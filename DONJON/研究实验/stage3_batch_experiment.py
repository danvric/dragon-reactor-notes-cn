#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 3 batch: 2-step state-transfer probe + constrained discrete search.

Default batch:
  A) State-transfer probe using the first two v16 actions:
     - capture step-1 BURN-INST and BUND-PW
     - compare native two-step continuation, full BURN+POWER checkpoint,
       and legacy BURN-only checkpoint
     - compare all 4560 BURN-INST and BUND-PW values
  B) Initial-state search comparison (3 seeds, 16 actions/method/seed):
     - reuse Stage 2 true-DONJON cache for pool-random / Ridge-PPF / Ridge-Keff
     - add random-start and Ridge-start discrete PSO, Ridge-guided one-swap local search,
       Ridge Pareto-front selection, and Ridge-Keff diversity selection
     - true DONJON decides feasibility and objective; no new CSV/log/state files
  C) one permutation-order probe for a cached four-channel action.

Run from the DONJON root; place this script and stage2_donjon_cache.json together.
"""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import math
import os
import random
import re
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

NTOT = 4560
NCH = 380
POOL_SIZE = 30
MAX_POOL_COMBOS = 1400
BUDGET_PER_METHOD = 16
SEEDS = (11, 22, 33)
PPF_LIMIT = 1.4000
DISPLAY_FEASIBLE_MAX = 1.3999
EXPECTED_BASE_SHA256 = "5def67be80e094c4504e75cb7429dfbd317b954bbc6e9c1565d3d41ab3d7df52"
EXPECTED_V16_BLOB_SHA1 = "c3f6f30c271e4186006a34ebfbc860e60bd7674c"
FLOAT_RE = re.compile(r"[-+]?(?:\d+\.\d*|\.\d+)(?:[Ee][-+]?\d+)?")
DUMP_RE = re.compile(r">\|\s*(BVB|BVP)\s+(\d+)\s+([-+]?(?:\d+\.\d*|\.\d+)(?:[Ee][-+]?\d+)?)")


def locate_root() -> Path:
    env_root = os.environ.get("DONJON_ROOT")
    if env_root:
        return Path(env_root).expanduser().resolve()
    cwd = Path.cwd().resolve()
    if (cwd / "rdonjon").is_file():
        return cwd
    return Path("/mnt/e/Programming/Ubuntu22/Version5.0/Donjon")


ROOT = locate_root()
SETBURN = ROOT / "data" / "Candu6_proc" / "SetBurnup.c2m"
BACKUP_BURN = ROOT / "SetBurnup_orig.c2m"
DECK_DATA = ROOT / "data" / "Candu6.x2m"
DECK_ROOT = ROOT / "Candu6.x2m"
RESULT = ROOT / "Linux_x86_64" / "Candu6.result"
CHANNELS_FILE = ROOT / "channels_list.txt"
CACHE_PATH = Path(__file__).resolve().with_name("stage2_donjon_cache.json")

HEAD = """PROCEDURE assertS SetModel SetReflPro SetDevPro
          SetFuelMap SetBurnup SetDevice SetDetect ;
LINKED_LIST GEOM MATEX TRACK DEVICE MACRO FMAP NEWFLUX
            MACROFUEL MACROFUEL2 MACRO3 SYSTEM FLUX POWER DETECT ;
MODULE DSET: CRE: MACINI: TRIVAT: TRIVAA: NEWMAC: DETECT:
       FLUD: FLPOW: TINST: DELETE: GREP: END:   ;
REAL Keff ;
REAL BV ;
INTEGER MaxR := 30000 ;
GEOM MATEX := SetModel :: <<MaxR>> ;
TRACK := TRIVAT: GEOM :: MAXR <<MaxR>> MCFD 1 ;
DEVICE MATEX := SetDevice MATEX ;
DEVICE := DSET: DEVICE ::
  EDIT 0
  LZC 1 LEVEL .5026 TIME 60. END
  LZC 2 LEVEL .5400 TIME 36. END
  LZC 3 LEVEL .3853 TIME 36. END
  LZC 4 LEVEL .3442 TIME 36. END
  LZC 5 LEVEL .4485 TIME 36. END
  LZC 6 LEVEL .5590 TIME 60. END
  LZC 7 LEVEL .3803 TIME 36. END
  LZC 8 LEVEL .4354 TIME 60. END
  LZC 9 LEVEL .5313 TIME 36. END
  LZC 10 LEVEL .5642 TIME 36. END
  LZC 11 LEVEL .4256 TIME 36. END
  LZC 12 LEVEL .4427 TIME 36. END
  LZC 13 LEVEL .5752 TIME 60. END
  LZC 14 LEVEL .5126 TIME 36. END
 ;
DETECT := SetDetect ;
FMAP MATEX := SetFuelMap MATEX ;
FMAP := SetBurnup FMAP ;
"""

MID = """LINKED_LIST CPOREFL ;
SEQ_ASCII CELNAT REFL ;
CPOREFL := REFL ;
MACRO := SetReflPro CPOREFL ;
LINKED_LIST GT ADJ ZCR STRUC ;
SEQ_ASCII GTUBEB RODB ZCPOB MATSTRB ;
GT := GTUBEB  ;
STRUC := MATSTRB ;
ZCR := ZCPOB   ;
ADJ := RODB   ;
MACRO := SetDevPro MACRO GT ADJ ZCR STRUC ;
LINKED_LIST CPOFUEL ;
SEQ_ASCII CELNAT ;
CPOFUEL := CELNAT ;
MACROFUEL := CRE: CPOFUEL FMAP :: EDIT 0 READ
            TABLE CPOFUEL
            MIX 1 'MIXTRXE    1'
            INST-BURN
            MICRO ALL
            ENDMIX ;
MACROFUEL2 MATEX := MACINI: MATEX MACRO MACROFUEL :: EDIT 0 ;
MACRO3 MATEX := NEWMAC: MATEX MACROFUEL2 DEVICE :: EDIT 0 ;
SYSTEM := TRIVAA: MACRO3 TRACK :: EDIT 0 ;
FLUX := FLUD: SYSTEM TRACK ::  EDIT 0 EXTE 100 1.E-6 ;
POWER NEWFLUX := FLPOW: FMAP FLUX TRACK MATEX :: EDIT 2 PTOT 2061.4 ;
DETECT := DETECT: DETECT NEWFLUX TRACK GEOM :: EDIT 5 REF 0 TIME 0.25 SIMEX ;
"""

TAIL = """SYSTEM MATEX TRACK MACRO MACROFUEL MACROFUEL2 GEOM DETECT
FMAP := DELETE: SYSTEM MATEX TRACK MACRO MACROFUEL MACROFUEL2 DETECT GEOM FMAP ;
GREP: FLUX :: GETVAL "K-EFFECTIVE" 1 >>Keff<< ;
ECHO "K-EFFECTIVE: " Keff ;
END: ;
QUIT .
"""

# First two actual actions from the pinned ai_loop16_v16.csv.
STEP1 = [("U10", -8), ("U13", 8), ("N14", 8), ("L10", 8)]
STEP2 = [("J07", -8), ("K16", -8), ("H09", 8), ("N09", -8)]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def git_blob_sha1(data: bytes) -> str:
    return hashlib.sha1(b"blob " + str(len(data)).encode("ascii") + b"\0" + data).hexdigest()


def locate_v16_source() -> Path:
    candidates = [
        ROOT / "ai_loop16.py",
        ROOT / "换料闭环" / "ai_loop16.py",
        ROOT / "DONJON" / "换料闭环" / "ai_loop16.py",
    ]
    for p in candidates:
        if p.is_file():
            return p
    raise FileNotFoundError("找不到 ai_loop16.py；请放在 Donjon 根目录或通过 --v16-source 指定。")


def extract_v16_constants(source_path: Path):
    import ast

    data = source_path.read_bytes()
    actual = git_blob_sha1(data)
    if actual != EXPECTED_V16_BLOB_SHA1:
        raise RuntimeError(
            "ai_loop16.py Git blob SHA 不匹配：expected=%s actual=%s；为避免比较错版本，停止运行。"
            % (EXPECTED_V16_BLOB_SHA1, actual)
        )
    tree = ast.parse(data.decode("utf-8"), filename=str(source_path))
    wanted = {"MEAN", "SCALE", "COEF_K", "COEF_P", "B"}
    found = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in wanted:
                    found[target.id] = ast.literal_eval(node.value)
    if wanted - set(found):
        raise RuntimeError("ai_loop16.py 缺少 Ridge 参数：%s" % sorted(wanted - set(found)))
    if any(len(found[k]) != 20 for k in ("MEAN", "SCALE", "COEF_K", "COEF_P")):
        raise RuntimeError("v16 Ridge 参数维度不是 20，停止运行。")
    if len(found["B"]) != 2:
        raise RuntimeError("v16 Ridge 截距维度不是 2，停止运行。")
    return found, sha256_bytes(data), actual


def load_channel_names() -> List[str]:
    names = [x.strip() for x in CHANNELS_FILE.read_text(encoding="utf-8").splitlines() if x.strip()]
    if len(names) != NCH or len(set(names)) != NCH:
        raise RuntimeError("channels_list.txt 必须有 380 个唯一通道名，当前=%d" % len(names))
    return names


def parse_burnup(text: str) -> np.ndarray:
    lines = text.splitlines()
    ib = next((i for i, x in enumerate(lines) if x.strip().startswith("INST-BVAL")), None)
    ip = next((i for i, x in enumerate(lines) if x.strip().startswith("BUNDLE-POW")), None)
    if ib is None or ip is None or ip <= ib:
        raise RuntimeError("SetBurnup 文件中找不到正确顺序的 INST-BVAL / BUNDLE-POW 区段")
    values = [float(x) for x in FLOAT_RE.findall(" ".join(lines[ib + 1:ip]).replace(";", " "))]
    if len(values) < NTOT:
        raise RuntimeError("SetBurnup 的 BURN-INST 只有 %d/%d 个值" % (len(values), NTOT))
    arr = np.asarray(values[:NTOT], dtype=np.float64)
    if not np.all(np.isfinite(arr)):
        raise RuntimeError("BURN-INST 有 NaN/Inf")
    return arr


def read_state_arrays(text: str) -> Tuple[np.ndarray, np.ndarray]:
    lines = text.splitlines()
    ib = next((i for i, x in enumerate(lines) if x.strip().startswith("INST-BVAL")), None)
    ip = next((i for i, x in enumerate(lines) if x.strip().startswith("BUNDLE-POW")), None)
    if ib is None or ip is None or ip <= ib:
        raise RuntimeError("SetBurnup 文件的 RESINI 区段不完整")
    burn_raw = [float(x) for x in FLOAT_RE.findall(" ".join(lines[ib + 1:ip]).replace(";", " "))]
    endp = next((i for i in range(ip + 1, len(lines)) if ";" in lines[i]), None)
    if endp is None:
        raise RuntimeError("SetBurnup 文件的 BUNDLE-POW 缺少结束分号")
    pow_raw = [float(x) for x in FLOAT_RE.findall(" ".join(lines[ip + 1:endp + 1]).replace(";", " "))]
    if len(burn_raw) < NTOT or len(pow_raw) < NTOT:
        raise RuntimeError("SetBurnup 状态长度错误：BURN=%d POWER=%d" % (len(burn_raw), len(pow_raw)))
    b = np.asarray(burn_raw[:NTOT], dtype=np.float64)
    p = np.asarray(pow_raw[:NTOT], dtype=np.float64)
    if not np.all(np.isfinite(b)) or not np.all(np.isfinite(p)):
        raise RuntimeError("SetBurnup BURN/POWER 状态有 NaN/Inf")
    return b, p


def format_rows(values: Sequence[float], with_semicolon: bool) -> List[str]:
    rows = ["  " + "".join("%12.5f" % float(v) for v in values[i:i + 5])
            for i in range(0, len(values), 5)]
    if with_semicolon:
        rows[-1] += "    ;"
    return rows


def rebuild_state(base_text: str, burn: Optional[Sequence[float]] = None,
                  power: Optional[Sequence[float]] = None) -> str:
    """Replace requested RESINI arrays; leave the other array byte-text untouched."""
    lines = base_text.splitlines()
    ib = next((i for i, x in enumerate(lines) if x.strip().startswith("INST-BVAL")), None)
    ip = next((i for i, x in enumerate(lines) if x.strip().startswith("BUNDLE-POW")), None)
    if ib is None or ip is None or ip <= ib:
        raise RuntimeError("无法定位 SetBurnup 的 INST-BVAL / BUNDLE-POW")
    endp = next((i for i in range(ip + 1, len(lines)) if ";" in lines[i]), None)
    if endp is None:
        raise RuntimeError("无法定位 BUNDLE-POW 结束分号")
    if burn is not None and len(burn) != NTOT:
        raise ValueError("BURN-INST 必须恰好 %d 个值" % NTOT)
    if power is not None and len(power) != NTOT:
        raise ValueError("BUND-PW 必须恰好 %d 个值" % NTOT)
    burn_rows = format_rows(burn, False) if burn is not None else lines[ib + 1:ip]
    power_rows = format_rows(power, True) if power is not None else lines[ip + 1:endp + 1]
    rebuilt = lines[:ib + 1] + burn_rows + [lines[ip]] + power_rows + lines[endp + 1:]
    return "\n".join(rebuilt) + ("\n" if base_text.endswith("\n") else "")


def build_deck(steps: Sequence[Sequence[Tuple[str, int]]], dump_field: Optional[str] = None,
               dump_lo: int = 1, dump_hi: int = NTOT) -> str:
    # Match the repository's native multi-step construction (loop5.py):
    # one TINST invocation per refuelling step, each terminated by its own ';'.
    tinst = ""
    for action in steps:
        if len(action) != 4:
            raise ValueError("每个动作必须恰好 4 个通道")
        if len({c for c, _ in action}) != 4:
            raise ValueError("动作中有重复通道")
        block = "FMAP := TINST: FMAP ::\n          EDIT 0\n          TIME 0.8 DAY\n"
        for channel, direction in action:
            if direction not in (-8, 8):
                raise ValueError("方向只能是 -8 / +8")
            block += "          REFUEL CHAN %s %d\n" % (channel, direction)
        block += "          TIME 1.2 DAY  ;\n"
        tinst += block
    dump = ""
    if dump_field:
        if dump_field not in ("B", "P"):
            raise ValueError("dump_field must be B or P")
        if not (1 <= dump_lo <= dump_hi <= NTOT):
            raise ValueError("dump range invalid")
        property_name, tag = ("BURN-INST", "BVB") if dump_field == "B" else ("BUND-PW", "BVP")
        dump = "".join(
            "GREP: FMAP :: GETVAL '%s' %d >>BV<< ;\nECHO \"%s %d \" BV ;\n"
            % (property_name, i, tag, i)
            for i in range(dump_lo, dump_hi + 1)
        )
    return HEAD + tinst + MID + dump + TAIL


def parse_metrics(text: str) -> Tuple[Optional[float], Optional[float]]:
    keff = None
    positions = [m.start() for m in re.finditer(r"K-EFFECTIVE", text, flags=re.IGNORECASE)]
    for pos in reversed(positions):
        m = FLOAT_RE.search(text[pos:pos + 180])
        if m:
            keff = float(m.group(0))
            break
    ppf_values = re.findall(r"MAX/AVG\s*=\s*([0-9]+\.[0-9]+)", text, flags=re.IGNORECASE)
    ppf = float(ppf_values[-1]) if ppf_values else None
    return keff, ppf


def run_donjon(deck: str, state_bytes: bytes, timeout: int, label: str,
               dump_field: Optional[str] = None, dump_lo: int = 1, dump_hi: int = NTOT):
    SETBURN.write_bytes(state_bytes)
    DECK_DATA.write_text(deck, encoding="utf-8")
    DECK_ROOT.write_text(deck, encoding="utf-8")
    if RESULT.exists():
        RESULT.unlink()
    t0 = time.time()
    completed = subprocess.run(
        ["./rdonjon", "Candu6.x2m"], cwd=str(ROOT),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, errors="replace", timeout=timeout, check=False
    )
    elapsed = time.time() - t0
    result_text = RESULT.read_text(encoding="utf-8", errors="replace") if RESULT.exists() else ""
    combined = completed.stdout + "\n" + result_text
    keff, ppf = parse_metrics(combined)
    if keff is None or ppf is None:
        tail = "\n".join(combined.splitlines()[-30:])
        raise RuntimeError("%s：无法解析 Keff/PPF，returncode=%d\n%s" % (label, completed.returncode, tail))
    if not math.isfinite(keff) or not math.isfinite(ppf):
        raise RuntimeError("%s：DONJON 返回非有限 Keff/PPF" % label)
    values = None
    if dump_field:
        tag = "BVB" if dump_field == "B" else "BVP"
        got = {}
        for line in result_text.splitlines():
            m = DUMP_RE.search(line)
            if m and m.group(1) == tag:
                idx = int(m.group(2))
                if idx in got:
                    raise RuntimeError("%s：重复导出索引 %d" % (label, idx))
                got[idx] = float(m.group(3))
        expected = set(range(dump_lo, dump_hi + 1))
        if set(got) != expected:
            missing = sorted(expected - set(got))[:12]
            extra = sorted(set(got) - expected)[:12]
            raise RuntimeError("%s：%s 导出数=%d/%d missing=%s extra=%s" %
                               (label, dump_field, len(got), len(expected), missing, extra))
        values = np.asarray([got[i] for i in range(dump_lo, dump_hi + 1)], dtype=np.float64)
        if not np.all(np.isfinite(values)):
            raise RuntimeError("%s：导出的 %s 数组含 NaN/Inf" % (label, dump_field))
    if completed.returncode != 0:
        tail = "\n".join(combined.splitlines()[-30:])
        raise RuntimeError("%s：rdonjon 返回非零退出码 %d；拒绝把该次结果纳入算法比较。\n%s" %
                           (label, completed.returncode, tail))
    return {"keff": keff, "ppf": ppf, "seconds": elapsed, "values": values,
            "returncode": completed.returncode}


def run_full_state_dump(state_bytes: bytes, steps, timeout: int, label: str):
    chunks = [(1, 2280), (2281, 4560)]
    arrays = {}
    metrics = []
    for field in ("B", "P"):
        pieces = []
        for lo, hi in chunks:
            tag = "%s-%s-%d-%d" % (label, field, lo, hi)
            deck = build_deck(steps, field, lo, hi)
            rec = run_donjon(deck, state_bytes, timeout, tag, field, lo, hi)
            pieces.append(rec["values"])
            metrics.append((rec["keff"], rec["ppf"]))
            print("  [%s] %s %d..%d  K=%.7f PPF=%.4f  %.1fs" %
                  (label, field, lo, hi, rec["keff"], rec["ppf"], rec["seconds"]))
        arrays[field] = np.concatenate(pieces)
        if len(arrays[field]) != NTOT:
            raise RuntimeError("%s %s array length=%d" % (label, field, len(arrays[field])))
    k_vals = [x[0] for x in metrics]
    p_vals = [x[1] for x in metrics]
    if max(k_vals) - min(k_vals) > 5e-7 or max(p_vals) - min(p_vals) > 1.1e-4:
        print("  [警告] %s 不同 dump 分块之间标量略有不一致：ΔK=%.3g ΔPPF=%.3g" %
              (label, max(k_vals) - min(k_vals), max(p_vals) - min(p_vals)))
    return {"burn": arrays["B"], "power": arrays["P"],
            "keff": float(np.mean(k_vals)), "ppf": float(np.mean(p_vals))}


def describe_diff(a: np.ndarray, b: np.ndarray, label: str):
    d = np.asarray(a, dtype=np.float64) - np.asarray(b, dtype=np.float64)
    ad = np.abs(d)
    return ("%s: 非零(|Δ|>1e-8)=%d/%d；>|5e-5|=%d；max|Δ|=%.8g；mean|Δ|=%.8g；RMSE=%.8g" %
            (label, int(np.count_nonzero(ad > 1e-8)), len(ad), int(np.count_nonzero(ad > 5e-5)),
             float(ad.max()), float(ad.mean()), float(np.sqrt(np.mean(d * d)))))


def run_state_transfer_probe(base_bytes: bytes, base_text: str, timeout: int):
    print("\n========== A. 两步状态续算差分审计 ==========")
    print("固定动作来自 main/ai_loop16_v16.csv：")
    print("  step1: U10 U13 N14 L10 | dirs=-8 +8 +8 +8")
    print("  step2: J07 K16 H09 N09 | dirs=-8 -8 +8 -8")
    print("本阶段只验证前两步；不会运行长周期闭环。每个字段分 2280+2280 导出，绕开 CLE 指令上限。")

    step1_state = run_full_state_dump(base_bytes, [STEP1], timeout, "S1-checkpoint-source")
    checkpoint_full_text = rebuild_state(base_text, step1_state["burn"], step1_state["power"])
    checkpoint_burn_text = rebuild_state(base_text, step1_state["burn"], None)
    round_burn, round_power = read_state_arrays(checkpoint_full_text)
    round_burn_only, _ = read_state_arrays(checkpoint_burn_text)
    print("  RESINI 写回舍入检查：BURN max|Δ|=%.8g；POWER max|Δ|=%.8g；BURN-only 写回确实保留了原 POWER。" %
          (float(np.max(np.abs(round_burn - step1_state["burn"]))),
           float(np.max(np.abs(round_power - step1_state["power"])))) )

    native = run_full_state_dump(base_bytes, [STEP1, STEP2], timeout, "S2-native-2steps")
    full_ckpt_bytes = checkpoint_full_text.encode("utf-8")
    full_ckpt = run_full_state_dump(full_ckpt_bytes, [STEP2], timeout, "S2-checkpoint-BURN+POWER")
    burn_ckpt_bytes = checkpoint_burn_text.encode("utf-8")
    burn_ckpt = run_full_state_dump(burn_ckpt_bytes, [STEP2], timeout, "S2-checkpoint-BURN-only")

    print("\n  --- Native 两步 vs 完整 BURN+POWER 检查点 ---")
    print("  ΔKeff=%.8g；ΔPPF=%.8g" % (full_ckpt["keff"] - native["keff"], full_ckpt["ppf"] - native["ppf"]))
    print("  " + describe_diff(native["burn"], full_ckpt["burn"], "BURN-INST"))
    print("  " + describe_diff(native["power"], full_ckpt["power"], "BUND-PW"))
    print("\n  --- Native 两步 vs 旧式 BURN-only 检查点 ---")
    print("  ΔKeff=%.8g；ΔPPF=%.8g" % (burn_ckpt["keff"] - native["keff"], burn_ckpt["ppf"] - native["ppf"]))
    print("  " + describe_diff(native["burn"], burn_ckpt["burn"], "BURN-INST"))
    print("  " + describe_diff(native["power"], burn_ckpt["power"], "BUND-PW"))

    full_burn_err = float(np.max(np.abs(native["burn"] - full_ckpt["burn"])))
    full_power_err = float(np.max(np.abs(native["power"] - full_ckpt["power"])))
    if full_burn_err <= 5e-5 and full_power_err <= 5e-5:
        print("  判读：前两步完整检查点与 native 两步在 5e-5 数组容差内一致；可继续扩大步数验证。")
    else:
        print("  判读：前两步完整检查点仍未达到 5e-5 全数组一致；暂时禁止把 180 步 checkpoint 闭环当作已验证。")
    burn_only_err = float(np.max(np.abs(native["burn"] - burn_ckpt["burn"])))
    burn_only_power_err = float(np.max(np.abs(native["power"] - burn_ckpt["power"])))
    if burn_only_err > 5e-5 or burn_only_power_err > 5e-5:
        print("  额外判读：BURN-only 与完整状态/Native 路径不同，旧 v16 仅写回燃耗的实现不能默认等价。")
    else:
        print("  额外判读：本测试下 BURN-only 未造成明显数组差异；但仍需更多状态验证。")

    return {"native": native, "full_checkpoint": full_ckpt, "burn_only": burn_ckpt,
            "full_match": full_burn_err <= 5e-5 and full_power_err <= 5e-5}


def predict_v16(values: np.ndarray, combo: Sequence[int], constants) -> Tuple[float, float]:
    features = [float(values.mean()), float(values.max()), float(values.min()), float(values.std())]
    for idx in combo:
        axial = values[int(idx)::NCH]
        features.extend([float(axial.mean()), float(axial.max()), float(axial.min()), float(axial.std())])
    z = (np.asarray(features, dtype=np.float64) - np.asarray(constants["MEAN"], dtype=np.float64)) / np.asarray(constants["SCALE"], dtype=np.float64)
    pk = float(z @ np.asarray(constants["COEF_K"], dtype=np.float64) + constants["B"][0])
    pp = float(z @ np.asarray(constants["COEF_P"], dtype=np.float64) + constants["B"][1])
    return pk, pp


def candidate_universe(values: np.ndarray, seed: int):
    a = np.asarray([values[(c - 1)::NCH][4:12].mean() for c in range(1, NCH + 1)], dtype=np.float64)
    b = np.asarray([values[(c - 1)::NCH][:8].mean() for c in range(1, NCH + 1)], dtype=np.float64)
    heat = np.maximum(a, b)
    signs = np.where(a >= b, 8, -8).astype(int)
    order = [int(x) for x in np.argsort(-heat)]
    pool = order[:POOL_SIZE]
    top4 = tuple(pool[:4])
    top4_sum = float(heat[order[:4]].sum())
    combos = [tuple(int(x) for x in cc) for cc in itertools.combinations(pool, 4)
              if float(heat[list(cc)].sum()) >= 0.72 * top4_sum]
    if not combos:
        combos = [top4]
    if len(combos) > MAX_POOL_COMBOS:
        candidates = random.Random(seed).sample(combos, MAX_POOL_COMBOS)
    else:
        candidates = list(combos)
    if top4 not in candidates:
        candidates.append(top4)
    return heat, signs, order, pool, candidates


def score_item(item, values, constants):
    pk, pp = predict_v16(values, item, constants)
    return {"combo": tuple(item), "pred_k": pk, "pred_p": pp}


def action_key(combo: Sequence[int], names: Sequence[str]) -> str:
    return "|".join(sorted(names[i] for i in combo))


def build_seed_plan(seed: int, values: np.ndarray, constants, names: Sequence[str]):
    heat, signs, order, pool, combos = candidate_universe(values, seed)
    predictions = [score_item(cc, values, constants) for cc in combos]
    if len(predictions) != 1401:
        raise RuntimeError("seed=%d 候选域期望 1401，实际 %d；与 Stage2 条件不一致。" % (seed, len(predictions)))
    lookup = {action_key(x["combo"], names): x for x in predictions}
    random_selected = random.Random(seed + 900_001).sample(predictions, BUDGET_PER_METHOD)
    ppf_selected = sorted(predictions, key=lambda x: (x["pred_p"], -x["pred_k"]))[:BUDGET_PER_METHOD]
    keff_selected = sorted(predictions, key=lambda x: (-x["pred_k"], x["pred_p"]))[:BUDGET_PER_METHOD]
    return {
        "seed": seed, "heat": heat, "signs": signs, "order": order, "pool": pool,
        "top4": tuple(pool[:4]), "predictions": predictions, "lookup": lookup,
        "pool-random": random_selected, "ridge-PPF": ppf_selected, "ridge-Keff": keff_selected,
    }


def pareto_select(predictions: List[dict], count: int, names: Sequence[str]) -> List[dict]:
    ks = np.asarray([x["pred_k"] for x in predictions], dtype=np.float64)
    ps = np.asarray([x["pred_p"] for x in predictions], dtype=np.float64)
    front = []
    for i in range(len(predictions)):
        dominates_i = (ks >= ks[i]) & (ps <= ps[i]) & ((ks > ks[i]) | (ps < ps[i]))
        if not np.any(dominates_i):
            front.append(i)
    if len(front) == 0:
        return sorted(predictions, key=lambda x: -x["pred_k"])[:count]
    dist = np.zeros(len(front), dtype=np.float64)
    for objective in (ks, -ps):
        local = objective[front]
        idx = np.argsort(local)
        dist[idx[0]] = np.inf
        dist[idx[-1]] = np.inf
        span = float(local[idx[-1]] - local[idx[0]])
        if span > 0:
            for j in range(1, len(idx) - 1):
                dist[idx[j]] += (local[idx[j + 1]] - local[idx[j - 1]]) / span
    chosen_indices = sorted(range(len(front)), key=lambda j: (dist[j], ks[front[j]]), reverse=True)[:count]
    chosen = [predictions[front[j]] for j in chosen_indices]
    if len(chosen) < count:
        used = {action_key(x["combo"], names) for x in chosen}
        filler = sorted(predictions, key=lambda x: (-x["pred_k"], x["pred_p"]))
        for x in filler:
            key = action_key(x["combo"], names)
            if key not in used:
                chosen.append(x); used.add(key)
            if len(chosen) == count:
                break
    return chosen


def ridge_keff_diverse_select(predictions: List[dict], count: int, names: Sequence[str]) -> List[dict]:
    ranked = sorted(predictions, key=lambda x: (-x["pred_k"], x["pred_p"]))
    selected = []
    selected_sets = []
    used = set()
    for max_overlap in (2, 3, 4):
        for item in ranked:
            key = action_key(item["combo"], names)
            if key in used:
                continue
            current = set(item["combo"])
            if all(len(current & previous) <= max_overlap for previous in selected_sets):
                selected.append(item); selected_sets.append(current); used.add(key)
            if len(selected) == count:
                return selected
    return selected


def build_neighbours(predictions: List[dict], names: Sequence[str]):
    key_by_combo = {tuple(sorted(x["combo"])): x for x in predictions}
    buckets = defaultdict(list)
    for key in key_by_combo:
        for tri in itertools.combinations(key, 3):
            buckets[tri].append(key)
    neighbours = {}
    for key in key_by_combo:
        acc = set()
        for tri in itertools.combinations(key, 3):
            acc.update(buckets[tri])
        acc.discard(key)
        neighbours[key] = acc
    return key_by_combo, neighbours


def local_search_search(plan, seed: int, names: Sequence[str], evaluator):
    """Four 4-evaluation walks; accept a swap only when true DONJON fitness improves."""
    predictions = plan["predictions"]
    lookup_by_tuple, neighbours = build_neighbours(predictions, names)
    high_k = max(predictions, key=lambda x: x["pred_k"])
    low_p = min(predictions, key=lambda x: x["pred_p"])
    rng = random.Random(seed + 6_700_021)
    starts = [tuple(sorted(plan["top4"])), tuple(sorted(high_k["combo"])),
              tuple(sorted(low_p["combo"])),
              tuple(sorted(rng.choice(predictions)["combo"]))]
    starts = list(dict.fromkeys(starts))
    for key in lookup_by_tuple:
        if len(starts) == 4:
            break
        if key not in starts:
            starts.append(key)

    globally_visited = set()
    selected_results = []
    for initial_key in starts[:4]:
        incumbent_key = initial_key
        incumbent_result = None
        for iteration in range(4):
            if iteration == 0 and incumbent_key not in globally_visited:
                candidate_key = incumbent_key
            else:
                available = [k for k in neighbours[incumbent_key] if k not in globally_visited]
                if not available:
                    available = [k for k in lookup_by_tuple if k not in globally_visited]
                if not available:
                    break
                ranked = sorted(available, key=lambda k: (-lookup_by_tuple[k]["pred_k"],
                                                          lookup_by_tuple[k]["pred_p"]))
                candidate_key = rng.choice(ranked[:min(12, len(ranked))])

            item = lookup_by_tuple[candidate_key]
            result = evaluator(item, seed, "ridge-local")
            globally_visited.add(candidate_key)
            selected_results.append((item, result))
            if incumbent_result is None or objective_key(result) > objective_key(incumbent_result):
                incumbent_key = candidate_key
                incumbent_result = result
            # If candidate is not better, incumbent_key intentionally remains unchanged.

    if len(selected_results) < BUDGET_PER_METHOD:
        remaining = [k for k in lookup_by_tuple if k not in globally_visited]
        remaining.sort(key=lambda k: (-lookup_by_tuple[k]["pred_k"], lookup_by_tuple[k]["pred_p"]))
        for key in remaining[:BUDGET_PER_METHOD - len(selected_results)]:
            item = lookup_by_tuple[key]
            result = evaluator(item, seed, "ridge-local-fill")
            globally_visited.add(key)
            selected_results.append((item, result))
    if len(selected_results) != BUDGET_PER_METHOD or len({tuple(sorted(x[0]["combo"])) for x in selected_results}) != BUDGET_PER_METHOD:
        raise RuntimeError("Ridge-guided local search did not evaluate exactly 16 unique actions")
    return selected_results


def objective_key(result: dict):
    if result.get("keff") is None or result.get("ppf") is None:
        return (0, -float("inf"), -float("inf"))
    k, p = result["keff"], result["ppf"]
    if p <= DISPLAY_FEASIBLE_MAX:
        return (1, k, -p)
    return (0, -p, k)



def load_stage2_cache(path: Path):
    if not path.is_file():
        raise FileNotFoundError("找不到 stage2_donjon_cache.json：%s；请与脚本放在同一目录。" % path)
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema") != "stage2-donjon-cache-v1":
        raise RuntimeError("Stage2 cache schema 不匹配")
    if data.get("base_state_sha256") != EXPECTED_BASE_SHA256 or data.get("v16_blob_sha1") != EXPECTED_V16_BLOB_SHA1:
        raise RuntimeError("Stage2 cache 的输入版本指纹不匹配")
    cache = {}
    for row in data.get("evaluations", []):
        key = row["key"]
        if key in cache:
            raise RuntimeError("Stage2 cache 有重复动作：%s" % key)
        channels = row["channels"]
        directions = row["directions"]
        keff, ppf = float(row["keff"]), float(row["ppf"])
        if len(channels) != 4 or len(set(channels)) != 4 or len(directions) != 4:
            raise RuntimeError("Stage2 cache 动作结构错误：%s" % key)
        if any(int(d) not in (-8, 8) for d in directions):
            raise RuntimeError("Stage2 cache 方向错误：%s" % key)
        if not math.isfinite(keff) or not math.isfinite(ppf):
            raise RuntimeError("Stage2 cache 指标非有限：%s" % key)
        cache[key] = {"keff": keff, "ppf": ppf,
                      "channels": channels, "directions": [int(d) for d in directions], "seconds": 0.0,
                      "source": "Stage2-cache"}
    if len(cache) != 142 or data.get("n_unique") != 142:
        raise RuntimeError("Stage2 cache 应包含 142 条唯一真算，实际 %d" % len(cache))
    return cache


def check_baseline_reproducibility(plans, cache, names):
    expected = 0
    for seed, plan in plans.items():
        for method in ("pool-random", "ridge-PPF", "ridge-Keff"):
            selected = plan[method]
            for item in selected:
                key = action_key(item["combo"], names)
                if key not in cache:
                    raise RuntimeError("Stage2 cache 缺少 seed=%d %s 动作：%s；拒绝重跑或混合版本。" %
                                       (seed, method, key))
                cached = cache[key]
                expected_channels = [names[i] for i in item["combo"]]
                expected_dirs = [int(plan["signs"][i]) for i in item["combo"]]
                if cached["channels"] != expected_channels or cached["directions"] != expected_dirs:
                    raise RuntimeError("Stage2 cache 动作顺序/方向与固定初态不匹配：seed=%d method=%s key=%s" %
                                       (seed, method, key))
                expected += 1
    if expected != 144:
        raise RuntimeError("Stage2 基线 assignment 数量异常：%d" % expected)
    print("Stage2 cache 验证通过：144 组旧方法 assignment 均命中 142 条唯一 DONJON 结果；本轮不重跑旧基线。")



def discrete_pso_search(plan, seed: int, names: Sequence[str], evaluator, initial_mode: str):
    """Four-particle, four-generation binary subset PSO using live true-DONJON feedback.

    initial_mode='random' gives an algorithm-only random swarm;
    initial_mode='ridge' seeds the same PSO from top4 / Ridge-Keff / Ridge-PPF.
    """
    predictions = plan["predictions"]
    pool = plan["pool"]
    pool_slot = {g: j for j, g in enumerate(pool)}
    matrix = np.zeros((len(predictions), POOL_SIZE), dtype=np.float64)
    keys = []
    for row, item in enumerate(predictions):
        matrix[row, [pool_slot[g] for g in item["combo"]]] = 1.0
        keys.append(tuple(sorted(item["combo"])))
    index_by_key = {k: i for i, k in enumerate(keys)}
    high_k = max(predictions, key=lambda x: x["pred_k"])
    low_p = min(predictions, key=lambda x: x["pred_p"])
    rng_py = random.Random(seed + (3_900_013 if initial_mode == "ridge" else 8_100_019))
    if initial_mode == "ridge":
        initial = [tuple(sorted(plan["top4"])), tuple(sorted(high_k["combo"])),
                   tuple(sorted(low_p["combo"]))]
        initial = list(dict.fromkeys(initial))
        for k in keys:
            if len(initial) == 3:
                break
            if k not in initial:
                initial.append(k)
    elif initial_mode == "random":
        initial = rng_py.sample(keys, 4)
    else:
        raise ValueError("unknown PSO initial mode: %s" % initial_mode)
    if len(initial) < 4:
        initial.extend(rng_py.sample([k for k in keys if k not in initial], 4 - len(initial)))
    positions = [index_by_key[k] for k in initial]
    velocities = [np.zeros(POOL_SIZE, dtype=np.float64) for _ in range(4)]
    pbest_keys = [None] * 4
    pbest_results = [None] * 4
    gbest_key = None
    gbest_result = None
    visited = set(initial)
    selected = []
    selected_results = []
    rng = np.random.default_rng(seed + 71_091)
    for generation in range(4):
        for particle in range(4):
            idx = positions[particle]
            item = predictions[idx]
            key = keys[idx]
            result = evaluator(item, seed, "discrete-PSO")
            selected.append(item)
            selected_results.append(result)
            if pbest_results[particle] is None or objective_key(result) > objective_key(pbest_results[particle]):
                pbest_keys[particle] = key
                pbest_results[particle] = result
            if gbest_result is None or objective_key(result) > objective_key(gbest_result):
                gbest_key = key
                gbest_result = result
        if generation == 3:
            break
        gbest_bits = np.zeros(POOL_SIZE, dtype=np.float64)
        gbest_bits[[pool_slot[g] for g in gbest_key]] = 1.0
        reserved = set(visited)
        next_positions = []
        for particle in range(4):
            current_idx = positions[particle]
            current_bits = matrix[current_idx]
            pbest_bits = np.zeros(POOL_SIZE, dtype=np.float64)
            pbest_bits[[pool_slot[g] for g in pbest_keys[particle]]] = 1.0
            r1 = rng.random(POOL_SIZE)
            r2 = rng.random(POOL_SIZE)
            velocities[particle] = 0.55 * velocities[particle] + 1.5 * r1 * (pbest_bits - current_bits) + 1.5 * r2 * (gbest_bits - current_bits)
            velocities[particle] = np.clip(velocities[particle], -4.0, 4.0)
            scores = matrix @ velocities[particle] + rng.gumbel(0.0, 0.25, size=len(predictions))
            available = np.asarray([keys[i] not in reserved for i in range(len(keys))], dtype=bool)
            if not np.any(available):
                raise RuntimeError("discrete PSO candidate domain exhausted")
            scores[~available] = -np.inf
            finite = scores[available]
            weights = np.zeros(len(scores), dtype=np.float64)
            weights[available] = np.exp(np.clip((finite - np.max(finite)) / 0.9, -60.0, 0.0))
            denom = float(weights.sum())
            if not math.isfinite(denom) or denom <= 0:
                probs = available.astype(np.float64) / int(available.sum())
            else:
                probs = weights / denom
                probs = 0.88 * probs + 0.12 * available.astype(np.float64) / int(available.sum())
            idx = int(rng.choice(len(predictions), p=probs))
            next_positions.append(idx)
            reserved.add(keys[idx])
        positions = next_positions
        visited.update(keys[i] for i in positions)
    if len(selected) != BUDGET_PER_METHOD or len({tuple(sorted(x["combo"])) for x in selected}) != BUDGET_PER_METHOD:
        raise RuntimeError("seed=%d discrete PSO did not produce 16 unique actions" % seed)
    return list(zip(selected, selected_results))
def run_search_batch(base_bytes: bytes, base_text: str, constants, names, cache, timeout: int):
    print("\n========== B. 同预算搜索算法对照 ==========")
    values = parse_burnup(base_text)
    plans = {seed: build_seed_plan(seed, values, constants, names) for seed in SEEDS}
    check_baseline_reproducibility(plans, cache, names)

    new_results_cache = {}
    run_counter = 0
    stage2_cache_hits = 0
    cross_method_reuses = 0
    total_new_assignments = 3 * 5 * BUDGET_PER_METHOD

    def evaluate(item, seed, label):
        nonlocal run_counter, stage2_cache_hits, cross_method_reuses
        key = action_key(item["combo"], names)
        if key in cache:
            stage2_cache_hits += 1
            return cache[key]
        if key in new_results_cache:
            cross_method_reuses += 1
            return new_results_cache[key]
        combo = item["combo"]
        action = [(names[i], int(plans[seed]["signs"][i])) for i in combo]
        deck = build_deck([action])
        run_counter += 1
        run_label = "SEARCH-%03d-s%d-%s" % (run_counter, seed, label)
        rec = run_donjon(deck, base_bytes, timeout, run_label)
        result = {"keff": rec["keff"], "ppf": rec["ppf"], "channels": [n for n, _ in action],
                  "directions": [d for _, d in action], "seconds": rec["seconds"], "source": "new-DONJON"}
        new_results_cache[key] = result
        print("  DONJON %03d K=%.7f PPF=%.4f %.1fs | %s | dirs=%s" %
              (run_counter, rec["keff"], rec["ppf"], rec["seconds"],
               " ".join(result["channels"]), " ".join("%+d" % d for d in result["directions"])))
        return result

    result_tables = {seed: {} for seed in SEEDS}
    # Surrogate-only shortlist variants; DONJON still verifies every assigned action.
    for seed in SEEDS:
        plan = plans[seed]
        fixed_methods = {
            "ridge-pareto": pareto_select(plan["predictions"], BUDGET_PER_METHOD, names),
            "ridge-Keff-diverse": ridge_keff_diverse_select(plan["predictions"], BUDGET_PER_METHOD, names),
        }
        for method, selected in fixed_methods.items():
            keys = [action_key(x["combo"], names) for x in selected]
            if len(selected) != BUDGET_PER_METHOD or len(set(keys)) != BUDGET_PER_METHOD:
                raise RuntimeError("seed=%d %s assignments are not 16 unique actions" % (seed, method))
            result_tables[seed][method] = [evaluate(x, seed, method) for x in selected]

    # Ridge-guided one-swap local search. Acceptance uses true DONJON results.
    for seed in SEEDS:
        pairs = local_search_search(plans[seed], seed, names, evaluate)
        result_tables[seed]["ridge-local"] = [result for _, result in pairs]

    # Two discrete PSO variants, same 4 particles x 4 generations = 16 unique true evaluations/seed.
    # Random-start PSO tests the algorithm without Ridge seeding; Ridge-start PSO tests the hybrid.
    for seed in SEEDS:
        pairs = discrete_pso_search(plans[seed], seed, names, evaluate, "random")
        result_tables[seed]["discrete-PSO-random"] = [result for _, result in pairs]
    for seed in SEEDS:
        pairs = discrete_pso_search(plans[seed], seed, names, evaluate, "ridge")
        result_tables[seed]["discrete-PSO-Ridge"] = [result for _, result in pairs]

    # Stage2 strategies are read from the exact cached DONJON results.
    for seed in SEEDS:
        for method in ("pool-random", "ridge-PPF", "ridge-Keff"):
            result_tables[seed][method] = [cache[action_key(x["combo"], names)] for x in plans[seed][method]]

    method_order = ["pool-random", "ridge-PPF", "ridge-Keff", "discrete-PSO-random",
                    "discrete-PSO-Ridge", "ridge-local", "ridge-pareto", "ridge-Keff-diverse"]
    averages = defaultdict(list)
    print("\n========== 每 seed / 每方法结果（每组 16 个动作） ==========")
    for seed in SEEDS:
        for method in method_order:
            rows = result_tables[seed][method]
            good = [r for r in rows if r.get("keff") is not None and r.get("ppf") is not None]
            feasible = [r for r in good if r["ppf"] <= DISPLAY_FEASIBLE_MAX]
            boundary = [r for r in good if abs(r["ppf"] - PPF_LIMIT) < 0.000051]
            avg_k = float(np.mean([r["keff"] for r in good])) if good else float("nan")
            avg_p = float(np.mean([r["ppf"] for r in good])) if good else float("nan")
            best = max(feasible, key=lambda r: r["keff"]) if feasible else None
            print("  seed=%d %-18s n=%d feasible=%d/%d boundary=%d avgK=%.7f avgPPF=%.4f" %
                  (seed, method, len(good), len(feasible), len(rows), len(boundary), avg_k, avg_p))
            if best:
                print("      best feasible: K=%.7f PPF=%.4f channels=%s dirs=%s [%s]" %
                      (best["keff"], best["ppf"], " ".join(best.get("channels", [])),
                       " ".join("%+d" % d for d in best.get("directions", [])), best.get("source", "cache")))
            else:
                print("      no confirmed feasible action")
            averages[method].append((avg_k, avg_p, len(feasible)))
    print("\n========== 跨 seed 等权平均 ==========")
    for method in method_order:
        vals = averages[method]
        print("  %-18s avgK=%.7f avgPPF=%.4f feasible=%d/48" %
              (method, float(np.mean([x[0] for x in vals])), float(np.mean([x[1] for x in vals])),
               sum(x[2] for x in vals)))
    print("\n新增实验统计：策略分配=%d；命中 Stage2 既有真算缓存=%d；本批方法间复用=%d；本批新增唯一 DONJON 调用=%d" %
          (total_new_assignments, stage2_cache_hits, cross_method_reuses, run_counter))
    print("注：3 个 seed 只改变初始候选抽样；物理初态相同，不是 3 条独立堆芯轨迹。")
    return result_tables

def run_permutation_probe(base_bytes: bytes, cache, names, constants, timeout: int):
    print("\n========== C. REFUEL 指令顺序置换检查 ==========")
    row = next(iter(cache.values()))
    channels = row["channels"]
    directions = row["directions"]
    key = "|".join(sorted(channels))
    # The stage-2 cache contains the exact action and result in its original order.
    if len(channels) != 4 or len(directions) != 4:
        raise RuntimeError("缓存中的置换测试动作不是四通道")
    reversed_action = list(reversed(list(zip(channels, directions))))
    deck = build_deck([reversed_action])
    rec = run_donjon(deck, base_bytes, timeout, "PERMUTED-REFUEL-ORDER")
    d_k = rec["keff"] - row["keff"]
    d_p = rec["ppf"] - row["ppf"]
    print("  action=%s；reverse order=%s" % (" ".join(channels), " ".join(x[0] for x in reversed_action)))
    print("  cached K=%.7f PPF=%.4f；reversed K=%.7f PPF=%.4f；ΔK=%.8g ΔPPF=%.8g" %
          (row["keff"], row["ppf"], rec["keff"], rec["ppf"], d_k, d_p))
    if abs(d_k) <= 1e-7 and abs(d_p) <= 1e-4:
        print("  判读：在该动作下，指令顺序对显示精度输出没有可见影响。")
    else:
        print("  判读：指令顺序可能影响结果；后续动作必须保留有序语义并进一步复验。")


def snapshot(path: Path):
    return path.read_bytes() if path.exists() else None


def restore(path: Path, payload):
    if payload is None:
        if path.exists():
            path.unlink()
    else:
        path.write_bytes(payload)


def self_test():
    # Minimal invariant tests that do not invoke DONJON.
    names = ["C%03d" % i for i in range(NCH)]
    values = np.linspace(100.0, 5000.0, NTOT, dtype=np.float64)
    const = {"MEAN": [0.0] * 20, "SCALE": [1.0] * 20,
             "COEF_K": [0.0] * 20, "COEF_P": [0.0] * 20, "B": [1.0, 1.3]}
    _, _, _, _, combos = candidate_universe(values, 11)
    assert len(combos) >= 16
    assert all(len(x) == 4 and len(set(x)) == 4 for x in combos)
    # State round-trip layout with 4560 values in both sections.
    base_lines = ["HEADER", "INST-BVAL"] + format_rows([0.0] * NTOT, False) + ["BUNDLE-POW"] + format_rows([1.0] * NTOT, True) + ["TAIL"]
    base_text = "\n".join(base_lines) + "\n"
    burn = np.arange(NTOT, dtype=np.float64)
    power = np.arange(NTOT, dtype=np.float64) * 2
    replaced = rebuild_state(base_text, burn, power)
    rb, rp = read_state_arrays(replaced)
    assert len(rb) == NTOT and len(rp) == NTOT
    assert np.max(np.abs(rb - burn)) <= 5e-6
    assert np.max(np.abs(rp - power)) <= 5e-6
    deck = build_deck([STEP1, STEP2], "B", 1, 10)
    # Catch the exact CLE-2000 failure from the first Stage 3 attempt:
    # CPOFUEL must be assigned from the CELNAT sequence before CRE uses it.
    assert "LINKED_LIST CPOFUEL ;\nSEQ_ASCII CELNAT ;\nCPOFUEL := CELNAT ;\nMACROFUEL := CRE: CPOFUEL FMAP" in deck
    assert deck.count("CPOFUEL := CELNAT ;") == 1
    assert deck.count("REFUEL CHAN") == 8
    assert "TIME 0.8 DAY" in deck and "TIME 1.2 DAY" in deck
    assert "GETVAL 'BURN-INST' 1" in deck and "BVB 10" in deck
    # Verify the lexicographic constraint comparator: any feasible point outranks infeasible.
    assert objective_key({"keff": 0.996, "ppf": 1.3999}) > objective_key({"keff": 0.999, "ppf": 1.4001})
    # Offline algorithm tests: 1401 legal actions, 16 unique proposals per method.
    synthetic_names = ["T%03d" % i for i in range(30)]
    synthetic_predictions = []
    rng = random.Random(1729)
    synthetic_combos = list(itertools.islice(itertools.combinations(range(30), 4), 1401))
    for combo in synthetic_combos:
        synthetic_predictions.append({"combo": tuple(combo),
                                      "pred_k": 0.996 + rng.random() * 0.0005,
                                      "pred_p": 1.28 + rng.random() * 0.16})
    synthetic_plan = {"predictions": synthetic_predictions, "pool": list(range(30)),
                      "top4": tuple(range(4))}
    pareto = pareto_select(synthetic_predictions, 16, synthetic_names)
    diverse = ridge_keff_diverse_select(synthetic_predictions, 16, synthetic_names)
    fake_calls = {}
    def fake_eval(item, seed, label):
        key = tuple(sorted(item["combo"]))
        fake_calls[key] = fake_calls.get(key, 0) + 1
        return {"keff": 0.996 + sum(key) * 1e-7, "ppf": 1.30 + (sum(key) % 17) * 0.002}
    local = local_search_search(synthetic_plan, 11, synthetic_names, fake_eval)
    pso_random = discrete_pso_search(synthetic_plan, 11, synthetic_names, fake_eval, "random")
    pso_ridge = discrete_pso_search(synthetic_plan, 11, synthetic_names, fake_eval, "ridge")
    for method, selected in (("pareto", pareto), ("diverse", diverse),
                             ("local", [x for x, _ in local]),
                             ("pso-random", [x for x, _ in pso_random]),
                             ("pso-ridge", [x for x, _ in pso_ridge])):
        assert len(selected) == 16, (method, len(selected))
        assert len({tuple(sorted(x["combo"])) for x in selected}) == 16, method
        assert all(len(x["combo"]) == 4 and len(set(x["combo"])) == 4 for x in selected), method
    assert len(local) == 16 and len(pso_random) == 16 and len(pso_ridge) == 16
    assert build_deck([STEP1, STEP2]).count("FMAP := TINST:") == 2
    print("自检 PASS：RESINI 写回、逐步 TINST deck、约束排序，以及 Pareto / 多样性 / 真算反馈局部搜索 / 随机起点与 Ridge 起点离散 PSO 均通过 16 唯一动作测试。")


def main():
    parser = argparse.ArgumentParser(description="Stage 3 combined state-transfer + search benchmark")
    parser.add_argument("--timeout", type=int, default=300, help="每次 DONJON 真算超时秒数")
    parser.add_argument("--v16-source", type=Path, default=None)
    parser.add_argument("--skip-state-audit", action="store_true")
    parser.add_argument("--skip-search", action="store_true")
    parser.add_argument("--skip-permutation", action="store_true")
    parser.add_argument("--self-test-only", action="store_true")
    args = parser.parse_args()

    self_test()
    if args.self_test_only:
        return
    if args.timeout <= 0:
        raise ValueError("--timeout 必须为正数")
    if not (ROOT / "rdonjon").is_file():
        raise FileNotFoundError("rdonjon 不存在：%s" % (ROOT / "rdonjon"))
    for p in (SETBURN, BACKUP_BURN, DECK_DATA, CHANNELS_FILE, ROOT / "Linux_x86_64"):
        if not p.exists():
            raise FileNotFoundError("DONJON 环境缺少：%s" % p)

    base_bytes = BACKUP_BURN.read_bytes()
    base_hash = sha256_bytes(base_bytes)
    if base_hash != EXPECTED_BASE_SHA256:
        raise RuntimeError("SetBurnup_orig.c2m SHA256 不匹配：expected=%s actual=%s；停止，不能混用初态。" %
                           (EXPECTED_BASE_SHA256, base_hash))
    base_text = base_bytes.decode("utf-8")
    # Parse both arrays before any DONJON call. This protects against wrong files/layout.
    parse_burnup(base_text)
    read_state_arrays(base_text)
    names = load_channel_names()
    source_path = args.v16_source.expanduser().resolve() if args.v16_source else locate_v16_source()
    constants, v16_sha256, v16_blob = extract_v16_constants(source_path)
    cache = load_stage2_cache(CACHE_PATH)
    # Verify all 144 Stage2 baseline assignments and their direction metadata
    # before the first DONJON call, so a cache/version mismatch costs zero physics runs.
    preflight_plans = {seed: build_seed_plan(seed, parse_burnup(base_text), constants, names)
                       for seed in SEEDS}
    check_baseline_reproducibility(preflight_plans, cache, names)

    print("========== Stage 3 多路实验批次 ==========")
    print("DONJON root=%s" % ROOT)
    print("base state=SetBurnup_orig.c2m SHA256=%s" % base_hash)
    print("v16 source=%s SHA256=%s Git blob=%s" % (source_path, v16_sha256, v16_blob))
    print("cache=%s unique=%d" % (CACHE_PATH, len(cache)))
    print("Python=%s NumPy=%s seeds=%s budget=%d/method/seed" %
          (sys.version.split()[0], np.__version__, SEEDS, BUDGET_PER_METHOD))
    print("新运行不创建 CSV/log/状态文件；退出或异常时恢复 SetBurnup.c2m、两个 deck 和原始 result。")

    protected = {p: snapshot(p) for p in (SETBURN, DECK_DATA, DECK_ROOT, RESULT)}
    try:
        if not args.skip_state_audit:
            try:
                run_state_transfer_probe(base_bytes, base_text, args.timeout)
            except Exception as exc:
                print("\n[STATE AUDIT FAILED] %s" % exc)
                print("状态审计未完成；主程序结束或异常退出时仍会恢复输入/输出文件。")
                if not args.skip_search:
                    print("继续初始态算法对照；它不依赖检查点续算结论。")
        # Search always resets each action to the pinned initial condition.
        restore(SETBURN, protected[SETBURN])
        if not args.skip_search:
            run_search_batch(base_bytes, base_text, constants, names, cache, args.timeout)
        if not args.skip_permutation and not args.skip_search:
            run_permutation_probe(base_bytes, cache, names, constants, args.timeout)
    finally:
        for path, content in protected.items():
            restore(path, content)
        print("\n文件恢复完成：SetBurnup.c2m、data/Candu6.x2m、根目录 Candu6.x2m、原始 Candu6.result 均按运行前快照恢复。")


if __name__ == "__main__":
    main()
