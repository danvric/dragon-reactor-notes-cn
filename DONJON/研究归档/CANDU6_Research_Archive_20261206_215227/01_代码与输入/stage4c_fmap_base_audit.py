#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 4C: compare FLMIX extrema and the full FMAP STATE-VECTOR.

This revision deliberately does NOT query FLMIX-INI: the user's real run
reported TYPE=99 and DRVGRP confirmed that this record is not stored in FMAP
for the current CANDU case (IGE-344 conditions it on Isim != 0).

DONJON budget: 4 calls to produce the BURN+POWER checkpoint + 2 snapshot calls.
No CSV/log/checkpoint files are written; protected input/result files restore.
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

RUNNER_SHA = "f97cc10e0339172e362e7305620d65f666321af605c0229df3d2c4d84d5c1d56"
STAGE4_SHA = "7493f53e4e3e53ba091e4cc170dd8675feaf80098d1f283495cea82275fd59ae"
STATE_VECTOR_SIZE = 40

TYPE_RE = re.compile(r">\|\s*TYPE-FLMIX\s+(\d+)\b")
MIN_RE = re.compile(r">\|\s*FLMIX-MIN\s+([-+]?\d+)\b")
MAX_RE = re.compile(r">\|\s*FLMIX-MAX\s+([-+]?\d+)\b")
SV_RE = re.compile(r">\|\s*FSV\s+(\d+)\s+([-+]?\d+)\b")


def diagnostic_head() -> str:
    old = "REAL BV ;\nINTEGER MaxR"
    new = "REAL BV ;\nINTEGER IV ITYPE ;\nINTEGER MaxR"
    if old not in s3.HEAD:
        raise RuntimeError("Stage 3 HEAD 声明块与预期不一致；拒绝盲目拼接")
    return s3.HEAD.replace(old, new, 1)


def snapshot_block() -> str:
    lines = [
        "GREP: FMAP :: TYPE FLMIX >>ITYPE<< ;",
        'ECHO "TYPE-FLMIX " ITYPE ;',
        "GREP: FMAP :: MINVAL FLMIX 1 4560 >>IV<< ;",
        'ECHO "FLMIX-MIN " IV ;',
        "GREP: FMAP :: MAXVAL FLMIX 1 4560 >>IV<< ;",
        'ECHO "FLMIX-MAX " IV ;',
    ]
    for i in range(1, STATE_VECTOR_SIZE + 1):
        lines.append("GREP: FMAP :: GETVAL 'STATE-VECTOR' %d >>IV<< ;" % i)
        lines.append('ECHO "FSV %d " IV ;' % i)
    return "\n".join(lines) + "\n"


def build_native_snapshot_deck() -> str:
    return (diagnostic_head() + s4.MID_STATIC + s4.tinst_block(s3.STEP1)
            + s4.mid_exec(False) + snapshot_block() + "END: ;\nQUIT .\n")


def build_restart_snapshot_deck() -> str:
    return diagnostic_head() + s4.MID_STATIC + snapshot_block() + "END: ;\nQUIT .\n"


def parse_snapshot(result_text: str, label: str) -> dict:
    type_hits = TYPE_RE.findall(result_text)
    min_hits = MIN_RE.findall(result_text)
    max_hits = MAX_RE.findall(result_text)
    if len(type_hits) != 1 or len(min_hits) != 1 or len(max_hits) != 1:
        tail = "\n".join(
            line for line in result_text.splitlines()
            if any(k in line for k in ("TYPE-FLMIX", "FLMIX-MIN", "FLMIX-MAX", "FSV"))
        )
        raise RuntimeError("%s: FLMIX TYPE/MINVAL/MAXVAL 输出不完整\n%s" % (label, tail[-5000:]))
    sv = {}
    for line in result_text.splitlines():
        m = SV_RE.search(line)
        if m:
            idx, val = int(m.group(1)), int(m.group(2))
            if idx in sv:
                raise RuntimeError("%s: STATE-VECTOR index %d duplicated" % (label, idx))
            sv[idx] = val
    expected = set(range(1, STATE_VECTOR_SIZE + 1))
    if set(sv) != expected:
        missing = sorted(expected - set(sv))
        raise RuntimeError("%s: STATE-VECTOR export %d/%d; missing=%s" %
                           (label, len(sv), STATE_VECTOR_SIZE, missing))
    result = {
        "flmix_type": int(type_hits[0]),
        "flmix_min": int(min_hits[0]),
        "flmix_max": int(max_hits[0]),
        "state_vector": np.asarray([sv[i] for i in range(1, STATE_VECTOR_SIZE + 1)], dtype=np.int64),
    }
    if result["flmix_type"] != 1:
        raise RuntimeError("%s: FLMIX type=%d, expected integer type 1" % (label, result["flmix_type"]))
    return result


def run_snapshot(deck: str, state_bytes: bytes, label: str, timeout: int) -> dict:
    s3.SETBURN.write_bytes(state_bytes)
    s3.DECK_DATA.write_text(deck, encoding="utf-8")
    s3.DECK_ROOT.write_text(deck, encoding="utf-8")
    if s3.RESULT.exists():
        s3.RESULT.unlink()
    t0 = time.time()
    proc = subprocess.run(
        ["./rdonjon", "Candu6.x2m"], cwd=str(s3.ROOT),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, errors="replace", timeout=timeout, check=False
    )
    elapsed = time.time() - t0
    result_text = s3.RESULT.read_text(encoding="utf-8", errors="replace") if s3.RESULT.exists() else ""
    if proc.returncode != 0:
        tail = "\n".join((proc.stdout + "\n" + result_text).splitlines()[-35:])
        raise RuntimeError("%s: DONJON exit=%d\n%s" % (label, proc.returncode, tail))
    parsed = parse_snapshot(result_text, label)
    print("[%s] FLMIX type=%d; min=%d; max=%d; STATE-VECTOR=40 项; %.1fs" %
          (label, parsed["flmix_type"], parsed["flmix_min"], parsed["flmix_max"], elapsed))
    print("  STATE-VECTOR: " + " ".join(str(int(x)) for x in parsed["state_vector"]))
    return parsed


def self_test():
    block = snapshot_block()
    assert "MINVAL FLMIX 1 4560" in block
    assert "MAXVAL FLMIX 1 4560" in block
    assert block.count("GETVAL 'STATE-VECTOR'") == STATE_VECTOR_SIZE
    assert "FLMIX-INI" not in block
    assert len(block.splitlines()) == 6 + 2 * STATE_VECTOR_SIZE
    native = build_native_snapshot_deck()
    restart = build_restart_snapshot_deck()
    assert native.index("REFUEL CHAN U10 -8") < native.index("FLUX := FLUD: SYSTEM TRACK")
    assert native.index("FLUX := FLUD: SYSTEM TRACK") < native.index("MINVAL FLMIX")
    assert "REFUEL CHAN" not in restart
    assert len(native.splitlines()) < 9999
    assert len(restart.splitlines()) < 9999
    print("自检 PASS：不访问未存储的 FLMIX-INI；对 FLMIX 全 4560 项做 MIN/MAX；完整导出 40 项 STATE-VECTOR。")


def main():
    p = argparse.ArgumentParser(description="Stage 4C FMAP base-record audit")
    p.add_argument("--timeout", type=int, default=300)
    p.add_argument("--self-test-only", action="store_true")
    a = p.parse_args()
    self_test()
    if a.self_test_only:
        return
    if a.timeout <= 0:
        raise ValueError("--timeout must be positive")
    if hashlib.sha256(Path(s3.__file__).resolve().read_bytes()).hexdigest() != RUNNER_SHA:
        raise RuntimeError("Stage3 runner SHA mismatch")
    if hashlib.sha256(Path(s4.__file__).resolve().read_bytes()).hexdigest() != STAGE4_SHA:
        raise RuntimeError("Stage4 runner SHA mismatch")
    if Path(s3.__file__).resolve().parent != Path(s4.__file__).resolve().parent:
        raise RuntimeError("Stage3 与 Stage4 必须位于同一目录")
    if not s3.BACKUP_BURN.is_file() or not (s3.ROOT / "rdonjon").is_file():
        raise FileNotFoundError("需要 DONJON 根目录、rdonjon 和 SetBurnup_orig.c2m")
    base_bytes = s3.BACKUP_BURN.read_bytes()
    if s3.sha256_bytes(base_bytes) != s3.EXPECTED_BASE_SHA256:
        raise RuntimeError("SetBurnup_orig.c2m SHA256 不匹配；停止")
    base_text = base_bytes.decode("utf-8")
    s3.parse_burnup(base_text)
    s3.read_state_arrays(base_text)

    protected_paths = (s3.SETBURN, s3.DECK_DATA, s3.DECK_ROOT, s3.RESULT)
    protected = {path: s3.snapshot(path) for path in protected_paths}
    try:
        print("========== Stage 4C：FLMIX 极值与 FMAP STATE-VECTOR 对照 ==========")
        print("比较点：Native = TINST1 → FLUD/FLPOW1 → dump；Restart = RESINI(BURN+POWER) → dump")
        print("不查询 FLMIX-INI（本模型 TYPE=99，且 DONJON 明确报告该 block 未存储）。")
        print("DONJON 预算：4 次生成 BURN+POWER checkpoint + 2 次字段快照 = 最多 6 次。")
        step1 = s4.collect(
            lambda field, lo, hi: s4.build_single_step(s3.STEP1, field, lo, hi),
            base_bytes, "S1-checkpoint-source", a.timeout
        )
        checkpoint_text = s3.rebuild_state(base_text, step1["burn"], step1["power"])
        round_burn, round_power = s3.read_state_arrays(checkpoint_text)
        print("RESINI round-trip: BURN max|Δ|=%.8g; POWER max|Δ|=%.8g" %
              (float(np.max(np.abs(round_burn - step1["burn"]))),
               float(np.max(np.abs(round_power - step1["power"])))))

        native = run_snapshot(build_native_snapshot_deck(), base_bytes,
                              "S1-native-after-MID1", a.timeout)
        restart = run_snapshot(build_restart_snapshot_deck(), checkpoint_text.encode("utf-8"),
                                "S1-restart-after-RESINI", a.timeout)
        print("\n--- 第一步结束、第二步 TINST 之前：基础 FMAP 记录差异 ---")
        print("FLMIX min/max: Native=(%d,%d), Restart=(%d,%d)" %
              (native["flmix_min"], native["flmix_max"], restart["flmix_min"], restart["flmix_max"]))
        nsv, rsv = native["state_vector"], restart["state_vector"]
        diffs = np.flatnonzero(nsv != rsv)
        print("STATE-VECTOR: 不同=%d/40" % len(diffs))
        for j in diffs:
            print("  S%d: Native=%d; Restart=%d" % (j + 1, nsv[j], rsv[j]))

        if native["flmix_min"] == native["flmix_max"] == restart["flmix_min"] == restart["flmix_max"] == 1:
            print("FLMIX：两条路径的 4560 项都可由 MIN/MAX 证明恒为 1，因此该记录没有映射差异。")
        elif (native["flmix_min"], native["flmix_max"]) != (restart["flmix_min"], restart["flmix_max"]):
            print("FLMIX：两条路径的全局极值范围不同；下一步需定位差异索引。")
        else:
            print("FLMIX：两条路径极值范围相同，但不能证明逐项映射相同；需再做全量逐项对照。")

        if len(diffs) == 0 and (native["flmix_min"], native["flmix_max"]) == (restart["flmix_min"], restart["flmix_max"]):
            print("基础映射与尺寸向量未显示差异；下一步转向 BUND-PW-INI、FLUX-AV、REF-SHIFT/REF-VECTOR/REF-SCHEME/REF-RATE/REF-CHAN、DEPL-TIME 和 AX-SHAPE/EPS-AX。")
        else:
            print("发现基础 FMAP 记录差异，先追查这些差异，不继续扩展字段。")
    finally:
        for path, payload in protected.items():
            s3.restore(path, payload)
        print("文件恢复完成：SetBurnup.c2m、两个 Candu6.x2m 和原始 Candu6.result 均恢复为运行前快照。")


if __name__ == "__main__":
    main()
