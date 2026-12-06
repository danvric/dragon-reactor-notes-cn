#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 4E: five-step recursive full-FMAP checkpoint audit (DONJON 5).

The audit compares complete FMAP restart against a continuous in-process path.
Each comparison is made after TINST_n and before MID_n, using all 4560 BURN-INST
and BUND-PW values. Restart checkpoints are exported after the matching MID_n.

Uses the already verified DONJON 5 sequential-binary grammar from Stage 4D:
  SEQ_BINARY FMSCPTO :: FILE '/absolute/path/FMSCPTO' ;
  FMSCPTO := FMAP ;
  FMAP := FMAP FMSCPTI ;

No RESINI state reconstruction. No CSV/log/state files are written.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import subprocess
import time
from pathlib import Path

import numpy as np
import stage4_state_timing_audit as s4

s3 = s4.s3
ROOT = Path(s3.ROOT).resolve()
IN_NAME = "FMSCPTI"
OUT_NAME = "FMSCPTO"
IN_PATH = ROOT / IN_NAME
OUT_PATH = ROOT / OUT_NAME
CHUNKS = ((1, 2280), (2281, 4560))
TOL = 5e-5

# Exact channel + direction order from rows 1..5 of the v16 action CSV.
ACTIONS = (
    (("U10", -8), ("U13", 8), ("N14", 8), ("L10", 8)),
    (("J07", -8), ("K16", -8), ("H09", 8), ("N09", -8)),
    (("E12", 8), ("Q12", -8), ("M17", 8), ("H11", 8)),
    (("J16", 8), ("N06", 8), ("V17", -8), ("G18", 8)),
    (("O15", 8), ("R10", 8), ("O01", 8), ("K07", 8)),
)


def _seq_decl(name: str, path: Path) -> str:
    physical_path = str(path.resolve())
    if "'" in physical_path or len(physical_path) > 120:
        raise RuntimeError("Invalid absolute SEQ_BINARY FILE path: " + physical_path)
    return "SEQ_BINARY %s :: FILE '%s' ;\n" % (name, physical_path)


def _head_with_seq_files(*names: str) -> str:
    match = re.search(r"(?ms)^LINKED_LIST\b.*?;", s3.HEAD)
    if not match:
        raise RuntimeError("Cannot locate LINKED_LIST declaration in DONJON HEAD")
    declarations = ""
    for name in names:
        path = IN_PATH if name == IN_NAME else OUT_PATH
        declarations += _seq_decl(name, path)
    return s3.HEAD[:match.end()] + "\n" + declarations + s3.HEAD[match.end():]


def _end() -> str:
    return "END: ;\nQUIT .\n"


def _export_out() -> str:
    return OUT_NAME + " := FMAP ;\n"


def build_initial_checkpoint() -> str:
    """Step 1: initial state -> TINST -> full MID -> export FMAP_1."""
    return (_head_with_seq_files(OUT_NAME) + s4.MID_STATIC
            + s4.tinst_block(ACTIONS[0]) + s4.mid_exec(False)
            + _export_out() + _end())


def build_step2_checkpoint() -> str:
    """Fresh process imports FMAP_1 -> TINST_2 -> MID_2 -> export FMAP_2."""
    return (_head_with_seq_files(IN_NAME, OUT_NAME)
            + "FMAP := FMAP " + IN_NAME + " ;\n"
            + s4.MID_STATIC + s4.tinst_block(ACTIONS[1])
            + s4.mid_exec(False) + _export_out() + _end())


def build_native_reference(step: int, field: str, lo: int, hi: int) -> str:
    """Native path: replay steps 1..step in one process, dump immediately post-TINST."""
    if not 3 <= step <= 5:
        raise ValueError("native reference step must be 3..5")
    body = [_head_with_seq_files(), s4.MID_STATIC]
    for i in range(step - 1):
        body.append(s4.tinst_block(ACTIONS[i]))
        # Native continuous path: first FLUD starts fresh; subsequent FLUD reuses FLUX.
        body.append(s4.mid_exec(i > 0))
    body.append(s4.tinst_block(ACTIONS[step - 1]))
    body.append(s4.dump_block(field, lo, hi))  # comparison point: before current MID
    body.append(_end())
    return "".join(body)


def build_restart_step(step: int, field: str, lo: int, hi: int) -> str:
    """Restart path: import FMAP_(step-1), TINST_n, dump, MID_n, export FMAP_n."""
    if not 3 <= step <= 5:
        raise ValueError("restart step must be 3..5")
    return (_head_with_seq_files(IN_NAME, OUT_NAME)
            + "FMAP := FMAP " + IN_NAME + " ;\n"
            + s4.MID_STATIC + s4.tinst_block(ACTIONS[step - 1])
            + s4.dump_block(field, lo, hi)
            + s4.mid_exec(False) + _export_out() + _end())


def _result_tail() -> str:
    return (s3.RESULT.read_text(encoding="utf-8", errors="replace")
            if s3.RESULT.exists() else "<Candu6.result missing>")


def _run_export_only(deck: str, state_bytes: bytes, tag: str, timeout: int) -> None:
    """Run a checkpoint-only deck; do not route it through the array-dump parser."""
    OUT_PATH.unlink(missing_ok=True)
    s3.SETBURN.write_bytes(state_bytes)
    s3.DECK_DATA.write_text(deck, encoding="utf-8")
    s3.DECK_ROOT.write_text(deck, encoding="utf-8")
    if s3.RESULT.exists():
        s3.RESULT.unlink()
    t0 = time.time()
    try:
        cp = subprocess.run(
            ["./rdonjon", "Candu6.x2m"], cwd=str(ROOT),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, errors="replace", timeout=timeout, check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("%s: DONJON timed out after %ss" % (tag, timeout)) from exc
    elapsed = time.time() - t0
    result_text = _result_tail()
    if cp.returncode != 0:
        tail = "\n".join((cp.stdout + "\n" + result_text).splitlines()[-100:])
        raise RuntimeError("%s: DONJON exit=%d\n%s" % (tag, cp.returncode, tail))
    if not OUT_PATH.is_file() or OUT_PATH.stat().st_size <= 0:
        tail = "\n".join((cp.stdout + "\n" + result_text).splitlines()[-100:])
        raise RuntimeError(
            "%s: DONJON returned 0 but did not retain the full FMAP checkpoint at %s.\n%s"
            % (tag, OUT_PATH, tail)
        )
    print("  [%s] full FMAP export %s size=%d bytes %.1fs" %
          (tag, OUT_PATH, OUT_PATH.stat().st_size, elapsed), flush=True)


def _run_array_dump(deck: str, state_bytes: bytes, tag: str, field: str,
                    lo: int, hi: int, timeout: int, require_checkpoint: bool):
    """Run a single BURN/POWER chunk; use the Stage-4 parser already proven on DONJON 5."""
    OUT_PATH.unlink(missing_ok=True)
    t0 = time.time()
    try:
        values = s4.run_dump_only(deck, state_bytes, tag, field, lo, hi, timeout)
    except Exception as exc:
        tail = "\n".join(_result_tail().splitlines()[-100:])
        print("\n--- DONJON diagnostic: last 100 Candu6.result lines ---", flush=True)
        print(tail, flush=True)
        print("--- failed deck: SEQ_BINARY / import / TINST / export statements ---", flush=True)
        for line in deck.splitlines():
            if ("SEQ_BINARY " in line or "FMAP := FMAP FMSCPTI" in line
                    or "REFUEL CHAN " in line or "FMSCPTO := FMAP" in line):
                print(line, flush=True)
        raise RuntimeError("%s: array export/import chain failed: %s" % (tag, exc)) from exc
    if require_checkpoint and (not OUT_PATH.is_file() or OUT_PATH.stat().st_size <= 0):
        tail = "\n".join(_result_tail().splitlines()[-100:])
        raise RuntimeError("%s: array dump succeeded but next FMAP checkpoint is missing.\n%s"
                           % (tag, tail))
    return values, time.time() - t0


def _write_initial_checkpoint(base_bytes: bytes, timeout: int) -> None:
    print("[checkpoint] 导出第 1 步完整 FMAP", flush=True)
    _run_export_only(build_initial_checkpoint(), base_bytes, "FMAP-step1-export", timeout)
    os.replace(OUT_PATH, IN_PATH)
    print("  已建立 FMAP_1：%s size=%d bytes" % (IN_PATH, IN_PATH.stat().st_size), flush=True)


def _write_step2_checkpoint(base_bytes: bytes, timeout: int) -> None:
    print("[checkpoint] 独立进程导入 FMAP_1，执行第 2 步并导出 FMAP_2", flush=True)
    _run_export_only(build_step2_checkpoint(), base_bytes, "FMAP-step2-export", timeout)
    IN_PATH.unlink(missing_ok=True)
    os.replace(OUT_PATH, IN_PATH)
    print("  已建立 FMAP_2：%s size=%d bytes" % (IN_PATH, IN_PATH.stat().st_size), flush=True)


def _collect_step(deck_builder, step: int, state_bytes: bytes, timeout: int,
                  label: str, require_checkpoint: bool):
    arrays = {}
    for field in ("B", "P"):
        parts = []
        for lo, hi in CHUNKS:
            tag = "%s-step%d-%s-%d-%d" % (label, step, field, lo, hi)
            deck = deck_builder(step, field, lo, hi)
            values, elapsed = _run_array_dump(deck, state_bytes, tag, field, lo, hi,
                                              timeout, require_checkpoint)
            parts.append(values)
            print("  [%s] %s %d..%d %d values %.1fs" %
                  (label, field, lo, hi, len(values), elapsed), flush=True)
        arrays[field] = np.concatenate(parts)
    return {"burn": arrays["B"], "power": arrays["P"]}


def _compare(step: int, native: dict, restart: dict) -> tuple[float, float]:
    print("\n--- Step %d：TINST 后、当前 MID 前对照 ---" % step, flush=True)
    s4.describe_diff(native["burn"], restart["burn"], "BURN-INST")
    s4.describe_diff(native["power"], restart["power"], "BUND-PW")
    db = float(np.max(np.abs(native["burn"] - restart["burn"])))
    dp = float(np.max(np.abs(native["power"] - restart["power"])))
    print("  step result: %s" % ("PASS" if db <= TOL and dp <= TOL else "FAIL"), flush=True)
    return db, dp


def self_test() -> None:
    init = build_initial_checkpoint()
    s2 = build_step2_checkpoint()
    assert "SEQ_BINARY FMSCPTO :: FILE '" in init
    assert _seq_decl(OUT_NAME, OUT_PATH) in init
    assert "FMSCPTO := FMAP ;" in init
    assert init.index("REFUEL CHAN U10 -8") < init.index("FLUX := FLUD: SYSTEM TRACK") < init.index("FMSCPTO := FMAP ;")
    assert "SEQ_BINARY FMSCPTI :: FILE '" in s2 and "SEQ_BINARY FMSCPTO :: FILE '" in s2
    assert s2.count("FMAP := FMAP FMSCPTI ;") == 1
    assert s2.index("FMAP := FMAP FMSCPTI ;") < s2.index("REFUEL CHAN J07 -8")
    assert s2.index("FLUX := FLUD: SYSTEM TRACK") < s2.index("FMSCPTO := FMAP ;")
    assert "GETVAL 'BURN-INST'" not in init + s2  # checkpoint-only calls are not parsed as array dumps
    for step in (3, 4, 5):
        native = build_native_reference(step, "B", 1, 2280)
        restart = build_restart_step(step, "B", 1, 2280)
        assert native.count("FMAP := TINST:") == step
        assert native.count("FLUX := FLUD: SYSTEM TRACK") == 1
        assert native.count("FLUX := FLUD: FLUX SYSTEM TRACK") == step - 2
        assert restart.count("FMAP := TINST:") == 1
        assert restart.count("FMAP := FMAP FMSCPTI ;") == 1
        assert restart.index("FMAP := FMAP FMSCPTI ;") < restart.index("REFUEL CHAN " + ACTIONS[step - 1][0][0])
        assert restart.index("GETVAL 'BURN-INST'") < restart.index("FLUX := FLUD: SYSTEM TRACK")
        assert restart.index("FLUX := FLUD: SYSTEM TRACK") < restart.index("FMSCPTO := FMAP ;")
        assert "RESINI:" not in native + restart
        assert len(s4.dump_block("B", 1, 2280).splitlines()) == 4560
        assert len(native.splitlines()) < 9999 and len(restart.splitlines()) < 9999
    assert len(ACTIONS) == 5
    print("自检 PASS：checkpoint-only deck 独立执行并验证 FMAP 文件；数组对照使用已验证的 GETVAL 分块解析；Native 复用连续 FLUX，Restart 每步独立导入完整 FMAP；各 deck 均低于 9999 条指令。")


def main() -> None:
    ap = argparse.ArgumentParser(description="Five-step recursive full-FMAP checkpoint audit")
    ap.add_argument("--timeout", type=int, default=300)
    ap.add_argument("--self-test-only", action="store_true")
    args = ap.parse_args()
    self_test()
    if args.self_test_only:
        return
    if args.timeout <= 0:
        raise ValueError("--timeout must be positive")

    runner_path = Path(s3.__file__).resolve()
    runner_sha = hashlib.sha256(runner_path.read_bytes()).hexdigest()
    expected_runner_sha = "f97cc10e0339172e362e7305620d65f666321af605c0229df3d2c4d84d5c1d56"
    if runner_sha != expected_runner_sha:
        raise RuntimeError("stage3_batch_experiment.py SHA256 mismatch: " + runner_sha)
    if not s3.BACKUP_BURN.is_file() or not (s3.ROOT / "rdonjon").is_file():
        raise FileNotFoundError("Missing DONJON root, rdonjon, or SetBurnup_orig.c2m")
    base_bytes = s3.BACKUP_BURN.read_bytes()
    if s3.sha256_bytes(base_bytes) != s3.EXPECTED_BASE_SHA256:
        raise RuntimeError("Initial-state SHA256 mismatch; refusing to run")
    if IN_PATH.exists() or OUT_PATH.exists():
        raise FileExistsError("Refusing to overwrite pre-existing FMAP file(s): %s %s" %
                              (IN_PATH, OUT_PATH))

    protected_paths = (s3.SETBURN, s3.DECK_DATA, s3.DECK_ROOT, s3.RESULT)
    protected = {p: s3.snapshot(p) for p in protected_paths}
    try:
        print("========== Stage 4E：五步递归完整 FMAP 检查点审计 ==========")
        print("动作：v16 CSV 第 1–5 步；每步 0.8 DAY → REFUEL → 1.2 DAY。")
        print("Native：同一进程逐步 TINST/MID；Restart：每步新进程导入上一完整 FMAP，再推进并生成下一检查点。")
        print("初态 SHA256=" + s3.EXPECTED_BASE_SHA256)
        print("预算：2 次生成第 1、2 步检查点 + 24 次第 3–5 步状态对照 = 最多 26 次 DONJON 调用。")

        _write_initial_checkpoint(base_bytes, args.timeout)
        _write_step2_checkpoint(base_bytes, args.timeout)

        results = []
        for step in (3, 4, 5):
            # Native reference replays from the immutable original state in one process.
            native = _collect_step(build_native_reference, step, base_bytes,
                                   args.timeout, "Native", False)
            # Restart consumes FMAP_(step-1); each chunk repeats the same deterministic
            # step from that unchanged input checkpoint. The final chunk leaves FMAP_step.
            restart = _collect_step(build_restart_step, step, base_bytes,
                                    args.timeout, "Restart", True)
            db, dp = _compare(step, native, restart)
            results.append((step, db, dp))
            if db > TOL or dp > TOL:
                print("停止：第 %d 步未通过，不继续传播偏差。" % step, flush=True)
                break
            IN_PATH.unlink(missing_ok=True)
            os.replace(OUT_PATH, IN_PATH)
            print("  已推进递归检查点至 FMAP_%d。" % step, flush=True)

        passed = len(results) == 3 and all(db <= TOL and dp <= TOL for _, db, dp in results)
        print("\n========== Stage 4E 总结 ==========")
        for step, db, dp in results:
            print("step%d: BURN maxΔ=%.8g; POWER maxΔ=%.8g" % (step, db, dp))
        if passed:
            print("总判定：PASS；v16 前五步（10 天）完整 FMAP 递归续算中，step 3–5 的 BURN/POWER 全部在 %.1e 内一致。" % TOL)
        else:
            print("总判定：未通过或提前停止；不可进入 180 步检查点闭环。")
    finally:
        for path in (IN_PATH, OUT_PATH):
            try:
                path.unlink(missing_ok=True)
            except Exception as exc:
                print("警告：临时检查点清理失败 %s: %s" % (path, exc), flush=True)
        for path, payload in protected.items():
            s3.restore(path, payload)
        print("文件恢复完成：SetBurnup.c2m、两个 Candu6.x2m 和原始 Candu6.result；临时 FMAP 检查点已清理。", flush=True)


if __name__ == "__main__":
    main()
