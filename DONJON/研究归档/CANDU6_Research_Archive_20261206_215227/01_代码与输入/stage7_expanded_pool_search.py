#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 7 / Round 3: paired expanded-pool dynamic CANDU-6 search.

This runner deliberately holds the Stage 6 physical model, initial state,
objective, branch mechanics and first six candidate proposals fixed. Per step
it re-evaluates those six baseline proposals, then adds six proposals drawn
from a wider top-60-channel pool (lower heat threshold, state-derived signs).
Every candidate starts from the same parent full-FMAP checkpoint. DONJON is the
only source of Keff/PPF and next-state FMAP data.

No PPF proxy is used as a feasibility filter. The legacy v16 Ridge score is
used only to prioritize Keff exploration; PPF predictions remain diagnostic.

Default: 180 steps * 12 candidates = 2160 fresh DONJON calls.
Run from the DONJON root, next to stage6_criticality_closed_loop.py.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import shutil
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

try:
    import stage6_criticality_closed_loop as s6
except ImportError as exc:
    raise SystemExit(
        "Missing stage6_criticality_closed_loop.py. Keep the verified Stage 6 runner "
        "in the same directory as this Stage 7 runner."
    ) from exc

STAGE = "stage7-expanded-pool-round3-final-v2"
WIDE_POOL_SIZE = 60
WIDE_HEAT_RATIO = 0.60
WIDE_SAMPLE_TARGET = 6000
WIDE_SAMPLE_ATTEMPTS = 250000
CORE_BUDGET = 6
WIDE_BUDGET = 6
TOTAL_BUDGET = CORE_BUDGET + WIDE_BUDGET
EXPECTED_STAGE6_RUNNER_SHA256 = "615998f651f5143cd493e278ab7cf8dd07c93a61c793ac7339dc207be9027edd"


def _score_candidates(values: np.ndarray, combos, constants):
    out = []
    for combo in combos:
        pk, pp = s6.predict_v16(values, combo, constants)
        out.append({"combo": tuple(combo), "pred_keff": float(pk), "pred_ppf": float(pp)})
    return out


def make_stage7_proposals(values: np.ndarray, channels: Sequence[str], constants: dict,
                          core_combos, hot4, cool_window, last_used: Sequence[int],
                          budget: int, seed: int, step: int) -> List[dict]:
    """Return six Stage-6-identical proposals plus six new top-60 proposals."""
    if budget != TOTAL_BUDGET:
        raise ValueError("Stage 7 paired design requires exactly %d candidates/step" % TOTAL_BUDGET)
    if len(last_used) != s6.NCH:
        raise ValueError("last_used must contain exactly 380 entries")

    core = s6.make_proposals(values, channels, constants, core_combos, hot4,
                             cool_window, CORE_BUDGET, seed, step)
    if len(core) != CORE_BUDGET:
        raise RuntimeError("Stage 7 needs six unique Stage 6 core proposals; got %d at step %d" %
                           (len(core), step))
    core_actions = {tuple(x["combo"]) for x in core}

    # Reconstruct the same state-derived channel heat and orientation used by Stage 6.
    a = np.asarray([values[(c - 1)::s6.NCH][4:12].mean()
                    for c in range(1, s6.NCH + 1)], dtype=np.float64)
    b = np.asarray([values[(c - 1)::s6.NCH][:8].mean()
                    for c in range(1, s6.NCH + 1)], dtype=np.float64)
    heat = np.maximum(a, b)
    order = [int(x) for x in np.argsort(-heat)]
    rank = {ch: pos for pos, ch in enumerate(order)}

    # Keep Stage 6's six actions unchanged as the paired control arm.
    # The treatment arm admits channels ranked 1..60 and a broader 0.60 heat-sum
    # threshold, while retaining the same four-channel action and ±8 direction rules.
    wide_pool = [i for i in order[:WIDE_POOL_SIZE]
                 if step - int(last_used[i]) > s6.COOLDOWN_STEPS]
    if len(wide_pool) < 7:
        wide_pool = order[:WIDE_POOL_SIZE]
    if len(wide_pool) < 4:
        raise RuntimeError("Wide candidate pool has fewer than four channels at step %d" % step)

    top4_sum = float(heat[order[:4]].sum())
    min_heat = WIDE_HEAT_RATIO * top4_sum
    rng = random.Random(seed * 3_000_017 + step * 271_003 + 7)
    wide_set = set()
    attempts = 0
    while len(wide_set) < WIDE_SAMPLE_TARGET and attempts < WIDE_SAMPLE_ATTEMPTS:
        attempts += 1
        combo = tuple(sorted(rng.sample(wide_pool, 4)))
        if combo in core_actions or not any(rank[i] >= 30 for i in combo):
            continue
        if float(heat[list(combo)].sum()) >= min_heat:
            wide_set.add(combo)

    # Do not silently relax the experimental domain if the intended treatment
    # arm cannot be generated; fail before any DONJON call instead.
    if len(wide_set) < WIDE_BUDGET:
        raise RuntimeError("Could not construct six unique expanded proposals at step %d; got %d" %
                           (step, len(wide_set)))

    wide_scored = _score_candidates(values, sorted(wide_set), constants)
    used = set(core_actions)
    extras: List[dict] = []

    def add_first(rows, source: str) -> bool:
        for row in rows:
            combo = tuple(row["combo"])
            if combo in used:
                continue
            item = dict(row)
            item["proposals"] = [source]
            extras.append(item)
            used.add(combo)
            return True
        return False

    by_high = sorted(wide_scored, key=lambda x: (-x["pred_keff"], x["combo"]))
    by_low = sorted(wide_scored, key=lambda x: (x["pred_keff"], x["combo"]))
    add_first(by_high, "wide-proxy-highK")
    add_first(by_low, "wide-proxy-lowK")

    band_31_45 = [x for x in wide_scored
                  if any(30 <= rank[i] <= 44 for i in x["combo"])]
    band_46_60 = [x for x in wide_scored
                  if any(45 <= rank[i] <= 59 for i in x["combo"])]
    add_first(sorted(band_31_45, key=lambda x: (x["pred_keff"], x["combo"])),
              "wide-rank31-45-lowK")
    add_first(sorted(band_46_60, key=lambda x: (x["pred_keff"], x["combo"])),
              "wide-rank46-60-lowK")

    # Fill remaining slots using a seeded random sample across the expanded set.
    random_rows = list(wide_scored)
    rng.shuffle(random_rows)
    random_source = 1
    for row in random_rows:
        if len(extras) >= WIDE_BUDGET:
            break
        combo = tuple(row["combo"])
        if combo in used:
            continue
        item = dict(row)
        item["proposals"] = ["wide-random-%d" % random_source]
        random_source += 1
        extras.append(item)
        used.add(combo)

    if len(extras) != WIDE_BUDGET:
        raise RuntimeError("Expanded proposal count %d/%d at step %d" %
                           (len(extras), WIDE_BUDGET, step))
    proposals = core + extras
    if len({tuple(x["combo"]) for x in proposals}) != TOTAL_BUDGET:
        raise RuntimeError("Duplicate proposal detected at step %d" % step)
    for item in proposals:
        combo = tuple(item["combo"])
        if len(combo) != 4 or len(set(combo)) != 4:
            raise RuntimeError("Invalid four-channel action at step %d: %s" % (step, combo))
        if any(i < 0 or i >= s6.NCH for i in combo):
            raise RuntimeError("Out-of-range channel index in step %d" % step)
    return proposals


class Stage7Experiment(s6.Stage6Experiment):
    def __init__(self, root: Path, args):
        super().__init__(root, args)
        stage6_path = Path(s6.__file__).resolve()
        stage6_sha = hashlib.sha256(stage6_path.read_bytes()).hexdigest()
        if stage6_sha != EXPECTED_STAGE6_RUNNER_SHA256:
            raise RuntimeError(
                "Stage 6 dependency SHA256 mismatch: expected %s, got %s. "
                "Restore the verified stage6_criticality_closed_loop.py before running Stage 7."
                % (EXPECTED_STAGE6_RUNNER_SHA256, stage6_sha)
            )
        if self.budget != TOTAL_BUDGET:
            raise ValueError("Stage 7 requires --budget %d to preserve the paired 6+6 design" % TOTAL_BUDGET)
        self.state_dir = Path(args.state_dir)
        if not self.state_dir.is_absolute():
            self.state_dir = self.root / self.state_dir
        self.state_dir = self.state_dir.resolve()
        self.progress_path = self.state_dir / "progress.json"
        self.output_json = self.state_dir / "stage7_round3_final_results.json"
        self.settings.update({
            "stage": STAGE,
            "candidate_strategy": "Stage6-identical-core6 + expanded-top60-treatment6",
            "wide_pool_size": WIDE_POOL_SIZE,
            "wide_heat_ratio": WIDE_HEAT_RATIO,
            "wide_sample_target": WIDE_SAMPLE_TARGET,
            "wide_sample_attempts": WIDE_SAMPLE_ATTEMPTS,
            "wide_heat_floor_ratio": WIDE_HEAT_RATIO,
            "core_budget": CORE_BUDGET,
            "wide_budget": WIDE_BUDGET,
            "total_budget": TOTAL_BUDGET,
            "same_parent_full_fmap_branching": True,
            "fixed_lzc": True,
        })

    def _candidate_cache_dir(self, step: int) -> Path:
        return self.state_dir / ("step_%03d_candidate_cache" % step)

    @staticmethod
    def _burn_bytes(values: np.ndarray) -> bytes:
        arr = np.asarray(values, dtype="<f8")
        if arr.shape != (s6.NTOT,) or not np.isfinite(arr).all():
            raise RuntimeError("Candidate BURN-INST vector must be a finite 4560-vector")
        return arr.tobytes(order="C")

    def _candidate_step_metadata(self, step: int, parent_checkpoint,
                                 burn: np.ndarray, last_used: Sequence[int],
                                 proposals: Sequence[dict], signs: np.ndarray) -> dict:
        parent_sha = (s6.sha256_bytes(parent_checkpoint) if parent_checkpoint
                      else self.base_state_sha256)
        burn_payload = self._burn_bytes(burn)
        last_used_payload = json.dumps([int(x) for x in last_used], separators=(",", ":")).encode("ascii")
        specs = []
        for candidate_id, proposal in enumerate(proposals, start=1):
            combo = tuple(int(x) for x in proposal["combo"])
            specs.append({
                "candidate_id": candidate_id,
                "arm": "core" if candidate_id <= CORE_BUDGET else "wide",
                "proposals": list(proposal["proposals"]),
                "combo_indices": list(combo),
                "channels": [self.channels[i] for i in combo],
                "directions": [int(signs[i]) for i in combo],
                "pred_keff": float(proposal["pred_keff"]),
                "pred_ppf": float(proposal["pred_ppf"]),
            })
        return {
            "schema": "stage7-step-candidate-cache-v1",
            "step": int(step),
            "parent_checkpoint_sha256": parent_sha,
            "current_burn_sha256": s6.sha256_bytes(burn_payload),
            "last_used_sha256": s6.sha256_bytes(last_used_payload),
            "candidate_specs": specs,
            "attempts": {},
        }

    def _load_candidate_cache(self, step_dir: Path, candidate_id: int,
                              expected_spec: dict, expected_parent_sha: str):
        stem = "candidate_%02d" % candidate_id
        meta_path = step_dir / (stem + ".json")
        checkpoint_path = step_dir / (stem + ".fmap")
        burn_path = step_dir / (stem + ".burn.f64")
        present = (meta_path.exists(), checkpoint_path.exists(), burn_path.exists())
        if not any(present):
            return None
        # If the commit marker is absent, the process may have stopped while
        # writing the candidate transaction. Remove only this incomplete item.
        if not all(present):
            if not meta_path.exists():
                checkpoint_path.unlink(missing_ok=True)
                burn_path.unlink(missing_ok=True)
                return None
            raise RuntimeError("Incomplete committed candidate cache for step %d candidate %d; preserve files for inspection" %
                               (step_dir.name, candidate_id))
        payload = json.loads(meta_path.read_text(encoding="utf-8"))
        if payload.get("schema") != "stage7-candidate-result-v1":
            raise RuntimeError("Unknown candidate-cache schema at %s" % meta_path)
        if payload.get("step") != int(step_dir.name.split("_")[1]) or payload.get("candidate_spec") != expected_spec:
            raise RuntimeError("Candidate cache identity mismatch at %s" % meta_path)
        if payload.get("parent_checkpoint_sha256") != expected_parent_sha:
            raise RuntimeError("Candidate cache parent-state mismatch at %s" % meta_path)
        checkpoint = checkpoint_path.read_bytes()
        burn_bytes = burn_path.read_bytes()
        if s6.sha256_bytes(checkpoint) != payload.get("checkpoint_sha256"):
            raise RuntimeError("Cached candidate FMAP SHA256 mismatch at %s" % checkpoint_path)
        if s6.sha256_bytes(burn_bytes) != payload.get("burn_sha256"):
            raise RuntimeError("Cached candidate BURN-INST SHA256 mismatch at %s" % burn_path)
        if len(burn_bytes) != s6.NTOT * 8:
            raise RuntimeError("Cached candidate BURN-INST byte length mismatch at %s" % burn_path)
        burn_vector = np.frombuffer(burn_bytes, dtype="<f8").astype(np.float64, copy=True)
        if burn_vector.shape != (s6.NTOT,) or not np.isfinite(burn_vector).all():
            raise RuntimeError("Cached candidate BURN-INST vector invalid at %s" % burn_path)
        row = payload.get("row")
        if not isinstance(row, dict) or row.get("candidate_id") != candidate_id:
            raise RuntimeError("Cached candidate row identity mismatch at %s" % meta_path)
        for key in ("keff", "ppf"):
            if key not in row or not math.isfinite(float(row[key])):
                raise RuntimeError("Cached candidate has invalid %s at %s" % (key, meta_path))
        if row.get("returncode") != 0:
            raise RuntimeError("Cached candidate return code is not zero at %s" % meta_path)
        row_expect = {
            "candidate_id": expected_spec["candidate_id"],
            "arm": expected_spec["arm"],
            "proposals": expected_spec["proposals"],
            "channels": expected_spec["channels"],
            "directions": expected_spec["directions"],
            "pred_keff": expected_spec["pred_keff"],
            "pred_ppf": expected_spec["pred_ppf"],
        }
        for key, value in row_expect.items():
            if row.get(key) != value:
                raise RuntimeError("Cached candidate row differs from deterministic proposal for %s at %s" %
                                   (key, meta_path))
        if row.get("checkpoint_sha256") != payload.get("checkpoint_sha256"):
            raise RuntimeError("Cached row/checkpoint SHA disagreement at %s" % meta_path)
        if int(row.get("checkpoint_bytes", -1)) != len(checkpoint):
            raise RuntimeError("Cached row/checkpoint byte-count disagreement at %s" % meta_path)
        if row.get("class") != s6.classify(float(row["keff"]), float(row["ppf"])):
            raise RuntimeError("Cached candidate class does not match DONJON metrics at %s" % meta_path)
        return {"row": row, "burn": burn_vector, "checkpoint": checkpoint}

    def _save_candidate_cache(self, step_dir: Path, step: int, expected_spec: dict,
                              parent_sha: str, result: dict, row: dict) -> dict:
        stem = "candidate_%02d" % int(expected_spec["candidate_id"])
        meta_path = step_dir / (stem + ".json")
        checkpoint_path = step_dir / (stem + ".fmap")
        burn_path = step_dir / (stem + ".burn.f64")
        checkpoint = result["checkpoint"]
        burn_bytes = self._burn_bytes(result["burn"])
        s6.atomic_write_bytes(checkpoint_path, checkpoint)
        s6.atomic_write_bytes(burn_path, burn_bytes)
        payload = {
            "schema": "stage7-candidate-result-v1",
            "step": int(step),
            "candidate_spec": expected_spec,
            "parent_checkpoint_sha256": parent_sha,
            "checkpoint_sha256": s6.sha256_bytes(checkpoint),
            "burn_sha256": s6.sha256_bytes(burn_bytes),
            "row": row,
        }
        # JSON is the commit marker and is written last.
        s6.atomic_write_json(meta_path, payload)
        return {"row": row, "burn": np.asarray(result["burn"], dtype=np.float64),
                "checkpoint": checkpoint}

    def _clean_committed_candidate_caches(self, completed_steps: int) -> None:
        for path in self.state_dir.glob("step_*_candidate_cache"):
            try:
                step = int(path.name.split("_")[1])
            except (ValueError, IndexError):
                continue
            if step <= completed_steps:
                shutil.rmtree(path, ignore_errors=True)

    def _load_progress(self):
        if not self.progress_path.exists():
            leftovers = list(self.state_dir.glob("fmap_step_*.bin"))
            if leftovers:
                raise RuntimeError("Found orphaned Stage 7 checkpoint without progress.json; inspect before restart")
            return {
                "schema": STAGE,
                "settings": self.settings,
                "base_state_sha256": self.base_state_sha256,
                "v16_source_sha256": self.v16_source_sha256,
                "v16_blob_sha1": self.v16_blob_sha1,
                "v16_csv_sha256": self.v16_csv_sha256,
                "v16_csv_blob_sha1": self.v16_csv_blob_sha1,
                "completed_steps": 0,
                "donjon_invocation_attempts": 0,
                "current_burn": self.initial_burn.tolist(),
                "last_used": [-999] * s6.NCH,
                "steps_data": [],
                "checkpoint_file": None,
                "checkpoint_sha256": None,
            }, None
        data = json.loads(self.progress_path.read_text(encoding="utf-8"))
        expected = {
            "schema": STAGE,
            "settings": self.settings,
            "base_state_sha256": self.base_state_sha256,
            "v16_source_sha256": self.v16_source_sha256,
            "v16_blob_sha1": self.v16_blob_sha1,
            "v16_csv_sha256": self.v16_csv_sha256,
            "v16_csv_blob_sha1": self.v16_csv_blob_sha1,
        }
        for key, value in expected.items():
            if data.get(key) != value:
                raise RuntimeError("Stage 7 resume metadata mismatch for %s; use a different --state-dir or explicit --fresh" % key)
        completed = int(data.get("completed_steps", -1))
        if not (0 <= completed <= self.max_steps):
            raise RuntimeError("Invalid Stage 7 completed_steps")
        if len(data.get("steps_data", [])) != completed:
            raise RuntimeError("Stage 7 progress ledger length does not match completed_steps")
        parent = None
        if completed:
            cp_path = self.state_dir / str(data.get("checkpoint_file"))
            if not cp_path.is_file():
                raise FileNotFoundError("Missing persisted Stage 7 FMAP checkpoint: %s" % cp_path)
            parent = cp_path.read_bytes()
            if s6.sha256_bytes(parent) != data.get("checkpoint_sha256"):
                raise RuntimeError("Stage 7 FMAP checkpoint SHA256 mismatch")
        return data, parent

    def _run_search(self):
        progress, parent_checkpoint = self._load_progress()
        completed = int(progress["completed_steps"])
        self._clean_committed_candidate_caches(completed)
        progress.setdefault("donjon_invocation_attempts", 0)
        if completed == self.max_steps:
            print("RESUME: Stage 7 is already complete; regenerating report from saved progress.", flush=True)
            self.write_final_results(progress)
            return
        burn = np.asarray(progress["current_burn"], dtype=np.float64)
        if burn.shape != (s6.NTOT,) or not np.isfinite(burn).all():
            raise RuntimeError("Persisted Stage 7 current_burn is invalid")
        last_used = [int(x) for x in progress["last_used"]]
        if len(last_used) != s6.NCH:
            raise RuntimeError("Persisted Stage 7 last_used vector must have 380 entries")

        print("========== Stage 7 / Round 3: paired expanded-pool dynamic search ==========")
        print("DONJON root=%s" % self.root)
        print("Initial state SHA256=%s" % self.base_state_sha256)
        print("v16 source blob=%s; v16 CSV blob=%s" % (self.v16_blob_sha1, self.v16_csv_blob_sha1))
        print("Physics: fixed LZC; per step 0.8 DAY -> 4-channel REFUEL -> 1.2 DAY; 180 steps/360 days.")
        print("Paired budget: Core 6 = Stage 6 top-30 / 0.72 heat rule; Wide 6 = top-60 / %.2f heat rule with at least one rank-31..60 channel." % WIDE_HEAT_RATIO)
        print("Interpretation: Wide is a combined expansion package (pool width + heat floor), not a pure top-60-only ablation.")
        print("Committed-result budget: %d candidates/step; target %d committed candidates. One DONJON invocation per candidate if no failures/retries." %
              (TOTAL_BUDGET, self.max_steps * TOTAL_BUDGET))
        print("Selection: PPF<=%.4f first; then Keff<=1 and maximize from below. No PPF proxy feasibility filter." %
              s6.PPF_FEASIBLE_MAX)
        print("Resume: completed_steps=%d/%d" % (completed, self.max_steps), flush=True)

        for step in range(completed + 1, self.max_steps + 1):
            heat, signs, order, pool, combos, hot4, cool_window = s6.build_dynamic_pool(
                burn, last_used, step, self.seed)
            proposals = make_stage7_proposals(burn, self.channels, self.constants,
                                              combos, hot4, cool_window, last_used,
                                              self.budget, self.seed, step)
            parent = parent_checkpoint
            parent_sha = (s6.sha256_bytes(parent) if parent else self.base_state_sha256)
            step_cache_dir = self._candidate_cache_dir(step)
            step_cache_dir.mkdir(parents=True, exist_ok=True)
            step_meta_path = step_cache_dir / "step_meta.json"
            expected_meta = self._candidate_step_metadata(step, parent, burn, last_used,
                                                          proposals, signs)
            if step_meta_path.exists():
                saved_meta = json.loads(step_meta_path.read_text(encoding="utf-8"))
                for key in ("schema", "step", "parent_checkpoint_sha256",
                            "current_burn_sha256", "last_used_sha256", "candidate_specs"):
                    if saved_meta.get(key) != expected_meta.get(key):
                        raise RuntimeError("In-progress candidate cache mismatch at step %d for %s" %
                                           (step, key))
                expected_meta["attempts"] = saved_meta.get("attempts", {})
            elif any(step_cache_dir.iterdir()):
                raise RuntimeError("In-progress candidate cache has files but no step_meta.json: %s" %
                                   step_cache_dir)
            s6.atomic_write_json(step_meta_path, expected_meta)

            evaluated = []
            winner_full = None
            print("\nSTEP %03d/%03d day=%d | core_pool=%d core_combos=%d | candidates=%d (6+6)" %
                  (step, self.max_steps, step * 2, len(pool), len(combos), len(proposals)), flush=True)
            for candidate_id, proposal in enumerate(proposals, start=1):
                spec = expected_meta["candidate_specs"][candidate_id - 1]
                cached = self._load_candidate_cache(step_cache_dir, candidate_id, spec, parent_sha)
                if cached is not None:
                    cached_row = cached["row"]
                    print("  cand %02d %-26s CACHED-COMMITTED K=%.7f PPF=%.4f" %
                          (candidate_id, "+".join(cached_row["proposals"]),
                           cached_row["keff"], cached_row["ppf"]), flush=True)
                    candidate_full = cached
                    row = cached_row
                else:
                    action = list(zip(spec["channels"], spec["directions"]))
                    attempts = dict(expected_meta.get("attempts", {}))
                    attempts[str(candidate_id)] = int(attempts.get(str(candidate_id), 0)) + 1
                    expected_meta["attempts"] = attempts
                    s6.atomic_write_json(step_meta_path, expected_meta)
                    result = self.run_candidate(step, action, parent, candidate_id)
                    row = {
                        "candidate_id": candidate_id,
                        "arm": spec["arm"],
                        "proposals": list(spec["proposals"]),
                        "channels": result["channels"],
                        "directions": result["directions"],
                        "pred_keff": float(spec["pred_keff"]),
                        "pred_ppf": float(spec["pred_ppf"]),
                        "keff": result["keff"],
                        "ppf": result["ppf"],
                        "class": result["class"],
                        "seconds": result["seconds"],
                        "returncode": result["returncode"],
                        "checkpoint_bytes": result["checkpoint_bytes"],
                        "checkpoint_sha256": result["checkpoint_sha256"],
                    }
                    candidate_full = self._save_candidate_cache(step_cache_dir, step, spec,
                                                                parent_sha, result, row)
                    self.out_path.unlink(missing_ok=True)
                    self.in_path.unlink(missing_ok=True)
                    print("  cand %02d %-26s K=%.7f PPF=%.4f %-30s | %s" %
                          (candidate_id, "+".join(row["proposals"]), row["keff"], row["ppf"],
                           row["class"], " ".join(row["channels"])), flush=True)
                evaluated.append(row)
                if winner_full is None or s6.criticality_rank(row) > s6.criticality_rank(winner_full["row"]):
                    winner_full = {"row": row, "burn": candidate_full["burn"],
                                   "checkpoint": candidate_full["checkpoint"]}
            if winner_full is None:
                raise RuntimeError("No Stage 7 candidate completed at step %d" % step)
            selected_row = winner_full["row"]
            progress["donjon_invocation_attempts"] = int(progress.get("donjon_invocation_attempts", 0)) + \
                sum(int(x) for x in expected_meta.get("attempts", {}).values())
            self._persist_step(progress, step, winner_full, evaluated)
            shutil.rmtree(step_cache_dir, ignore_errors=True)
            parent_checkpoint = winner_full["checkpoint"]
            burn = winner_full["burn"]
            last_used = [int(x) for x in progress["last_used"]]
            joint = sum(1 for r in evaluated if r["ppf"] <= s6.PPF_FEASIBLE_MAX and r["keff"] <= s6.KEFF_LIMIT)
            core_joint = sum(1 for r in evaluated if r["arm"] == "core" and r["ppf"] <= s6.PPF_FEASIBLE_MAX and r["keff"] <= s6.KEFF_LIMIT)
            wide_joint = sum(1 for r in evaluated if r["arm"] == "wide" and r["ppf"] <= s6.PPF_FEASIBLE_MAX and r["keff"] <= s6.KEFF_LIMIT)
            print("SELECT step=%03d day=%3d K=%.7f PPF=%.4f class=%s joint=%d/12 (core=%d wide=%d) arm=%s actions=%s" %
                  (step, step * 2, selected_row["keff"], selected_row["ppf"], selected_row["class"],
                   joint, core_joint, wide_joint, selected_row["arm"],
                   " ".join(selected_row["channels"])), flush=True)
            if step == min(3, self.max_steps):
                print("LIVE DONJON SMOKE CHECK PASS after %d steps: 6+6 proposal generation, full-FMAP branch import/export and metric parsing completed. This is not a Native-vs-Restart equivalence proof." % step, flush=True)

        self.write_final_results(progress)

    def build_summary(self, result: dict) -> dict:
        summary = super().build_summary(result)
        core_joint_steps = 0
        wide_joint_steps = 0
        wide_only_recovery_steps = 0
        selected_from_wide = 0
        wide_rank_wins = 0
        core_joint_total = 0
        wide_joint_total = 0
        for item in result["steps_data"]:
            rows = item["candidate_rows"]
            core = [r for r in rows if r.get("arm") == "core"]
            wide = [r for r in rows if r.get("arm") == "wide"]
            core_joint = [r for r in core if r["ppf"] <= s6.PPF_FEASIBLE_MAX and r["keff"] <= s6.KEFF_LIMIT]
            wide_joint = [r for r in wide if r["ppf"] <= s6.PPF_FEASIBLE_MAX and r["keff"] <= s6.KEFF_LIMIT]
            core_joint_total += len(core_joint)
            wide_joint_total += len(wide_joint)
            core_joint_steps += bool(core_joint)
            wide_joint_steps += bool(wide_joint)
            wide_only_recovery_steps += bool(wide_joint and not core_joint)
            selected_from_wide += item["selected"].get("arm") == "wide"
            if core and wide:
                core_best = max(core, key=s6.criticality_rank)
                wide_best = max(wide, key=s6.criticality_rank)
                wide_rank_wins += s6.criticality_rank(wide_best) > s6.criticality_rank(core_best)
        summary["paired_core_vs_wide"] = {
            "core_joint_candidate_total": int(core_joint_total),
            "wide_joint_candidate_total": int(wide_joint_total),
            "core_steps_with_at_least_one_joint_candidate": int(core_joint_steps),
            "wide_steps_with_at_least_one_joint_candidate": int(wide_joint_steps),
            "wide_only_joint_recovery_steps": int(wide_only_recovery_steps),
            "selected_from_wide_steps": int(selected_from_wide),
            "wide_best_ranked_better_than_core_steps": int(wide_rank_wins),
            "design": "paired on identical parent state each step; six Stage 6 core candidates vs six expanded candidates",
        }
        return summary

    def write_final_results(self, progress: dict):
        report = {
            "schema": STAGE,
            "settings": self.settings,
            "base_state_sha256": self.base_state_sha256,
            "v16_source_sha256": self.v16_source_sha256,
            "v16_blob_sha1": self.v16_blob_sha1,
            "v16_csv_sha256": self.v16_csv_sha256,
            "v16_csv_blob_sha1": self.v16_csv_blob_sha1,
            "completed_steps": int(progress["completed_steps"]),
            "donjon_invocation_attempts": int(progress.get("donjon_invocation_attempts", 0)),
            "steps_data": progress["steps_data"],
        }
        report["summary"] = self.build_summary(report)
        s6.atomic_write_json(self.output_json, report)
        s6.atomic_write_json(self.root / "stage7_round3_results.json", report)
        self.print_report(report)

    def print_report(self, report: dict):
        summary = report["summary"]
        trajectory = summary["trajectory"]
        baseline = summary["baseline_v16"]
        paired = summary["paired_core_vs_wide"]
        print("\n========== ROUND 3 FINAL SUMMARY ==========")
        print("Completed=%d/%d; committed candidate evaluations=%d; DONJON invocation attempts=%d." %
              (report["completed_steps"], self.max_steps, summary["candidate_row_count"],
               report.get("donjon_invocation_attempts", summary["candidate_row_count"])))
        print("v16 baseline: PPF-feasible=%d/180; joint Keff<=1=%d/180; meanK=%.7f; maxPPF=%.4f; first K>1=%s" %
              (baseline["ppf_feasible"], baseline["joint_feasible_keff_le_1"], baseline["mean_keff_all"],
               baseline["max_ppf"], str(baseline["first_supercritical_step"])))
        print("Round3 trajectory: PPF-feasible=%d/%d; PPF-infeasible=%d; joint-feasible=%d/%d; strict-subcritical=%d; supercritical-review=%d" %
              (trajectory["ppf_feasible"], trajectory["n"], trajectory["ppf_infeasible"],
               trajectory["joint_feasible_keff_le_1"], trajectory["n"], trajectory["strict_subcritical"],
               trajectory["ppf_feasible_supercritical"]))
        print("meanK(all)=%.7f meanPPF(all)=%.4f; maxK=%.7f maxPPF=%.4f; first K>1=%s; first PPF>%.4f=%s; longest joint streak=%d" %
              (trajectory["mean_keff_all"], trajectory["mean_ppf_all"], trajectory["max_keff"],
               trajectory["max_ppf"], str(trajectory["first_supercritical_step"]),
               s6.PPF_FEASIBLE_MAX, str(trajectory["first_ppf_infeasible_step"]),
               trajectory["consecutive_joint_feasible_max"]))
        print("Paired ablation: core joint candidate rows=%d; wide joint candidate rows=%d; core steps with any=%d; wide steps with any=%d; wide-only recovery=%d; selected wide=%d; wide beats core rank=%d" %
              (paired["core_joint_candidate_total"], paired["wide_joint_candidate_total"],
               paired["core_steps_with_at_least_one_joint_candidate"],
               paired["wide_steps_with_at_least_one_joint_candidate"],
               paired["wide_only_joint_recovery_steps"], paired["selected_from_wide_steps"],
               paired["wide_best_ranked_better_than_core_steps"]))
        k_corr = summary["mean_within_step_pred_keff_spearman"]
        p_corr = summary["mean_within_step_pred_ppf_spearman"]
        print("Within-step proxy Spearman: Keff=%s PPF=%s across %d step-wise comparisons" %
              ("NA" if k_corr is None else "%.4f" % k_corr,
               "NA" if p_corr is None else "%.4f" % p_corr,
               summary["within_step_correlation_n"]))
        print("Candidate source summary:")
        for source, stats in summary["candidate_source_summary"].items():
            print("  %-25s n=%d joint=%d PPFbad=%d meanK=%.7f meanPPF=%.4f" %
                  (source, stats.get("n", 0), stats.get("joint_feasible_keff_le_1", 0),
                   stats.get("ppf_infeasible", 0), stats.get("mean_keff_all", float("nan")),
                   stats.get("mean_ppf_all", float("nan"))))
        print("\nPAIR_LEDGER_BEGIN")
        print("step,day,core_n,core_joint,core_ppf_feasible,core_best_class,core_bestK,core_bestPPF,wide_n,wide_joint,wide_ppf_feasible,wide_best_class,wide_bestK,wide_bestPPF,selected_arm")
        for item in report["steps_data"]:
            rows = item["candidate_rows"]
            core = [r for r in rows if r.get("arm") == "core"]
            wide = [r for r in rows if r.get("arm") == "wide"]
            core_joint = [r for r in core if r["ppf"] <= s6.PPF_FEASIBLE_MAX and r["keff"] <= s6.KEFF_LIMIT]
            wide_joint = [r for r in wide if r["ppf"] <= s6.PPF_FEASIBLE_MAX and r["keff"] <= s6.KEFF_LIMIT]
            core_ppf = [r for r in core if r["ppf"] <= s6.PPF_FEASIBLE_MAX]
            wide_ppf = [r for r in wide if r["ppf"] <= s6.PPF_FEASIBLE_MAX]
            core_best = max(core, key=s6.criticality_rank) if core else None
            wide_best = max(wide, key=s6.criticality_rank) if wide else None
            selected_arm = item["selected"].get("arm", "unknown")
            print("%d,%d,%d,%d,%d,%s,%.7f,%.4f,%d,%d,%d,%s,%.7f,%.4f,%s" %
                  (item["step"], item["day"], len(core), len(core_joint), len(core_ppf),
                   core_best["class"] if core_best else "none",
                   core_best["keff"] if core_best else float("nan"),
                   core_best["ppf"] if core_best else float("nan"),
                   len(wide), len(wide_joint), len(wide_ppf),
                   wide_best["class"] if wide_best else "none",
                   wide_best["keff"] if wide_best else float("nan"),
                   wide_best["ppf"] if wide_best else float("nan"), selected_arm))
        print("PAIR_LEDGER_END")
        print("\nSTEP_LEDGER_BEGIN")
        print("step,day,Keff,PPF,class,joint_candidates,budget,selected_arm,channels,directions,proposals")
        for item in report["steps_data"]:
            row = item["selected"]
            print("%d,%d,%.7f,%.4f,%s,%d,%d,%s,%s,%s,%s" %
                  (item["step"], item["day"], row["keff"], row["ppf"], row["class"],
                   item["n_joint_feasible_candidates"], len(item["candidate_rows"]),
                   row.get("arm", "unknown"), "+".join(row["channels"]),
                   "/".join("%+d" % d for d in row["directions"]),
                   "+".join(row["proposals"])))
        print("STEP_LEDGER_END")
        print("Results JSON: %s" % self.output_json)
        print("Progress JSON: %s" % self.progress_path)
        completed = int(report.get("completed_steps", 0))
        print("Selected FMAP checkpoint: %s" %
              (self.state_dir / ("fmap_step_%03d.bin" % completed) if completed else "none"))
        print("RESTORE PASS is printed by the run wrapper only after original files are restored.")

    def self_test(self):
        # Verify the Stage 6 control arm and Stage 7 treatment arm without DONJON.
        values = np.asarray([100.0 + c * 0.7 + a * 2.0 + ((c * a) % 17) * 0.01
                             for c in range(s6.NCH) for a in range(12)], dtype=np.float64)
        channels = ["%s%02d" % (chr(ord("A") + i // 100), i % 100)
                    for i in range(s6.NCH)]
        constants = {
            "MEAN": [100.0] * 20,
            "SCALE": [100.0] * 20,
            "COEF_K": [0.001] * 20,
            "COEF_P": [0.001] * 20,
            "B": [0.99, 1.30],
        }
        last = [-999] * s6.NCH
        _, _, _, _, combos, hot4, cool = s6.build_dynamic_pool(values, last, 1, 20261205)
        proposals = make_stage7_proposals(values, channels, constants, combos, hot4, cool,
                                          last, TOTAL_BUDGET, 20261205, 1)
        assert len(proposals) == TOTAL_BUDGET
        assert len({tuple(x["combo"]) for x in proposals}) == TOTAL_BUDGET
        assert all(len(x["combo"]) == 4 and len(set(x["combo"])) == 4 for x in proposals)
        assert all(x["proposals"] for x in proposals)
        assert sum(1 for x in proposals if x["proposals"][0].startswith("wide-")) == WIDE_BUDGET
        assert all(max(x["combo"]) < s6.NCH for x in proposals)
        # The first six proposals must be byte-for-byte identical to Stage 6.
        core = s6.make_proposals(values, channels, constants, combos, hot4, cool,
                                 CORE_BUDGET, 20261205, 1)
        assert [(tuple(x["combo"]), x["proposals"]) for x in proposals[:CORE_BUDGET]] == \
               [(tuple(x["combo"]), x["proposals"]) for x in core]
        # Each treatment candidate must include at least one channel outside the top-30 rank pool.
        heat = np.maximum(
            np.asarray([values[(c - 1)::s6.NCH][4:12].mean() for c in range(1, s6.NCH + 1)]),
            np.asarray([values[(c - 1)::s6.NCH][:8].mean() for c in range(1, s6.NCH + 1)]),
        )
        order = [int(x) for x in np.argsort(-heat)]
        assert all(any(order.index(i) >= 30 for i in x["combo"]) for x in proposals[CORE_BUDGET:])
        print("SELF-TEST PASS: 6 Stage-6-identical control proposals + 6 unique top-60 treatment proposals; four-channel action legality; deterministic generation; no DONJON call.")

    def run(self):
        if self.args.self_test_only:
            self.self_test()
            return
        if self.args.report_only:
            if not self.output_json.is_file():
                raise FileNotFoundError("No Stage 7 results JSON at %s" % self.output_json)
            self.print_report(json.loads(self.output_json.read_text(encoding="utf-8")))
            return
        if self.args.dry_run:
            self.self_test()
            _, signs, _, _, combos, hot4, cool = s6.build_dynamic_pool(
                self.initial_burn, [-999] * s6.NCH, 1, self.seed)
            proposals = make_stage7_proposals(self.initial_burn, self.channels, self.constants,
                                              combos, hot4, cool, [-999] * s6.NCH,
                                              self.budget, self.seed, 1)
            sample_action = [(self.channels[i], int(signs[i]))
                             for i in proposals[0]["combo"]]
            deck = self.make_deck(1, sample_action)
            if len(deck.splitlines()) >= 9999:
                raise RuntimeError("DONJON deck instruction limit exceeded")
            print("DRY-RUN PASS: step1 paired candidates=%d (6+6); deck_lines=%d; no DONJON call executed." %
                  (len(proposals), len(deck.splitlines())))
            return
        self._state_dir_prepare()
        protected_paths = (self.setburn, self.deck_data, self.deck_root, self.result)
        protected = {p: s6.snapshot(p) for p in protected_paths}
        try:
            self._run_search()
        finally:
            self.in_path.unlink(missing_ok=True)
            self.out_path.unlink(missing_ok=True)
            restore_errors = []
            for path, payload in protected.items():
                try:
                    s6.restore(path, payload)
                except Exception as exc:
                    restore_errors.append("%s: %s" % (path, exc))
            if restore_errors:
                print("CRITICAL: failed to restore protected files:\n" + "\n".join(restore_errors), flush=True)
                raise RuntimeError("Stage 7 DONJON protected-file restoration failed")
            print("RESTORE PASS: SetBurnup.c2m, data/Candu6.x2m, root Candu6.x2m and original Candu6.result restored byte-for-byte.", flush=True)


def main(argv: Optional[Sequence[str]] = None):
    parser = argparse.ArgumentParser(description="Stage 7 paired expanded-pool dynamic DONJON search")
    parser.add_argument("--steps", type=int, default=180)
    parser.add_argument("--budget", type=int, default=TOTAL_BUDGET)
    parser.add_argument("--seed", type=int, default=20261205)
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--state-dir", default="stage7_round3_final_state")
    parser.add_argument("--fresh", action="store_true")
    parser.add_argument("--self-test-only", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--report-only", action="store_true")
    args = parser.parse_args(argv)
    root = s6.locate_root()
    experiment = Stage7Experiment(root, args)
    experiment.run()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("INTERRUPTED: protected DONJON files are restored by finally; completed steps remain resumable.", file=sys.stderr)
        raise
