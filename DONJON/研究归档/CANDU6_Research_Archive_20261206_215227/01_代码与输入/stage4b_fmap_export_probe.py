#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""One-run probe for GREP/GETVAL access to FMAP integer records.

Runs only step 1 with a small set of FLMIX/FLMIX-INI/STATE-VECTOR indices.
Prints raw tagged output and diagnostic lines to terminal; writes no logs/CSVs.
All protected DONJON files are restored on exit.
"""
from __future__ import annotations

import argparse
import hashlib
import subprocess
import time
from pathlib import Path

import stage3_batch_experiment as s3
import stage4_state_timing_audit as s4

RUNNER_SHA = "f97cc10e0339172e362e7305620d65f666321af605c0229df3d2c4d84d5c1d56"
STAGE4_SHA = "7493f53e4e3e53ba091e4cc170dd8675feaf80098d1f283495cea82275fd59ae"


def probe_deck() -> str:
    head = s3.HEAD.replace("REAL BV ;\nINTEGER MaxR", "REAL BV ;\nINTEGER IV ITYPE ;\nINTEGER MaxR", 1)
    if head == s3.HEAD:
        raise RuntimeError("Cannot add IV/ITYPE declarations to Stage3 HEAD")
    out = [head, s4.MID_STATIC, s4.tinst_block(s3.STEP1), s4.mid_exec(False)]
    out += [
        "GREP: FMAP :: TYPE FLMIX >>ITYPE<< ;",
        'ECHO "TYPE FLMIX " ITYPE ;',
        "GREP: FMAP :: TYPE FLMIX-INI >>ITYPE<< ;",
        'ECHO "TYPE FLMIX-INI " ITYPE ;',
        "GREP: FMAP :: TYPE STATE-VECTOR >>ITYPE<< ;",
        'ECHO "TYPE STATE-VECTOR " ITYPE ;',
    ]
    tests = {
        "FLMIX": (1, 2, 3, 379, 380, 381, 4559, 4560),
        "FLMIX-INI": (1, 2, 3, 379, 380, 381, 4559, 4560),
        "STATE-VECTOR": (1, 2, 3, 17, 40),
    }
    tags = {"FLMIX": "FMX", "FLMIX-INI": "FMI", "STATE-VECTOR": "FSV"}
    for field, indices in tests.items():
        for i in indices:
            out.append("GREP: FMAP :: GETVAL '%s' %d >>IV<< ;" % (field, i))
            out.append('ECHO "%s %d " IV ;' % (tags[field], i))
    out += ["END: ;", "QUIT ."]
    return "\n".join(out) + "\n"


def self_test():
    d = probe_deck()
    for field in ("FLMIX", "FLMIX-INI", "STATE-VECTOR"):
        assert "TYPE %s >>ITYPE<<" % field in d
    assert "GETVAL 'FLMIX' 4560" in d
    assert "GETVAL 'STATE-VECTOR' 40" in d
    assert "REFUEL CHAN U10 -8" in d
    assert d.index("FLUX := FLUD: SYSTEM TRACK") < d.index("GETVAL 'FLMIX'")
    print("自检 PASS：仅执行第一步；抽查 FLMIX/FLMIX-INI 的首尾与通道边界索引，以及 STATE-VECTOR；不批量导出。")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--self-test-only", action="store_true")
    p.add_argument("--timeout", type=int, default=300)
    a = p.parse_args()
    self_test()
    if a.self_test_only:
        return
    if a.timeout <= 0:
        raise ValueError("timeout must be positive")
    if hashlib.sha256(Path(s3.__file__).resolve().read_bytes()).hexdigest() != RUNNER_SHA:
        raise RuntimeError("Stage3 runner SHA mismatch")
    if hashlib.sha256(Path(s4.__file__).resolve().read_bytes()).hexdigest() != STAGE4_SHA:
        raise RuntimeError("Stage4 runner SHA mismatch")
    base = s3.BACKUP_BURN.read_bytes()
    if s3.sha256_bytes(base) != s3.EXPECTED_BASE_SHA256:
        raise RuntimeError("initial state SHA mismatch")
    protected_paths = (s3.SETBURN, s3.DECK_DATA, s3.DECK_ROOT, s3.RESULT)
    snapshots = {x: s3.snapshot(x) for x in protected_paths}
    try:
        deck = probe_deck()
        print("========== Stage 4B：FMAP GETVAL 最小索引探针 ==========")
        print("本轮 DONJON 调用：1 次；只跑第一步并抽查少量索引。")
        print("CLE deck lines=%d" % len(deck.splitlines()))
        s3.SETBURN.write_bytes(base)
        s3.DECK_DATA.write_text(deck, encoding="utf-8")
        s3.DECK_ROOT.write_text(deck, encoding="utf-8")
        if s3.RESULT.exists():
            s3.RESULT.unlink()
        t0 = time.time()
        proc = subprocess.run(["./rdonjon", "Candu6.x2m"], cwd=str(s3.ROOT),
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, errors="replace", timeout=a.timeout, check=False)
        elapsed = time.time() - t0
        result = s3.RESULT.read_text(encoding="utf-8", errors="replace") if s3.RESULT.exists() else ""
        print("DONJON exit=%d, elapsed=%.1fs" % (proc.returncode, elapsed))
        print("--- tagged values and TYPE outputs ---")
        rows = [ln for ln in result.splitlines() if ">|" in ln and any(t in ln for t in ("FMX", "FMI", "FSV", "TYPE"))]
        for ln in rows:
            print(ln)
        print("--- diagnostic lines (if any) ---")
        diag_keys = ("GREP", "GETVAL", "FLMIX", "INDEX", "OUT OF", "ERROR", "ABORT", "WARNING", "TYPE")
        diag = [ln for ln in (proc.stdout + "\n" + result).splitlines()
                if any(k in ln.upper() for k in diag_keys)]
        for ln in diag[-100:]:
            print(ln)
        if proc.returncode != 0:
            print("--- process tail ---")
            print("\n".join((proc.stdout + "\n" + result).splitlines()[-40:]))
        print("Probe complete. Raw tagged outputs above are the evidence; no interpretation is inferred by this script.")
    finally:
        for path, payload in snapshots.items():
            s3.restore(path, payload)
        print("文件恢复完成：SetBurnup.c2m、两个 Candu6.x2m 和原始 Candu6.result 均恢复为运行前快照。")


if __name__ == "__main__":
    main()
