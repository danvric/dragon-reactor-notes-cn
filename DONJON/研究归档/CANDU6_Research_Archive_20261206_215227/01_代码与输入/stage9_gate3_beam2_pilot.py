#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Gate 3: equal-budget 20-step greedy vs Beam-2 CANDU-6 pilot.

This is a research-screening experiment for the pinned DONJON 5.0.12 model.
DONJON is the sole source of all reported physical metrics, BURN-INST vectors,
and full FMAP checkpoints. The pinned v16 Ridge model proposes actions only.

Design (same initial state, same proposal generator, same per-layer budget):
  * Step 1: one shared root expansion of 12 DONJON-evaluated actions.
    Greedy retains the best 1 successor; Beam-2 retains the best 2.
  * Steps 2..20:
      - Greedy: 12 candidates from its single parent state.
      - Beam-2: 6 candidates from each of its 2 parent states (12 total).
  * Each method has 240 logical candidate evaluations. The shared first-layer
    12 evaluations are executed once and counted for both methods, so the
    total number of DONJON candidate invocations total 12 + 19*12 + 19*12 = 468 (repeated inputs across arms are deliberately rerun).

Beam pruning uses the exact pinned Stage-6 criticality_rank ordering. All
parent branches are immutable: each candidate starts from its parent's exact
FMAP checkpoint, and only retained successor nodes are expanded later.

A 4-decimal MAX/AVG vs high-precision GETVAL comparison accepts only the
documented half-last-digit rounding boundary (+1e-12 float guard). A saved
failed run at exactly that boundary is validated from raw logs and retried
to ensure the FMAP checkpoint is archived. Other failures are never auto-cleared.

Run from the DONJON root. See Gate3_Recovery_README.txt for recovery steps.
"""
from __future__ import annotations

import argparse
import fcntl
import gzip
import hashlib
import json
import math
import os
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
SCHEMA = "stage9-gate3-beam2-pilot-v1"
REPORT_SCHEMA = "stage9-gate3-beam2-report-v1"
AUDIT_SCHEMA = "stage9-gate3-beam2-audit-v1"
N_STEPS = 20
GREEDY_BUDGET = 12
BEAM_WIDTH = 2
BEAM_CANDIDATES_PER_NODE = 6
PROPOSAL_SEED = 20261206
KEFF_LIMIT = 1.0
FORM_CHAN_LIMIT = 1.3999  # Project research-screening threshold only; not a plant limit.
FORM_CHAN_MAPPING_TOLERANCE = 5e-5  # Half-unit at the listing's 4-decimal MAX/AVG precision.
FORM_CHAN_ROUNDING_EPSILON = 1e-12  # Floating-point guard only; does not widen physical screens.
FLOAT_RE = s6.FLOAT_RE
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
# Stage-7 Round-3 DONJON outputs used 11,838,816-byte FMAP checkpoints.
# Require conservative free-space headroom on a fresh full run.
REFERENCE_CHECKPOINT_BYTES = 11_838_816
DISK_HEADROOM_FACTOR = 1.35
MIN_FREE_GIB_FRESH = 8.0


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


def make_experiment(root: Path, timeout: int, seed: int) -> s6.Stage6Experiment:
    args = SimpleNamespace(steps=N_STEPS, budget=GREEDY_BUDGET, seed=seed,
                           timeout=timeout, state_dir="__stage9_gate3_unused__", fresh=False)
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
    head = exp.constants["HEAD"]
    if "REAL Keff ;" not in head:
        raise RuntimeError("Pinned deck header lacks REAL Keff declaration")
    if "AUD_FC" not in head:
        exp.constants["HEAD"] = head.replace("REAL Keff ;", "REAL Keff ;\n" + AUDIT_DECLARATIONS, 1)
    if "AUDIT FORM-CHAN" not in exp.constants["MID"]:
        exp.constants["MID"] += AUDIT_QUERIES


def parse_audit_field(text: str, field: str) -> Optional[float]:
    pattern = re_pattern_for_field(field)
    hits = pattern.findall(text)
    return float(hits[-1]) if hits else None


def re_pattern_for_field(field: str):
    import re
    return re.compile(r"AUDIT\s+" + re.escape(field) + r"\s*:\s*(" + FLOAT_RE.pattern + r")", re.I)


def build_deck_check(exp: s6.Stage6Experiment) -> int:
    sample_action = [(exp.channels[i], 8) for i in (0, 1, 2, 3)]
    deck = exp.make_deck(1, sample_action)
    expected_queries = [
        'GETVAL "FORM-CHAN"', 'GETVAL "FORM-BUND"',
        'GETVAL "PMAX-CHAN"', 'GETVAL "PMAX-BUND"'
    ]
    for query in expected_queries:
        if deck.count(query) != 1:
            raise RuntimeError("Gate-3 deck must contain exactly one %s query" % query)
    if deck.index(expected_queries[-1]) > deck.index("GETVAL 'BURN-INST'"):
        raise RuntimeError("POWER GETVAL queries must precede BURN-INST export")
    nlines = len(deck.splitlines())
    if nlines >= 9999:
        raise RuntimeError("Gate-3 deck exceeds DONJON 9999-instruction guard: %d" % nlines)
    return nlines


def make_metadata(exp: s6.Stage6Experiment, seed: int, state_dir: Path) -> dict:
    return {
        "schema": SCHEMA,
        "stage6_runner_sha256": EXPECTED_STAGE6_SHA256,
        "initial_state_sha256": exp.base_state_sha256,
        "v16_blob_sha1": exp.v16_blob_sha1,
        "v16_csv_blob_sha1": exp.v16_csv_blob_sha1,
        "steps": N_STEPS,
        "model_days": N_STEPS * 2,
        "fixed_lzc": True,
        "proposal_seed": seed,
        "proposal_generator": "pinned Stage-6 build_dynamic_pool + make_proposals; Top30 / 0.72",
        "selection_rule": "pinned Stage-6 criticality_rank; FORM-CHAN screen first; subcritical Keff<=1 then maximize Keff from below",
        "beam_width": BEAM_WIDTH,
        "greedy_candidates_per_step": GREEDY_BUDGET,
        "beam_candidates_per_parent_after_root": BEAM_CANDIDATES_PER_NODE,
        "root_expansion_candidates_shared": GREEDY_BUDGET,
        "logical_evaluations_per_method": GREEDY_BUDGET * N_STEPS,
        "planned_donjon_invocations": GREEDY_BUDGET + GREEDY_BUDGET * (N_STEPS - 1) * 2,
        "form_chan_screen_threshold": FORM_CHAN_LIMIT,
        "keff_screen_threshold": KEFF_LIMIT,
        "form_chan_mapping_tolerance": FORM_CHAN_MAPPING_TOLERANCE,
        "metric_mapping": "DONJON POWER FORM-CHAN cross-checked against same-run CHANNEL-POWER FORM FACTOR MAX/AVG",
        "power_getval_fields": list(AUDIT_FIELDS),
        "shared_root_expansion": True,
        "interpretation_scope": "20-step fixed-LZC method pilot; not a 180-step trajectory validation or plant-safety assessment",
    }


def load_or_create_progress(state_dir: Path, metadata: dict) -> dict:
    path = state_dir / "progress.json"
    if not path.exists():
        if state_dir.exists() and any(state_dir.iterdir()):
            raise RuntimeError("Gate-3 state folder contains files but no progress.json; preserve and inspect")
        return {
            "schema": SCHEMA,
            "metadata": metadata,
            "planned_donjon_invocations": int(metadata["planned_donjon_invocations"]),
            "completed_evaluations": 0,
            "donjon_invocation_attempts": 0,
            "recovered_failures": [],
            "completed_steps": 0,
            "candidate_rows": [],
            "step_records": [],
            "pending_step": None,
            "greedy_frontier": ["ROOT"],
            "beam_frontier": ["ROOT"],
            "failure": None,
        }
    progress = read_json(path)
    if progress.get("schema") != SCHEMA or progress.get("metadata") != metadata:
        raise RuntimeError("Gate-3 resume metadata mismatch; use a new --state-dir")
    rows = progress.get("candidate_rows", [])
    if len(rows) != int(progress.get("completed_evaluations", -1)):
        raise RuntimeError("Gate-3 progress row count is inconsistent")
    ids = [row.get("proposal_id") for row in rows]
    if len(ids) != len(set(ids)):
        raise RuntimeError("Gate-3 progress contains duplicate proposal IDs")
    if progress.get("failure") is not None:
        raise RuntimeError("Gate-3 progress contains a recorded failure; preserve and inspect failure artifacts")
    if int(progress.get("completed_steps", -1)) != len(progress.get("step_records", [])):
        raise RuntimeError("Gate-3 completed_steps does not match step_records")
    if progress.get("pending_step") is not None:
        pending = progress["pending_step"]
        if int(pending.get("step", -1)) != int(progress["completed_steps"]) + 1:
            raise RuntimeError("Gate-3 pending_step is not the next sequential step")
    return progress


def root_node(exp: s6.Stage6Experiment) -> dict:
    return {
        "node_id": "ROOT",
        "depth": 0,
        "checkpoint_sha256": None,
        "checkpoint_bytes": 0,
        "checkpoint_file": None,
        "burn_vector_file": None,
        "burn_vector_sha256": None,
        "burn": exp.initial_burn.astype(np.float64, copy=True),
        "last_used": [-999] * s6.NCH,
        "path": [],
        "last_row": None,
    }


def derived_node_seed(base_seed: int, node_id: str, step: int) -> int:
    if node_id == "ROOT":
        return int(base_seed)
    digest = int(hashlib.sha256(node_id.encode("utf-8")).hexdigest()[:8], 16)
    return int(base_seed) + digest + int(step) * 65_537


def node_sort_key(row: dict):
    rank = s6.criticality_rank({"keff": float(row["keff"]), "ppf": float(row["form_chan"])})
    # Deterministic tie break: lower candidate_id wins exact metric ties.
    return (rank, -int(row["candidate_id"]))


def ranked_rows(rows: list[dict], count: int) -> list[dict]:
    if len(rows) < count:
        raise RuntimeError("Cannot retain %d successors from only %d evaluated candidates" % (count, len(rows)))
    return sorted(rows, key=node_sort_key, reverse=True)[:count]


def build_node_registry(exp: s6.Stage6Experiment, state_dir: Path, rows: list[dict]) -> dict[str, dict]:
    registry = {"ROOT": root_node(exp)}
    channel_to_index = {name: i for i, name in enumerate(exp.channels)}
    for row in sorted(rows, key=lambda x: (int(x["step"]), str(x["proposal_id"]))):
        parent_id = str(row["parent_node_id"])
        if parent_id not in registry:
            raise RuntimeError("Candidate %s references unknown parent node %s" % (row["proposal_id"], parent_id))
        parent = registry[parent_id]
        step = int(row["step"])
        if step != int(parent["depth"]) + 1:
            raise RuntimeError("Candidate %s is not one step below its parent" % row["proposal_id"])
        if row.get("parent_checkpoint_sha256") != parent.get("checkpoint_sha256"):
            raise RuntimeError("Parent checkpoint SHA mismatch at %s" % row["proposal_id"])
        channels = row.get("channels")
        directions = row.get("directions")
        if not isinstance(channels, list) or len(channels) != 4 or len(set(channels)) != 4:
            raise RuntimeError("Invalid four-channel action at %s" % row["proposal_id"])
        if not isinstance(directions, list) or len(directions) != 4 or any(int(d) not in (-8, 8) for d in directions):
            raise RuntimeError("Invalid refuelling direction at %s" % row["proposal_id"])
        last_used = list(parent["last_used"])
        for channel in channels:
            if channel not in channel_to_index:
                raise RuntimeError("Unknown channel %s at %s" % (channel, row["proposal_id"]))
            last_used[channel_to_index[channel]] = step
        child_id = str(row["child_node_id"])
        if child_id in registry:
            raise RuntimeError("Duplicate child node ID %s" % child_id)
        burn_path = state_dir / str(row["burn_vector_file"])
        burn_raw = burn_path.read_bytes()
        if len(burn_raw) != s6.NTOT * 8 or sha256_bytes(burn_raw) != row.get("burn_vector_sha256"):
            raise RuntimeError("Burn vector cannot be loaded with verified hash at %s" % row["proposal_id"])
        burn = np.frombuffer(burn_raw, dtype="<f8").astype(np.float64, copy=True)
        if burn.shape != (s6.NTOT,) or not np.isfinite(burn).all():
            raise RuntimeError("Invalid 4560-item burn vector at %s" % row["proposal_id"])
        registry[child_id] = {
            "node_id": child_id,
            "depth": step,
            "checkpoint_sha256": row["checkpoint_sha256"],
            "checkpoint_bytes": int(row["checkpoint_bytes"]),
            "checkpoint_file": row["checkpoint_file"],
            "burn_vector_file": row["burn_vector_file"],
            "burn_vector_sha256": row["burn_vector_sha256"],
            "burn": burn,
            "last_used": last_used,
            "path": list(parent["path"]) + [row["proposal_id"]],
            "last_row": row,
        }
    return registry


def make_jobs_for_step(exp: s6.Stage6Experiment, registry: dict[str, dict], step: int,
                       greedy_frontier: list[str], beam_frontier: list[str], seed: int) -> list[dict]:
    specs = []
    if step == 1:
        if greedy_frontier != ["ROOT"] or beam_frontier != ["ROOT"]:
            raise RuntimeError("Gate-3 first layer must start from the same ROOT state")
        specs.append(("shared", "ROOT", GREEDY_BUDGET))
    else:
        if len(greedy_frontier) != 1:
            raise RuntimeError("Greedy frontier must contain exactly one parent")
        if len(beam_frontier) != BEAM_WIDTH:
            raise RuntimeError("Beam-2 frontier must contain exactly two parents")
        specs.append(("greedy", greedy_frontier[0], GREEDY_BUDGET))
        for node_id in beam_frontier:
            specs.append(("beam", node_id, BEAM_CANDIDATES_PER_NODE))

    jobs = []
    for arm, parent_id, budget in specs:
        if parent_id not in registry:
            raise RuntimeError("Missing parent node %s for step %d" % (parent_id, step))
        parent = registry[parent_id]
        branch_seed = derived_node_seed(seed, parent_id, step)
        heat, signs, order, pool, combos, hot4, cool_window = s6.build_dynamic_pool(
            parent["burn"], parent["last_used"], step, branch_seed)
        proposals = s6.make_proposals(parent["burn"], exp.channels, exp.constants,
                                      combos, hot4, cool_window, budget, branch_seed, step)
        if len(proposals) != budget:
            raise RuntimeError("Candidate pool yielded %d/%d proposals at step %d parent %s" %
                               (len(proposals), budget, step, parent_id))
        if len({tuple(p["combo"]) for p in proposals}) != budget:
            raise RuntimeError("Proposal generator emitted duplicate actions at step %d parent %s" %
                               (step, parent_id))
        for candidate_id, proposal in enumerate(proposals, start=1):
            combo = tuple(int(i) for i in proposal["combo"])
            if len(combo) != 4 or len(set(combo)) != 4:
                raise RuntimeError("Proposal must contain four distinct channel indices")
            channels = [exp.channels[i] for i in combo]
            directions = [int(signs[i]) for i in combo]
            prefix = "SHARED" if arm == "shared" else arm.upper()
            proposal_id = "%s_S%03d_%s_C%02d" % (prefix, step, parent_id[:12], candidate_id)
            jobs.append({
                "proposal_id": proposal_id,
                "arm": arm,
                "step": step,
                "model_day": step * 2,
                "candidate_id": candidate_id,
                "parent_node_id": parent_id,
                "parent_checkpoint_sha256": parent.get("checkpoint_sha256"),
                "parent_checkpoint_bytes": int(parent.get("checkpoint_bytes", 0)),
                "combo_indices": list(combo),
                "channels": channels,
                "directions": directions,
                "pred_keff": float(proposal["pred_keff"]),
                "pred_form_chan_proxy": float(proposal["pred_ppf"]),
                "proposal_sources": list(proposal["proposals"]),
                "branch_seed": int(branch_seed),
                "pool_count_after_cooldown": len(pool),
                "candidate_universe_size": len(combos),
                "candidate_universe_capped": bool(len(combos) >= s6.MAX_POOL_COMBOS),
            })
    expected_jobs = GREEDY_BUDGET if step == 1 else GREEDY_BUDGET * 2
    if len(jobs) != expected_jobs:
        raise RuntimeError("Gate-3 per-layer DONJON budget is not exactly 12 (got %d)" % len(jobs))
    if len({job["proposal_id"] for job in jobs}) != len(jobs):
        raise RuntimeError("Duplicate proposal IDs in Gate-3 step plan")
    return jobs


def artifact_paths(state_dir: Path, job: dict) -> dict[str, Path]:
    arm_dir = str(job["arm"])
    step_dir = "step_%03d" % int(job["step"])
    parent_dir = str(job["parent_node_id"])
    prefix = "cand_%02d_%s" % (int(job["candidate_id"]), str(job["proposal_id"]))
    base = Path("artifacts") / arm_dir / step_dir / parent_dir
    return {
        "checkpoint": state_dir / base / (prefix + ".fmap"),
        "burn": state_dir / base / (prefix + ".burn.f64"),
        "result": state_dir / base / (prefix + ".result.gz"),
        "stdout": state_dir / base / (prefix + ".stdout.gz"),
    }


def resolve_known_mapping_rounding_failure(state_dir: Path, metadata: dict) -> None:
    """Resolve only the known MAX/AVG display-rounding boundary failure.

    This is deliberately strict: it verifies the saved DONJON raw outputs,
    exact pending proposal, completed BURN-INST dump, and normal DONJON end.
    The candidate itself is rerun because its binary FMAP checkpoint was not
    committed before the previous validation exception.
    """
    progress_path = state_dir / "progress.json"
    failure_path = state_dir / "failure.json"
    if not progress_path.is_file():
        return
    progress = read_json(progress_path)
    failure = progress.get("failure")
    if failure is None:
        return
    if progress.get("schema") != SCHEMA or progress.get("metadata") != metadata:
        raise RuntimeError("Gate-3 failure recovery refused: progress metadata/schema mismatch")
    if not failure_path.is_file():
        raise RuntimeError("Gate-3 failure recovery refused: failure.json is missing")
    saved_failure = read_json(failure_path)
    if saved_failure != failure:
        raise RuntimeError("Gate-3 failure recovery refused: progress failure differs from failure.json")

    err = str(failure.get("error", ""))
    if "MAX/AVG versus GETVAL FORM-CHAN mismatch:" not in err:
        raise RuntimeError("Gate-3 failure is not the recognized MAX/AVG rounding-boundary case; do not auto-resume")
    pending = progress.get("pending_step")
    if not isinstance(pending, dict) or int(pending.get("step", -1)) != int(failure.get("step", -2)):
        raise RuntimeError("Gate-3 failure recovery refused: pending step does not match failure")
    jobs = pending.get("jobs", [])
    matches = [j for j in jobs if j.get("proposal_id") == failure.get("proposal_id")]
    if len(matches) != 1:
        raise RuntimeError("Gate-3 failure recovery refused: failed proposal is not unique in pending jobs")
    job = matches[0]
    committed = {r.get("proposal_id") for r in progress.get("candidate_rows", [])}
    if job["proposal_id"] in committed:
        raise RuntimeError("Gate-3 failure recovery refused: failed proposal is already committed")

    paths = artifact_paths(state_dir, job)
    failed_result = paths["result"].with_name(paths["result"].name.replace(".result.gz", ".failed.result.gz"))
    failed_stdout = paths["stdout"].with_name(paths["stdout"].name.replace(".stdout.gz", ".failed.stdout.gz"))
    if not failed_result.is_file() or not failed_stdout.is_file():
        raise RuntimeError("Gate-3 failure recovery refused: both failed raw-output archives are required")
    for key in ("checkpoint", "burn", "result", "stdout"):
        if paths[key].exists():
            raise RuntimeError("Gate-3 failure recovery refused: normal candidate artifact already exists: %s" % paths[key])

    try:
        result_text = gzip.decompress(failed_result.read_bytes()).decode("utf-8", errors="replace")
        stdout_text = gzip.decompress(failed_stdout.read_bytes()).decode("utf-8", errors="replace")
    except Exception as exc:
        raise RuntimeError("Gate-3 failure recovery refused: failed raw-output gzip is corrupt: %r" % exc) from exc
    combined = result_text + "\n" + stdout_text
    if not re.search(r"normal end of execution for donjon\s+5\s+Version\s+5\.0\.12", combined, re.I):
        raise RuntimeError("Gate-3 failure recovery refused: raw output lacks DONJON 5.0.12 normal-end marker")

    raw_keff, raw_maxavg = s6.extract_metrics(combined)
    form_chan_getval = parse_audit_field(combined, "FORM-CHAN")
    if raw_keff is None or raw_maxavg is None or form_chan_getval is None:
        raise RuntimeError("Gate-3 failure recovery refused: raw Keff/MAX-AVG/GETVAL FORM-CHAN fields are incomplete")
    if not all(math.isfinite(float(x)) for x in (raw_keff, raw_maxavg, form_chan_getval)):
        raise RuntimeError("Gate-3 failure recovery refused: non-finite metric in failed raw outputs")
    for field in AUDIT_FIELDS:
        value = parse_audit_field(combined, field)
        if value is None or not math.isfinite(float(value)):
            raise RuntimeError("Gate-3 failure recovery refused: missing/non-finite %s in failed raw outputs" % field)
    try:
        burn = s6.extract_burn_vector(result_text)
    except Exception as exc:
        raise RuntimeError("Gate-3 failure recovery refused: failed raw output does not contain a complete BURN-INST vector: %r" % exc) from exc
    if burn.shape != (s6.NTOT,) or not np.isfinite(burn).all():
        raise RuntimeError("Gate-3 failure recovery refused: BURN-INST vector is invalid")

    mapping_diff = abs(float(raw_maxavg) - float(form_chan_getval))
    allowed = FORM_CHAN_MAPPING_TOLERANCE + FORM_CHAN_ROUNDING_EPSILON
    if not (mapping_diff > FORM_CHAN_MAPPING_TOLERANCE and mapping_diff <= allowed):
        raise RuntimeError(
            "Gate-3 failure recovery refused: raw metric difference %.12g is not solely the accepted 4-decimal rounding boundary (allowed %.12g)"
            % (mapping_diff, allowed)
        )

    history = list(progress.get("recovered_failures", []))
    archive_name = "failure_resolved_mapping_rounding_%02d.json" % (len(history) + 1)
    archive_path = state_dir / archive_name
    if archive_path.exists():
        raise RuntimeError("Gate-3 failure recovery refused: resolution archive already exists: %s" % archive_path)
    atomic_write_json(archive_path, {
        "failure": failure,
        "proposal_id": job["proposal_id"],
        "failed_result_file": str(failed_result.relative_to(state_dir)),
        "failed_stdout_file": str(failed_stdout.relative_to(state_dir)),
        "raw_keff": float(raw_keff),
        "raw_maxavg_form_chan": float(raw_maxavg),
        "raw_getval_form_chan": float(form_chan_getval),
        "mapping_abs_difference": mapping_diff,
        "accepted_tolerance_plus_float_epsilon": allowed,
        "burn_vector_values_verified": int(burn.size),
        "donjon_normal_end_verified": True,
        "resolution": "The four-decimal MAX/AVG display rounded at the half-last-digit boundary. The failed run did not archive its returned FMAP checkpoint; rerun this exact pending candidate to create the full checkpoint/burn/raw archive. The prior physical invocation is counted separately.",
    })

    # The old run predates invocation accounting. Count its completed rows plus
    # this known successful-but-uncommitted DONJON call. Future calls are counted
    # immediately before execution by run_gate3().
    if "donjon_invocation_attempts" not in progress:
        progress["donjon_invocation_attempts"] = len(progress.get("candidate_rows", [])) + 1
    progress["recovered_failures"] = history + [{
        "archive": archive_name,
        "proposal_id": job["proposal_id"],
        "step": int(job["step"]),
        "reason": "4-decimal MAX/AVG rounding-boundary comparison",
        "mapping_abs_difference": mapping_diff,
    }]
    progress["failure"] = None
    atomic_write_json(progress_path, progress)
    failure_path.unlink(missing_ok=True)
    print("RECOVERY PREFLIGHT PASS: verified the prior normal DONJON end, four POWER metrics, and all 4560 BURN-INST values.", flush=True)
    print("RECOVERY NOTE: prior failed-validation invocation is preserved and counted; exact candidate will be rerun to archive its FMAP checkpoint.", flush=True)


def load_parent_checkpoint(state_dir: Path, parent: dict) -> Optional[bytes]:
    if parent["depth"] == 0:
        return None
    path = state_dir / str(parent["checkpoint_file"])
    raw = path.read_bytes()
    if len(raw) != int(parent["checkpoint_bytes"]) or sha256_bytes(raw) != parent["checkpoint_sha256"]:
        raise RuntimeError("Parent FMAP checkpoint hash/size mismatch at node %s" % parent["node_id"])
    return raw


def run_one_candidate(exp: s6.Stage6Experiment, state_dir: Path,
                      registry: dict[str, dict], job: dict,
                      on_donjon_invocation=None) -> dict:
    parent = registry[job["parent_node_id"]]
    parent_checkpoint = load_parent_checkpoint(state_dir, parent)
    captured_stdout: list[str] = []
    real_run = s6.subprocess.run
    paths = artifact_paths(state_dir, job)
    try:
        def capture_run(*args, **kwargs):
            if on_donjon_invocation is not None:
                on_donjon_invocation()
            cp = real_run(*args, **kwargs)
            captured_stdout.append(cp.stdout or "")
            return cp
        s6.subprocess.run = capture_run
        start = time.time()
        result = exp.run_candidate(
            step=int(job["step"]),
            action=list(zip(job["channels"], job["directions"])),
            parent_checkpoint=parent_checkpoint,
            candidate_id=int(job["candidate_id"]),
        )
        elapsed = round(time.time() - start, 3)
        result_raw = exp.result.read_bytes() if exp.result.is_file() else b""
        stdout_raw = "\n".join(captured_stdout).encode("utf-8", errors="replace")
        result_text = result_raw.decode("utf-8", errors="replace")
        stdout_text = stdout_raw.decode("utf-8", errors="replace")
        combined = result_text + "\n" + stdout_text
        fields = {name: parse_audit_field(combined, name) for name in AUDIT_FIELDS}
        missing = [key for key, value in fields.items() if value is None or not math.isfinite(float(value))]
        if missing:
            raise RuntimeError("Missing/non-finite verified scalar GETVAL fields: %s" % missing)
        keff = float(result["keff"])
        form_chan = float(result["ppf"])  # Stage-6 MAX/AVG mapping; independently cross-checked below.
        form_chan_getval = float(fields["FORM-CHAN"])
        mapping_diff = abs(form_chan - form_chan_getval)
        if mapping_diff > FORM_CHAN_MAPPING_TOLERANCE + FORM_CHAN_ROUNDING_EPSILON:
            raise RuntimeError("MAX/AVG versus GETVAL FORM-CHAN mismatch: %.9g" % mapping_diff)
        if int(result["returncode"]) != 0:
            raise RuntimeError("DONJON returned nonzero status %d" % int(result["returncode"]))
        raw_keff, raw_form_chan = s6.extract_metrics(combined)
        if raw_keff is None or raw_form_chan is None:
            raise RuntimeError("Raw DONJON log did not contain parseable Keff/FORM-CHAN")
        if abs(float(raw_keff) - keff) > 1e-9 or abs(float(raw_form_chan) - form_chan) > FORM_CHAN_MAPPING_TOLERANCE + FORM_CHAN_ROUNDING_EPSILON:
            raise RuntimeError("DONJON raw-output metrics differ from Stage-6 parsed values")

        checkpoint = result["checkpoint"]
        burn = np.asarray(result["burn"], dtype=np.float64)
        if burn.shape != (s6.NTOT,) or not np.isfinite(burn).all():
            raise RuntimeError("DONJON returned an invalid 4560-item BURN-INST vector")
        checkpoint_hash = sha256_bytes(checkpoint)
        burn_raw = burn.astype("<f8", copy=False).tobytes(order="C")
        burn_hash = sha256_bytes(burn_raw)
        atomic_write_bytes(paths["checkpoint"], checkpoint)
        atomic_write_bytes(paths["burn"], burn_raw)
        atomic_write_bytes(paths["result"], gzip.compress(result_raw, mtime=0))
        atomic_write_bytes(paths["stdout"], gzip.compress(stdout_raw, mtime=0))
        child_id = "N" + sha256_bytes((str(job["parent_node_id"]) + "|" + job["proposal_id"] + "|" + checkpoint_hash).encode("utf-8"))[:20]
        row = dict(job)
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
            "classification": (
                "joint-feasible-subcritical" if form_chan <= FORM_CHAN_LIMIT and keff < KEFF_LIMIT else
                "joint-feasible-at-boundary" if form_chan <= FORM_CHAN_LIMIT and keff == KEFF_LIMIT else
                "screen-pass-supercritical-review" if form_chan <= FORM_CHAN_LIMIT and keff > KEFF_LIMIT else
                "form-chan-screen-fail"
            ),
            "child_node_id": child_id,
            "checkpoint_sha256": checkpoint_hash,
            "checkpoint_bytes": len(checkpoint),
            "burn_vector_sha256": burn_hash,
            "burn_vector_bytes": len(burn_raw),
            "elapsed_seconds": elapsed,
            "checkpoint_file": str(paths["checkpoint"].relative_to(state_dir)),
            "burn_vector_file": str(paths["burn"].relative_to(state_dir)),
            "raw_result_gz": str(paths["result"].relative_to(state_dir)),
            "raw_stdout_gz": str(paths["stdout"].relative_to(state_dir)),
        })
        return row
    except Exception:
        result_raw = exp.result.read_bytes() if exp.result.is_file() else b""
        stdout_raw = "\n".join(captured_stdout).encode("utf-8", errors="replace")
        if result_raw:
            atomic_write_bytes(paths["result"].with_name(paths["result"].name.replace(".result.gz", ".failed.result.gz")),
                               gzip.compress(result_raw, mtime=0))
        if stdout_raw:
            atomic_write_bytes(paths["stdout"].with_name(paths["stdout"].name.replace(".stdout.gz", ".failed.stdout.gz")),
                               gzip.compress(stdout_raw, mtime=0))
        raise
    finally:
        s6.subprocess.run = real_run


def backup_paths(exp: s6.Stage6Experiment, backup_dir: Path):
    paths = [exp.setburn, exp.deck_data, exp.deck_root, exp.result, exp.in_path, exp.out_path]
    backup_dir.mkdir(parents=True, exist_ok=False)
    saved = {}
    manifest = {"schema": "stage9-gate3-backup-v1", "files": {}}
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
        raise RuntimeError("Persistent Gate-3 backup exists without manifest.json; inspect manually")
    manifest = read_json(manifest_path)
    if manifest.get("schema") != "stage9-gate3-backup-v1":
        raise RuntimeError("Unexpected Gate-3 backup schema")
    saved = {}
    for rel, item in manifest.get("files", {}).items():
        path = exp.root / rel
        if item.get("exists"):
            raw = (backup_dir / item["backup_copy"]).read_bytes()
            if len(raw) != int(item.get("bytes", -1)) or sha256_bytes(raw) != item.get("sha256"):
                raise RuntimeError("Gate-3 persistent backup integrity failure: %s" % rel)
            saved[path] = (raw, int(item.get("mode", 0o644)))
        else:
            saved[path] = None
    required = {exp.setburn, exp.deck_data, exp.deck_root, exp.result, exp.in_path, exp.out_path}
    if set(saved) != required:
        raise RuntimeError("Gate-3 backup file list is incomplete")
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


def ensure_no_rdonjon() -> None:
    try:
        cp = subprocess.run(["ps", "-eo", "comm="], stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, check=False)
        active = [line.strip() for line in cp.stdout.splitlines() if line.strip() == "rdonjon"]
        if active:
            raise RuntimeError("Another rdonjon process is already running; do not run concurrent DONJON jobs")
    except FileNotFoundError:
        # The dedicated file lock below still prevents concurrent Gate-3 runs.
        pass


def free_space_check(root: Path, remaining_calls: int, pilot: bool = False) -> tuple[float, float]:
    free_gib = shutil.disk_usage(root).free / (1024 ** 3)
    if pilot:
        required_gib = 0.15
    else:
        # Reference output is ~11.84 MB/checkpoint; apply 35% headroom for raw logs and filesystem overhead.
        required_bytes = max(0, int(remaining_calls)) * REFERENCE_CHECKPOINT_BYTES * DISK_HEADROOM_FACTOR
        required_gib = max(MIN_FREE_GIB_FRESH if remaining_calls >= 468 else 0.0,
                           required_bytes / (1024 ** 3))
    return free_gib, required_gib


def child_frontiers_for_step(step: int, step_rows: list[dict]) -> tuple[list[str], list[str]]:
    if step == 1:
        source = [r for r in step_rows if r["arm"] == "shared"]
        greedy = [ranked_rows(source, 1)[0]["child_node_id"]]
        beam = [r["child_node_id"] for r in ranked_rows(source, BEAM_WIDTH)]
    else:
        g_rows = [r for r in step_rows if r["arm"] == "greedy"]
        b_rows = [r for r in step_rows if r["arm"] == "beam"]
        greedy = [ranked_rows(g_rows, 1)[0]["child_node_id"]]
        beam = [r["child_node_id"] for r in ranked_rows(b_rows, BEAM_WIDTH)]
    return greedy, beam


def current_registry_and_frontier(exp: s6.Stage6Experiment, state_dir: Path, progress: dict):
    registry = build_node_registry(exp, state_dir, progress["candidate_rows"])
    return registry


def complete_step_record(exp: s6.Stage6Experiment, state_dir: Path, progress: dict) -> None:
    pending = progress.get("pending_step")
    if not pending:
        raise RuntimeError("No pending step to complete")
    step = int(pending["step"])
    jobs = pending["jobs"]
    row_by_id = {row["proposal_id"]: row for row in progress["candidate_rows"]}
    missing = [job["proposal_id"] for job in jobs if job["proposal_id"] not in row_by_id]
    if missing:
        raise RuntimeError("Cannot close step %d; %d candidates are missing" % (step, len(missing)))
    step_rows = [row_by_id[job["proposal_id"]] for job in jobs]
    greedy_after, beam_after = child_frontiers_for_step(step, step_rows)
    record = {
        "step": step,
        "greedy_frontier_before": list(pending["greedy_frontier_before"]),
        "beam_frontier_before": list(pending["beam_frontier_before"]),
        "jobs": jobs,
        "greedy_frontier_after": greedy_after,
        "beam_frontier_after": beam_after,
    }
    progress["step_records"].append(record)
    progress["completed_steps"] = step
    progress["greedy_frontier"] = greedy_after
    progress["beam_frontier"] = beam_after
    progress["pending_step"] = None
    atomic_write_json(state_dir / ("step_%03d_summary.json" % step), {
        "step": step,
        "greedy_frontier_after": greedy_after,
        "beam_frontier_after": beam_after,
        "greedy_candidate_count": sum(1 for r in step_rows if r["arm"] in ("shared", "greedy")),
        "beam_candidate_count": sum(1 for r in step_rows if r["arm"] in ("shared", "beam")),
        "candidate_rows_this_step": len(step_rows),
        "node_registry_size": 1 + len(progress["candidate_rows"]),
    })


def run_gate3(exp: s6.Stage6Experiment, state_dir: Path, backup_dir: Path,
              metadata: dict, pilot_only: bool) -> int:
    state_dir.mkdir(parents=True, exist_ok=True)
    had_progress_file = (state_dir / "progress.json").is_file()
    progress = load_or_create_progress(state_dir, metadata)
    progress.setdefault("donjon_invocation_attempts", len(progress.get("candidate_rows", [])))
    progress.setdefault("recovered_failures", [])
    atomic_write_json(state_dir / "progress.json", progress)
    if int(progress["completed_steps"]) >= N_STEPS and progress.get("pending_step") is None:
        print("Gate-3 trajectory already complete; no DONJON calls needed.", flush=True)
        return 0

    backup_exists = backup_dir.exists()
    if backup_exists:
        saved = load_backup(exp, backup_dir)
        recovered = restore_paths(saved)
        if any(v not in ("PASS", "restored-absent") for v in recovered.values()):
            raise RuntimeError("Could not recover the original DONJON working files from Gate-3 backup")
    else:
        if had_progress_file:
            raise RuntimeError("Gate-3 progress exists but persistent backup is missing; refusing unsafe resume")
        saved = None

    if exp.in_path.exists() or exp.out_path.exists():
        raise RuntimeError("FMSCPTI/FMSCPTO exists before Gate-3; inspect rather than overwrite")

    if saved is None:
        saved = backup_paths(exp, backup_dir)
    # Persist the empty or resumable ledger only after the durable working-file backup exists.
    atomic_write_json(state_dir / "progress.json", progress)

    restoration_status = {}
    try:
        ensure_no_rdonjon()
        while int(progress["completed_steps"]) < N_STEPS:
            if progress.get("pending_step") is None:
                step = int(progress["completed_steps"]) + 1
                registry = build_node_registry(exp, state_dir, progress["candidate_rows"])
                greedy_before = list(progress["greedy_frontier"])
                beam_before = list(progress["beam_frontier"])
                jobs = make_jobs_for_step(exp, registry, step, greedy_before, beam_before,
                                          int(metadata["proposal_seed"]))
                progress["pending_step"] = {
                    "step": step,
                    "greedy_frontier_before": greedy_before,
                    "beam_frontier_before": beam_before,
                    "jobs": jobs,
                }
                atomic_write_json(state_dir / "progress.json", progress)

            pending = progress["pending_step"]
            step = int(pending["step"])
            existing_ids = {row["proposal_id"] for row in progress["candidate_rows"]}
            jobs_to_run = [job for job in pending["jobs"] if job["proposal_id"] not in existing_ids]
            if not jobs_to_run:
                complete_step_record(exp, state_dir, progress)
                atomic_write_json(state_dir / "progress.json", progress)
                print("STEP %02d/%02d COMPLETE | rows=%d | greedy frontier=%s | beam frontier=%s" %
                      (step, N_STEPS, progress["completed_evaluations"],
                       progress["greedy_frontier"][0], ",".join(progress["beam_frontier"])), flush=True)
                continue

            if pilot_only:
                jobs_to_run = jobs_to_run[:1]
            registry = build_node_registry(exp, state_dir, progress["candidate_rows"])
            for job in jobs_to_run:
                print("GATE3 step=%02d/20 arm=%s parent=%s candidate=%02d/%d action=%s dirs=%s" %
                      (job["step"], job["arm"], job["parent_node_id"], job["candidate_id"],
                       GREEDY_BUDGET if job["arm"] in ("shared", "greedy") else BEAM_CANDIDATES_PER_NODE,
                       " ".join(job["channels"]), " ".join("%+d" % d for d in job["directions"])), flush=True)
                try:
                    def record_donjon_invocation():
                        progress["donjon_invocation_attempts"] = int(progress.get("donjon_invocation_attempts", 0)) + 1
                        atomic_write_json(state_dir / "progress.json", progress)
                    row = run_one_candidate(exp, state_dir, registry, job,
                                            on_donjon_invocation=record_donjon_invocation)
                except Exception as exc:
                    progress["failure"] = {
                        "step": job["step"],
                        "arm": job["arm"],
                        "proposal_id": job["proposal_id"],
                        "parent_node_id": job["parent_node_id"],
                        "error": repr(exc),
                        "traceback": traceback.format_exc(),
                    }
                    atomic_write_json(state_dir / "progress.json", progress)
                    atomic_write_json(state_dir / "failure.json", progress["failure"])
                    print("GATE3 STOP: candidate failure recorded; working files will be restored.", file=sys.stderr, flush=True)
                    return 2
                progress["candidate_rows"].append(row)
                progress["completed_evaluations"] = len(progress["candidate_rows"])
                atomic_write_json(state_dir / "progress.json", progress)
                print("  PASS K=%.7f FORM-CHAN=%.4f FORM-BUND=%.4f PMAX-CHAN=%.3f kW PMAX-BUND=%.3f kW sha=%s" %
                      (row["keff"], row["form_chan"], row["form_bund"], row["pmax_chan_kw"],
                       row["pmax_bund_kw"], row["checkpoint_sha256"][:16]), flush=True)
                if pilot_only:
                    print("PILOT STOP: the first successful DONJON call is saved and counts toward both methods' 240-evaluation budgets.", flush=True)
                    return 0

            if len([r for r in progress["candidate_rows"] if int(r["step"]) == step]) == len(pending["jobs"]):
                complete_step_record(exp, state_dir, progress)
                atomic_write_json(state_dir / "progress.json", progress)
                print("STEP %02d/%02d COMPLETE | DONJON invocations=%d | greedy frontier=%s | beam frontier=%s" %
                      (step, N_STEPS, progress["completed_evaluations"],
                       progress["greedy_frontier"][0], ",".join(progress["beam_frontier"])), flush=True)

        report = build_report(exp, state_dir, progress)
        atomic_write_json(state_dir / "gate3_results.json", report)
        print("Gate-3 20-step pilot simulation completed; archive audit follows after restoration.", flush=True)
        return 0
    finally:
        restoration_status = restore_paths(saved)
        atomic_write_json(state_dir / "restoration.json", restoration_status)
        if any(v not in ("PASS", "restored-absent") for v in restoration_status.values()):
            raise RuntimeError("Gate-3 DONJON working-file restoration failed; recover from %s" % backup_dir)
        print("RESTORE PASS: all six protected DONJON working files restored byte-for-byte.", flush=True)


def path_metrics(path_rows: list[dict]) -> dict:
    if len(path_rows) != N_STEPS:
        raise RuntimeError("Selected path must contain exactly 20 DONJON-evaluated steps")
    joint = [r for r in path_rows if r["form_chan"] <= FORM_CHAN_LIMIT and r["keff"] <= KEFF_LIMIT]
    strict = [r for r in path_rows if r["form_chan"] <= FORM_CHAN_LIMIT and r["keff"] < KEFF_LIMIT]
    form_pass = [r for r in path_rows if r["form_chan"] <= FORM_CHAN_LIMIT]
    supercrit = [r for r in path_rows if r["keff"] > KEFF_LIMIT]
    streak = best = 0
    for row in path_rows:
        if row["form_chan"] <= FORM_CHAN_LIMIT and row["keff"] <= KEFF_LIMIT:
            streak += 1
            best = max(best, streak)
        else:
            streak = 0
    return {
        "steps": len(path_rows),
        "model_days": len(path_rows) * 2,
        "form_chan_pass_steps": len(form_pass),
        "joint_feasible_steps_keff_le_1": len(joint),
        "strict_subcritical_joint_steps": len(strict),
        "supercritical_steps": len(supercrit),
        "first_supercritical_step": next((int(r["step"]) for r in path_rows if r["keff"] > KEFF_LIMIT), None),
        "first_form_chan_screen_fail_step": next((int(r["step"]) for r in path_rows if r["form_chan"] > FORM_CHAN_LIMIT), None),
        "longest_joint_feasible_streak": best,
        "mean_keff": float(np.mean([r["keff"] for r in path_rows])),
        "max_keff": float(max(r["keff"] for r in path_rows)),
        "min_keff": float(min(r["keff"] for r in path_rows)),
        "mean_form_chan": float(np.mean([r["form_chan"] for r in path_rows])),
        "max_form_chan": float(max(r["form_chan"] for r in path_rows)),
        "mean_form_bund": float(np.mean([r["form_bund"] for r in path_rows])),
        "max_pmax_chan_kw": float(max(r["pmax_chan_kw"] for r in path_rows)),
        "max_pmax_bund_kw": float(max(r["pmax_bund_kw"] for r in path_rows)),
    }


def build_report(exp: s6.Stage6Experiment, state_dir: Path, progress: dict) -> dict:
    complete = (int(progress.get("completed_steps", -1)) == N_STEPS and
                len(progress.get("step_records", [])) == N_STEPS and
                progress.get("pending_step") is None and
                len(progress.get("candidate_rows", [])) == int(progress["metadata"]["planned_donjon_invocations"]) and
                progress.get("failure") is None)
    base = {
        "schema": REPORT_SCHEMA,
        "complete": bool(complete),
        "completed_steps": int(progress.get("completed_steps", 0)),
        "planned_steps": N_STEPS,
        "completed_donjon_invocations": len(progress.get("candidate_rows", [])),
        "donjon_invocation_attempts": int(progress.get("donjon_invocation_attempts", len(progress.get("candidate_rows", [])))),
        "recovered_failed_attempts": len(progress.get("recovered_failures", [])),
        "planned_donjon_invocations": int(progress["metadata"]["planned_donjon_invocations"]),
        "logical_evaluations_per_method": int(progress["metadata"]["logical_evaluations_per_method"]),
        "shared_root_evaluations": GREEDY_BUDGET,
        "candidate_rows_by_arm": {
            "shared": sum(1 for r in progress.get("candidate_rows", []) if r.get("arm") == "shared"),
            "greedy_only": sum(1 for r in progress.get("candidate_rows", []) if r.get("arm") == "greedy"),
            "beam_only": sum(1 for r in progress.get("candidate_rows", []) if r.get("arm") == "beam"),
        },
        "design": {
            "greedy": "one parent x 12 DONJON candidates per decision step",
            "beam2": "two parents x 6 DONJON candidates per parent per decision step",
            "pruning": "pinned Stage-6 criticality_rank, global top-2 successors",
            "proposal_generator": "pinned Stage-6 Top30 / 0.72",
            "same_initial_state": True,
            "fixed_lzc": True,
        },
        "screening_definitions": {
            "keff": "DONJON Keff <= 1.0 (strict subcritical if < 1.0)",
            "form_chan": "DONJON POWER::GETVAL FORM-CHAN, cross-checked against same-run CHANNEL-POWER FORM FACTOR MAX/AVG",
            "form_chan_threshold": FORM_CHAN_LIMIT,
            "threshold_status": "project screening threshold only; not a plant operating or nuclear-safety limit",
        },
        "failure": progress.get("failure"),
        "interpretation_scope": "20-step / 40-model-day / one-seed pilot only; not a 180-step validation, statistical generalization, dynamic-LZC validation, or plant-safety assessment",
    }
    if not complete:
        return base

    registry = build_node_registry(exp, state_dir, progress["candidate_rows"])
    g_frontier = progress.get("greedy_frontier", [])
    b_frontier = progress.get("beam_frontier", [])
    if len(g_frontier) != 1 or len(b_frontier) != BEAM_WIDTH:
        raise RuntimeError("Final Gate-3 frontiers have an invalid width")
    g_node = registry[g_frontier[0]]
    b_node = registry[b_frontier[0]]
    row_by_id = {r["proposal_id"]: r for r in progress["candidate_rows"]}
    g_path = [row_by_id[x] for x in g_node["path"]]
    b_path = [row_by_id[x] for x in b_node["path"]]
    g_metrics = path_metrics(g_path)
    b_metrics = path_metrics(b_path)
    delta = {
        "beam_minus_greedy_joint_feasible_steps": b_metrics["joint_feasible_steps_keff_le_1"] - g_metrics["joint_feasible_steps_keff_le_1"],
        "beam_minus_greedy_strict_subcritical_steps": b_metrics["strict_subcritical_joint_steps"] - g_metrics["strict_subcritical_joint_steps"],
        "beam_minus_greedy_form_chan_pass_steps": b_metrics["form_chan_pass_steps"] - g_metrics["form_chan_pass_steps"],
        "beam_minus_greedy_mean_keff": b_metrics["mean_keff"] - g_metrics["mean_keff"],
        "beam_minus_greedy_max_keff": b_metrics["max_keff"] - g_metrics["max_keff"],
        "beam_minus_greedy_mean_form_chan": b_metrics["mean_form_chan"] - g_metrics["mean_form_chan"],
        "beam_minus_greedy_longest_joint_streak": b_metrics["longest_joint_feasible_streak"] - g_metrics["longest_joint_feasible_streak"],
    }
    primary = "joint_feasible_steps_keff_le_1"
    if b_metrics[primary] > g_metrics[primary]:
        primary_result = "BEAM2_BETTER"
    elif b_metrics[primary] < g_metrics[primary]:
        primary_result = "GREEDY_BETTER"
    else:
        primary_result = "TIED_ON_PRIMARY_ENDPOINT"
    def path_export(rows):
        return [{
            "step": int(r["step"]), "model_day": int(r["model_day"]),
            "proposal_id": r["proposal_id"], "channels": r["channels"],
            "directions": r["directions"], "keff": r["keff"],
            "form_chan": r["form_chan"], "form_bund": r["form_bund"],
            "pmax_chan_kw": r["pmax_chan_kw"], "pmax_bund_kw": r["pmax_bund_kw"],
            "checkpoint_sha256": r["checkpoint_sha256"],
        } for r in rows]
    shared_rows = [r for r in progress["candidate_rows"] if r["arm"] == "shared"]
    greedy_only_rows = [r for r in progress["candidate_rows"] if r["arm"] == "greedy"]
    beam_only_rows = [r for r in progress["candidate_rows"] if r["arm"] == "beam"]

    def candidate_pool_summary(candidate_rows):
        return {
            "evaluations": len(candidate_rows),
            "form_chan_pass": sum(1 for r in candidate_rows if r["form_chan"] <= FORM_CHAN_LIMIT),
            "joint_feasible_keff_le_1": sum(1 for r in candidate_rows
                                             if r["form_chan"] <= FORM_CHAN_LIMIT and r["keff"] <= KEFF_LIMIT),
            "strict_subcritical_joint": sum(1 for r in candidate_rows
                                             if r["form_chan"] <= FORM_CHAN_LIMIT and r["keff"] < KEFF_LIMIT),
            "mean_keff": float(np.mean([r["keff"] for r in candidate_rows])),
            "mean_form_chan": float(np.mean([r["form_chan"] for r in candidate_rows])),
            "max_keff": float(max(r["keff"] for r in candidate_rows)),
            "max_form_chan": float(max(r["form_chan"] for r in candidate_rows)),
        }

    base.update({
        "primary_endpoint": primary,
        "primary_endpoint_result": primary_result,
        "greedy_trajectory": g_metrics,
        "beam2_trajectory": b_metrics,
        "beam2_minus_greedy": delta,
        "greedy_candidate_pool": candidate_pool_summary(shared_rows + greedy_only_rows),
        "beam2_candidate_pool": candidate_pool_summary(shared_rows + beam_only_rows),
        "selected_greedy_path": path_export(g_path),
        "selected_beam2_path": path_export(b_path),
        "final_beam2_frontier": [
            {"node_id": node_id, "last_step_keff": registry[node_id]["last_row"]["keff"],
             "last_step_form_chan": registry[node_id]["last_row"]["form_chan"],
             "last_step_checkpoint_sha256": registry[node_id]["checkpoint_sha256"]}
            for node_id in b_frontier
        ],
    })
    return base


def verify_row_artifacts(state_dir: Path, row: dict) -> tuple[list[str], dict[str, float]]:
    errors = []
    diffs = {"keff": 0.0, "form_chan": 0.0, "form_chan_getval": 0.0,
             "form_bund": 0.0, "pmax_chan_kw": 0.0, "pmax_bund_kw": 0.0}
    def safe_path(rel: str) -> Path:
        p = (state_dir / rel).resolve()
        if not p.is_relative_to(state_dir.resolve()):
            raise RuntimeError("Artifact path escapes Gate-3 state directory: %s" % rel)
        return p
    try:
        cp_path = safe_path(str(row["checkpoint_file"]))
        burn_path = safe_path(str(row["burn_vector_file"]))
        result_path = safe_path(str(row["raw_result_gz"]))
        stdout_path = safe_path(str(row["raw_stdout_gz"]))
        for path in (cp_path, burn_path, result_path, stdout_path):
            if not path.is_file():
                errors.append("missing artifact %s" % path)
        if errors:
            return errors, diffs
        checkpoint_raw = cp_path.read_bytes()
        if len(checkpoint_raw) != int(row["checkpoint_bytes"]) or sha256_bytes(checkpoint_raw) != row["checkpoint_sha256"]:
            errors.append("FMAP checkpoint hash/size mismatch at %s" % row["proposal_id"])
        burn_raw = burn_path.read_bytes()
        if len(burn_raw) != s6.NTOT * 8 or sha256_bytes(burn_raw) != row["burn_vector_sha256"]:
            errors.append("BURN-INST vector hash/size mismatch at %s" % row["proposal_id"])
        else:
            arr = np.frombuffer(burn_raw, dtype="<f8")
            if not np.isfinite(arr).all():
                errors.append("BURN-INST vector contains non-finite value at %s" % row["proposal_id"])
        if int(row.get("returncode", -1)) != 0:
            errors.append("nonzero DONJON return code at %s" % row["proposal_id"])
        result_raw = gzip.decompress(result_path.read_bytes())
        stdout_raw = gzip.decompress(stdout_path.read_bytes())
        result_text = result_raw.decode("utf-8", errors="replace")
        stdout_text = stdout_raw.decode("utf-8", errors="replace")
        combined = result_text + "\n" + stdout_text
        burn_from_log = s6.extract_burn_vector(result_text)
        burn_log_raw = burn_from_log.astype("<f8", copy=False).tobytes(order="C")
        if sha256_bytes(burn_log_raw) != row["burn_vector_sha256"]:
            errors.append("raw log BURN-INST differs from archived vector at %s" % row["proposal_id"])
        raw_keff, raw_form_chan = s6.extract_metrics(combined)
        if raw_keff is None or raw_form_chan is None:
            errors.append("raw DONJON log metric parser failed at %s" % row["proposal_id"])
        else:
            diffs["keff"] = abs(float(raw_keff) - float(row["keff"]))
            diffs["form_chan"] = abs(float(raw_form_chan) - float(row["form_chan"]))
            if diffs["keff"] > 1e-9 or diffs["form_chan"] > FORM_CHAN_MAPPING_TOLERANCE + FORM_CHAN_ROUNDING_EPSILON:
                errors.append("raw Keff/FORM-CHAN differs from ledger at %s" % row["proposal_id"])
        for field, key in (("FORM-CHAN", "form_chan_getval"), ("FORM-BUND", "form_bund"),
                           ("PMAX-CHAN", "pmax_chan_kw"), ("PMAX-BUND", "pmax_bund_kw")):
            value = parse_audit_field(combined, field)
            if value is None:
                errors.append("raw log missing %s at %s" % (field, row["proposal_id"]))
            else:
                diffs[key] = abs(float(value) - float(row[key]))
                tol = (5e-5 + FORM_CHAN_ROUNDING_EPSILON) if field == "FORM-CHAN" else 1e-7 * max(1.0, abs(float(value)))
                if diffs[key] > tol:
                    errors.append("raw log %s differs from ledger at %s" % (field, row["proposal_id"]))
        map_diff = abs(float(row["form_chan"]) - float(row["form_chan_getval"]))
        if map_diff > FORM_CHAN_MAPPING_TOLERANCE + FORM_CHAN_ROUNDING_EPSILON or abs(map_diff - float(row["form_chan_mapping_abs_difference"])) > 1e-12:
            errors.append("FORM-CHAN/MAX-AVG same-run mapping check failed at %s" % row["proposal_id"])
    except Exception as exc:
        errors.append("artifact audit exception at %s: %r" % (row.get("proposal_id", "?"), exc))
    return errors, diffs


def audit_gate3_archive(exp: s6.Stage6Experiment, state_dir: Path,
                        metadata: dict) -> tuple[int, dict]:
    progress_path = state_dir / "progress.json"
    if not progress_path.is_file():
        raise FileNotFoundError("Missing Gate-3 progress.json")
    progress = load_or_create_progress(state_dir, metadata)
    if int(progress.get("completed_steps", -1)) != N_STEPS or len(progress.get("step_records", [])) != N_STEPS:
        raise RuntimeError("Gate-3 run is incomplete: need 20/20 completed steps")
    if progress.get("pending_step") is not None or len(progress.get("candidate_rows", [])) != GREEDY_BUDGET + GREEDY_BUDGET * (N_STEPS - 1) * 2:
        raise RuntimeError("Gate-3 candidate archive is incomplete")
    attempts = int(progress.get("donjon_invocation_attempts", len(progress.get("candidate_rows", []))))
    expected_attempts = len(progress.get("candidate_rows", [])) + len(progress.get("recovered_failures", []))
    if attempts != expected_attempts:
        raise RuntimeError("Gate-3 DONJON attempt ledger mismatch: attempts=%d expected=%d" % (attempts, expected_attempts))
    restoration_path = state_dir / "restoration.json"
    if not restoration_path.is_file():
        raise FileNotFoundError("Missing Gate-3 restoration.json")
    restoration = read_json(restoration_path)
    if len(restoration) != 6 or any(v not in ("PASS", "restored-absent") for v in restoration.values()):
        raise RuntimeError("Gate-3 protected working-file restoration did not fully PASS")

    errors: list[str] = []
    checkpoint_verified = burn_verified = raw_pairs_verified = 0
    max_diffs = {"keff": 0.0, "form_chan": 0.0, "form_chan_getval": 0.0,
                 "form_bund": 0.0, "pmax_chan_kw": 0.0, "pmax_bund_kw": 0.0}
    registry = {"ROOT": root_node(exp)}
    rows_by_step: dict[int, list[dict]] = {}
    for row in progress["candidate_rows"]:
        rows_by_step.setdefault(int(row["step"]), []).append(row)
    expected_completed = 0

    for step, record in enumerate(progress["step_records"], start=1):
        if int(record.get("step", -1)) != step:
            errors.append("step record ordering mismatch at %d" % step)
            continue
        g_before = list(progress["step_records"][step - 2]["greedy_frontier_after"]) if step > 1 else ["ROOT"]
        b_before = list(progress["step_records"][step - 2]["beam_frontier_after"]) if step > 1 else ["ROOT"]
        if record.get("greedy_frontier_before") != g_before or record.get("beam_frontier_before") != b_before:
            errors.append("frontier chain mismatch before step %d" % step)
        try:
            regenerated_jobs = make_jobs_for_step(exp, registry, step, g_before, b_before,
                                                   int(metadata["proposal_seed"]))
            if regenerated_jobs != record.get("jobs"):
                errors.append("deterministic proposal plan mismatch at step %d" % step)
        except Exception as exc:
            errors.append("proposal regeneration failed at step %d: %r" % (step, exc))
            continue

        expected_ids = [j["proposal_id"] for j in regenerated_jobs]
        step_rows = rows_by_step.get(step, [])
        actual_ids = [r.get("proposal_id") for r in step_rows]
        if set(actual_ids) != set(expected_ids) or len(actual_ids) != len(expected_ids):
            errors.append("candidate IDs/count mismatch at step %d" % step)
            continue
        row_by_id = {r["proposal_id"]: r for r in step_rows}
        for job in regenerated_jobs:
            row = row_by_id[job["proposal_id"]]
            for key, value in job.items():
                if row.get(key) != value:
                    errors.append("candidate plan field %s mismatch at %s" % (key, job["proposal_id"]))
            if row.get("parent_node_id") not in registry:
                errors.append("unknown parent node at %s" % job["proposal_id"])
                continue
            parent = registry[row["parent_node_id"]]
            if row.get("parent_checkpoint_sha256") != parent.get("checkpoint_sha256"):
                errors.append("parent FMAP linkage mismatch at %s" % job["proposal_id"])
            row_errors, diffs = verify_row_artifacts(state_dir, row)
            errors.extend(row_errors)
            for key, value in diffs.items():
                max_diffs[key] = max(max_diffs.get(key, 0.0), float(value))
            cp_path = state_dir / str(row.get("checkpoint_file", ""))
            burn_path = state_dir / str(row.get("burn_vector_file", ""))
            result_path = state_dir / str(row.get("raw_result_gz", ""))
            stdout_path = state_dir / str(row.get("raw_stdout_gz", ""))
            if cp_path.is_file() and sha256_bytes(cp_path.read_bytes()) == row.get("checkpoint_sha256"):
                checkpoint_verified += 1
            if burn_path.is_file() and sha256_bytes(burn_path.read_bytes()) == row.get("burn_vector_sha256"):
                burn_verified += 1
            if result_path.is_file() and stdout_path.is_file():
                try:
                    gzip.decompress(result_path.read_bytes())
                    gzip.decompress(stdout_path.read_bytes())
                    raw_pairs_verified += 1
                except Exception:
                    pass

        # All rows at this layer become nodes. Only the recorded frontier nodes
        # are eligible to become parents at the next layer.
        try:
            registry = build_node_registry(exp, state_dir, [r for s in range(1, step + 1) for r in rows_by_step.get(s, [])])
            expected_g_after, expected_b_after = child_frontiers_for_step(step, step_rows)
            if record.get("greedy_frontier_after") != expected_g_after:
                errors.append("greedy frontier pruning mismatch after step %d" % step)
            if record.get("beam_frontier_after") != expected_b_after:
                errors.append("Beam-2 top-2 pruning mismatch after step %d" % step)
            expected_completed += len(expected_ids)
        except Exception as exc:
            errors.append("node/frontier reconstruction failed at step %d: %r" % (step, exc))

    if expected_completed != len(progress["candidate_rows"]):
        errors.append("candidate row total is not fully covered by 20 step plans")
    expected_counts = {
        "shared": 12,
        "greedy": 12 * (N_STEPS - 1),
        "beam": 12 * (N_STEPS - 1),
    }
    observed_counts = {arm: sum(1 for r in progress["candidate_rows"] if r.get("arm") == arm)
                       for arm in expected_counts}
    if observed_counts != expected_counts:
        errors.append("per-arm / shared evaluation counts mismatch: %r" % observed_counts)
    if len(restoration) != 6:
        errors.append("restoration ledger must contain exactly six protected paths")

    rebuilt = build_report(exp, state_dir, progress)
    report_path = state_dir / "gate3_results.json"
    if not report_path.is_file():
        errors.append("missing gate3_results.json")
    else:
        try:
            saved_report = read_json(report_path)
            if saved_report != rebuilt:
                errors.append("gate3_results.json differs from deterministic rebuild")
        except Exception as exc:
            errors.append("could not compare saved Gate-3 report: %r" % exc)

    audit = {
        "schema": AUDIT_SCHEMA,
        "complete": not errors,
        "planned_steps": N_STEPS,
        "completed_steps": int(progress["completed_steps"]),
        "planned_donjon_invocations": int(metadata["planned_donjon_invocations"]),
        "audited_candidate_rows": len(progress["candidate_rows"]),
        "donjon_invocation_attempts": int(progress.get("donjon_invocation_attempts", len(progress["candidate_rows"]))),
        "recovered_failed_attempts": len(progress.get("recovered_failures", [])),
        "checkpoint_files_verified": checkpoint_verified,
        "burn_vector_files_verified": burn_verified,
        "raw_output_pairs_verified": raw_pairs_verified,
        "working_file_restoration_pass": all(v in ("PASS", "restored-absent") for v in restoration.values()),
        "max_recomputed_metric_differences": max_diffs,
        "errors": errors,
        "interpretation": "Offline archive/proposal/path integrity check; it does not rerun DONJON or validate plant safety.",
    }
    atomic_write_json(state_dir / "gate3_archive_audit.json", audit)
    return (0 if not errors else 2), {"audit": audit, "report": rebuilt, "progress": progress}


def print_final_summary(status: str, progress: Optional[dict], state_dir: Path,
                        audit: Optional[dict] = None, report: Optional[dict] = None,
                        pilot_row: Optional[dict] = None, restoration: Optional[dict] = None,
                        error: Optional[str] = None) -> None:
    rows = progress.get("candidate_rows", []) if progress else []
    completed = len(rows)
    planned = GREEDY_BUDGET + GREEDY_BUDGET * (N_STEPS - 1) * 2
    print("\n===== FINAL SUMMARY BEGIN =====")
    print("status=%s" % status)
    print("stage=Gate3 20-step greedy_vs_Beam2 pilot")
    print("completed_steps=%s/%d" % (progress.get("completed_steps", 0) if progress else 0, N_STEPS))
    print("DONJON_committed_candidates=%d/%d" % (completed, planned))
    attempts = int(progress.get("donjon_invocation_attempts", completed)) if progress else 0
    retries = len(progress.get("recovered_failures", [])) if progress else 0
    print("DONJON_invocation_attempts=%d" % attempts)
    print("recovered_failed_attempts=%d" % retries)
    print("logical_budget_per_method=240")
    print("shared_root_evaluations=12")
    if pilot_row:
        print("pilot_candidate=%s" % pilot_row["proposal_id"])
        print("pilot_Keff=%.7f" % pilot_row["keff"])
        print("pilot_FORM_CHAN=%.4f" % pilot_row["form_chan"])
        print("pilot_FORM_BUND=%.4f" % pilot_row["form_bund"])
        print("pilot_checkpoint_sha256=%s" % pilot_row["checkpoint_sha256"])
    if report and report.get("complete"):
        g = report["greedy_trajectory"]
        b = report["beam2_trajectory"]
        d = report["beam2_minus_greedy"]
        print("greedy_joint_feasible=%d/20" % g["joint_feasible_steps_keff_le_1"])
        print("beam2_joint_feasible=%d/20" % b["joint_feasible_steps_keff_le_1"])
        print("delta_joint_feasible_beam_minus_greedy=%+d" % d["beam_minus_greedy_joint_feasible_steps"])
        print("greedy_strict_subcritical=%d/20" % g["strict_subcritical_joint_steps"])
        print("beam2_strict_subcritical=%d/20" % b["strict_subcritical_joint_steps"])
        print("greedy_first_Keff_gt_1=%s" % g["first_supercritical_step"])
        print("beam2_first_Keff_gt_1=%s" % b["first_supercritical_step"])
        print("greedy_mean_Keff=%.7f max_Keff=%.7f" % (g["mean_keff"], g["max_keff"]))
        print("beam2_mean_Keff=%.7f max_Keff=%.7f" % (b["mean_keff"], b["max_keff"]))
        print("greedy_mean_FORM_CHAN=%.4f max_FORM_CHAN=%.4f" % (g["mean_form_chan"], g["max_form_chan"]))
        print("beam2_mean_FORM_CHAN=%.4f max_FORM_CHAN=%.4f" % (b["mean_form_chan"], b["max_form_chan"]))
        print("greedy_mean_FORM_BUND=%.4f max_PMAX_CHAN=%.3f kW max_PMAX_BUND=%.3f kW" %
              (g["mean_form_bund"], g["max_pmax_chan_kw"], g["max_pmax_bund_kw"]))
        print("beam2_mean_FORM_BUND=%.4f max_PMAX_CHAN=%.3f kW max_PMAX_BUND=%.3f kW" %
              (b["mean_form_bund"], b["max_pmax_chan_kw"], b["max_pmax_bund_kw"]))
        print("primary_endpoint_result=%s" % report["primary_endpoint_result"])
        gc = report["greedy_candidate_pool"]
        bc = report["beam2_candidate_pool"]
        print("greedy_candidate_pool_joint=%d/240 strict=%d/240 mean_Keff=%.7f" %
              (gc["joint_feasible_keff_le_1"], gc["strict_subcritical_joint"], gc["mean_keff"]))
        print("beam2_candidate_pool_joint=%d/240 strict=%d/240 mean_Keff=%.7f" %
              (bc["joint_feasible_keff_le_1"], bc["strict_subcritical_joint"], bc["mean_keff"]))
    if audit:
        print("archive_audit=%s" % ("PASS" if audit.get("complete") else "FAIL"))
        print("checkpoint_verified=%s" % audit.get("checkpoint_files_verified"))
        print("burn_vectors_verified=%s" % audit.get("burn_vector_files_verified"))
        print("raw_output_pairs_verified=%s" % audit.get("raw_output_pairs_verified"))
    if restoration is not None:
        restoration_ok = (len(restoration) == 6 and
                          all(v in ("PASS", "restored-absent") for v in restoration.values()))
        print("working_file_restoration=%s" % ("PASS" if restoration_ok else "FAIL"))
    elif audit:
        print("working_file_restoration=%s" % ("PASS" if audit.get("working_file_restoration_pass") else "FAIL"))
    else:
        print("working_file_restoration=NOT_RUN")
    print("state_dir=%s" % state_dir)
    if error:
        print("error=%s" % error.replace("\n", " | ")[:1200])
    if status == "PASS":
        print("next_action=send this FINAL SUMMARY; no further DONJON gate is planned")
    elif status == "PILOT_PASS":
        print("next_action=after pilot review, run stage9_gate3_beam2_pilot.py --run")
    elif status == "DRY_RUN_PASS":
        print("next_action=run --pilot-only for one DONJON candidate")
    else:
        print("next_action=send this FINAL SUMMARY and the failure file/log named above")
    print("===== FINAL SUMMARY END =====")
    print("COPY THE FINAL SUMMARY ABOVE TO CHATGPT")


def self_test() -> None:
    # Pure-Python/NumPy tests: no DONJON process, no root files changed.
    assert s6.criticality_rank({"keff": 0.9999, "ppf": 1.3999}) > s6.criticality_rank({"keff": 1.0001, "ppf": 1.3999})
    assert s6.criticality_rank({"keff": 0.9999, "ppf": 1.3999}) > s6.criticality_rank({"keff": 0.9999, "ppf": 1.4000})
    assert derived_node_seed(123, "ROOT", 2) == 123
    assert derived_node_seed(123, "NODE_A", 2) == derived_node_seed(123, "NODE_A", 2)
    assert derived_node_seed(123, "NODE_A", 2) != derived_node_seed(123, "NODE_B", 2)
    synthetic = np.linspace(1.0, 2.0, s6.NTOT, dtype=np.float64)
    constants = {
        "MEAN": np.zeros(20).tolist(), "SCALE": np.ones(20).tolist(),
        "COEF_K": np.linspace(-1e-4, 1e-4, 20).tolist(),
        "COEF_P": np.linspace(1e-4, -1e-4, 20).tolist(), "B": [0.995, 1.3],
    }
    last = [-999] * s6.NCH
    heat, signs, order, pool, combos, hot4, cool = s6.build_dynamic_pool(synthetic, last, 1, 123)
    proposals = s6.make_proposals(synthetic, ["A%02d" % i for i in range(s6.NCH)],
                                  constants, combos, hot4, cool, 12, 123, 1)
    assert len(proposals) == 12
    assert len({tuple(x["combo"]) for x in proposals}) == 12
    assert all(len(x["combo"]) == 4 and len(set(x["combo"])) == 4 for x in proposals)

    # Synthetic branch-graph test: exercise the exact 12 -> (12 greedy + 6+6 beam)
    # job planner, parent-state restoration metadata, and depth/path reconstruction.
    import tempfile
    fake_exp = SimpleNamespace(
        channels=["C%03d" % i for i in range(s6.NCH)],
        constants=constants,
        initial_burn=synthetic.copy(),
    )
    with tempfile.TemporaryDirectory(prefix="gate3-selftest-") as temp_name:
        temp_dir = Path(temp_name)
        reg0 = {"ROOT": root_node(fake_exp)}
        root_jobs = make_jobs_for_step(fake_exp, reg0, 1, ["ROOT"], ["ROOT"], 2026)
        assert len(root_jobs) == 12 and {j["arm"] for j in root_jobs} == {"shared"}

        def materialize_test_rows(jobs, step):
            made = []
            for n, job in enumerate(jobs, start=1):
                paths = artifact_paths(temp_dir, job)
                checkpoint = ("TEST-FMAP-%03d-" % step + job["proposal_id"]).encode("ascii")
                burn = synthetic + (step * 100 + n) * 1e-8
                burn_raw = burn.astype("<f8", copy=False).tobytes(order="C")
                atomic_write_bytes(paths["checkpoint"], checkpoint)
                atomic_write_bytes(paths["burn"], burn_raw)
                child_id = "N" + sha256_bytes((job["proposal_id"] + sha256_bytes(checkpoint)).encode())[:20]
                row = dict(job)
                row.update({
                    "child_node_id": child_id,
                    "checkpoint_sha256": sha256_bytes(checkpoint),
                    "checkpoint_bytes": len(checkpoint),
                    "burn_vector_sha256": sha256_bytes(burn_raw),
                    "burn_vector_bytes": len(burn_raw),
                    "checkpoint_file": str(paths["checkpoint"].relative_to(temp_dir)),
                    "burn_vector_file": str(paths["burn"].relative_to(temp_dir)),
                    "keff": 0.99950 + 0.00001 * (n % 12),
                    "form_chan": 1.3300 + 0.0010 * (n % 12),
                    "form_bund": 1.98,
                    "pmax_chan_kw": 7200.0,
                    "pmax_bund_kw": 890.0,
                })
                made.append(row)
            return made

        rows1 = materialize_test_rows(root_jobs, 1)
        reg1 = build_node_registry(fake_exp, temp_dir, rows1)
        gf, bf = child_frontiers_for_step(1, rows1)
        assert len(gf) == 1 and len(bf) == 2 and gf[0] == bf[0]
        step2_jobs = make_jobs_for_step(fake_exp, reg1, 2, gf, bf, 2026)
        assert len(step2_jobs) == 24
        assert sum(j["arm"] == "greedy" for j in step2_jobs) == 12
        assert sum(j["arm"] == "beam" for j in step2_jobs) == 12
        assert {j["parent_node_id"] for j in step2_jobs if j["arm"] == "greedy"} == {gf[0]}
        assert {j["parent_node_id"] for j in step2_jobs if j["arm"] == "beam"} == set(bf)
        assert all(sum(j["parent_node_id"] == node for j in step2_jobs if j["arm"] == "beam") == 6 for node in bf)
        assert make_jobs_for_step(fake_exp, reg1, 2, gf, bf, 2026) == step2_jobs

        rows2 = materialize_test_rows(step2_jobs, 2)
        reg2 = build_node_registry(fake_exp, temp_dir, rows1 + rows2)
        assert len(reg2) == 1 + 12 + 24
        assert all(reg2[r["child_node_id"]]["depth"] == 2 for r in rows2)
        assert all(len(reg2[r["child_node_id"]]["path"]) == 2 for r in rows2)
        gf2, bf2 = child_frontiers_for_step(2, rows2)
        assert len(gf2) == 1 and len(bf2) == 2
        assert len(make_jobs_for_step(fake_exp, reg2, 3, gf2, bf2, 2026)) == 24

    test_log = "AUDIT FORM-CHAN: 1.328619e+00\nAUDIT PMAX-CHAN: 7.207303e+03"
    assert abs(parse_audit_field(test_log, "FORM-CHAN") - 1.328619) < 1e-12
    assert abs(parse_audit_field(test_log, "PMAX-CHAN") - 7207.303) < 1e-9
    assert 5.0000000005e-5 <= FORM_CHAN_MAPPING_TOLERANCE + FORM_CHAN_ROUNDING_EPSILON
    assert 5.0002e-5 > FORM_CHAN_MAPPING_TOLERANCE + FORM_CHAN_ROUNDING_EPSILON
    assert parse_audit_field(test_log, "FORM-BUND") is None
    dummy_path = [{"step": i, "keff": 0.9998 + i * 1e-5, "form_chan": 1.33,
                   "form_bund": 1.98, "pmax_chan_kw": 7200.0, "pmax_bund_kw": 890.0}
                  for i in range(1, N_STEPS + 1)]
    m = path_metrics(dummy_path)
    assert m["steps"] == 20 and m["joint_feasible_steps_keff_le_1"] == 20
    assert m["first_supercritical_step"] is None
    print("SELF-TEST PASS: Stage-6 proposal generator, unique 12-action root pool, deterministic branch seeds,")
    print("               12 -> (12 greedy + 6+6 Beam-2) branching, parent/depth/path reconstruction,")
    print("               criticality ordering, four-field metric parser, and 20-step trajectory metrics.")
    print("               No DONJON calls were made.")


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Gate-3 equal-budget 20-step greedy vs Beam-2 pilot")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--self-test-only", action="store_true", help="pure software tests; no DONJON calls")
    mode.add_argument("--dry-run", action="store_true", help="validate inputs and proposal budgets; no DONJON calls")
    mode.add_argument("--pilot-only", action="store_true", help="run one DONJON candidate; resumable and counted in final budget")
    mode.add_argument("--run", action="store_true", help="run/resume the complete 20-step equal-budget pilot")
    mode.add_argument("--audit-only", action="store_true", help="offline full archive/proposal/path integrity audit")
    parser.add_argument("--state-dir", default="stage9_gate3_beam2_state")
    parser.add_argument("--backup-dir", default="stage9_gate3_beam2_backup")
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--seed", type=int, default=PROPOSAL_SEED)
    args = parser.parse_args(argv)

    if args.self_test_only:
        self_test()
        return 0

    root = locate_root()
    if not root.is_dir():
        raise FileNotFoundError("DONJON root does not exist: %s" % root)
    exp = make_experiment(root, args.timeout, args.seed)
    patch_power_queries(exp)
    deck_lines = build_deck_check(exp)
    state_dir = Path(args.state_dir)
    if not state_dir.is_absolute():
        state_dir = root / state_dir
    backup_dir = Path(args.backup_dir)
    if not backup_dir.is_absolute():
        backup_dir = root / backup_dir
    if state_dir == backup_dir or state_dir in backup_dir.parents or backup_dir in state_dir.parents:
        raise RuntimeError("Gate-3 state and backup directories must be separate, non-nested paths")
    if state_dir == root or backup_dir == root:
        raise RuntimeError("Do not use the DONJON root itself as a Gate-3 state/backup directory")
    metadata = make_metadata(exp, args.seed, state_dir)

    if args.run:
        resolve_known_mapping_rounding_failure(state_dir, metadata)

    if args.dry_run:
        progress = load_or_create_progress(state_dir, metadata)
        registry = build_node_registry(exp, state_dir, progress["candidate_rows"])
        jobs = make_jobs_for_step(exp, registry, 1, ["ROOT"], ["ROOT"], args.seed)
        free_gib, required_gib = free_space_check(root, 468, pilot=False)
        print("GATE3 DRY-RUN PASS")
        print("Initial state SHA256=%s" % exp.base_state_sha256)
        print("Stage-6 runner SHA256=%s" % EXPECTED_STAGE6_SHA256)
        print("Steps=%d; model days=%d; fixed LZC" % (N_STEPS, N_STEPS * 2))
        print("Greedy logical budget=%d; Beam-2 logical budget=%d" %
              (GREEDY_BUDGET * N_STEPS, GREEDY_BUDGET * N_STEPS))
        print("Beam-2: step 1 shared root=12; steps 2..20 = 2 parents x 6 candidates")
        print("DONJON invocations planned=%d; shared root calls=12" % metadata["planned_donjon_invocations"])
        print("First-layer candidates=%d; deck lines=%d (<9999)" % (len(jobs), deck_lines))
        for job in jobs[:3]:
            print("  PREVIEW %s | %s %s | proxyK=%.7f" %
                  (job["proposal_id"], " ".join(job["channels"]),
                   " ".join("%+d" % d for d in job["directions"]), job["pred_keff"]))
        print("Disk free=%.2f GiB; conservative full-run reserve=%.2f GiB" % (free_gib, required_gib))
        print("DONJON calls made=0")
        print_final_summary("DRY_RUN_PASS", progress, state_dir)
        return 0

    progress = load_or_create_progress(state_dir, metadata)
    if args.pilot_only and int(progress.get("completed_evaluations", 0)) > 0:
        if int(progress.get("completed_steps", 0)) >= N_STEPS:
            print_final_summary("ALREADY_COMPLETE", progress, state_dir,
                                restoration=read_json(state_dir / "restoration.json")
                                if (state_dir / "restoration.json").is_file() else None,
                                error="The full Gate-3 run is already complete; use --audit-only.")
        else:
            print_final_summary("PILOT_ALREADY_DONE", progress, state_dir,
                                pilot_row=progress["candidate_rows"][0],
                                restoration=read_json(state_dir / "restoration.json")
                                if (state_dir / "restoration.json").is_file() else None,
                                error="A pilot candidate is already recorded; do not repeat --pilot-only. Proceed to --run after pilot review.")
        return 0

    if args.audit_only:
        status, result = audit_gate3_archive(exp, state_dir, metadata)
        report = result["report"]
        print_final_summary("PASS" if status == 0 else "FAIL", result["progress"], state_dir,
                            audit=result["audit"], report=report,
                            restoration=read_json(state_dir / "restoration.json"),
                            error=None if status == 0 else "; ".join(result["audit"]["errors"][:5]))
        return status

    remaining = max(0, int(metadata["planned_donjon_invocations"]) - len(progress["candidate_rows"]))
    free_gib, required_gib = free_space_check(root, remaining, pilot=args.pilot_only)
    if free_gib < required_gib:
        raise RuntimeError("Insufficient free disk space: %.2f GiB free; %.2f GiB required by Gate-3 preflight" %
                           (free_gib, required_gib))

    lock_path = root / ".stage9_gate3_run.lock"
    with lock_path.open("a+") as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("Another Gate-3 process holds the DONJON run lock") from exc
        status = run_gate3(exp, state_dir, backup_dir, metadata, args.pilot_only)

    progress = read_json(state_dir / "progress.json")
    restoration_path = state_dir / "restoration.json"
    restoration = read_json(restoration_path) if restoration_path.is_file() else {}
    pilot_row = progress["candidate_rows"][-1] if args.pilot_only and progress["candidate_rows"] else None
    if args.pilot_only:
        if int(progress.get("completed_steps", 0)) >= N_STEPS:
            print_final_summary("ALREADY_COMPLETE", progress, state_dir,
                                restoration=restoration,
                                error="The full Gate-3 run is already complete; use --audit-only.")
            return 0
        print_final_summary("PILOT_PASS" if status == 0 and pilot_row else "FAIL", progress,
                            state_dir, pilot_row=pilot_row, restoration=restoration,
                            error=None if status == 0 else "Gate-3 pilot stopped with failure; inspect progress.json/failure.json")
        return status

    if status != 0:
        print_final_summary("FAIL", progress, state_dir, restoration=restoration,
                            error="Gate-3 execution did not complete; inspect failure.json and raw failed output")
        return status
    audit_status, result = audit_gate3_archive(exp, state_dir, metadata)
    print_final_summary("PASS" if audit_status == 0 else "FAIL", result["progress"], state_dir,
                        audit=result["audit"], report=result["report"], restoration=restoration,
                        error=None if audit_status == 0 else "; ".join(result["audit"]["errors"][:5]))
    return audit_status


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\n===== FINAL SUMMARY BEGIN =====", file=sys.stderr)
        print("status=INTERRUPTED", file=sys.stderr)
        print("stage=Gate3 20-step greedy_vs_Beam2 pilot", file=sys.stderr)
        print("state_dir=stage9_gate3_beam2_state", file=sys.stderr)
        print("backup_dir=stage9_gate3_beam2_backup", file=sys.stderr)
        print("next_action=preserve both directories; rerun --run to restore from backup and resume", file=sys.stderr)
        print("===== FINAL SUMMARY END =====", file=sys.stderr)
        print("INTERRUPTED: the active run's finally handler attempted byte-for-byte restoration.",
              file=sys.stderr, flush=True)
        raise
    except Exception as exc:
        message = repr(exc).replace("\n", " | ")[:1600]
        print("\n===== FINAL SUMMARY BEGIN =====", file=sys.stderr)
        print("status=FAIL", file=sys.stderr)
        print("stage=Gate3 20-step greedy_vs_Beam2 pilot", file=sys.stderr)
        print("error=%s" % message, file=sys.stderr)
        print("state_dir=stage9_gate3_beam2_state", file=sys.stderr)
        print("backup_dir=stage9_gate3_beam2_backup", file=sys.stderr)
        print("next_action=preserve state/backup directories and send this summary; do not delete or restart with a new state-dir", file=sys.stderr)
        print("===== FINAL SUMMARY END =====", file=sys.stderr)
        traceback.print_exc()
        raise
