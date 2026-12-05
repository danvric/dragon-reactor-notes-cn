#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Matched-timing checkpoint audit for two sequential CANDU-6 refuelling steps.

Requires the corrected stage3_batch_experiment.py beside this file. No logs,
CSVs, or checkpoint files are written; protected DONJON files are restored.
"""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path

import numpy as np
import stage3_batch_experiment as s3

CHUNKS = ((1, 2280), (2281, 4560))

MID_STATIC = """LINKED_LIST CPOREFL ;
SEQ_ASCII CELNAT REFL ;
CPOREFL := REFL ;
LINKED_LIST GT ADJ ZCR STRUC ;
SEQ_ASCII GTUBEB RODB ZCPOB MATSTRB ;
GT := GTUBEB ;
STRUC := MATSTRB ;
ZCR := ZCPOB ;
ADJ := RODB ;
LINKED_LIST CPOFUEL ;
SEQ_ASCII CELNAT ;
CPOFUEL := CELNAT ;
"""

FINAL = """GREP: FLUX :: GETVAL "K-EFFECTIVE" 1 >>Keff<< ;
ECHO "K-EFFECTIVE: " Keff ;
END: ;
QUIT .
"""


def tinst_block(action):
    lines = ["FMAP := TINST: FMAP ::", "          EDIT 0", "          TIME 0.8 DAY"]
    for channel, direction in action:
        lines.append("          REFUEL CHAN %s %d" % (channel, direction))
    lines.append("          TIME 1.2 DAY  ;")
    return "\n".join(lines) + "\n"


def mid_exec(reuse_flux: bool) -> str:
    flux_call = "FLUX := FLUD: FLUX SYSTEM TRACK ::  EDIT 0 EXTE 100 1.E-6 ;" if reuse_flux \
        else "FLUX := FLUD: SYSTEM TRACK ::  EDIT 0 EXTE 100 1.E-6 ;"
    return """MACRO := SetReflPro CPOREFL ;
MACRO := SetDevPro MACRO GT ADJ ZCR STRUC ;
MACROFUEL := CRE: CPOFUEL FMAP :: EDIT 0 READ
            TABLE CPOFUEL
            MIX 1 'MIXTRXE    1'
            INST-BURN
            MICRO ALL
            ENDMIX ;
MACROFUEL2 MATEX := MACINI: MATEX MACRO MACROFUEL :: EDIT 0 ;
MACROFUEL := DELETE: MACROFUEL ;
MACRO3 MATEX := NEWMAC: MATEX MACROFUEL2 DEVICE :: EDIT 0 ;
MACROFUEL2 := DELETE: MACROFUEL2 ;
MACRO := DELETE: MACRO ;
SYSTEM := TRIVAA: MACRO3 TRACK :: EDIT 0 ;
MACRO3 := DELETE: MACRO3 ;
""" + flux_call + "\n" + """SYSTEM := DELETE: SYSTEM ;
POWER NEWFLUX := FLPOW: FMAP FLUX TRACK MATEX :: EDIT 2 PTOT 2061.4 ;
DETECT := DETECT: DETECT NEWFLUX TRACK GEOM :: EDIT 5 REF 0 TIME 0.25 SIMEX ;
POWER := DELETE: POWER ;
NEWFLUX := DELETE: NEWFLUX ;
"""


def dump_block(field: str, lo: int, hi: int) -> str:
    prop, tag = ("BURN-INST", "BVB") if field == "B" else ("BUND-PW", "BVP")
    return "".join(
        "GREP: FMAP :: GETVAL '%s' %d >>BV<< ;\nECHO \"%s %d \" BV ;\n" % (prop, i, tag, i)
        for i in range(lo, hi + 1)
    )


def build_single_step(action, field: str, lo: int, hi: int) -> str:
    return s3.HEAD + MID_STATIC + tinst_block(action) + mid_exec(False) + dump_block(field, lo, hi) + FINAL


def build_native_two_steps(field: str, lo: int, hi: int) -> str:
    return (s3.HEAD + MID_STATIC + tinst_block(s3.STEP1) + mid_exec(False)
            + tinst_block(s3.STEP2) + mid_exec(True) + dump_block(field, lo, hi) + FINAL)


def build_restart_step2(field: str, lo: int, hi: int) -> str:
    return s3.HEAD + MID_STATIC + tinst_block(s3.STEP2) + mid_exec(False) + dump_block(field, lo, hi) + FINAL


def collect(deck_builder, state_bytes: bytes, label: str, timeout: int):
    arrays = {}
    metrics = []
    for field in ("B", "P"):
        parts = []
        for lo, hi in CHUNKS:
            deck = deck_builder(field, lo, hi)
            tag = "%s-%s-%d-%d" % (label, field, lo, hi)
            rec = s3.run_donjon(deck, state_bytes, timeout, tag, field, lo, hi)
            parts.append(rec["values"])
            metrics.append((rec["keff"], rec["ppf"]))
            print("  [%s] %s %d..%d K=%.7f PPF=%.4f %.1fs" %
                  (label, field, lo, hi, rec["keff"], rec["ppf"], rec["seconds"]))
        arrays[field] = np.concatenate(parts)
    return {
        "burn": arrays["B"],
        "power": arrays["P"],
        "keff": float(np.mean([x[0] for x in metrics])),
        "ppf": float(np.mean([x[1] for x in metrics])),
    }


def describe_diff(a, b, label):
    d = np.asarray(a, dtype=np.float64) - np.asarray(b, dtype=np.float64)
    ad = np.abs(d)
    print("  %s: nonzero=%d/4560; >5e-5=%d; max=%.8g; mean=%.8g; RMSE=%.8g" %
          (label, int(np.count_nonzero(ad > 1e-8)), int(np.count_nonzero(ad > 5e-5)),
           float(ad.max()), float(ad.mean()), float(np.sqrt(np.mean(d * d)))))


def self_test():
    d = build_native_two_steps("B", 1, 2280)
    first_tinst = d.index("REFUEL CHAN U10 -8")
    first_flux = d.index("FLUX := FLUD: SYSTEM TRACK")
    second_tinst = d.index("REFUEL CHAN J07 -8")
    second_flux = d.index("FLUX := FLUD: FLUX SYSTEM TRACK")
    assert first_tinst < first_flux < second_tinst < second_flux
    assert d.count("FMAP := TINST:") == 2
    assert d.count("FLUX := FLUD:") == 2
    assert "CPOFUEL := CELNAT ;" in d
    assert "SYSTEM := DELETE: SYSTEM ;" in d
    assert "FLUX := DELETE: FLUX" not in d
    assert len(dump_block("B", 1, 2280).splitlines()) == 4560
    assert len(dump_block("B", 2281, 4560).splitlines()) == 4560
    print("自检 PASS：Native 路径严格按 TINST1 → FLUD/FLPOW1 → TINST2 → FLUD/FLPOW2；FMAP 与 FLUX 跨步保留；数组导出分块不超过 2280 项。")


def main():
    parser = argparse.ArgumentParser(description="Matched-timing 2-step checkpoint audit")
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--self-test-only", action="store_true")
    args = parser.parse_args()
    self_test()
    if args.self_test_only:
        return
    if args.timeout <= 0:
        raise ValueError("--timeout must be positive")

    runner_path = Path(s3.__file__).resolve()
    runner_sha = hashlib.sha256(runner_path.read_bytes()).hexdigest()
    if runner_sha != "f97cc10e0339172e362e7305620d65f666321af605c0229df3d2c4d84d5c1d56":
        raise RuntimeError("stage3_batch_experiment.py 不是已验证修正版；sha256=" + runner_sha)
    if not s3.BACKUP_BURN.is_file() or not (s3.ROOT / "rdonjon").is_file():
        raise FileNotFoundError("需要 DONJON 根目录、rdonjon 和 SetBurnup_orig.c2m")
    base_bytes = s3.BACKUP_BURN.read_bytes()
    if s3.sha256_bytes(base_bytes) != s3.EXPECTED_BASE_SHA256:
        raise RuntimeError("SetBurnup_orig.c2m SHA256 不匹配；停止，避免混用初态")
    base_text = base_bytes.decode("utf-8")
    s3.parse_burnup(base_text)
    s3.read_state_arrays(base_text)

    protected_paths = (s3.SETBURN, s3.DECK_DATA, s3.DECK_ROOT, s3.RESULT)
    protected = {p: s3.snapshot(p) for p in protected_paths}
    try:
        print("========== Stage 4：匹配物理时序的两步状态续算审计 ==========")
        print("Native: step1 TINST → full FLUD/FLPOW → step2 TINST → full FLUD/FLPOW")
        print("Restart: step1 TINST → full FLUD/FLPOW → RESINI(BURN+POWER) → step2 TINST → full FLUD/FLPOW")
        print("初态 SHA256=" + s3.EXPECTED_BASE_SHA256)

        step1 = collect(lambda f, lo, hi: build_single_step(s3.STEP1, f, lo, hi),
                        base_bytes, "S1-checkpoint-source", args.timeout)
        checkpoint_text = s3.rebuild_state(base_text, step1["burn"], step1["power"])
        round_burn, round_power = s3.read_state_arrays(checkpoint_text)
        print("RESINI round-trip: BURN max|Δ|=%.8g; POWER max|Δ|=%.8g" %
              (float(np.max(np.abs(round_burn - step1["burn"]))),
               float(np.max(np.abs(round_power - step1["power"])))))

        native = collect(build_native_two_steps, base_bytes, "S2-native-interleaved", args.timeout)
        restart = collect(build_restart_step2, checkpoint_text.encode("utf-8"),
                          "S2-checkpoint-restart", args.timeout)

        print("\n--- 匹配时序后：Native interleaved vs checkpoint restart ---")
        print("ΔKeff=%.8g; ΔPPF=%.8g" % (restart["keff"] - native["keff"], restart["ppf"] - native["ppf"]))
        describe_diff(native["burn"], restart["burn"], "BURN-INST")
        describe_diff(native["power"], restart["power"], "BUND-PW")
        max_b = float(np.max(np.abs(native["burn"] - restart["burn"])))
        max_p = float(np.max(np.abs(native["power"] - restart["power"])))
        if max_b <= 5e-5 and max_p <= 5e-5:
            print("判定：匹配物理时序后，BURN+POWER 检查点通过 5e-5 数组容差；可继续扩大到 5 步验证。")
        else:
            print("判定：匹配物理时序后仍有数组差异；这时才进入 FMAP 隐藏状态字段审计，不得直接归因。")
    finally:
        for path, payload in protected.items():
            s3.restore(path, payload)
        print("文件恢复完成：SetBurnup.c2m、两个 Candu6.x2m 和原始 Candu6.result 均恢复为运行前快照。")


if __name__ == "__main__":
    main()
