#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 4D: full FMAP LCM checkpoint/restart audit.

Critical details:
- Version5 CLE-2000 cleanup (kdrcln) deletes generated files unless the
  sequential file data structure is declared with the FILE attribute.
- The initialized deck already creates FMAP. The official equality syntax
  therefore requires the in-place replacement form FMAP := FMAP FMSCPT1 ;
  rather than the new-object form FMAP := FMSCPT1 ;.
The checkpoint is declared as:
  SEQ_BINARY FMSCPT1 :: FILE '/absolute/path/FMSCPT1' ;
This is required for the file to survive the first DONJON process and be
imported by the second process. The path is explicit; no guessed directory
search is used. No CSV/log/state files are written.
"""
from __future__ import annotations

import argparse
import hashlib
import subprocess
import time
from pathlib import Path

import numpy as np
import stage4_state_timing_audit as s4

s3 = s4.s3
CHECKPOINT_NAME = "FMSCPT1"  # character*12 data-structure name
CHECKPOINT_PATH = (s3.ROOT.resolve() / CHECKPOINT_NAME)
CHUNKS = s4.CHUNKS
TOL = 5e-5


def seq_binary_decl() -> str:
    """Version5 FILE attribute prevents kdrcln from deleting the checkpoint."""
    physical_path = str(CHECKPOINT_PATH)
    if "'" in physical_path:
        raise RuntimeError("Checkpoint path cannot contain a single quote: " + physical_path)
    if len(physical_path) > 120:
        raise RuntimeError("Checkpoint path is unexpectedly long for CLE-2000: " + physical_path)
    return "SEQ_BINARY %s :: FILE '%s' ;\n" % (CHECKPOINT_NAME, physical_path)


def head_with_seq_binary(head: str) -> str:
    """Declare the persistent sequential-binary file after the first LCM list."""
    import re
    pattern = re.compile(r"(?ms)^LINKED_LIST\b.*?;")
    match = pattern.search(head)
    if not match:
        raise RuntimeError("Cannot find LINKED_LIST declaration in DONJON HEAD")
    return head[:match.end()] + "\n" + seq_binary_decl() + head[match.end():]


def build_snapshot_deck() -> str:
    return (head_with_seq_binary(s3.HEAD) + s4.MID_STATIC
            + s4.tinst_block(s3.STEP1) + s4.mid_exec(False)
            + CHECKPOINT_NAME + " := FMAP ;\nEND: ;\nQUIT .\n")


def build_import_pre_mid(field: str, lo: int, hi: int) -> str:
    # s3.HEAD has already created FMAP (SetFuelMap + SetBurnup).
    # IGE-294 equality grammar is NAME1 := [NAME1] NAME2 ;
    # To replace an existing LCM object with a sequential-binary import,
    # NAME1 must appear again on the RHS: FMAP := FMAP FMSCPT1 ;
    return (head_with_seq_binary(s3.HEAD)
            + "FMAP := FMAP " + CHECKPOINT_NAME + " ;\n"
            + s4.MID_STATIC + s4.tinst_block(s3.STEP2)
            + s4.dump_block(field, lo, hi) + "END: ;\nQUIT .\n")


def run_snapshot(deck: str, state_bytes: bytes, timeout: int) -> Path:
    s3.SETBURN.write_bytes(state_bytes)
    s3.DECK_DATA.write_text(deck, encoding="utf-8")
    s3.DECK_ROOT.write_text(deck, encoding="utf-8")
    if s3.RESULT.exists():
        s3.RESULT.unlink()
    if CHECKPOINT_PATH.exists():
        raise FileExistsError("Refusing to overwrite an existing checkpoint: " + str(CHECKPOINT_PATH))
    t0 = time.time()
    cp = subprocess.run(["./rdonjon", "Candu6.x2m"], cwd=str(s3.ROOT),
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                        text=True, errors="replace", timeout=timeout, check=False)
    elapsed = time.time() - t0
    result_text = s3.RESULT.read_text(encoding="utf-8", errors="replace") if s3.RESULT.exists() else ""
    if cp.returncode != 0:
        tail = "\n".join((cp.stdout + "\n" + result_text).splitlines()[-40:])
        raise RuntimeError("FMAP snapshot DONJON exit=%d\n%s" % (cp.returncode, tail))
    if not CHECKPOINT_PATH.is_file() or CHECKPOINT_PATH.stat().st_size <= 0:
        tail = "\n".join((cp.stdout + "\n" + result_text).splitlines()[-50:])
        raise RuntimeError(
            "DONJON reported an export but the explicitly FILE-declared checkpoint was not retained at: %s\n"
            "Expected deck declaration: %s\n%s" %
            (CHECKPOINT_PATH, seq_binary_decl().strip(), tail)
        )
    print("  [FMAP full-object export] %s size=%d bytes %.1fs" %
          (CHECKPOINT_PATH, CHECKPOINT_PATH.stat().st_size, elapsed))
    return CHECKPOINT_PATH


def collect_import_pre_mid(state_bytes: bytes, timeout: int):
    arrays = {}
    for field in ("B", "P"):
        parts = []
        for lo, hi in CHUNKS:
            tag = "S2-full-FMAP-restart-%s-%d-%d" % (field, lo, hi)
            deck = build_import_pre_mid(field, lo, hi)
            try:
                values = s4.run_dump_only(deck, state_bytes, tag, field, lo, hi, timeout)
            except Exception as exc:
                result_text = (s3.RESULT.read_text(encoding="utf-8", errors="replace")
                               if s3.RESULT.exists() else "<Candu6.result missing>")
                tail = "\n".join(result_text.splitlines()[-100:])
                print("\n--- DONJON import diagnostic (last 100 result lines) ---", flush=True)
                print(tail, flush=True)
                print("--- failed import deck statements ---", flush=True)
                for line in deck.splitlines():
                    if ("SEQ_BINARY FMSCPT1" in line or "FMAP := FMAP FMSCPT1" in line
                            or "TINST:" in line or "GETVAL 'BURN-INST'" in line):
                        print(line, flush=True)
                raise RuntimeError("%s: import/TINST/dump failed; DONJON result tail shown above; cause=%s"
                                   % (tag, exc)) from exc
            if not CHECKPOINT_PATH.is_file() or CHECKPOINT_PATH.stat().st_size <= 0:
                raise RuntimeError("Checkpoint disappeared after import call: " + str(CHECKPOINT_PATH))
            parts.append(values)
        arrays[field] = np.concatenate(parts)
    return {"burn": arrays["B"], "power": arrays["P"]}


def self_test():
    declaration = seq_binary_decl()
    assert declaration.startswith("SEQ_BINARY FMSCPT1 :: FILE '")
    assert declaration.rstrip().endswith(" ;")
    head = head_with_seq_binary(s3.HEAD)
    assert head.count(declaration) == 1
    source = build_snapshot_deck()
    assert source.index("REFUEL CHAN U10 -8") < source.index("FLUX := FLUD: SYSTEM TRACK")
    assert source.index("FLUX := FLUD: SYSTEM TRACK") < source.index("FMSCPT1 := FMAP ;")
    assert "SEQ_BINARY FMSCPT1 :: FILE '" in source
    restored = build_import_pre_mid("B", 1, 2280)
    assert restored.count("FMAP := FMAP FMSCPT1 ;") == 1
    assert restored.index(declaration.strip()) < restored.index("FMAP := FMAP FMSCPT1 ;")
    assert restored.index("FMAP := FMAP FMSCPT1 ;") < restored.index("REFUEL CHAN J07 -8")
    assert "FMAP := FMSCPT1 ;" not in restored
    assert restored.index("REFUEL CHAN J07 -8") < restored.index("GETVAL 'BURN-INST'")
    assert "RESINI:" not in restored
    print("自检 PASS：SEQ_BINARY 使用 DONJON Version5 FILE 属性保留完整 FMAP 文件；导出/导入均指向同一绝对路径；先导入再执行第二步 TINST。")


def main():
    ap = argparse.ArgumentParser(description="Full-FMAP checkpoint restart audit")
    ap.add_argument("--timeout", type=int, default=300)
    ap.add_argument("--self-test-only", action="store_true")
    args = ap.parse_args()
    self_test()
    if args.self_test_only:
        return
    if args.timeout <= 0:
        raise ValueError("--timeout must be positive")

    runner_sha = hashlib.sha256(Path(s3.__file__).resolve().read_bytes()).hexdigest()
    expected_runner_sha = "f97cc10e0339172e362e7305620d65f666321af605c0229df3d2c4d84d5c1d56"
    if runner_sha != expected_runner_sha:
        raise RuntimeError("stage3_batch_experiment.py SHA256 mismatch: " + runner_sha)
    if not s3.BACKUP_BURN.is_file() or not (s3.ROOT / "rdonjon").is_file():
        raise FileNotFoundError("Missing DONJON root, rdonjon, or SetBurnup_orig.c2m")
    base_bytes = s3.BACKUP_BURN.read_bytes()
    if s3.sha256_bytes(base_bytes) != s3.EXPECTED_BASE_SHA256:
        raise RuntimeError("Initial-state SHA256 mismatch; refusing to run")
    base_text = base_bytes.decode("utf-8")
    s3.parse_burnup(base_text)
    s3.read_state_arrays(base_text)
    if CHECKPOINT_PATH.exists():
        raise FileExistsError("Reserved checkpoint path already exists; preserve and inspect it first: " + str(CHECKPOINT_PATH))

    protected_paths = (s3.SETBURN, s3.DECK_DATA, s3.DECK_ROOT, s3.RESULT)
    protected = {p: s3.snapshot(p) for p in protected_paths}
    checkpoint_created = False
    try:
        print("========== Stage 4D：完整 FMAP 对象检查点续算审计 ==========")
        print("DONJON Version5 FILE 属性：防止 CLE-2000 kdrcln 在进程结束时删除检查点。")
        print("比较：Native = TINST1 → FLUD/FLPOW1 → TINST2；Restart = 导入完整 FMAP → TINST2。")
        print("初态 SHA256=" + s3.EXPECTED_BASE_SHA256)
        print("FMAP checkpoint：" + str(CHECKPOINT_PATH))
        print("预算：1 次完整 FMAP 导出 + 4 次 Native 数组导出 + 4 次 Restart 数组导出 = 9 次 DONJON 调用。")

        ckpt = run_snapshot(build_snapshot_deck(), base_bytes, args.timeout)
        checkpoint_created = True
        native = s4.collect_pre_mid(s4.build_native_pre_mid, base_bytes,
                                    "S2-native-pre-MID2", args.timeout)
        restart = collect_import_pre_mid(base_bytes, args.timeout)

        print("\n--- 第二步 TINST 后、第二次 FLUD/FLPOW 前：完整 FMAP 检查点对照 ---")
        s4.describe_diff(native["burn"], restart["burn"], "BURN-INST")
        s4.describe_diff(native["power"], restart["power"], "BUND-PW")
        db = float(np.max(np.abs(native["burn"] - restart["burn"])))
        dp = float(np.max(np.abs(native["power"] - restart["power"])))
        if db <= TOL and dp <= TOL:
            print("判定：PASS；完整 FMAP 检查点在匹配时序下恢复了第二步 TINST 所需状态（BURN/POWER max Δ 均 ≤ %.1e）。" % TOL)
        else:
            print("判定：未通过；完整 FMAP 序列化后仍有差异，下一步应转查 FMAP 之外的全局状态/求解路径。")
    finally:
        if checkpoint_created or CHECKPOINT_PATH.exists():
            try:
                CHECKPOINT_PATH.unlink(missing_ok=True)
                print("临时 FMAP 检查点已删除：" + str(CHECKPOINT_PATH))
            except Exception as exc:
                print("警告：临时 FMAP 检查点删除失败 %s: %s" % (CHECKPOINT_PATH, exc))
        for path, payload in protected.items():
            s3.restore(path, payload)
        print("文件恢复完成：SetBurnup.c2m、两个 Candu6.x2m 和原始 Candu6.result。")


if __name__ == "__main__":
    main()
