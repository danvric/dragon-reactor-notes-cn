#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 4F: ten-step recursive full-FMAP checkpoint audit (DONJON 5.0.12).

Extends the user-run Stage 4E five-step audit without changing its proven
DONJON grammar or comparison method. The tested v16 actions 1..10 are replayed
on a continuous Native path and a recursively restored full-FMAP Restart path.
At steps 3..10, compare all 4560 BURN-INST and 4560 BUND-PW values immediately
after TINST and before that step's MID (FLUD/FLPOW).

Full-FMAP grammar is the Stage 4D/4E user-verified form:
  SEQ_BINARY FMSCPTO :: FILE '/absolute/path/FMSCPTO' ;
  FMSCPTO := FMAP ;
  FMAP := FMAP FMSCPTI ;

No RESINI state reconstruction. The only persisted state between steps is the
serialized FMAP checkpoint. Runtime DONJON outputs and protected input files
are restored/cleaned in finally, including on Ctrl+C.
"""
from __future__ import annotations

import argparse
import ast
import csv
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
SCRIPT_DIR = Path(__file__).resolve().parent
IN_NAME = "FMSCPTI"
OUT_NAME = "FMSCPTO"
IN_PATH = ROOT / IN_NAME
OUT_PATH = ROOT / OUT_NAME
CHUNKS = ((1, 2280), (2281, 4560))
ARRAY_SIZE = 4560
TOL = 5e-5
N_STEPS = 10

# Git blob SHA-1 of DONJON/换料闭环/ai_loop16_v16.csv on the pinned research branch.
# Runtime validation checks both this immutable source file and the exact first
# ten channel/direction assignments used below.
EXPECTED_V16_CSV_BLOB_SHA1 = "efbd5d29d787a302ced70a7b68ebe04556b6472b"
V16_CSV_CANDIDATES = (
    SCRIPT_DIR / "ai_loop16_v16.csv",         # Same directory as the audit script (user layout)
    ROOT / "ai_loop16_v16.csv",              # DONJON root exposed by the Stage 3 runner
    SCRIPT_DIR / "换料闭环" / "ai_loop16_v16.csv",  # Repository-style subdirectory layout
    ROOT / "换料闭环" / "ai_loop16_v16.csv",
    ROOT.parent / "换料闭环" / "ai_loop16_v16.csv",  # Legacy sibling layout
)

# First ten exact action rows from the pinned v16 CSV; CSV validation below is
# the authority at run time, so accidental local edits stop before DONJON runs.
ACTIONS = (
    (("U10", -8), ("U13", 8), ("N14", 8), ("L10", 8)),
    (("J07", -8), ("K16", -8), ("H09", 8), ("N09", -8)),
    (("E12", 8), ("Q12", -8), ("M17", 8), ("H11", 8)),
    (("J16", 8), ("N06", 8), ("V17", -8), ("G18", 8)),
    (("O15", 8), ("R10", 8), ("O01", 8), ("K07", 8)),
    (("O04", -8), ("M02", -8), ("F09", 8), ("R17", -8)),
    (("N22", 8), ("P09", -8), ("P07", -8), ("H08", -8)),
    (("Q14", -8), ("U15", 8), ("E19", -8), ("M04", -8)),
    (("J19", -8), ("G14", 8), ("E13", -8), ("O11", 8)),
    (("J15", -8), ("J21", -8), ("R09", -8), ("J13", -8)),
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
    """Step 1: original state -> TINST -> full MID -> export FMAP_1."""
    return (_head_with_seq_files(OUT_NAME) + s4.MID_STATIC
            + s4.tinst_block(ACTIONS[0]) + s4.mid_exec(False)
            + _export_out() + _end())


def build_step2_checkpoint() -> str:
    """Fresh process imports FMAP_1 -> TINST_2 -> full MID -> export FMAP_2."""
    return (_head_with_seq_files(IN_NAME, OUT_NAME)
            + "FMAP := FMAP " + IN_NAME + " ;\n"
            + s4.MID_STATIC + s4.tinst_block(ACTIONS[1])
            + s4.mid_exec(False) + _export_out() + _end())


def build_native_reference(step: int, field: str, lo: int, hi: int) -> str:
    """Native path: replay steps 1..step in one process; dump after current TINST."""
    if not 3 <= step <= N_STEPS:
        raise ValueError("native reference step must be 3..%d" % N_STEPS)
    body = [_head_with_seq_files(), s4.MID_STATIC]
    for i in range(step - 1):
        body.append(s4.tinst_block(ACTIONS[i]))
        # Same continuous Native sequence as Stage 4E: fresh FLUX at step 1,
        # then retain/update FLUX through subsequent in-process MID calculations.
        body.append(s4.mid_exec(i > 0))
    body.append(s4.tinst_block(ACTIONS[step - 1]))
    body.append(s4.dump_block(field, lo, hi))  # before current step's MID
    body.append(_end())
    return "".join(body)


def build_restart_step(step: int, field: str, lo: int, hi: int) -> str:
    """Fresh process: import FMAP_(step-1), TINST_n, dump, MID_n, export FMAP_n."""
    if not 3 <= step <= N_STEPS:
        raise ValueError("restart step must be 3..%d" % N_STEPS)
    return (_head_with_seq_files(IN_NAME, OUT_NAME)
            + "FMAP := FMAP " + IN_NAME + " ;\n"
            + s4.MID_STATIC + s4.tinst_block(ACTIONS[step - 1])
            + s4.dump_block(field, lo, hi)
            + s4.mid_exec(False) + _export_out() + _end())


def _result_tail() -> str:
    return (s3.RESULT.read_text(encoding="utf-8", errors="replace")
            if s3.RESULT.exists() else "<Candu6.result missing>")


def _run_export_only(deck: str, state_bytes: bytes, tag: str, timeout: int) -> None:
    """Execute a checkpoint-only deck; deliberately bypass the GETVAL parser."""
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
            "%s: DONJON returned 0 but no non-empty FMAP checkpoint was retained at %s.\n%s"
            % (tag, OUT_PATH, tail)
        )
    print("  [%s] full FMAP export %s size=%d bytes %.1fs" %
          (tag, OUT_PATH, OUT_PATH.stat().st_size, elapsed), flush=True)


def _run_array_dump(deck: str, state_bytes: bytes, tag: str, field: str,
                    lo: int, hi: int, timeout: int, require_checkpoint: bool):
    """Use the GETVAL parser proven by Stages 4D/4E; enforce complete finite arrays."""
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
    values = np.asarray(values, dtype=np.float64)
    if values.shape != (hi - lo + 1,) or not np.isfinite(values).all():
        raise RuntimeError("%s: invalid %s array shape=%s or contains NaN/Inf" %
                           (tag, field, values.shape))
    if require_checkpoint and (not OUT_PATH.is_file() or OUT_PATH.stat().st_size <= 0):
        tail = "\n".join(_result_tail().splitlines()[-100:])
        raise RuntimeError("%s: array dump succeeded but next FMAP checkpoint is missing.\n%s"
                           % (tag, tail))
    return values, time.time() - t0


def _checkpoint_digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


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
    for key, label in (("burn", "BURN-INST"), ("power", "BUND-PW")):
        for route, group in (("Native", native), ("Restart", restart)):
            arr = np.asarray(group[key], dtype=np.float64)
            if arr.shape != (ARRAY_SIZE,) or not np.isfinite(arr).all():
                raise RuntimeError("step %d %s %s array invalid: shape=%s" %
                                   (step, route, label, arr.shape))
    print("\n--- Step %d：TINST 后、当前 MID 前对照 ---" % step, flush=True)
    s4.describe_diff(native["burn"], restart["burn"], "BURN-INST")
    s4.describe_diff(native["power"], restart["power"], "BUND-PW")
    db = float(np.max(np.abs(native["burn"] - restart["burn"])))
    dp = float(np.max(np.abs(native["power"] - restart["power"])))
    print("  step result: %s" % ("PASS" if db <= TOL and dp <= TOL else "FAIL"), flush=True)
    return db, dp


def _git_blob_sha1(path: Path) -> str:
    data = path.read_bytes()
    header = ("blob %d\0" % len(data)).encode("ascii")
    return hashlib.sha1(header + data).hexdigest()


def verify_v16_action_source() -> Path:
    """Pin the exact CSV blob and ensure the first ten rows match ACTIONS."""
    existing = [p for p in V16_CSV_CANDIDATES if p.is_file()]
    if not existing:
        raise FileNotFoundError(
            "找不到 ai_loop16_v16.csv。请将该 CSV 放在 DONJON 根目录（与本脚本同目录）；"
            "也兼容换料闭环/子目录。实际查找位置：%s" %
            " ; ".join(str(p) for p in V16_CSV_CANDIDATES)
        )
    matches = []
    for path in existing:
        blob = _git_blob_sha1(path)
        if blob == EXPECTED_V16_CSV_BLOB_SHA1:
            matches.append(path)
    if not matches:
        actual = "; ".join("%s=%s" % (p, _git_blob_sha1(p)) for p in existing)
        raise RuntimeError(
            "v16 CSV 与已审计 GitHub 文件不一致；为防止动作序列漂移，停止 DONJON 运行。\n"
            "expected Git blob SHA1=%s\nactual: %s" % (EXPECTED_V16_CSV_BLOB_SHA1, actual)
        )
    csv_path = matches[0]
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if len(rows) < N_STEPS:
        raise RuntimeError("v16 CSV 只有 %d 行，少于要求的前 %d 步" % (len(rows), N_STEPS))
    parsed = []
    for i, row in enumerate(rows[:N_STEPS], start=1):
        if int(row.get("Step", "-1")) != i:
            raise RuntimeError("v16 CSV 第 %d 行 Step 字段不匹配" % i)
        channels = ast.literal_eval(row["Channels"])
        directions = [int(x) for x in row["Dirs"].split()]
        if not isinstance(channels, list) or len(channels) != 4 or len(directions) != 4:
            raise RuntimeError("v16 CSV 第 %d 步不是四通道换料动作" % i)
        if any(not isinstance(ch, str) or not re.fullmatch(r"[A-Z]\d{2}", ch) for ch in channels):
            raise RuntimeError("v16 CSV 第 %d 步含非法通道名" % i)
        if any(d not in (-8, 8) for d in directions):
            raise RuntimeError("v16 CSV 第 %d 步含非 ±8 的换料方向" % i)
        parsed.append(tuple(zip(channels, directions)))
    if tuple(parsed) != ACTIONS:
        raise RuntimeError("脚本内前十步动作与 v16 CSV 不一致；停止 DONJON 运行")
    print("v16 动作源验证 PASS：%s；Git blob SHA1=%s" % (csv_path, EXPECTED_V16_CSV_BLOB_SHA1), flush=True)
    return csv_path


def self_test() -> None:
    init = build_initial_checkpoint()
    step2 = build_step2_checkpoint()
    assert len(ACTIONS) == N_STEPS == 10
    assert "SEQ_BINARY FMSCPTO :: FILE '" in init
    assert _seq_decl(OUT_NAME, OUT_PATH) in init
    assert "FMSCPTO := FMAP ;" in init
    assert init.index("REFUEL CHAN U10 -8") < init.index("FLUX := FLUD: SYSTEM TRACK") < init.index("FMSCPTO := FMAP ;")
    assert "SEQ_BINARY FMSCPTI :: FILE '" in step2 and "SEQ_BINARY FMSCPTO :: FILE '" in step2
    assert step2.count("FMAP := FMAP FMSCPTI ;") == 1
    assert step2.index("FMAP := FMAP FMSCPTI ;") < step2.index("REFUEL CHAN J07 -8")
    assert step2.index("FLUX := FLUD: SYSTEM TRACK") < step2.index("FMSCPTO := FMAP ;")
    assert "GETVAL 'BURN-INST'" not in init + step2

    for step in range(3, N_STEPS + 1):
        for field in ("B", "P"):
            for lo, hi in CHUNKS:
                native = build_native_reference(step, field, lo, hi)
                restart = build_restart_step(step, field, lo, hi)
                current_action = ACTIONS[step - 1]
                first_current_refuel = "REFUEL CHAN %s %d" % current_action[0]
                assert native.count("FMAP := TINST:") == step
                assert native.count("REFUEL CHAN ") == step * 4
                assert native.count("FLUX := FLUD: SYSTEM TRACK") == 1
                assert native.count("FLUX := FLUD: FLUX SYSTEM TRACK") == step - 2
                assert restart.count("FMAP := TINST:") == 1
                assert restart.count("REFUEL CHAN ") == 4
                assert restart.count("FMAP := FMAP FMSCPTI ;") == 1
                assert restart.index("FMAP := FMAP FMSCPTI ;") < restart.index(first_current_refuel)
                assert restart.index(first_current_refuel) < restart.index("GETVAL '")
                assert restart.index("GETVAL '") < restart.index("FLUX := FLUD: SYSTEM TRACK")
                assert restart.index("FLUX := FLUD: SYSTEM TRACK") < restart.index("FMSCPTO := FMAP ;")
                assert "RESINI:" not in native + restart
                assert len(s4.dump_block(field, lo, hi).splitlines()) == (hi - lo + 1) * 2
                assert len(native.splitlines()) < 9999 and len(restart.splitlines()) < 9999
    print("自检 PASS：10 步动作完整；Native 连续 FLUX 与 Restart 独立 FMAP 导入时序正确；"
          "所有比较 deck 均在 9999 条指令限制内，数组分块完整且比较点位于 TINST 后/MID 前。", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description="Ten-step recursive full-FMAP checkpoint audit")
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
    verify_v16_action_source()
    if not s3.BACKUP_BURN.is_file() or not (ROOT / "rdonjon").is_file():
        raise FileNotFoundError("Missing DONJON root, rdonjon, or SetBurnup_orig.c2m")
    base_bytes = s3.BACKUP_BURN.read_bytes()
    if s3.sha256_bytes(base_bytes) != s3.EXPECTED_BASE_SHA256:
        raise RuntimeError("Initial-state SHA256 mismatch; refusing to run")
    base_text = base_bytes.decode("utf-8")
    s3.parse_burnup(base_text)
    s3.read_state_arrays(base_text)
    if IN_PATH.exists() or OUT_PATH.exists():
        raise FileExistsError("Refusing to overwrite pre-existing FMAP file(s): %s %s" %
                              (IN_PATH, OUT_PATH))

    protected_paths = (s3.SETBURN, s3.DECK_DATA, s3.DECK_ROOT, s3.RESULT)
    protected = {p: s3.snapshot(p) for p in protected_paths}
    results = []
    status = 0
    try:
        print("========== Stage 4F：十步递归完整 FMAP 检查点审计 ==========")
        print("动作：v16 CSV 第 1–10 步；每步 0.8 DAY → REFUEL → 1.2 DAY，共 20 天。")
        print("Native：同一进程逐步 TINST/MID；Restart：每步新进程导入上一完整 FMAP，再推进并生成下一检查点。")
        print("比较点：step 3–10，每步 TINST 后、当前 MID 前；全量 4560 项 BURN-INST 与 BUND-PW。")
        print("初态 SHA256=" + s3.EXPECTED_BASE_SHA256)
        print("预算：2 次生成 FMAP_1/2 + 8 步 × 8 次数组分块对照 = 最多 66 次 DONJON 调用。")
        print("验收：每步 BURN 与 POWER 的 max|Δ| 均 ≤ %.1e；任一步失败立即停止传播。" % TOL)

        _write_initial_checkpoint(base_bytes, args.timeout)
        _write_step2_checkpoint(base_bytes, args.timeout)

        for step in range(3, N_STEPS + 1):
            print("\n========== 递归对照 step %d/10 ==========" % step, flush=True)
            # Native reference replays from the immutable original state in one process.
            native = _collect_step(build_native_reference, step, base_bytes,
                                   args.timeout, "Native", False)
            # Every Restart chunk begins from the same previous full-FMAP checkpoint.
            # The last P chunk leaves the next-step FMAP in FMSCPTO.
            restart = _collect_step(build_restart_step, step, base_bytes,
                                    args.timeout, "Restart", True)
            db, dp = _compare(step, native, restart)
            results.append((step, db, dp))
            if db > TOL or dp > TOL:
                print("停止：step %d 未通过，不继续传播偏差。" % step, flush=True)
                status = 2
                break
            IN_PATH.unlink(missing_ok=True)
            os.replace(OUT_PATH, IN_PATH)
            if not IN_PATH.is_file() or IN_PATH.stat().st_size <= 0:
                raise RuntimeError("step %d PASS but recursive FMAP checkpoint is missing" % step)
            print("  已推进递归检查点至 FMAP_%d：size=%d bytes SHA256=%s" %
                  (step, IN_PATH.stat().st_size, _checkpoint_digest(IN_PATH)), flush=True)

        passed = len(results) == (N_STEPS - 2) and all(db <= TOL and dp <= TOL
                                                       for _, db, dp in results)
        print("\n========== Stage 4F 总结 ==========")
        for step, db, dp in results:
            print("step%d: BURN maxΔ=%.8g; POWER maxΔ=%.8g" % (step, db, dp))
        if passed:
            print("总判定：PASS；v16 前十步（20 天）完整 FMAP 递归续算中，step 3–10 的 BURN/POWER 全部在 %.1e 内一致。" % TOL)
            print("结论边界：通过 20 天的递归状态一致性验证；这不是 180 步/360 天全周期验收，也不是动态 LZC/机组安全验证。")
        else:
            print("总判定：FAIL/未完成；不得启动 180 步检查点闭环。", flush=True)
            status = status or 2
    finally:
        cleanup_errors = []
        for path in (IN_PATH, OUT_PATH):
            try:
                path.unlink(missing_ok=True)
            except Exception as exc:
                cleanup_errors.append("%s: %s" % (path, exc))
        restore_errors = []
        for path, payload in protected.items():
            try:
                s3.restore(path, payload)
            except Exception as exc:
                restore_errors.append("%s: %s" % (path, exc))
        if cleanup_errors:
            print("严重警告：临时 FMAP 检查点清理失败：" + " | ".join(cleanup_errors), flush=True)
            status = 3
        if restore_errors:
            print("严重警告：以下保护文件恢复失败：" + " | ".join(restore_errors), flush=True)
            status = 3
        if not cleanup_errors and not restore_errors:
            print("文件恢复完成：SetBurnup.c2m、两个 Candu6.x2m 和原始 Candu6.result；临时 FMAP 检查点已清理。", flush=True)
        elif not restore_errors:
            print("保护文件已恢复；但临时 FMAP 文件未能清理，请先人工检查后再运行。", flush=True)
    if status:
        raise SystemExit(status)


if __name__ == "__main__":
    main()
