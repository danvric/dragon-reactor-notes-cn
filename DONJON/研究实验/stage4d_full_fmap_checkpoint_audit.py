#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 4D: serialize the complete DONJON FMAP LCM object and test restart.

Uses the already-audited Stage 4 deck builders and Stage 3 runner. The FMAP
checkpoint is a temporary SEQ_BINARY object (export/import via the documented
LCM equality module). It is deleted at exit; protected DONJON files are restored.
No CSV, log, or persistent state files are written.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
import time
from pathlib import Path

import numpy as np
import stage4_state_timing_audit as s4

s3 = s4.s3
CHECKPOINT_NAME = "FMSCPT1"  # <= 12 chars; temporary sequential-binary LCM file
# rdonjon executes the solver in the architecture directory; Candu6.result is
# written there too. SEQ_BINARY follows that same runtime working directory.
CHECKPOINT_DIRS = tuple(dict.fromkeys((s3.RESULT.parent, s3.ROOT, s3.DECK_DATA.parent)))
CHUNKS = s4.CHUNKS
TOL = 5e-5


def head_with_seq_binary(head: str) -> str:
    """Add the temporary sequential-binary declaration to the first LCM list."""
    pattern = re.compile(r"(?ms)^LINKED_LIST\b.*?;")
    match = pattern.search(head)
    if not match:
        raise RuntimeError("Cannot find LINKED_LIST declaration in DONJON HEAD")
    return head[:match.end()] + "\nSEQ_BINARY " + CHECKPOINT_NAME + " ;" + head[match.end():]


def build_snapshot_deck() -> str:
    return (head_with_seq_binary(s3.HEAD) + s4.MID_STATIC
            + s4.tinst_block(s3.STEP1) + s4.mid_exec(False)
            + CHECKPOINT_NAME + " := FMAP ;\nEND: ;\nQUIT .\n")


def build_import_pre_mid(field: str, lo: int, hi: int) -> str:
    # Import the entire FMAP before TINST2; unlike RESINI, this preserves all
    # nested LCM directories, including per-shift BSHIFT/PSHIFT/ISHIFT records.
    return (head_with_seq_binary(s3.HEAD)
            + "FMAP := " + CHECKPOINT_NAME + " ;\n"
            + s4.MID_STATIC + s4.tinst_block(s3.STEP2)
            + s4.dump_block(field, lo, hi) + "END: ;\nQUIT .\n")


def find_checkpoint_files() -> list[Path]:
    found = {}
    for directory in CHECKPOINT_DIRS:
        if directory.is_dir():
            for path in directory.glob(CHECKPOINT_NAME + "*"):
                if path.is_file() and path.stat().st_size > 0:
                    found[str(path.resolve())] = path
    return sorted(found.values(), key=lambda p: str(p))


def run_snapshot(deck: str, state_bytes: bytes, timeout: int) -> Path:
    s3.SETBURN.write_bytes(state_bytes)
    s3.DECK_DATA.write_text(deck, encoding="utf-8")
    s3.DECK_ROOT.write_text(deck, encoding="utf-8")
    if s3.RESULT.exists():
        s3.RESULT.unlink()
    t0 = time.time()
    cp = subprocess.run(["./rdonjon", "Candu6.x2m"], cwd=str(s3.ROOT),
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                        text=True, errors="replace", timeout=timeout, check=False)
    elapsed = time.time() - t0
    result_text = s3.RESULT.read_text(encoding="utf-8", errors="replace") if s3.RESULT.exists() else ""
    if cp.returncode != 0:
        tail = "\n".join((cp.stdout + "\n" + result_text).splitlines()[-35:])
        raise RuntimeError("FMAP snapshot DONJON exit=%d\n%s" % (cp.returncode, tail))
    candidates = find_checkpoint_files()
    if not candidates:
        tail = "\n".join((cp.stdout + "\n" + result_text).splitlines()[-35:])
        raise RuntimeError("DONJON returned 0 but did not create %s sequential-binary file.\n%s" %
                           (CHECKPOINT_NAME, tail))
    # Exact logical name should be preferred; reject ambiguity rather than
    # importing an arbitrary similarly named file.
    exact = [p for p in candidates if p.name.rstrip() == CHECKPOINT_NAME]
    if len(exact) == 1:
        target = exact[0]
    elif len(candidates) == 1:
        target = candidates[0]
    else:
        raise RuntimeError("Ambiguous temporary FMAP checkpoint files: " +
                           ", ".join(p.name for p in candidates))
    print("  [FMAP full-object export] %s size=%d bytes %.1fs" %
          (target.name, target.stat().st_size, elapsed))
    return target


def collect_import_pre_mid(state_bytes: bytes, timeout: int):
    arrays = {}
    for field in ("B", "P"):
        parts = []
        for lo, hi in CHUNKS:
            tag = "S2-full-FMAP-restart-%s-%d-%d" % (field, lo, hi)
            values = s4.run_dump_only(build_import_pre_mid(field, lo, hi), state_bytes,
                                      tag, field, lo, hi, timeout)
            parts.append(values)
        arrays[field] = np.concatenate(parts)
    return {"burn": arrays["B"], "power": arrays["P"]}


def self_test():
    head = head_with_seq_binary(s3.HEAD)
    assert head.count("SEQ_BINARY " + CHECKPOINT_NAME + " ;") == 1
    source = build_snapshot_deck()
    assert source.index("REFUEL CHAN U10 -8") < source.index("FLUX := FLUD: SYSTEM TRACK")
    assert source.index("FLUX := FLUD: SYSTEM TRACK") < source.index(CHECKPOINT_NAME + " := FMAP ;")
    restored = build_import_pre_mid("B", 1, 2280)
    assert restored.index("FMAP := " + CHECKPOINT_NAME + " ;") < restored.index("REFUEL CHAN J07 -8")
    assert restored.index("REFUEL CHAN J07 -8") < restored.index("GETVAL 'BURN-INST'")
    assert "RESINI:" not in restored
    assert "SEQ_BINARY " + CHECKPOINT_NAME + " ;" in restored
    print("自检 PASS：完整 FMAP 先导出到临时 SEQ_BINARY，再由独立进程导入后执行第二步 TINST；不会退回 BURN+POWER 数组重建。")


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

    # The previous run's export completed, but its wrapper failed to find the
    # file because it searched ROOT while rdonjon wrote beside Candu6.result.
    # Reuse exactly one non-empty reserved checkpoint in the solver directory;
    # reject ambiguous locations or collisions elsewhere.
    existing = find_checkpoint_files()
    reusable = None
    if existing:
        expected_runtime_dir = s3.RESULT.parent.resolve()
        runtime_matches = [p for p in existing if p.parent.resolve() == expected_runtime_dir]
        if len(existing) == 1 and len(runtime_matches) == 1:
            reusable = runtime_matches[0]
            print("检测到上次已成功导出的临时 FMAP：%s（将直接复用，跳过重复导出）" % reusable)
        else:
            raise RuntimeError("Temporary-name collision/ambiguous path; inspect before running: " +
                               ", ".join(str(p) for p in existing))
    protected_paths = (s3.SETBURN, s3.DECK_DATA, s3.DECK_ROOT, s3.RESULT)
    protected = {p: s3.snapshot(p) for p in protected_paths}
    created = []
    try:
        print("========== Stage 4D：完整 FMAP 对象检查点续算审计 ==========")
        print("目标：直接保存/恢复完整 FMAP LCM，保留 RESINI 数组写回遗漏的换料历史目录。")
        print("比较：Native = TINST1 → FLUD/FLPOW1 → TINST2；Restart = 导入完整 FMAP → TINST2。")
        print("初态 SHA256=" + s3.EXPECTED_BASE_SHA256)
        print("预算：1 次完整 FMAP 导出 + 4 次 Native 数组导出 + 4 次 Restart 数组导出 = 9 次 DONJON 调用。")

        ckpt = reusable if reusable is not None else run_snapshot(build_snapshot_deck(), base_bytes, args.timeout)
        created.append(ckpt)
        print("完整 FMAP 检查点路径：%s" % ckpt.resolve())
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
        for path in created:
            try:
                path.unlink(missing_ok=True)
            except Exception as exc:
                print("警告：临时检查点删除失败 %s: %s" % (path, exc))
        # Clean any file variants created under the reserved, collision-checked prefix.
        for path in find_checkpoint_files():
            try:
                path.unlink()
            except Exception as exc:
                print("警告：临时文件删除失败 %s: %s" % (path, exc))
        for path, payload in protected.items():
            s3.restore(path, payload)
        print("文件恢复完成：SetBurnup.c2m、两个 Candu6.x2m、原始 Candu6.result；临时 FMAP 检查点已清理。")


if __name__ == "__main__":
    main()
