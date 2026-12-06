#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Compare FMAP's fuel-mixture map before step 2 on native vs RESINI restart.

This is a diagnostic only: it does not change the checkpoint method or run step 2.
It regenerates the first-step BURN/POWER checkpoint, then compares FLMIX,
FLMIX-INI and STATE-VECTOR between the native and restarted FMAP objects.
No logs, CSVs or state files are written; protected DONJON files are restored.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
import time
from pathlib import Path

import numpy as np
import stage3_batch_experiment as s3
import stage4_state_timing_audit as s4

NCH = 380
NTOT = 4560
MIX_CHUNKS = ((1, 1800), (1801, 3600), (3601, 4560))
STATE_VECTOR_SIZE = 40

# Echo integer-valued GETVAL results using the same marker format as Stage 4.
VALUE_RE = re.compile(
    r">\|\s*(FMX|FMI|FSV)\s+(\d+)\s+([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][-+]?\d+)?)"
)


def diagnostic_head() -> str:
    old = "REAL BV ;\nINTEGER MaxR"
    new = "REAL BV ;\nINTEGER IV ;\nINTEGER MaxR"
    if old not in s3.HEAD:
        raise RuntimeError("Stage 3 HEAD 声明块与预期不一致；拒绝盲目拼接")
    return s3.HEAD.replace(old, new, 1)


def dump_fmap_records(lo: int, hi: int) -> str:
    if not (1 <= lo <= hi <= NTOT):
        raise ValueError("invalid FLMIX dump range")
    lines: list[str] = []
    for i in range(lo, hi + 1):
        lines.append("GREP: FMAP :: GETVAL 'FLMIX' %d >>IV<< ;" % i)
        lines.append('ECHO "FMX %d " IV ;' % i)
        lines.append("GREP: FMAP :: GETVAL 'FLMIX-INI' %d >>IV<< ;" % i)
        lines.append('ECHO "FMI %d " IV ;' % i)
    if lo == 1:
        for i in range(1, STATE_VECTOR_SIZE + 1):
            lines.append("GREP: FMAP :: GETVAL 'STATE-VECTOR' %d >>IV<< ;" % i)
            lines.append('ECHO "FSV %d " IV ;' % i)
    return "\n".join(lines) + "\n"


def build_native_map_deck(lo: int, hi: int) -> str:
    return (
        diagnostic_head()
        + s4.MID_STATIC
        + s4.tinst_block(s3.STEP1)
        + s4.mid_exec(False)
        + dump_fmap_records(lo, hi)
        + "END: ;\nQUIT .\n"
    )


def build_restart_map_deck(lo: int, hi: int) -> str:
    # SetBurnup.c2m loads the BURN+POWER checkpoint through RESINI; no TINST2 yet.
    return (
        diagnostic_head()
        + s4.MID_STATIC
        + dump_fmap_records(lo, hi)
        + "END: ;\nQUIT .\n"
    )


def _read_tagged_values(result_text: str, tag: str, expected: set[int], label: str) -> np.ndarray:
    found: dict[int, float] = {}
    for line in result_text.splitlines():
        m = VALUE_RE.search(line)
        if m and m.group(1) == tag:
            index = int(m.group(2))
            if index in found:
                raise RuntimeError("%s: %s index %d duplicated" % (label, tag, index))
            found[index] = float(m.group(3))
    if set(found) != expected:
        missing = sorted(expected - set(found))[:12]
        extra = sorted(set(found) - expected)[:12]
        raise RuntimeError(
            "%s: %s export %d/%d; missing=%s extra=%s" %
            (label, tag, len(found), len(expected), missing, extra)
        )
    values = np.asarray([found[i] for i in sorted(expected)], dtype=np.float64)
    rounded = np.rint(values)
    if np.max(np.abs(values - rounded)) > 1e-8:
        raise RuntimeError("%s: %s returned non-integer values" % (label, tag))
    return rounded.astype(np.int64)


def run_map_dump(deck: str, state_bytes: bytes, lo: int, hi: int,
                 label: str, timeout: int) -> dict[str, np.ndarray]:
    s3.SETBURN.write_bytes(state_bytes)
    s3.DECK_DATA.write_text(deck, encoding="utf-8")
    s3.DECK_ROOT.write_text(deck, encoding="utf-8")
    if s3.RESULT.exists():
        s3.RESULT.unlink()

    start = time.time()
    completed = subprocess.run(
        ["./rdonjon", "Candu6.x2m"],
        cwd=str(s3.ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        timeout=timeout,
        check=False,
    )
    elapsed = time.time() - start
    result_text = (
        s3.RESULT.read_text(encoding="utf-8", errors="replace")
        if s3.RESULT.exists() else ""
    )
    if completed.returncode != 0:
        tail = "\n".join((completed.stdout + "\n" + result_text).splitlines()[-30:])
        raise RuntimeError("%s: DONJON exit=%d\n%s" % (label, completed.returncode, tail))

    indices = set(range(lo, hi + 1))
    data = {
        "FLMIX": _read_tagged_values(result_text, "FMX", indices, label),
        "FLMIX-INI": _read_tagged_values(result_text, "FMI", indices, label),
    }
    if lo == 1:
        data["STATE-VECTOR"] = _read_tagged_values(
            result_text, "FSV", set(range(1, STATE_VECTOR_SIZE + 1)), label
        )
    print("  [%s] FLMIX/FLMIX-INI %d..%d; %.1fs" % (label, lo, hi, elapsed))
    return data


def collect_map(deck_builder, state_bytes: bytes, label: str, timeout: int):
    pieces = {"FLMIX": [], "FLMIX-INI": []}
    state_vector = None
    for lo, hi in MIX_CHUNKS:
        one = run_map_dump(deck_builder(lo, hi), state_bytes, lo, hi,
                           "%s-%d-%d" % (label, lo, hi), timeout)
        for key in pieces:
            pieces[key].append(one[key])
        if "STATE-VECTOR" in one:
            state_vector = one["STATE-VECTOR"]
    if state_vector is None:
        raise RuntimeError("%s: STATE-VECTOR was not exported" % label)
    result = {key: np.concatenate(parts) for key, parts in pieces.items()}
    for key, values in result.items():
        if len(values) != NTOT:
            raise RuntimeError("%s: %s length=%d, expected=%d" %
                               (label, key, len(values), NTOT))
    result["STATE-VECTOR"] = state_vector
    return result


def report_difference(a: np.ndarray, b: np.ndarray, label: str, max_rows: int = 20):
    a = np.asarray(a)
    b = np.asarray(b)
    if a.shape != b.shape:
        print("  %s: SHAPE MISMATCH %s vs %s" % (label, a.shape, b.shape))
        return
    diff_idx = np.flatnonzero(a != b)
    print("  %s: 不同=%d/%d" % (label, len(diff_idx), a.size))
    if len(diff_idx):
        print("    首批差异（按项目层优先索引：index=(channel-1)+380*(bundle-1)）：")
        for zero_idx in diff_idx[:max_rows]:
            channel = int(zero_idx % NCH) + 1
            bundle = int(zero_idx // NCH) + 1
            print("      i=%d ch#%03d bundle=%02d native=%d restart=%d" %
                  (zero_idx + 1, channel, bundle, int(a[zero_idx]), int(b[zero_idx])))


def self_test():
    head = diagnostic_head()
    assert "INTEGER IV ;" in head
    assert head.count("INTEGER IV ;") == 1
    block = dump_fmap_records(1, 1800)
    # Two integer records: GETVAL + ECHO per item, plus the 40-entry state vector.
    assert block.count("GETVAL 'FLMIX'") == 1800
    assert block.count("GETVAL 'FLMIX-INI'") == 1800
    assert block.count("GETVAL 'STATE-VECTOR'") == 40
    assert len(block.splitlines()) == 2 * 1800 * 2 + 40 * 2
    native = build_native_map_deck(1, 1800)
    restart = build_restart_map_deck(1, 1800)
    assert native.index("REFUEL CHAN U10 -8") < native.index("FLUX := FLUD: SYSTEM TRACK")
    assert native.index("FLUX := FLUD: SYSTEM TRACK") < native.index("GETVAL 'FLMIX'")
    assert "REFUEL CHAN J07 -8" not in native
    assert "FLUX := FLUD:" not in restart
    assert len(block.splitlines()) < 9999
    print("自检 PASS：仅导出 FLMIX、FLMIX-INI、STATE-VECTOR；每个分块低于 9999 条指令；Native/Restart 比较点位于第二步 TINST 之前。")


def main():
    parser = argparse.ArgumentParser(description="Stage 4 FMAP record diagnostic")
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--self-test-only", action="store_true")
    args = parser.parse_args()
    self_test()
    if args.self_test_only:
        return
    if args.timeout <= 0:
        raise ValueError("--timeout must be positive")

    runner_sha = hashlib.sha256(Path(s3.__file__).resolve().read_bytes()).hexdigest()
    if runner_sha != "f97cc10e0339172e362e7305620d65f666321af605c0229df3d2c4d84d5c1d56":
        raise RuntimeError("stage3_batch_experiment.py 不是已验证修正版；sha256=" + runner_sha)
    stage4_sha = hashlib.sha256(Path(s4.__file__).resolve().read_bytes()).hexdigest()
    if stage4_sha != "7493f53e4e3e53ba091e4cc170dd8675feaf80098d1f283495cea82275fd59ae":
        raise RuntimeError("stage4_state_timing_audit.py 不是已验证修正版；sha256=" + stage4_sha)
    if Path(s3.__file__).resolve().parent != Path(s4.__file__).resolve().parent:
        raise RuntimeError("Stage 3 与 Stage 4 脚本不在同一目录；拒绝混用模块")
    if not s3.BACKUP_BURN.is_file() or not (s3.ROOT / "rdonjon").is_file():
        raise FileNotFoundError("需要 DONJON 根目录、rdonjon 和 SetBurnup_orig.c2m")
    base_bytes = s3.BACKUP_BURN.read_bytes()
    if s3.sha256_bytes(base_bytes) != s3.EXPECTED_BASE_SHA256:
        raise RuntimeError("SetBurnup_orig.c2m SHA256 不匹配；停止，避免混用初态")
    base_text = base_bytes.decode("utf-8")
    s3.parse_burnup(base_text)
    s3.read_state_arrays(base_text)

    protected_paths = (s3.SETBURN, s3.DECK_DATA, s3.DECK_ROOT, s3.RESULT)
    protected = {path: s3.snapshot(path) for path in protected_paths}
    try:
        print("========== Stage 4B：第二步 TINST 前 FMAP 内部记录审计 ==========")
        print("比较点：Native = TINST1 → FLUD/FLPOW1 → dump；Restart = RESINI(BURN+POWER) → dump")
        print("仅检查 FLMIX、FLMIX-INI 和 STATE-VECTOR；不执行第二步 TINST，不做最终物理求解。")
        print("初态 SHA256=" + s3.EXPECTED_BASE_SHA256)
        print("预计 DONJON 调用：4 次生成 BURN+POWER checkpoint + 6 次导出 FMAP 记录，共 10 次。")

        step1 = s4.collect(
            lambda field, lo, hi: s4.build_single_step(s3.STEP1, field, lo, hi),
            base_bytes, "S1-checkpoint-source", args.timeout
        )
        checkpoint_text = s3.rebuild_state(base_text, step1["burn"], step1["power"])
        round_burn, round_power = s3.read_state_arrays(checkpoint_text)
        print("RESINI round-trip: BURN max|Δ|=%.8g; POWER max|Δ|=%.8g" %
              (float(np.max(np.abs(round_burn - step1["burn"]))),
               float(np.max(np.abs(round_power - step1["power"])))))

        native = collect_map(build_native_map_deck, base_bytes, "S1-native-after-MID1", args.timeout)
        restart = collect_map(build_restart_map_deck, checkpoint_text.encode("utf-8"),
                              "S1-restart-after-RESINI", args.timeout)

        print("\n--- 第一步结束、第二步 TINST 开始前：FMAP 字段差异 ---")
        for key in ("STATE-VECTOR", "FLMIX-INI", "FLMIX"):
            report_difference(native[key], restart[key], key)

        mix_diff = int(np.count_nonzero(native["FLMIX"] != restart["FLMIX"]))
        ini_diff = int(np.count_nonzero(native["FLMIX-INI"] != restart["FLMIX-INI"]))
        sv_diff = int(np.count_nonzero(native["STATE-VECTOR"] != restart["STATE-VECTOR"]))
        print("\n判定摘要：")
        if mix_diff and not ini_diff and not sv_diff:
            print("FLMIX 已改变但 FLMIX-INI / STATE-VECTOR 未改变：强烈支持当前 RESINI 重启丢失了换料后的动态燃料映射；仍需用完整字段恢复/补写实验确认其对 BURN-INST 差异的因果作用。")
        elif mix_diff or ini_diff or sv_diff:
            print("发现 FMAP 基础映射/状态向量差异；先定位具体字段，再设计最小恢复试验。")
        else:
            print("这三类记录一致；FLMIX 不是当前差异的直接解释。下一轮应扩展到功率初值、平均通量和换料历史记录。")
    finally:
        for path, payload in protected.items():
            s3.restore(path, payload)
        print("文件恢复完成：SetBurnup.c2m、两个 Candu6.x2m 和原始 Candu6.result 均恢复为运行前快照。")


if __name__ == "__main__":
    main()
