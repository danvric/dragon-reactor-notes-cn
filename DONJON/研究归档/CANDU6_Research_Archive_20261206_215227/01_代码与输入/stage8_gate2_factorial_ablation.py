#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Gate 2: matched-parent 2x2 ablation for CANDU-6 DONJON refuelling.

This experiment branches six independent candidate actions from each of eight
archived Round-3 replay FMAP parent states. The factorial factors are:
  pool size: Top 30 vs Top 60
  heat threshold: 0.72 vs 0.60 of hottest-four aggregate heat

Total design: 8 parent states x 4 cells x 6 candidates = 192 DONJON calls.
The --pilot-only option runs the first planned candidate (one DONJON call),
which is retained in the same resumable ledger and counts toward the 192.

DONJON is the sole source of Keff, FORM-CHAN, FORM-BUND, PMAX-CHAN,
PMAX-BUND, burn vectors and FMAP checkpoints. The v16 model is proposal-only.
No candidate is chained into another candidate: all six candidates in a cell
start from the same exact parent checkpoint.

Run from the DONJON root. See Gate2_README.txt in the companion ZIP.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import itertools
import json
import math
import os
import random
import re
import shutil
import stat
import subprocess
import sys
import time
import traceback
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional

import numpy as np
import stage6_criticality_closed_loop as s6

EXPECTED_STAGE6_SHA256 = "615998f651f5143cd493e278ab7cf8dd07c93a61c793ac7339dc207be9027edd"
EXPECTED_BASE_STATE_SHA256 = "5def67be80e094c4504e75cb7429dfbd317b954bbc6e9c1565d3d41ab3d7df52"
EXPECTED_V16_BLOB_SHA1 = "c3f6f30c271e4186006a34ebfbc860e60bd7674c"
EXPECTED_V16_CSV_BLOB_SHA1 = "efbd5d29d787a302ced70a7b68ebe04556b6472b"
EXPECTED_ROUND3_RESULTS_SHA256 = "34dabb8fee83ca897f56eb95bb50471951bff406ad398803b8049624c6c4303b"
GATE1_SCHEMA = "stage7-selected-trajectory-replay-v1"
GATE1_SUMMARY_SCHEMA = "stage7-selected-trajectory-replay-summary-v1"
SCHEMA = "stage8-gate2-factorial-ablation-v1"
PARENT_STEPS = (15, 45, 75, 90, 120, 135, 165, 180)
POOL_SIZES = (30, 60)
HEAT_THRESHOLDS = (0.72, 0.60)
CANDIDATES_PER_CELL = 6
PROPOSAL_SEED = 20261206
KEFF_LIMIT = 1.0
FORM_CHAN_LIMIT = 1.3999  # Project screening threshold only; not a plant operating limit.
FORM_CHAN_MAPPING_TOLERANCE = 5e-5
FLOAT_RE = re.compile(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][-+]?\d+)?")
AUDIT_FIELDS = ("FORM-CHAN", "FORM-BUND", "PMAX-CHAN", "PMAX-BUND")
AUDIT_VARIABLES = ("AUD_FC", "AUD_FB", "AUD_PC", "AUD_PB")
AUDIT_DECLARATIONS = "\n".join("REAL %s ;" % name for name in AUDIT_VARIABLES)
AUDIT_QUERIES = r"""
GREP: POWER :: GETVAL "FORM-CHAN" 1 >>AUD_FC<< ;
ECHO "AUDIT FORM-CHAN: " AUD_FC ;
GREP: POWER :: GETVAL "FORM-BUND" 1 >>AUD_FB<< ;
ECHO "AUDIT FORM-BUND: " AUD_FB ;
GREP: POWER :: GETVAL "PMAX-CHAN" 1 >>AUD_PC<< ;
ECHO "AUDIT PMAX-CHAN: " AUD_PC ;
GREP: POWER :: GETVAL "PMAX-BUND" 1 >>AUD_PB<< ;
ECHO "AUDIT PMAX-BUND: " AUD_PB ;
"""


def sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def atomic_write_bytes(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(payload)
    os.replace(tmp, path)


def atomic_write_json(path: Path, obj: dict) -> None:
    payload = json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")
    atomic_write_bytes(path, payload)


def read_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def locate_root() -> Path:
    env_root = os.environ.get("DONJON_ROOT")
    if env_root:
        return Path(env_root).expanduser().resolve()
    cwd = Path.cwd().resolve()
    if (cwd / "rdonjon").is_file():
        return cwd
    return Path("/mnt/e/Programming/Ubuntu22/Version5.0/Donjon").resolve()


def make_experiment(root: Path, timeout: int) -> s6.Stage6Experiment:
    args = SimpleNamespace(steps=180, budget=6, seed=PROPOSAL_SEED,
                           timeout=timeout, state_dir="__stage8_gate2_unused__", fresh=False)
    exp = s6.Stage6Experiment(root, args)
    actual = sha256_bytes(Path(s6.__file__).resolve().read_bytes())
    if actual != EXPECTED_STAGE6_SHA256:
        raise RuntimeError("Pinned Stage-6 runner SHA256 mismatch: expected %s, got %s" %
                           (EXPECTED_STAGE6_SHA256, actual))
    if exp.base_state_sha256 != EXPECTED_BASE_STATE_SHA256:
        raise RuntimeError("Pinned initial-state SHA256 mismatch: %s" % exp.base_state_sha256)
    if exp.v16_blob_sha1 != EXPECTED_V16_BLOB_SHA1 or exp.v16_csv_blob_sha1 != EXPECTED_V16_CSV_BLOB_SHA1:
        raise RuntimeError("Pinned v16 source/CSV Git blob mismatch")
    if not exp.rdonjon.is_file():
        raise FileNotFoundError("Missing DONJON executable: %s" % exp.rdonjon)
    return exp


def patch_power_queries(exp: s6.Stage6Experiment) -> None:
    """Add four verified scalar GETVAL fields; deliberately omit a fifth query."""
    head = exp.constants["HEAD"]
    if "REAL Keff ;" not in head:
        raise RuntimeError("Pinned deck header lacks REAL Keff declaration")
    if "AUD_FC" not in head:
        exp.constants["HEAD"] = head.replace("REAL Keff ;", "REAL Keff ;\n" + AUDIT_DECLARATIONS, 1)
    if "AUDIT FORM-CHAN" not in exp.constants["MID"]:
        exp.constants["MID"] += AUDIT_QUERIES


def load_gate1_parent_states(root: Path, exp: s6.Stage6Experiment, gate1_dir: Path):
    progress_path = gate1_dir / "progress.json"
    summary_path = gate1_dir / "replay_summary.json"
    restoration_path = gate1_dir / "restoration.json"
    for p in (progress_path, summary_path, restoration_path):
        if not p.is_file():
            raise FileNotFoundError("Missing Gate-1 artifact: %s" % p)

    progress = read_json(progress_path)
    summary = read_json(summary_path)
    restoration = read_json(restoration_path)
    if progress.get("schema") != GATE1_SCHEMA:
        raise RuntimeError("Unexpected Gate-1 progress schema")
    if int(progress.get("completed_steps", -1)) != 180 or len(progress.get("steps_data", [])) != 180:
        raise RuntimeError("Gate 1 is not complete at 180/180 steps")
    if progress.get("failure") is not None:
        raise RuntimeError("Gate-1 progress contains a failure; do not start Gate 2")
    if summary.get("schema") != GATE1_SUMMARY_SCHEMA:
        raise RuntimeError("Unexpected Gate-1 summary schema")
    required_summary = {
        "completed_steps": 180,
        "target_steps": 180,
        "model_days_completed": 360,
        "metric_match_steps": 180,
        "checkpoint_sha_exact_match_steps": 180,
        "checkpoint_size_exact_match_steps": 180,
        "max_abs_keff_difference": 0.0,
        "max_abs_form_chan_difference": 0.0,
        "first_checkpoint_sha_mismatch_step": None,
        "first_metric_mismatch_step": None,
        "failure": None,
    }
    for key, expected in required_summary.items():
        if summary.get(key) != expected:
            raise RuntimeError("Gate-1 summary check failed for %s: expected %r, got %r" %
                               (key, expected, summary.get(key)))
    if len(restoration) != 6 or any(v not in ("PASS", "restored-absent") for v in restoration.values()):
        raise RuntimeError("Gate-1 DONJON working-file restoration was not fully PASS")

    metadata = progress.get("metadata", {})
    if metadata.get("initial_state_sha256") != EXPECTED_BASE_STATE_SHA256:
        raise RuntimeError("Gate-1 metadata initial state does not match pinned base state")
    if metadata.get("stage6_runner_sha256") != EXPECTED_STAGE6_SHA256:
        raise RuntimeError("Gate-1 metadata Stage-6 runner hash mismatch")
    if metadata.get("source_results_sha256") != EXPECTED_ROUND3_RESULTS_SHA256:
        raise RuntimeError("Gate-1 Round-3 source-results hash mismatch")
    if metadata.get("steps") != 180 or metadata.get("model_days") != 360:
        raise RuntimeError("Gate-1 metadata does not confirm the pinned 180-step/360-model-day path")
    if metadata.get("metric_mapping") != "DONJON FORM-CHAN, confirmed against same-run CHANNEL-POWER FORM FACTOR MAX/AVG output":
        raise RuntimeError("Gate-1 FORM-CHAN mapping metadata is not the verified mapping")
    if metadata.get("keff_tolerance") != 5e-7 or metadata.get("form_chan_tolerance") != 5e-5:
        raise RuntimeError("Gate-1 replay tolerances differ from the preregistered values")
    if metadata.get("v16_blob_sha1") != EXPECTED_V16_BLOB_SHA1 or metadata.get("v16_csv_blob_sha1") != EXPECTED_V16_CSV_BLOB_SHA1:
        raise RuntimeError("Gate-1 metadata v16 hashes mismatch")

    rows = progress["steps_data"]
    for index, row in enumerate(rows, start=1):
        if int(row.get("step", -1)) != index or int(row.get("day", -1)) != index * 2:
            raise RuntimeError("Gate-1 step/day ordering error at step %d" % index)
        if row.get("returncode") != 0 or row.get("metrics_match") is not True:
            raise RuntimeError("Gate-1 metric/return-code failure at step %d" % index)
        if abs(float(row.get("actual_keff")) - float(row.get("expected_keff"))) > 5e-7:
            raise RuntimeError("Gate-1 Keff numerical tolerance failure at step %d" % index)
        if abs(float(row.get("actual_form_chan")) - float(row.get("expected_form_chan"))) > 5e-5:
            raise RuntimeError("Gate-1 FORM-CHAN numerical tolerance failure at step %d" % index)
        if row.get("checkpoint_sha_match") is not True or row.get("checkpoint_size_match") is not True:
            raise RuntimeError("Gate-1 checkpoint mismatch at step %d" % index)
        if index > 1 and row.get("parent_checkpoint_sha256") != rows[index - 2].get("replay_checkpoint_sha256"):
            raise RuntimeError("Gate-1 parent checkpoint chain broken at step %d" % index)

    parents = {}
    last_used_all = [-999] * s6.NCH
    channel_to_index = {name: i for i, name in enumerate(exp.channels)}
    for index, row in enumerate(rows, start=1):
        channels = row.get("channels")
        if not isinstance(channels, list) or len(channels) != 4 or len(set(channels)) != 4:
            raise RuntimeError("Invalid selected action in Gate-1 history at step %d" % index)
        for channel in channels:
            if channel not in channel_to_index:
                raise RuntimeError("Unknown channel %s in Gate-1 history" % channel)
            last_used_all[channel_to_index[channel]] = index
        # A parent checkpoint is the state AFTER this step, so its cooldown
        # history must include the selected action made at this same step.
        if index in PARENT_STEPS:
            checkpoint_path = gate1_dir / str(row.get("checkpoint_file", ""))
            burn_path = gate1_dir / str(row.get("burn_vector_file", ""))
            if not checkpoint_path.is_file() or not burn_path.is_file():
                raise FileNotFoundError("Missing Gate-1 parent checkpoint/burn vector for step %d" % index)
            checkpoint = checkpoint_path.read_bytes()
            burn_raw = burn_path.read_bytes()
            if sha256_bytes(checkpoint) != row.get("replay_checkpoint_sha256"):
                raise RuntimeError("Gate-1 checkpoint file hash mismatch at parent step %d" % index)
            if len(checkpoint) != int(row.get("replay_checkpoint_bytes", -1)):
                raise RuntimeError("Gate-1 checkpoint size mismatch at parent step %d" % index)
            if sha256_bytes(burn_raw) != row.get("burn_vector_sha256"):
                raise RuntimeError("Gate-1 burn-vector hash mismatch at parent step %d" % index)
            if len(burn_raw) != s6.NTOT * 8:
                raise RuntimeError("Gate-1 burn vector must contain exactly %d float64 values" % s6.NTOT)
            burn = np.frombuffer(burn_raw, dtype="<f8").astype(np.float64, copy=True)
            if burn.shape != (s6.NTOT,) or not np.isfinite(burn).all():
                raise RuntimeError("Invalid Gate-1 burn vector at parent step %d" % index)
            parents[index] = {
                "step": index,
                "day": index * 2,
                "checkpoint": checkpoint,
                "checkpoint_sha256": sha256_bytes(checkpoint),
                "checkpoint_bytes": len(checkpoint),
                "burn": burn,
                "last_used": list(last_used_all),
            }

    if set(parents) != set(PARENT_STEPS):
        raise RuntimeError("Could not load exactly the eight preregistered parent states")
    return progress, summary, parents


def build_dynamic_pool_factor(values: np.ndarray, last_used: list[int], decision_step: int,
                              seed: int, pool_size: int, heat_threshold: float):
    """Stage-6 proposal logic with only pool size and heat threshold varied."""
    if values.shape != (s6.NTOT,) or not np.isfinite(values).all():
        raise RuntimeError("Dynamic burnup state must be a finite 4560-vector")
    a = np.asarray([values[(c - 1)::s6.NCH][4:12].mean() for c in range(1, s6.NCH + 1)], dtype=np.float64)
    b = np.asarray([values[(c - 1)::s6.NCH][:8].mean() for c in range(1, s6.NCH + 1)], dtype=np.float64)
    heat = np.maximum(a, b)
    signs = np.where(a >= b, 8, -8).astype(int)
    order = [int(x) for x in np.argsort(-heat)]
    top4 = tuple(sorted(order[:4]))
    top4_sum = float(heat[order[:4]].sum())
    pool = [i for i in order[:pool_size] if decision_step - int(last_used[i]) > s6.COOLDOWN_STEPS]
    if len(pool) < 7:
        pool = order[:pool_size]
    cutoff = heat_threshold * top4_sum
    combos = []
    for c in itertools.combinations(pool, 4):
        # Scalar arithmetic avoids allocating a NumPy array for every one of
        # the up-to-487,635 Top-60 combinations.
        if heat[c[0]] + heat[c[1]] + heat[c[2]] + heat[c[3]] >= cutoff:
            combos.append(tuple(sorted(int(x) for x in c)))
    # Combinations are unique by construction; sorting preserves the original
    # lexicographic order without the unnecessary set conversion.
    combos.sort()
    if not combos:
        combos = [tuple(sorted(pool[:4]))]
    rng = random.Random(seed * 1_000_003 + decision_step * 97)
    if len(combos) > s6.MAX_POOL_COMBOS:
        sampled = rng.sample(combos, s6.MAX_POOL_COMBOS)
        if top4 in combos and top4 not in sampled:
            sampled.append(top4)
        combos = sorted(sampled)
    hot4 = top4 if top4 in combos else None
    rank = {ch: pos for pos, ch in enumerate(order)}
    cool_window = None
    for combo in combos:
        if all(7 <= rank[i] <= 25 for i in combo):
            cool_window = combo
            break
    return heat, signs, order, pool, combos, hot4, cool_window



def make_proposals_fast(values: np.ndarray, constants: dict, combos: list[tuple[int, ...]],
                        hot4, cool_window, budget: int, seed: int, step: int) -> list[dict]:
    """Vectorized replica of Stage-6 proposal ranking for large Top-60 universes.

    Proposal sources, score definition, tie-breaking, RNG seed formula and
    random fill are kept identical to s6.make_proposals. The matrix operation
    replaces hundreds of thousands of repeated 20-feature scalar predictions.
    """
    if budget < 2:
        raise ValueError("Candidate budget must be at least 2")
    if not combos:
        raise RuntimeError("Candidate universe is empty")
    combo_array = np.asarray(combos, dtype=np.int32)
    global_x = np.asarray([float(values.mean()), float(values.max()), float(values.min()),
                           float(values.std())], dtype=np.float64)
    means = np.asarray(constants["MEAN"], dtype=np.float64)
    scales = np.asarray(constants["SCALE"], dtype=np.float64)
    coef_k = np.asarray(constants["COEF_K"], dtype=np.float64)
    coef_p = np.asarray(constants["COEF_P"], dtype=np.float64)
    if any(x.shape != (20,) for x in (means, scales, coef_k, coef_p)) or np.any(scales == 0):
        raise RuntimeError("v16 predictor constants must be finite 20-vectors with nonzero scales")
    z_global = (global_x - means[:4]) / scales[:4]
    channel_raw = np.empty((s6.NCH, 4), dtype=np.float64)
    for idx in range(s6.NCH):
        axial = values[idx::s6.NCH]
        channel_raw[idx] = [float(axial.mean()), float(axial.max()),
                            float(axial.min()), float(axial.std())]
    channel_z_by_slot = np.empty((4, s6.NCH, 4), dtype=np.float64)
    for slot in range(4):
        start = 4 + slot * 4
        channel_z_by_slot[slot] = (channel_raw - means[start:start + 4]) / scales[start:start + 4]

    zmat = np.empty((len(combos), 20), dtype=np.float64)
    zmat[:, :4] = z_global
    for slot in range(4):
        zmat[:, 4 + slot * 4:8 + slot * 4] = channel_z_by_slot[slot, combo_array[:, slot], :]
    pred_k = zmat @ coef_k + float(constants["B"][0])
    # Compute P proxy too, because the proposal rows retain the legacy score
    # for traceability even though ranking is Keff-only.
    pred_p = zmat @ coef_p + float(constants["B"][1])
    if not np.isfinite(pred_k).all() or not np.isfinite(pred_p).all():
        raise RuntimeError("Vectorized v16 proposal scores contain NaN/Inf")

    # Stage-6 sorts by score first, then the four-index tuple lexicographically.
    lex = (combo_array[:, 3], combo_array[:, 2], combo_array[:, 1], combo_array[:, 0])
    high_order = np.lexsort(lex + (-pred_k,))
    low_order = np.lexsort(lex + (pred_k,))
    high_combo = tuple(int(x) for x in combo_array[int(high_order[0])])
    low_combo = tuple(int(x) for x in combo_array[int(low_order[0])])

    # Check the vectorized score against the pinned scalar implementation for
    # the selected extrema. If a floating-point boundary changes the ranking
    # materially, fail closed instead of silently changing proposal identity.
    high_exact = s6.predict_v16(values, high_combo, constants)
    low_exact = s6.predict_v16(values, low_combo, constants)
    high_fast = (float(pred_k[int(high_order[0])]), float(pred_p[int(high_order[0])]))
    low_fast = (float(pred_k[int(low_order[0])]), float(pred_p[int(low_order[0])]))
    score_tol = 2e-10
    if max(abs(high_exact[0] - high_fast[0]), abs(high_exact[1] - high_fast[1]),
           abs(low_exact[0] - low_fast[0]), abs(low_exact[1] - low_fast[1])) > score_tol:
        raise RuntimeError("Vectorized proposal score differs from pinned scalar predictor beyond tolerance")

    target = min(budget, len(combos))
    proposals: list[dict] = []
    used: set[tuple[int, ...]] = set()
    combo_lookup = set()  # only four optional seed proposals are checked below
    for special in (hot4, cool_window):
        if special is not None:
            combo_lookup.add(tuple(special))

    def add(combo, source):
        if combo is None:
            return
        combo = tuple(int(x) for x in combo)
        if combo in (hot4, cool_window) and combo not in combo_lookup:
            return
        if combo not in used:
            pk, pp = s6.predict_v16(values, combo, constants)
            proposals.append({"combo": combo, "pred_keff": pk, "pred_ppf": pp, "proposals": [source]})
            used.add(combo)
        else:
            for row in proposals:
                if row["combo"] == combo and source not in row["proposals"]:
                    row["proposals"].append(source)
                    return

    add(high_combo, "v16-proxy-highK")
    add(low_combo, "v16-proxy-lowK")
    add(hot4, "current-hot4")
    add(cool_window, "current-cool-window")

    rng = random.Random(seed * 2_000_033 + step * 131)
    remaining = [c for c in combos if c not in used]
    rng.shuffle(remaining)
    random_id = 1
    while len(proposals) < target and remaining:
        add(remaining.pop(), "random-%d" % random_id)
        random_id += 1
    if len(proposals) < target:
        raise RuntimeError("Candidate universe only produced %d/%d unique proposals at step %d" %
                           (len(proposals), target, step))
    return proposals[:target]

def build_plan(exp: s6.Stage6Experiment, parents: dict, seed: int) -> list[dict]:
    plan: list[dict] = []
    for parent_step in PARENT_STEPS:
        parent = parents[parent_step]
        decision_step = parent_step + 1
        for pool_size in POOL_SIZES:
            for threshold in HEAT_THRESHOLDS:
                heat, signs, order, pool, combos, hot4, cool = build_dynamic_pool_factor(
                    parent["burn"], parent["last_used"], decision_step, seed, pool_size, threshold)
                proposals = make_proposals_fast(parent["burn"], exp.constants, combos,
                                                hot4, cool, CANDIDATES_PER_CELL,
                                                seed, decision_step)
                # For every factor cell, verify the vectorized replica against
                # the original scalar proposal generator before freezing IDs.
                reference = s6.make_proposals(parent["burn"], exp.channels, exp.constants,
                                              combos, hot4, cool, CANDIDATES_PER_CELL,
                                              seed, decision_step)
                if [x["combo"] for x in proposals] != [x["combo"] for x in reference]:
                    raise RuntimeError("Vectorized proposal identities differ from pinned Stage-6 generator: parent=%d pool=%d threshold=%.2f" %
                                       (parent_step, pool_size, threshold))
                for fast_row, ref_row in zip(proposals, reference):
                    if (fast_row["proposals"] != ref_row["proposals"] or
                        abs(fast_row["pred_keff"] - ref_row["pred_keff"]) > 2e-10 or
                        abs(fast_row["pred_ppf"] - ref_row["pred_ppf"]) > 2e-10):
                        raise RuntimeError("Vectorized proposal score/source mismatch: %s" % fast_row["combo"])
                if pool_size == 30 and abs(threshold - 0.72) < 1e-12:
                    legacy = s6.build_dynamic_pool(parent["burn"], parent["last_used"], decision_step, seed)
                    if (legacy[3] != pool or legacy[4] != combos or legacy[5] != hot4 or legacy[6] != cool):
                        raise RuntimeError("Top30/0.72 candidate pool no longer matches pinned Stage-6 baseline at parent %d" % parent_step)
                cell = "P%d_H%03d" % (pool_size, int(round(threshold * 100)))
                for candidate_id, proposal in enumerate(proposals, start=1):
                    action = [(exp.channels[i], int(signs[i])) for i in proposal["combo"]]
                    plan.append({
                        "plan_index": len(plan) + 1,
                        "parent_step": parent_step,
                        "parent_day": parent_step * 2,
                        "decision_step": decision_step,
                        "condition": cell,
                        "pool_size": pool_size,
                        "heat_threshold": threshold,
                        "candidate_id": candidate_id,
                        "proposal_id": "%s_%03d_%s_C%02d" % ("P", parent_step, cell, candidate_id),
                        "proposal_sources": list(proposal["proposals"]),
                        "channels": [x[0] for x in action],
                        "directions": [x[1] for x in action],
                        "pred_keff": float(proposal["pred_keff"]),
                        "pred_legacy_form_chan": float(proposal["pred_ppf"]),
                        "pool_count_after_cooldown": len(pool),
                        "candidate_universe_size": len(combos),
                        "parent_checkpoint_sha256": parent["checkpoint_sha256"],
                    })
    if len(plan) != len(PARENT_STEPS) * len(POOL_SIZES) * len(HEAT_THRESHOLDS) * CANDIDATES_PER_CELL:
        raise RuntimeError("Gate-2 plan does not contain exactly 192 evaluations")
    return plan


def parse_audit_field(text: str, field: str) -> Optional[float]:
    pattern = re.compile(r"AUDIT\s+" + re.escape(field) + r"\s*:\s*(" + FLOAT_RE.pattern + r")", re.I)
    hits = pattern.findall(text)
    if not hits:
        return None
    return float(hits[-1])


def backup_paths(exp: s6.Stage6Experiment, backup_dir: Path):
    paths = [exp.setburn, exp.deck_data, exp.deck_root, exp.result, exp.in_path, exp.out_path]
    backup_dir.mkdir(parents=True, exist_ok=False)
    saved = {}
    manifest = {"schema": "stage8-gate2-backup-v1", "files": {}}
    for path in paths:
        rel = str(path.relative_to(exp.root))
        if path.exists():
            raw = path.read_bytes()
            mode = stat.S_IMODE(path.stat().st_mode)
            saved[path] = (raw, mode)
            dest = backup_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(raw)
            dest.chmod(mode)
            manifest["files"][rel] = {"exists": True, "bytes": len(raw),
                                      "sha256": sha256_bytes(raw), "mode": mode,
                                      "backup_copy": str(dest.relative_to(backup_dir))}
        else:
            saved[path] = None
            manifest["files"][rel] = {"exists": False}
    atomic_write_json(backup_dir / "manifest.json", manifest)
    return saved


def load_backup(exp: s6.Stage6Experiment, backup_dir: Path):
    manifest_path = backup_dir / "manifest.json"
    if not manifest_path.is_file():
        raise RuntimeError("Persistent Gate-2 backup exists without manifest.json; inspect manually")
    manifest = read_json(manifest_path)
    if manifest.get("schema") != "stage8-gate2-backup-v1":
        raise RuntimeError("Unexpected Gate-2 backup schema")
    saved = {}
    for rel, item in manifest.get("files", {}).items():
        path = exp.root / rel
        if item.get("exists"):
            raw = (backup_dir / item["backup_copy"]).read_bytes()
            if len(raw) != int(item.get("bytes", -1)) or sha256_bytes(raw) != item.get("sha256"):
                raise RuntimeError("Gate-2 backup integrity failure: %s" % rel)
            saved[path] = (raw, int(item.get("mode", 0o644)))
        else:
            saved[path] = None
    required = {exp.setburn, exp.deck_data, exp.deck_root, exp.result, exp.in_path, exp.out_path}
    if set(saved) != required:
        raise RuntimeError("Gate-2 backup file list is incomplete")
    return saved


def restore_paths(saved: dict) -> dict[str, str]:
    status = {}
    for path, item in saved.items():
        try:
            if item is None:
                path.unlink(missing_ok=True)
                status[str(path)] = "restored-absent"
            else:
                raw, mode = item
                atomic_write_bytes(path, raw)
                path.chmod(mode)
                status[str(path)] = "PASS" if path.read_bytes() == raw else "FAIL"
        except Exception as exc:
            status[str(path)] = "ERROR: %r" % exc
    return status


def load_or_create_progress(state_dir: Path, metadata: dict, plan: list[dict]) -> dict:
    path = state_dir / "progress.json"
    if not path.exists():
        if state_dir.exists() and any(state_dir.iterdir()):
            raise RuntimeError("Gate-2 output folder contains files but no progress.json; preserve and inspect")
        return {
            "schema": SCHEMA,
            "metadata": metadata,
            "planned_evaluations": len(plan),
            "completed_evaluations": 0,
            "candidate_rows": [],
            "failure": None,
        }
    progress = read_json(path)
    if progress.get("schema") != SCHEMA or progress.get("metadata") != metadata:
        raise RuntimeError("Gate-2 resume metadata mismatch; use a new --state-dir")
    if int(progress.get("planned_evaluations", -1)) != len(plan):
        raise RuntimeError("Gate-2 progress plan length mismatch")
    rows = progress.get("candidate_rows", [])
    if len(rows) != int(progress.get("completed_evaluations", -1)):
        raise RuntimeError("Gate-2 progress candidate count is inconsistent")
    expected_ids = [x["proposal_id"] for x in plan[:len(rows)]]
    actual_ids = [x.get("proposal_id") for x in rows]
    if actual_ids != expected_ids:
        raise RuntimeError("Gate-2 completed candidate sequence differs from the frozen plan")
    if progress.get("failure") is not None:
        raise RuntimeError("Gate-2 progress has a recorded failure; upload the failure artifacts before retrying")
    return progress


def make_metadata(gate1_dir: Path, exp: s6.Stage6Experiment, seed: int, state_dir: Path) -> dict:
    gate1_progress = gate1_dir / "progress.json"
    gate1_summary = gate1_dir / "replay_summary.json"
    gate1_restoration = gate1_dir / "restoration.json"
    return {
        "schema": SCHEMA,
        "stage6_runner_sha256": EXPECTED_STAGE6_SHA256,
        "initial_state_sha256": exp.base_state_sha256,
        "v16_blob_sha1": exp.v16_blob_sha1,
        "v16_csv_blob_sha1": exp.v16_csv_blob_sha1,
        "gate1_progress_sha256": sha256_bytes(gate1_progress.read_bytes()),
        "gate1_summary_sha256": sha256_bytes(gate1_summary.read_bytes()),
        "gate1_restoration_sha256": sha256_bytes(gate1_restoration.read_bytes()),
        "parent_steps": list(PARENT_STEPS),
        "pool_sizes": list(POOL_SIZES),
        "heat_thresholds": list(HEAT_THRESHOLDS),
        "candidates_per_cell": CANDIDATES_PER_CELL,
        "proposal_seed": seed,
        "form_chan_screen_threshold": FORM_CHAN_LIMIT,
        "keff_limit": KEFF_LIMIT,
        "form_chan_mapping_tolerance": FORM_CHAN_MAPPING_TOLERANCE,
        "power_getval_fields": list(AUDIT_FIELDS),
        "pilot_is_part_of_192": True,
    }


def candidate_artifact_paths(state_dir: Path, item: dict):
    rel = Path("artifacts") / ("parent_%03d" % item["parent_step"]) / item["condition"]
    return {
        "checkpoint": state_dir / rel / ("candidate_%02d.fmap" % item["candidate_id"]),
        "burn": state_dir / rel / ("candidate_%02d.burn.f64" % item["candidate_id"]),
        "result": state_dir / rel / ("candidate_%02d.result.gz" % item["candidate_id"]),
        "stdout": state_dir / rel / ("candidate_%02d.stdout.gz" % item["candidate_id"]),
    }


def build_cell_summary(rows: list[dict]) -> dict:
    if not rows:
        return {"candidate_count": 0}
    joint = [r for r in rows if r["form_chan"] <= FORM_CHAN_LIMIT and r["keff"] <= KEFF_LIMIT]
    strict = [r for r in rows if r["form_chan"] <= FORM_CHAN_LIMIT and r["keff"] < KEFF_LIMIT]
    fc_ok = [r for r in rows if r["form_chan"] <= FORM_CHAN_LIMIT]
    def mean(key):
        return float(np.mean([r[key] for r in rows]))
    best_joint = None
    if joint:
        best_joint = max(joint, key=lambda r: (r["keff"], -r["form_chan"]))["proposal_id"]
    return {
        "candidate_count": len(rows),
        "form_chan_pass_count": len(fc_ok),
        "joint_feasible_count_keff_le_1": len(joint),
        "joint_feasible_rate": len(joint) / len(rows),
        "strict_subcritical_count": len(strict),
        "mean_keff": mean("keff"),
        "mean_form_chan": mean("form_chan"),
        "mean_form_bund": mean("form_bund"),
        "mean_pmax_chan_kw": mean("pmax_chan_kw"),
        "mean_pmax_bund_kw": mean("pmax_bund_kw"),
        "min_keff": min(r["keff"] for r in rows),
        "max_keff": max(r["keff"] for r in rows),
        "max_form_chan": max(r["form_chan"] for r in rows),
        "best_joint_proposal_id": best_joint,
    }


def factorial_effects(cell_summaries: dict) -> dict:
    """Descriptive repeated-parent factorial contrasts; no candidate-level p-values."""
    metrics = ["joint_feasible_rate", "mean_keff", "mean_form_chan", "mean_form_bund",
               "mean_pmax_chan_kw", "mean_pmax_bund_kw"]
    per_parent = {}
    for parent_step in PARENT_STEPS:
        cells = {c: cell_summaries["parent_%03d" % parent_step][c] for c in ("P30_H072", "P60_H072", "P30_H060", "P60_H060")}
        per_parent[str(parent_step)] = {}
        for metric in metrics:
            a = float(cells["P30_H072"][metric])
            b = float(cells["P60_H072"][metric])
            c = float(cells["P30_H060"][metric])
            d = float(cells["P60_H060"][metric])
            per_parent[str(parent_step)][metric] = {
                "pool_size_main_effect_top60_minus_top30": ((b + d) / 2.0) - ((a + c) / 2.0),
                "threshold_main_effect_060_minus_072": ((c + d) / 2.0) - ((a + b) / 2.0),
                "interaction_difference_in_differences": (d - c) - (b - a),
            }
    aggregate = {}
    for metric in metrics:
        aggregate[metric] = {}
        for effect in ("pool_size_main_effect_top60_minus_top30",
                       "threshold_main_effect_060_minus_072",
                       "interaction_difference_in_differences"):
            vals = [per_parent[str(step)][metric][effect] for step in PARENT_STEPS]
            aggregate[metric][effect] = {
                "mean_across_8_preregistered_parent_states": float(np.mean(vals)),
                "median_across_8_preregistered_parent_states": float(np.median(vals)),
                "parent_state_contrasts": {str(step): per_parent[str(step)][metric][effect] for step in PARENT_STEPS},
            }
    return {
        "experimental_unit": "preregistered parent FMAP state (n=8); candidate rows are nested within parent-condition cells",
        "inferential_warning": "Descriptive contrasts only. Do not treat 192 candidate evaluations as 192 independent experimental units or report candidate-level significance tests.",
        "per_parent_state": per_parent,
        "aggregate": aggregate,
    }


def build_report(progress: dict) -> dict:
    rows = progress.get("candidate_rows", [])
    cells = {}
    for parent in PARENT_STEPS:
        cells["parent_%03d" % parent] = {}
        for condition in ("P30_H072", "P60_H072", "P30_H060", "P60_H060"):
            selected = [r for r in rows if r["parent_step"] == parent and r["condition"] == condition]
            cells["parent_%03d" % parent][condition] = build_cell_summary(selected)
    complete = len(rows) == 192 and progress.get("failure") is None
    effects = None
    if complete and all(cells["parent_%03d" % p][c].get("candidate_count") == CANDIDATES_PER_CELL
                       for p in PARENT_STEPS for c in ("P30_H072", "P60_H072", "P30_H060", "P60_H060")):
        effects = factorial_effects(cells)
    return {
        "schema": "stage8-gate2-factorial-ablation-report-v1",
        "completed_evaluations": len(rows),
        "planned_evaluations": 192,
        "complete": complete,
        "donjon_invocations_committed": len(rows),
        "factorial_design": {
            "parent_steps": list(PARENT_STEPS),
            "pool_size_levels": list(POOL_SIZES),
            "heat_threshold_levels": list(HEAT_THRESHOLDS),
            "candidates_per_cell": CANDIDATES_PER_CELL,
            "cells_per_parent": 4,
            "total": "8 x 2 x 2 x 6 = 192",
        },
        "cell_summaries": cells,
        "factorial_effects": effects,
        "interpretation_scope": "Matched-state local candidate-pool ablation only; not a 180-step trajectory comparison, not a plant-safety validation, and not an operating recommendation.",
    }


def save_progress(state_dir: Path, progress: dict) -> None:
    atomic_write_json(state_dir / "progress.json", progress)
    atomic_write_json(state_dir / "gate2_results.json", build_report(progress))


def run_one_candidate(exp: s6.Stage6Experiment, state_dir: Path, parent: dict, item: dict) -> dict:
    captured_stdout: list[str] = []
    real_run = s6.subprocess.run

    def capture_run(*args, **kwargs):
        cp = real_run(*args, **kwargs)
        captured_stdout.append(cp.stdout or "")
        return cp

    paths = candidate_artifact_paths(state_dir, item)
    try:
        s6.subprocess.run = capture_run
        start = time.time()
        result = exp.run_candidate(
            step=item["decision_step"],
            action=list(zip(item["channels"], item["directions"])),
            parent_checkpoint=parent["checkpoint"],
            candidate_id=item["candidate_id"],
        )
        elapsed = round(time.time() - start, 3)
        result_raw = exp.result.read_bytes() if exp.result.is_file() else b""
        stdout_raw = "\n".join(captured_stdout).encode("utf-8", errors="replace")
        result_text = result_raw.decode("utf-8", errors="replace")
        fields = {name: parse_audit_field(result_text + "\n" + stdout_raw.decode("utf-8", errors="replace"), name)
                  for name in AUDIT_FIELDS}
        missing = [key for key, value in fields.items() if value is None or not math.isfinite(float(value))]
        if missing:
            raise RuntimeError("Missing/non-finite verified scalar GETVAL fields: %s" % missing)
        form_chan = float(result["ppf"])
        form_chan_getval = float(fields["FORM-CHAN"])
        mapping_diff = abs(form_chan - form_chan_getval)
        if mapping_diff > FORM_CHAN_MAPPING_TOLERANCE:
            raise RuntimeError("MAX/AVG versus GETVAL FORM-CHAN mismatch: %.9g" % mapping_diff)

        checkpoint = result["checkpoint"]
        burn = result["burn"]
        checkpoint_hash = sha256_bytes(checkpoint)
        burn_raw = burn.astype("<f8", copy=False).tobytes(order="C")
        burn_hash = sha256_bytes(burn_raw)
        atomic_write_bytes(paths["checkpoint"], checkpoint)
        atomic_write_bytes(paths["burn"], burn_raw)
        atomic_write_bytes(paths["result"], gzip.compress(result_raw, mtime=0))
        atomic_write_bytes(paths["stdout"], gzip.compress(stdout_raw, mtime=0))

        keff = float(result["keff"])
        row = dict(item)
        row.update({
            "returncode": int(result["returncode"]),
            "keff": keff,
            "form_chan": form_chan,
            "form_chan_getval": form_chan_getval,
            "form_chan_mapping_abs_difference": mapping_diff,
            "form_bund": float(fields["FORM-BUND"]),
            "pmax_chan_kw": float(fields["PMAX-CHAN"]),
            "pmax_bund_kw": float(fields["PMAX-BUND"]),
            "form_chan_pass": bool(form_chan <= FORM_CHAN_LIMIT),
            "joint_feasible_keff_le_1": bool(form_chan <= FORM_CHAN_LIMIT and keff <= KEFF_LIMIT),
            "strict_subcritical_joint": bool(form_chan <= FORM_CHAN_LIMIT and keff < KEFF_LIMIT),
            "parent_checkpoint_sha256": parent["checkpoint_sha256"],
            "parent_checkpoint_bytes": parent["checkpoint_bytes"],
            "checkpoint_sha256": checkpoint_hash,
            "checkpoint_bytes": len(checkpoint),
            "burn_vector_sha256": burn_hash,
            "burn_vector_bytes": len(burn_raw),
            "elapsed_seconds": elapsed,
            "raw_result_gz": str(paths["result"].relative_to(state_dir)),
            "raw_stdout_gz": str(paths["stdout"].relative_to(state_dir)),
            "checkpoint_file": str(paths["checkpoint"].relative_to(state_dir)),
            "burn_vector_file": str(paths["burn"].relative_to(state_dir)),
        })
        return row
    except Exception:
        result_raw = exp.result.read_bytes() if exp.result.is_file() else b""
        stdout_raw = "\n".join(captured_stdout).encode("utf-8", errors="replace")
        atomic_write_bytes(paths["result"].with_name(paths["result"].name.replace(".result.gz", ".failed.result.gz")),
                           gzip.compress(result_raw, mtime=0))
        atomic_write_bytes(paths["stdout"].with_name(paths["stdout"].name.replace(".stdout.gz", ".failed.stdout.gz")),
                           gzip.compress(stdout_raw, mtime=0))
        raise
    finally:
        s6.subprocess.run = real_run


def run_gate2(root: Path, exp: s6.Stage6Experiment, state_dir: Path, backup_dir: Path,
              parents: dict, plan: list[dict], metadata: dict, pilot_only: bool) -> int:
    state_dir.mkdir(parents=True, exist_ok=True)
    progress = load_or_create_progress(state_dir, metadata, plan)
    save_progress(state_dir, progress)
    completed = int(progress["completed_evaluations"])
    if completed >= len(plan):
        print("Gate-2 already complete: 192/192; no DONJON calls executed.")
        return 0
    if pilot_only:
        stop_at = min(completed + 1, len(plan))
    else:
        stop_at = len(plan)

    if backup_dir.exists():
        saved = load_backup(exp, backup_dir)
        recovered = restore_paths(saved)
        if any(v not in ("PASS", "restored-absent") for v in recovered.values()):
            raise RuntimeError("Could not restore pre-Gate-2 working files from persistent backup")
    else:
        saved = backup_paths(exp, backup_dir)

    restoration_status = {}
    try:
        if exp.in_path.exists() or exp.out_path.exists():
            raise RuntimeError("FMSCPTI/FMSCPTO exists after recovery; refusing to overwrite unexpected checkpoint files")
        for index in range(completed, stop_at):
            item = plan[index]
            parent = parents[item["parent_step"]]
            print("GATE2 %03d/192 parent=%03d condition=%s candidate=%d/6 action=%s dirs=%s" %
                  (index + 1, item["parent_step"], item["condition"], item["candidate_id"],
                   " ".join(item["channels"]), " ".join("%+d" % d for d in item["directions"])), flush=True)
            try:
                row = run_one_candidate(exp, state_dir, parent, item)
            except Exception as exc:
                progress["failure"] = {
                    "plan_index": index + 1,
                    "proposal_id": item["proposal_id"],
                    "parent_step": item["parent_step"],
                    "condition": item["condition"],
                    "error": repr(exc),
                    "traceback": traceback.format_exc(),
                }
                save_progress(state_dir, progress)
                print("STOP: Gate-2 candidate failed; preserve all files and upload the failure artifacts.",
                      file=sys.stderr, flush=True)
                return 2
            progress["candidate_rows"].append(row)
            progress["completed_evaluations"] = len(progress["candidate_rows"])
            save_progress(state_dir, progress)
            print("  PASS K=%.7f FORM-CHAN=%.4f FORM-BUND=%.4f PMAX-CHAN=%.3f kW PMAX-BUND=%.3f kW sha=%s" %
                  (row["keff"], row["form_chan"], row["form_bund"], row["pmax_chan_kw"],
                   row["pmax_bund_kw"], row["checkpoint_sha256"][:16]), flush=True)
        report = build_report(progress)
        print(json.dumps({
            "completed_evaluations": report["completed_evaluations"],
            "planned_evaluations": report["planned_evaluations"],
            "complete": report["complete"],
            "next_action": "Upload pilot artifacts for review" if pilot_only else "Upload final Gate-2 artifacts for analysis",
        }, indent=2, ensure_ascii=False))
        print("Gate-2 state directory: %s" % state_dir)
        return 0
    finally:
        restoration_status = restore_paths(saved)
        atomic_write_json(state_dir / "restoration.json", restoration_status)
        if any(v not in ("PASS", "restored-absent") for v in restoration_status.values()):
            raise RuntimeError("Gate-2 DONJON working-file restoration failed; recover from %s" % backup_dir)
        print("RESTORE PASS: DONJON working files restored byte-for-byte.", flush=True)



def audit_gate2_archive(exp: s6.Stage6Experiment, state_dir: Path, gate1_dir: Path, seed: int) -> int:
    """Offline audit of all 192 outputs; this mode executes no DONJON calls."""
    gate1_progress, gate1_summary, parents = load_gate1_parent_states(exp.root, exp, gate1_dir)
    plan = build_plan(exp, parents, seed)
    metadata = make_metadata(gate1_dir, exp, seed, state_dir)
    progress_path = state_dir / "progress.json"
    if not progress_path.is_file():
        raise FileNotFoundError("Missing Gate-2 progress.json")
    progress = load_or_create_progress(state_dir, metadata, plan)
    if int(progress.get("completed_evaluations", -1)) != 192 or len(progress.get("candidate_rows", [])) != 192:
        raise RuntimeError("Gate-2 archive is not complete at 192/192 evaluations")
    if progress.get("failure") is not None:
        raise RuntimeError("Gate-2 archive contains a recorded failure")
    restoration_path = state_dir / "restoration.json"
    if not restoration_path.is_file():
        raise FileNotFoundError("Missing Gate-2 restoration.json")
    restoration = read_json(restoration_path)
    if any(v not in ("PASS", "restored-absent") for v in restoration.values()):
        raise RuntimeError("Gate-2 working-file restoration audit is not PASS")

    report_errors = []
    checkpoint_verified = 0
    burn_verified = 0
    raw_verified = 0
    max_metric_diffs = {"keff": 0.0, "form_chan": 0.0, "form_bund": 0.0,
                        "pmax_chan_kw": 0.0, "pmax_bund_kw": 0.0}
    for index, (item, row) in enumerate(zip(plan, progress["candidate_rows"]), start=1):
        if row.get("proposal_id") != item["proposal_id"]:
            report_errors.append("proposal order mismatch at %d" % index)
            continue
        for key in ("parent_step", "condition", "candidate_id", "channels", "directions", "parent_checkpoint_sha256"):
            if row.get(key) != item.get(key):
                report_errors.append("plan field %s mismatch at %s" % (key, item["proposal_id"]))
        parent = parents[item["parent_step"]]
        if row.get("parent_checkpoint_sha256") != parent["checkpoint_sha256"]:
            report_errors.append("parent FMAP hash mismatch at %s" % item["proposal_id"])
        if row.get("returncode") != 0:
            report_errors.append("nonzero DONJON return code at %s" % item["proposal_id"])
        for metric_key in ("keff", "form_chan", "form_chan_getval", "form_bund", "pmax_chan_kw", "pmax_bund_kw"):
            try:
                if not math.isfinite(float(row[metric_key])):
                    report_errors.append("non-finite %s at %s" % (metric_key, item["proposal_id"]))
            except Exception:
                report_errors.append("missing %s at %s" % (metric_key, item["proposal_id"]))

        checkpoint_path = state_dir / str(row.get("checkpoint_file", ""))
        burn_path = state_dir / str(row.get("burn_vector_file", ""))
        result_path = state_dir / str(row.get("raw_result_gz", ""))
        stdout_path = state_dir / str(row.get("raw_stdout_gz", ""))
        for path in (checkpoint_path, burn_path, result_path, stdout_path):
            if not path.is_file():
                report_errors.append("missing artifact %s" % path)
        if report_errors and any(not p.is_file() for p in (checkpoint_path, burn_path, result_path, stdout_path)):
            continue
        checkpoint_raw = checkpoint_path.read_bytes()
        burn_raw = burn_path.read_bytes()
        checkpoint_ok = (sha256_bytes(checkpoint_raw) == row.get("checkpoint_sha256")
                         and len(checkpoint_raw) == int(row.get("checkpoint_bytes", -1)))
        if checkpoint_ok:
            checkpoint_verified += 1
        else:
            report_errors.append("candidate FMAP checksum/size mismatch at %s" % item["proposal_id"])
        burn_ok = (sha256_bytes(burn_raw) == row.get("burn_vector_sha256")
                   and len(burn_raw) == s6.NTOT * 8)
        burn_array = np.frombuffer(burn_raw, dtype="<f8") if len(burn_raw) == s6.NTOT * 8 else np.asarray([], dtype=np.float64)
        burn_ok = burn_ok and bool(np.isfinite(burn_array).all())
        if burn_ok:
            burn_verified += 1
        else:
            report_errors.append("candidate burn-vector checksum/size or finite-value failure at %s" % item["proposal_id"])

        try:
            result_raw = gzip.decompress(result_path.read_bytes())
            stdout_raw = gzip.decompress(stdout_path.read_bytes())
            result_text = result_raw.decode("utf-8", errors="replace")
            stdout_text = stdout_raw.decode("utf-8", errors="replace")
            raw_combined = result_text + "\n" + stdout_text
            burn_from_log = s6.extract_burn_vector(result_text)
            burn_from_log_raw = burn_from_log.astype("<f8", copy=False).tobytes(order="C")
            burn_log_ok = sha256_bytes(burn_from_log_raw) == row.get("burn_vector_sha256")
            if not burn_log_ok:
                report_errors.append("raw log BURN-INST does not match stored burn vector at %s" % item["proposal_id"])
            raw_keff, raw_form_chan = s6.extract_metrics(raw_combined)
            metrics_ok = raw_keff is not None and raw_form_chan is not None
            if not metrics_ok:
                report_errors.append("raw log Keff/FORM-CHAN parser failed at %s" % item["proposal_id"])
            else:
                diff = abs(float(raw_keff) - float(row["keff"]))
                max_metric_diffs["keff"] = max(max_metric_diffs["keff"], diff)
                if diff > 1e-9:
                    metrics_ok = False
                    report_errors.append("raw log Keff mismatch at %s" % item["proposal_id"])
                diff = abs(float(raw_form_chan) - float(row["form_chan"]))
                max_metric_diffs["form_chan"] = max(max_metric_diffs["form_chan"], diff)
                if diff > 5e-5:
                    metrics_ok = False
                    report_errors.append("raw log MAX/AVG mismatch at %s" % item["proposal_id"])
            fields_ok = True
            for field, row_key in (("FORM-CHAN", "form_chan_getval"), ("FORM-BUND", "form_bund"),
                                   ("PMAX-CHAN", "pmax_chan_kw"), ("PMAX-BUND", "pmax_bund_kw")):
                value = parse_audit_field(raw_combined, field)
                if value is None:
                    fields_ok = False
                    report_errors.append("raw log missing %s at %s" % (field, item["proposal_id"]))
                else:
                    diff = abs(float(value) - float(row[row_key]))
                    max_metric_diffs[row_key] = max(max_metric_diffs.get(row_key, 0.0), diff)
                    if diff > 1e-7 * max(1.0, abs(float(value))):
                        fields_ok = False
                        report_errors.append("raw log %s mismatch at %s" % (field, item["proposal_id"]))
            if fields_ok and metrics_ok and burn_log_ok and checkpoint_ok and burn_ok:
                raw_verified += 1
        except Exception as exc:
            report_errors.append("raw-output parse failure at %s: %r" % (item["proposal_id"], exc))

    rebuilt = build_report(progress)
    saved_report_path = state_dir / "gate2_results.json"
    if not saved_report_path.is_file():
        report_errors.append("missing gate2_results.json")
    else:
        saved_report = read_json(saved_report_path)
        if saved_report != rebuilt:
            report_errors.append("gate2_results.json differs from deterministic rebuild")

    audit = {
        "schema": "stage8-gate2-archive-audit-v1",
        "complete": not report_errors,
        "planned_evaluations": 192,
        "audited_candidate_rows": 192,
        "checkpoint_files_verified": checkpoint_verified,
        "burn_vector_files_verified": burn_verified,
        "raw_output_pairs_verified": raw_verified,
        "working_file_restoration_pass": True,
        "maximum_recomputed_metric_differences": max_metric_diffs,
        "errors": report_errors,
        "interpretation": "Offline archive integrity check only; it does not rerun DONJON or validate plant safety.",
    }
    atomic_write_json(state_dir / "gate2_archive_audit.json", audit)
    print(json.dumps(audit, indent=2, ensure_ascii=False))
    return 0 if not report_errors else 2

def self_test() -> None:
    # Synthetic deterministic burn vector; verifies factorial proposal cells and GETVAL parser.
    dummy = np.arange(s6.NTOT, dtype=np.float64) + 1.0
    last = [-999] * s6.NCH
    channels = ["%s%02d" % (chr(65 + (i // 99) % 26), (i % 99) + 1) for i in range(s6.NCH)]
    constants = {
        "MEAN": np.linspace(-0.7, 0.9, 20).tolist(),
        "SCALE": np.linspace(0.6, 1.4, 20).tolist(),
        "COEF_K": np.linspace(-0.002, 0.003, 20).tolist(),
        "COEF_P": np.linspace(0.004, -0.001, 20).tolist(),
        "B": [0.99, 1.3],
    }
    for pool in POOL_SIZES:
        for threshold in HEAT_THRESHOLDS:
            heat, signs, order, available, combos, hot4, cool = build_dynamic_pool_factor(
                dummy, last, 16, PROPOSAL_SEED, pool, threshold)
            reference = s6.make_proposals(dummy, channels, constants, combos, hot4, cool,
                                          CANDIDATES_PER_CELL, PROPOSAL_SEED, 16)
            fast = make_proposals_fast(dummy, constants, combos, hot4, cool,
                                       CANDIDATES_PER_CELL, PROPOSAL_SEED, 16)
            assert [x["combo"] for x in fast] == [x["combo"] for x in reference]
            for fast_row, ref_row in zip(fast, reference):
                assert abs(fast_row["pred_keff"] - ref_row["pred_keff"]) < 2e-10
                assert abs(fast_row["pred_ppf"] - ref_row["pred_ppf"]) < 2e-10
                assert fast_row["proposals"] == ref_row["proposals"]
            assert len(fast) == CANDIDATES_PER_CELL
            assert len({x["combo"] for x in fast}) == CANDIDATES_PER_CELL
            assert all(len(p["combo"]) == 4 and len(set(p["combo"])) == 4 for p in fast)
    test_text = "AUDIT FORM-CHAN: 1.328619e+00\nAUDIT PMAX-CHAN: 7.207303e+03"
    assert abs(parse_audit_field(test_text, "FORM-CHAN") - 1.328619) < 1e-12
    assert abs(parse_audit_field(test_text, "PMAX-CHAN") - 7207.303) < 1e-9
    assert parse_audit_field(test_text, "FORM-BUND") is None
    print("SELF-TEST PASS: 2x2 proposal generation, six unique candidates/cell, scalar GETVAL parser.")


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Gate-2 matched-parent factorial ablation")
    parser.add_argument("--gate1-state-dir", default="stage7_round3_replay_state")
    parser.add_argument("--state-dir", default="stage8_gate2_factorial_state")
    parser.add_argument("--backup-dir", default="stage8_gate2_factorial_backup")
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--seed", type=int, default=PROPOSAL_SEED)
    parser.add_argument("--dry-run", action="store_true", help="validate all Gate-1 parents and print plan; no DONJON calls")
    parser.add_argument("--pilot-only", action="store_true", help="execute only the next planned DONJON candidate; pilot counts toward 192")
    parser.add_argument("--self-test-only", action="store_true")
    parser.add_argument("--audit-only", action="store_true", help="offline integrity audit after 192/192; no DONJON calls")
    args = parser.parse_args(argv)

    if args.self_test_only:
        self_test()
        return 0

    root = locate_root()
    exp = make_experiment(root, args.timeout)
    patch_power_queries(exp)
    gate1_dir = Path(args.gate1_state_dir)
    if not gate1_dir.is_absolute():
        gate1_dir = root / gate1_dir
    state_dir = Path(args.state_dir)
    if not state_dir.is_absolute():
        state_dir = root / state_dir
    backup_dir = Path(args.backup_dir)
    if not backup_dir.is_absolute():
        backup_dir = root / backup_dir

    gate1_progress, gate1_summary, parents = load_gate1_parent_states(root, exp, gate1_dir)
    plan = build_plan(exp, parents, args.seed)
    first = plan[0]
    first_action = list(zip(first["channels"], first["directions"]))
    first_deck = exp.make_deck(first["decision_step"], first_action)
    if first_deck.count('GETVAL "FORM-CHAN"') != 1 or first_deck.count('GETVAL "FORM-BUND"') != 1 or \
       first_deck.count('GETVAL "PMAX-CHAN"') != 1 or first_deck.count('GETVAL "PMAX-BUND"') != 1:
        raise RuntimeError("Gate-2 deck does not contain exactly the four preregistered scalar GETVAL queries")
    if first_deck.index('GETVAL "PMAX-BUND"') > first_deck.index("GETVAL 'BURN-INST'"):
        raise RuntimeError("Power GETVAL queries must precede the BURN-INST export section")
    if len(first_deck.splitlines()) >= 9999:
        raise RuntimeError("Generated Gate-2 deck exceeds the DONJON instruction limit")
    if args.audit_only:
        return audit_gate2_archive(exp, state_dir, gate1_dir, args.seed)

    if args.dry_run:
        print("GATE2 DRY-RUN PASS")
        print("Gate-1 replay: 180/180; metrics, checkpoint SHA and size verified")
        print("Parent steps: %s" % (", ".join(str(x) for x in PARENT_STEPS)))
        print("Conditions: Top30/0.72, Top60/0.72, Top30/0.60, Top60/0.60")
        print("Candidate budget: 6 per parent-condition cell; total=%d" % len(plan))
        print("Deck: four POWER GETVAL scalars + full 4560-value BURN-INST export; lines=%d" % len(first_deck.splitlines()))
        print("First proposal: %s | parent FMAP SHA256=%s" %
              (plan[0]["proposal_id"], plan[0]["parent_checkpoint_sha256"]))
        print("Last proposal: %s | parent FMAP SHA256=%s" %
              (plan[-1]["proposal_id"], plan[-1]["parent_checkpoint_sha256"]))
        print("Deck generation not executed; no DONJON calls made")
        return 0

    metadata = make_metadata(gate1_dir, exp, args.seed, state_dir)
    return run_gate2(root, exp, state_dir, backup_dir, parents, plan, metadata, args.pilot_only)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("INTERRUPTED: working DONJON files are restored by finally; completed evaluations remain in progress.json.",
              file=sys.stderr, flush=True)
        raise
