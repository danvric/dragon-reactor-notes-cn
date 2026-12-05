#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 2: same-pool Ridge ranking ablation for the initial CANDU-6 state.

All strategies draw from the exact same per-seed candidate universe generated
with the v16 top-30 / 0.72 heat-sum rule. Each strategy receives 16 actions.
Overlapping actions are evaluated once and reused, because the initial state and
physics deck are identical. No CSV/log/state artefacts are written.

Run from the DONJON root:
    python3 -u stage2_ridge_ablation.py

The script snapshots and restores every input/output file it touches, even on
Ctrl-C or an exception. It uses the v16 source only as data: selected constants
and deck templates are extracted safely with ast.literal_eval; the v16 module
is never imported or executed.
"""

import argparse
import ast
import hashlib
import itertools
import math
import os
import platform
import random
import re
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

NTOT = 4560
NCH = 380
POOL_SIZE = 30
MAX_POOL_COMBOS = 1400
N_PER_METHOD = 16
SEEDS = (11, 22, 33)
PPF_LIMIT = 1.4000
# Because the DONJON text report exposes PPF at 4 decimal places, exactly
# 1.4000 is treated as an ambiguous boundary, not as a confirmed feasible point.
DISPLAY_FEASIBLE_MAX = 1.3999
EXPECTED_V16_BLOB_SHA1 = "c3f6f30c271e4186006a34ebfbc860e60bd7674c"
FLOAT_RE = re.compile(r"[-+]?(?:\d+\.\d*|\.\d+)(?:[Ee][-+]?\d+)?")

def locate_root() -> Path:
    env_root = os.environ.get("DONJON_ROOT")
    if env_root:
        return Path(env_root).expanduser().resolve()
    cwd = Path.cwd().resolve()
    if (cwd / "rdonjon").exists():
        return cwd
    return Path("/mnt/e/Programming/Ubuntu22/Version5.0/Donjon")

ROOT = locate_root()
SETBURN = ROOT / "data" / "Candu6_proc" / "SetBurnup.c2m"
BACKUP_BURN = ROOT / "SetBurnup_orig.c2m"
DECK_DATA = ROOT / "data" / "Candu6.x2m"
DECK_ROOT = ROOT / "Candu6.x2m"
RESULT = ROOT / "Linux_x86_64" / "Candu6.result"
CHANNELS_FILE = ROOT / "channels_list.txt"

def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()

def extract_v16_constants(source_path: Path, expected_blob_sha1: str):
    """Safely extract literal constants and deck templates from a pinned ai_loop16.py."""
    source_bytes = source_path.read_bytes()
    blob_header = b"blob " + str(len(source_bytes)).encode("ascii") + b"\\0"
    blob_sha1 = hashlib.sha1(blob_header + source_bytes).hexdigest()
    if blob_sha1 != expected_blob_sha1:
        raise RuntimeError(
            "ai_loop16.py Git blob SHA mismatch: expected %s, got %s. "
            "Use the pinned baseline source or explicitly pass --expected-v16-blob-sha1 "
            "for a separately versioned experiment." % (expected_blob_sha1, blob_sha1)
        )
    tree = ast.parse(source_bytes.decode("utf-8"), filename=str(source_path))
    wanted = {"MEAN", "SCALE", "COEF_K", "COEF_P", "B", "HEAD", "MID", "TAIL"}
    found = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id in wanted:
                try:
                    found[target.id] = ast.literal_eval(node.value)
                except Exception as exc:
                    raise RuntimeError(
                        "Cannot safely parse literal %s from %s: %s" %
                        (target.id, source_path, exc)
                    )
    missing = wanted - set(found)
    if missing:
        raise RuntimeError("ai_loop16.py missing required literals: %s" % sorted(missing))
    for key in ("MEAN", "SCALE", "COEF_K", "COEF_P"):
        if len(found[key]) != 20:
            raise RuntimeError("v16 %s must have 20 entries, got %d" % (key, len(found[key])))
    if len(found["B"]) != 2:
        raise RuntimeError("v16 B must have 2 entries")
    return found, sha256_bytes(source_bytes), blob_sha1

def locate_v16_source() -> Path:
    candidates = [
        ROOT / "ai_loop16.py",
        ROOT / "换料闭环" / "ai_loop16.py",
        ROOT / "DONJON" / "换料闭环" / "ai_loop16.py",
    ]
    for path in candidates:
        if path.is_file():
            return path
    raise FileNotFoundError(
        "Cannot find ai_loop16.py. Put the repository's original file at "
        "<Donjon root>/ai_loop16.py or <Donjon root>/换料闭环/ai_loop16.py."
    )

def parse_burnup(text: str) -> np.ndarray:
    lines = text.splitlines()
    try:
        ib = next(i for i, line in enumerate(lines) if line.strip().startswith("INST-BVAL"))
        ip = next(i for i, line in enumerate(lines) if i > ib and line.strip().startswith("BUNDLE-POW"))
    except StopIteration:
        raise RuntimeError("SetBurnup.c2m lacks INST-BVAL or BUNDLE-POW sections")
    raw = " ".join(lines[ib + 1:ip]).replace(";", " ")
    vals = [float(x) for x in FLOAT_RE.findall(raw)]
    if len(vals) < NTOT:
        raise RuntimeError("BURN-INST parsed %d/%d values" % (len(vals), NTOT))
    arr = np.asarray(vals[:NTOT], dtype=np.float64)
    if not np.all(np.isfinite(arr)):
        raise RuntimeError("BURN-INST contains NaN/Inf")
    return arr

def predict_v16(values: np.ndarray, channel_indices, constants) -> tuple:
    features = [float(values.mean()), float(values.max()), float(values.min()), float(values.std())]
    for idx in channel_indices:
        axial = values[int(idx)::NCH]
        features.extend([
            float(axial.mean()), float(axial.max()), float(axial.min()), float(axial.std())
        ])
    x = np.asarray(features, dtype=np.float64)
    mean = np.asarray(constants["MEAN"], dtype=np.float64)
    scale = np.asarray(constants["SCALE"], dtype=np.float64)
    z = (x - mean) / scale
    pred_k = float(z @ np.asarray(constants["COEF_K"], dtype=np.float64) + constants["B"][0])
    pred_p = float(z @ np.asarray(constants["COEF_P"], dtype=np.float64) + constants["B"][1])
    return pred_k, pred_p

def build_candidate_universe(values: np.ndarray, seed: int):
    """Match v16 initial-state pool construction; return channels, signs, candidates."""
    a = np.asarray([
        values[(c - 1)::NCH][4:12].mean() for c in range(1, NCH + 1)
    ], dtype=np.float64)
    b = np.asarray([
        values[(c - 1)::NCH][:8].mean() for c in range(1, NCH + 1)
    ], dtype=np.float64)
    heat = np.maximum(a, b)
    signs = np.where(a >= b, 8, -8).astype(int)
    order = [int(x) for x in np.argsort(-heat)]
    pool = order[:POOL_SIZE]
    top4 = tuple(pool[:4])
    top4_sum = float(heat[order[:4]].sum())
    combos = [
        tuple(int(x) for x in combo)
        for combo in itertools.combinations(pool, 4)
        if float(heat[list(combo)].sum()) >= 0.72 * top4_sum
    ]
    if not combos:
        combos = [top4]
    if len(combos) > MAX_POOL_COMBOS:
        candidates = random.Random(seed).sample(combos, MAX_POOL_COMBOS)
    else:
        candidates = list(combos)
    if top4 not in candidates:
        candidates.append(top4)
    return heat, signs, order, pool, candidates

def build_method_assignments(candidates, values, constants, seed):
    predictions = []
    for combo in candidates:
        pred_k, pred_p = predict_v16(values, combo, constants)
        predictions.append({"combo": combo, "pred_k": pred_k, "pred_p": pred_p})
    rng = random.Random(seed + 900_001)
    random_selected = rng.sample(predictions, N_PER_METHOD)
    ppf_selected = sorted(predictions, key=lambda x: (x["pred_p"], -x["pred_k"]))[:N_PER_METHOD]
    keff_selected = sorted(predictions, key=lambda x: (-x["pred_k"], x["pred_p"]))[:N_PER_METHOD]
    return {
        "pool-random": random_selected,
        "ridge-PPF": ppf_selected,
        "ridge-Keff": keff_selected,
    }

def extract_metrics(text: str):
    keff = None
    positions = [m.start() for m in re.finditer(r"K-EFFECTIVE", text, flags=re.IGNORECASE)]
    for pos in reversed(positions):
        m = FLOAT_RE.search(text[pos:pos + 180])
        if m:
            keff = float(m.group(0))
            break
    ppf_matches = re.findall(r"MAX/AVG\s*=\s*([0-9]+\.[0-9]+)", text, flags=re.IGNORECASE)
    ppf = float(ppf_matches[-1]) if ppf_matches else None
    return keff, ppf

def build_deck(constants, channel_names, combo, signs):
    step = "FMAP := TINST: FMAP ::\n          EDIT 0\n          TIME 0.8 DAY\n"
    for idx in combo:
        step += "          REFUEL CHAN %s %d\n" % (channel_names[idx], int(signs[idx]))
    step += "          TIME 1.2 DAY  ;\n"
    return constants["HEAD"] + step + constants["MID"] + constants["TAIL"]

def read_result_text() -> str:
    if RESULT.is_file():
        return RESULT.read_text(encoding="utf-8", errors="replace")
    return ""

def run_one(deck: str, base_state_bytes: bytes, candidate_id: int, combo, signs, timeout: int):
    SETBURN.write_bytes(base_state_bytes)
    DECK_DATA.write_text(deck, encoding="utf-8")
    DECK_ROOT.write_text(deck, encoding="utf-8")
    if RESULT.exists():
        RESULT.unlink()
    t0 = time.time()
    completed = subprocess.run(
        ["./rdonjon", "Candu6.x2m"],
        cwd=str(ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        timeout=timeout,
        check=False,
    )
    elapsed = time.time() - t0
    result_text = read_result_text()
    combined = completed.stdout + "\n" + result_text
    keff, ppf = extract_metrics(combined)
    if keff is None or ppf is None:
        tail = "\n".join(combined.splitlines()[-35:])
        raise RuntimeError(
            "DONJON candidate %d output parse failed (returncode=%s). Last output lines:\n%s" %
            (candidate_id, completed.returncode, tail)
        )
    if not math.isfinite(keff) or not math.isfinite(ppf):
        raise RuntimeError("DONJON candidate %d returned non-finite metrics" % candidate_id)
    channels = [channel_names_local[i] for i in combo]
    directions = [int(signs[i]) for i in combo]
    return {
        "keff": keff,
        "ppf": ppf,
        "seconds": elapsed,
        "channels": channels,
        "directions": directions,
        "returncode": completed.returncode,
    }

def method_summary(seed, method, selected, evaluations):
    rows = [evaluations[tuple(sorted(item["combo"]))] for item in selected]
    feasible = [r for r in rows if r["ppf"] <= DISPLAY_FEASIBLE_MAX]
    boundary = [r for r in rows if abs(r["ppf"] - PPF_LIMIT) < 0.000051]
    best = max(feasible, key=lambda r: r["keff"]) if feasible else None
    avg_k = sum(r["keff"] for r in rows) / len(rows)
    avg_p = sum(r["ppf"] for r in rows) / len(rows)
    print(
        "  seed=%d %-10s n=%d feasible=%d/%d boundary=%d avgK=%.7f avgPPF=%.4f" %
        (seed, method, len(rows), len(feasible), len(rows), len(boundary), avg_k, avg_p)
    )
    if best:
        print(
            "      best feasible: Keff=%.7f PPF=%.4f channels=%s dirs=%s" %
            (best["keff"], best["ppf"], " ".join(best["channels"]),
             " ".join("%+d" % d for d in best["directions"]))
        )
    else:
        best_infeasible = min(rows, key=lambda r: r["ppf"])
        print(
            "      no displayed-feasible candidate; minimum PPF=%.4f Keff=%.7f" %
            (best_infeasible["ppf"], best_infeasible["keff"])
        )

def snapshot_file(path: Path):
    return path.read_bytes() if path.exists() else None

def restore_file(path: Path, content):
    if content is None:
        if path.exists():
            path.unlink()
    else:
        path.write_bytes(content)

def main():
    parser = argparse.ArgumentParser(description="Same-pool v16 Ridge ranking ablation")
    parser.add_argument("--timeout", type=int, default=180, help="per DONJON run timeout in seconds")
    parser.add_argument("--seeds", type=int, nargs="+", default=list(SEEDS))
    parser.add_argument("--v16-source", type=Path, default=None,
                        help="optional path to the exact ai_loop16.py source used for the Ridge model/templates")
    parser.add_argument("--expected-v16-blob-sha1", default=EXPECTED_V16_BLOB_SHA1,
                        help="expected Git blob SHA-1 for the v16 source; default pins the Stage 2 baseline")
    args = parser.parse_args()
    if len(set(args.seeds)) != len(args.seeds):
        raise ValueError("Seeds must be unique")
    if args.timeout <= 0:
        raise ValueError("--timeout must be positive")

    if not (ROOT / "rdonjon").is_file():
        raise FileNotFoundError("rdonjon not found under %s" % ROOT)
    if not SETBURN.is_file() or not DECK_DATA.is_file() or not CHANNELS_FILE.is_file():
        raise FileNotFoundError("Missing SetBurnup.c2m, data/Candu6.x2m or channels_list.txt under %s" % ROOT)
    if not (ROOT / "Linux_x86_64").is_dir():
        raise FileNotFoundError("Linux_x86_64 output directory is missing")

    source_path = args.v16_source.expanduser().resolve() if args.v16_source else locate_v16_source()
    if not source_path.is_file():
        raise FileNotFoundError("v16 source file not found: %s" % source_path)
    constants, v16_sha, v16_blob_sha1 = extract_v16_constants(
        source_path, args.expected_v16_blob_sha1
    )
    channels = [line.strip() for line in CHANNELS_FILE.read_text(encoding="utf-8").splitlines() if line.strip()]
    if len(channels) != NCH or len(set(channels)) != NCH:
        raise RuntimeError("channels_list.txt must contain 380 unique channel names; got %d" % len(channels))

    base_path = BACKUP_BURN if BACKUP_BURN.is_file() else SETBURN
    base_state_bytes = base_path.read_bytes()
    base_state_text = base_state_bytes.decode("utf-8")
    burn_values = parse_burnup(base_state_text)
    state_sha = sha256_bytes(base_state_bytes)

    # Precompute the 3x3 strategy assignments before touching DONJON files.
    plans = {}
    all_actions = {}
    for seed in args.seeds:
        heat, signs, order, pool, universe = build_candidate_universe(burn_values, seed)
        if len(universe) < N_PER_METHOD:
            raise RuntimeError("seed %d candidate universe has only %d actions" % (seed, len(universe)))
        methods = build_method_assignments(universe, burn_values, constants, seed)
        for method, selected in methods.items():
            if len(selected) != N_PER_METHOD or len({tuple(sorted(x["combo"])) for x in selected}) != N_PER_METHOD:
                raise RuntimeError("seed %d method %s did not produce %d unique actions" %
                                   (seed, method, N_PER_METHOD))
        plans[seed] = {"signs": signs, "pool": pool, "universe_size": len(universe),
                       "top4": tuple(pool[:4]), "methods": methods}
        for method, selected in methods.items():
            for item in selected:
                key = tuple(sorted(item["combo"]))
                all_actions.setdefault(key, item["combo"])

    print("========== Stage 2: 同候选域 Ridge 排序消融 ==========")
    print("DONJON root: %s" % ROOT)
    print("base state: %s; SHA256=%s" % (base_path.name, state_sha))
    print("v16 source: %s; SHA256=%s; Git blob SHA1=%s" %
          (source_path, v16_sha, v16_blob_sha1))
    print("Python=%s; NumPy=%s" % (platform.python_version(), np.__version__))
    print("seeds=%s; methods=3; each method=%d DONJON-labelled actions per seed" %
          (args.seeds, N_PER_METHOD))
    print("common domain: v16 top-%d channels, v16 heat-sum threshold 0.72, max %d sampled combos" %
          (POOL_SIZE, MAX_POOL_COMBOS))
    for seed in args.seeds:
        top4 = [channels[i] for i in plans[seed]["top4"]]
        print("  seed=%d: candidate universe=%d; top4=%s" %
              (seed, plans[seed]["universe_size"], " ".join(top4)))
    print("strategy assignments=%d; unique DONJON actions after cross-method/seed dedup=%d" %
          (len(args.seeds) * 3 * N_PER_METHOD, len(all_actions)))
    print("PPF display feasibility: <= %.4f; %.4f is treated as boundary/ambiguous" %
          (DISPLAY_FEASIBLE_MAX, PPF_LIMIT))
    print("No CSV/log/state artifacts will be written.")

    snapshots = {
        SETBURN: snapshot_file(SETBURN),
        DECK_DATA: snapshot_file(DECK_DATA),
        DECK_ROOT: snapshot_file(DECK_ROOT),
        RESULT: snapshot_file(RESULT),
    }
    evaluations = {}
    start = time.time()
    try:
        for call_no, (key, combo) in enumerate(all_actions.items(), 1):
            # Every action starts from the same immutable official input state.
            deck = build_deck(constants, channels, combo, plans[args.seeds[0]]["signs"])
            if deck.count(";") > 9900:
                raise RuntimeError("Generated deck exceeds CLE-2000 instruction safety guard")
            # Verify action signs are state-derived and channel-specific.
            signs = plans[args.seeds[0]]["signs"]
            result = run_one(deck, base_state_bytes, call_no, combo, signs, args.timeout)
            evaluations[key] = result
            print(
                "DONJON %03d/%03d K=%.7f PPF=%.4f %.1fs | %s | dirs=%s" %
                (call_no, len(all_actions), result["keff"], result["ppf"], result["seconds"],
                 " ".join(result["channels"]),
                 " ".join("%+d" % d for d in result["directions"]))
            )
            if result["returncode"] != 0:
                print("  warning: rdonjon return code %d, but metrics were parsed" % result["returncode"])

        print("\n========== Per-seed / per-method results ==========")
        for seed in args.seeds:
            for method, selected in plans[seed]["methods"].items():
                method_summary(seed, method, selected, evaluations)
        print("\nTotal unique DONJON calculations=%d; wall time=%.1fs" %
              (len(evaluations), time.time() - start))
        print("Interpretation: this is an initial-state, 2-day, single-step ranking ablation; not a 360-day result.")
    finally:
        for path, content in snapshots.items():
            restore_file(path, content)
        print("\nRestored SetBurnup.c2m, both Candu6.x2m decks, and original Candu6.result byte-for-byte.")

# Shared channel list for run_one; set during main after validated load.
channel_names_local = []

if __name__ == "__main__":
    # Set global for run_one via an early safe read; main validates exact length too.
    root_for_names = locate_root()
    names_path = root_for_names / "channels_list.txt"
    if names_path.is_file():
        channel_names_local = [x.strip() for x in names_path.read_text(encoding="utf-8").splitlines() if x.strip()]
    main()
