#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Replay the exact 180 selected Round-3 actions through DONJON 5.0.12.

This is NOT a search and does NOT generate or rank new candidates. It replays
one already-selected action per step, in the original order, and saves every
replayed full FMAP checkpoint, 4560-value BURN-INST vector, and compressed raw
DONJON result. It compares Keff and the legacy MAX/AVG scalar (now mapped by
same-run evidence to DONJON FORM-CHAN) with the archived Round-3 selected row.

The script is resumable after ordinary interruption. All DONJON working files
are backed up and restored byte-for-byte on normal exit/error. The backup
folder is persistent for recovery after forced termination.

Run from the DONJON root:
  python3 -m py_compile replay_stage7_selected_trajectory.py stage6_criticality_closed_loop.py
  python3 -u replay_stage7_selected_trajectory.py --dry-run
  python3 -u replay_stage7_selected_trajectory.py

Exactly 180 DONJON calls are expected for a complete replay; no extra search
candidates are evaluated.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import os
import stat
import sys
import time
import traceback
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional

import stage6_criticality_closed_loop as s6

EXPECTED_STAGE6_SHA256 = "615998f651f5143cd493e278ab7cf8dd07c93a61c793ac7339dc207be9027edd"
EXPECTED_BASE_STATE_SHA256 = "5def67be80e094c4504e75cb7429dfbd317b954bbc6e9c1565d3d41ab3d7df52"
EXPECTED_V16_BLOB_SHA1 = "c3f6f30c271e4186006a34ebfbc860e60bd7674c"
EXPECTED_V16_CSV_BLOB_SHA1 = "efbd5d29d787a302ced70a7b68ebe04556b6472b"
KEFF_TOLERANCE = 5e-7
FORM_CHAN_TOLERANCE = 5e-5
SCHEMA = "stage7-selected-trajectory-replay-v1"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def atomic_write_json(path: Path, data: dict) -> None:
    payload = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")
    atomic_write_bytes(path, payload)


def atomic_write_text(path: Path, data: str) -> None:
    atomic_write_bytes(path, data.encode("utf-8", errors="replace"))


def read_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def resolve_results_path(root: Path, requested: Optional[str]) -> Path:
    if requested:
        path = Path(requested).expanduser()
        if not path.is_absolute():
            path = root / path
        if not path.is_file():
            raise FileNotFoundError(path)
        return path.resolve()
    options = [
        root / "stage7_round3_final_results.json",
        root / "stage7_round3_final_state" / "stage7_round3_final_results.json",
    ]
    for path in options:
        if path.is_file():
            return path.resolve()
    raise FileNotFoundError(
        "Cannot find stage7_round3_final_results.json in the DONJON root or "
        "stage7_round3_final_state/. Copy the archived Round-3 results JSON there."
    )


def validate_round3_results(data: dict, exp: s6.Stage6Experiment) -> list[dict]:
    if data.get("schema") != "stage7-expanded-pool-round3-final-v2":
        raise ValueError("Unexpected Round-3 results schema: %r" % data.get("schema"))
    if int(data.get("completed_steps", -1)) != 180:
        raise ValueError("Round-3 source must contain exactly 180 completed steps")
    steps = data.get("steps_data")
    if not isinstance(steps, list) or len(steps) != 180:
        raise ValueError("Round-3 source must contain exactly 180 steps_data rows")
    if data.get("base_state_sha256") != EXPECTED_BASE_STATE_SHA256:
        raise ValueError("Round-3 initial-state SHA256 differs from the pinned state")
    if data.get("v16_blob_sha1") != EXPECTED_V16_BLOB_SHA1:
        raise ValueError("Round-3 v16 source blob differs from the pinned source")
    if data.get("v16_csv_blob_sha1") != EXPECTED_V16_CSV_BLOB_SHA1:
        raise ValueError("Round-3 v16 CSV blob differs from the pinned baseline")
    if exp.base_state_sha256 != data.get("base_state_sha256"):
        raise ValueError("Local SetBurnup_orig.c2m SHA256 does not match Round-3 source")
    if exp.v16_blob_sha1 != data.get("v16_blob_sha1"):
        raise ValueError("Local v16 source does not match Round-3 source")
    if exp.v16_csv_blob_sha1 != data.get("v16_csv_blob_sha1"):
        raise ValueError("Local v16 CSV does not match Round-3 source")
    settings = data.get("settings", {})
    if settings.get("fixed_lzc") is not True:
        raise ValueError("Round-3 source does not declare fixed LZC")

    normalized: list[dict] = []
    for index, item in enumerate(steps, start=1):
        if int(item.get("step", -1)) != index or int(item.get("day", -1)) != index * 2:
            raise ValueError("Step/day sequence mismatch at row %d" % index)
        selected = item.get("selected")
        rows = item.get("candidate_rows")
        if not isinstance(selected, dict) or not isinstance(rows, list) or len(rows) != 12:
            raise ValueError("Invalid selected/candidate rows at step %d" % index)
        candidate = next((r for r in rows if r.get("candidate_id") == selected.get("candidate_id")
                          and r.get("arm") == selected.get("arm")), None)
        if candidate is None or candidate != selected:
            raise ValueError("Selected row does not exactly match candidate ledger at step %d" % index)
        channels = selected.get("channels")
        directions = selected.get("directions")
        if not isinstance(channels, list) or len(channels) != 4 or len(set(channels)) != 4:
            raise ValueError("Step %d does not contain four distinct channel names" % index)
        if not isinstance(directions, list) or len(directions) != 4 or any(int(d) not in (-8, 8) for d in directions):
            raise ValueError("Step %d has invalid refuelling directions" % index)
        if any(c not in exp.channels for c in channels):
            raise ValueError("Step %d contains a channel not present in channels_list.txt" % index)
        for key in ("keff", "ppf"):
            if key not in selected or not math.isfinite(float(selected[key])):
                raise ValueError("Step %d has invalid selected %s" % (index, key))
        if int(selected.get("returncode", -1)) != 0:
            raise ValueError("Archived selected candidate at step %d was not returncode 0" % index)
        if not re_full_sha256(selected.get("checkpoint_sha256")):
            raise ValueError("Archived selected candidate at step %d lacks checkpoint SHA256" % index)
        normalized.append({
            "step": index,
            "day": index * 2,
            "candidate_id": int(selected["candidate_id"]),
            "arm": selected.get("arm"),
            "channels": list(channels),
            "directions": [int(d) for d in directions],
            "expected_keff": float(selected["keff"]),
            "expected_form_chan": float(selected["ppf"]),
            "expected_checkpoint_sha256": selected["checkpoint_sha256"],
            "expected_checkpoint_bytes": int(selected.get("checkpoint_bytes", -1)),
        })
    return normalized


def re_full_sha256(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value.lower())


def make_experiment(root: Path, timeout: int) -> s6.Stage6Experiment:
    args = SimpleNamespace(
        steps=180,
        budget=6,
        seed=20261205,
        timeout=timeout,
        state_dir="stage7_round3_replay_state_unused_by_replay",
        fresh=False,
    )
    exp = s6.Stage6Experiment(root, args)
    actual_sha = sha256_bytes(Path(s6.__file__).resolve().read_bytes())
    if actual_sha != EXPECTED_STAGE6_SHA256:
        raise RuntimeError(
            "Stage-6 runner SHA256 mismatch: expected %s, got %s" %
            (EXPECTED_STAGE6_SHA256, actual_sha)
        )
    if not exp.rdonjon.is_file():
        raise FileNotFoundError("Missing DONJON executable: %s" % exp.rdonjon)
    return exp


def make_metadata(source_path: Path, source_hash: str, exp: s6.Stage6Experiment) -> dict:
    return {
        "schema": SCHEMA,
        "source_results_file": source_path.name,
        "source_results_sha256": source_hash,
        "stage6_runner_sha256": EXPECTED_STAGE6_SHA256,
        "initial_state_sha256": exp.base_state_sha256,
        "v16_blob_sha1": exp.v16_blob_sha1,
        "v16_csv_blob_sha1": exp.v16_csv_blob_sha1,
        "steps": 180,
        "model_days": 360,
        "decision_step_days": 2.0,
        "metric_mapping": "DONJON FORM-CHAN, confirmed against same-run CHANNEL-POWER FORM FACTOR MAX/AVG output",
        "keff_tolerance": KEFF_TOLERANCE,
        "form_chan_tolerance": FORM_CHAN_TOLERANCE,
    }


def backup_paths(exp: s6.Stage6Experiment, backup_dir: Path) -> dict[Path, Optional[tuple[bytes, int]]]:
    paths = [exp.setburn, exp.deck_data, exp.deck_root, exp.result, exp.in_path, exp.out_path]
    backup_dir.mkdir(parents=True, exist_ok=False)
    saved: dict[Path, Optional[tuple[bytes, int]]] = {}
    manifest = {"schema": "stage7-replay-backup-v1", "files": {}}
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
            manifest["files"][rel] = {
                "exists": True,
                "bytes": len(raw),
                "sha256": sha256_bytes(raw),
                "mode": mode,
                "backup_copy": str(dest.relative_to(backup_dir)),
            }
        else:
            saved[path] = None
            manifest["files"][rel] = {"exists": False}
    atomic_write_json(backup_dir / "manifest.json", manifest)
    return saved


def load_backup(exp: s6.Stage6Experiment, backup_dir: Path) -> dict[Path, Optional[tuple[bytes, int]]]:
    manifest_path = backup_dir / "manifest.json"
    if not manifest_path.is_file():
        raise RuntimeError("Replay backup exists but manifest.json is missing; inspect backup manually")
    manifest = read_json(manifest_path)
    if manifest.get("schema") != "stage7-replay-backup-v1":
        raise RuntimeError("Unexpected replay backup schema")
    saved: dict[Path, Optional[tuple[bytes, int]]] = {}
    for rel, item in manifest.get("files", {}).items():
        path = exp.root / rel
        if item.get("exists"):
            backup_path = backup_dir / item["backup_copy"]
            raw = backup_path.read_bytes()
            if sha256_bytes(raw) != item.get("sha256") or len(raw) != int(item.get("bytes", -1)):
                raise RuntimeError("Backup integrity failure for %s" % rel)
            saved[path] = (raw, int(item.get("mode", 0o644)))
        else:
            saved[path] = None
    required = {exp.setburn, exp.deck_data, exp.deck_root, exp.result, exp.in_path, exp.out_path}
    if set(saved) != required:
        raise RuntimeError("Replay backup file list is incomplete or does not match this DONJON root")
    return saved


def restore_paths(saved: dict[Path, Optional[tuple[bytes, int]]]) -> dict[str, str]:
    status: dict[str, str] = {}
    for path, item in saved.items():
        try:
            if item is None:
                path.unlink(missing_ok=True)
                status[str(path)] = "restored-absent"
            else:
                raw, mode = item
                atomic_write_bytes(path, raw)
                path.chmod(mode)
                status[str(path)] = "PASS" if sha256_bytes(path.read_bytes()) == sha256_bytes(raw) else "FAIL"
        except Exception as exc:
            status[str(path)] = "ERROR: %r" % exc
    return status


def load_progress(state_dir: Path, metadata: dict) -> tuple[dict, Optional[bytes]]:
    path = state_dir / "progress.json"
    if not path.exists():
        if state_dir.exists() and any(state_dir.iterdir()):
            raise RuntimeError("Replay state folder has files but no progress.json; preserve and inspect it")
        return {
            "schema": SCHEMA,
            "metadata": metadata,
            "completed_steps": 0,
            "steps_data": [],
            "last_checkpoint_file": None,
            "last_checkpoint_sha256": None,
            "failure": None,
        }, None
    data = read_json(path)
    if data.get("schema") != SCHEMA or data.get("metadata") != metadata:
        raise RuntimeError("Replay progress metadata mismatch; do not reuse this replay state with other inputs")
    completed = int(data.get("completed_steps", -1))
    if not (0 <= completed <= 180) or len(data.get("steps_data", [])) != completed:
        raise RuntimeError("Replay progress step count is invalid")
    parent = None
    if completed:
        filename = data.get("last_checkpoint_file")
        if not filename:
            raise RuntimeError("Replay progress has no final checkpoint filename")
        cp_path = state_dir / filename
        parent = cp_path.read_bytes()
        if sha256_bytes(parent) != data.get("last_checkpoint_sha256"):
            raise RuntimeError("Replay parent FMAP checkpoint SHA256 mismatch")
    return data, parent


def build_summary(progress: dict) -> dict:
    rows = progress.get("steps_data", [])
    return {
        "schema": "stage7-selected-trajectory-replay-summary-v1",
        "completed_steps": int(progress.get("completed_steps", 0)),
        "target_steps": 180,
        "model_days_completed": int(progress.get("completed_steps", 0)) * 2,
        "metric_match_steps": sum(bool(x.get("metrics_match")) for x in rows),
        "checkpoint_sha_exact_match_steps": sum(bool(x.get("checkpoint_sha_match")) for x in rows),
        "checkpoint_size_exact_match_steps": sum(bool(x.get("checkpoint_size_match")) for x in rows),
        "max_abs_keff_difference": max((float(x["keff_abs_diff"]) for x in rows), default=None),
        "max_abs_form_chan_difference": max((float(x["form_chan_abs_diff"]) for x in rows), default=None),
        "first_checkpoint_sha_mismatch_step": next((int(x["step"]) for x in rows if not x.get("checkpoint_sha_match")), None),
        "first_metric_mismatch_step": next((int(x["step"]) for x in rows if not x.get("metrics_match")), None),
        "failure": progress.get("failure"),
        "interpretation": (
            "A complete 180/180 metric match supports numerical replay of the archived selected path. "
            "Exact FMAP SHA matches provide stronger byte-level checkpoint evidence; SHA differences "
            "must be investigated even when printed metrics match. This replay is not a plant-safety validation."
        ),
    }


def save_outputs(state_dir: Path, progress: dict) -> None:
    atomic_write_json(state_dir / "progress.json", progress)
    atomic_write_json(state_dir / "stage7_round3_replay_results.json", {
        "schema": SCHEMA,
        "metadata": progress["metadata"],
        "completed_steps": progress["completed_steps"],
        "steps_data": progress["steps_data"],
        "failure": progress.get("failure"),
    })
    atomic_write_json(state_dir / "replay_summary.json", build_summary(progress))


def run_replay(root: Path, source_path: Path, timeout: int, state_dir: Path, backup_dir: Path) -> int:
    exp = make_experiment(root, timeout)
    source_bytes = source_path.read_bytes()
    source_hash = sha256_bytes(source_bytes)
    source_data = json.loads(source_bytes.decode("utf-8"))
    selected_steps = validate_round3_results(source_data, exp)
    metadata = make_metadata(source_path, source_hash, exp)

    state_dir.mkdir(parents=True, exist_ok=True)
    progress_file = state_dir / "progress.json"
    if progress_file.exists() and not backup_dir.exists():
        raise RuntimeError(
            "Replay progress exists but the persistent DONJON backup folder is missing. "
            "Do not resume until the original working files are recovered."
        )
    if backup_dir.exists():
        saved = load_backup(exp, backup_dir)
        # Recover original working files first, including after a forced termination.
        restore_status = restore_paths(saved)
        if any(v not in ("PASS", "restored-absent") for v in restore_status.values()):
            raise RuntimeError("Could not restore pre-replay DONJON files from persistent backup: %r" % restore_status)
    else:
        # Never back up an in-flight DONJON state as the recovery baseline.
        if exp.in_path.exists() or exp.out_path.exists():
            raise FileExistsError(
                "FMSCPTI or FMSCPTO already exists and no replay backup is available. "
                "Inspect the files before starting; do not overwrite them."
            )
        saved = backup_paths(exp, backup_dir)
    # If a prior process was forcibly terminated, its persistent backup is
    # restored above before checking these transient files.
    if exp.in_path.exists() or exp.out_path.exists():
        raise FileExistsError(
            "FMSCPTI or FMSCPTO still exists after recovery. Stop and inspect; no DONJON call was made."
        )
    progress, parent_checkpoint = load_progress(state_dir, metadata)
    completed = int(progress["completed_steps"])
    progress["failure"] = None
    save_outputs(state_dir, progress)

    real_subprocess_run = s6.subprocess.run
    active_step = None
    restore_status: dict[str, str] = {}
    try:
        for step in range(completed + 1, 181):
            active_step = step
            target = selected_steps[step - 1]
            action = list(zip(target["channels"], target["directions"]))
            parent_sha256 = sha256_bytes(parent_checkpoint) if parent_checkpoint else exp.base_state_sha256
            captured_stdout: list[str] = []

            def capture_run(*args, **kwargs):
                cp = real_subprocess_run(*args, **kwargs)
                captured_stdout.append(cp.stdout or "")
                return cp

            s6.subprocess.run = capture_run
            start = time.time()
            try:
                result = exp.run_candidate(
                    step=step,
                    action=action,
                    parent_checkpoint=parent_checkpoint,
                    candidate_id=target["candidate_id"],
                )
                elapsed = time.time() - start
                result_raw = exp.result.read_bytes() if exp.result.is_file() else b""
                stdout_raw = "\n".join(captured_stdout).encode("utf-8", errors="replace")
                raw_dir = state_dir / "raw_output"
                raw_dir.mkdir(parents=True, exist_ok=True)
                atomic_write_bytes(raw_dir / ("step_%03d.result.gz" % step), gzip.compress(result_raw, mtime=0))
                atomic_write_bytes(raw_dir / ("step_%03d.stdout.gz" % step), gzip.compress(stdout_raw, mtime=0))

                actual_keff = float(result["keff"])
                actual_form_chan = float(result["ppf"])
                keff_diff = abs(actual_keff - target["expected_keff"])
                form_diff = abs(actual_form_chan - target["expected_form_chan"])
                metrics_match = keff_diff <= KEFF_TOLERANCE and form_diff <= FORM_CHAN_TOLERANCE
                replay_checkpoint = result["checkpoint"]
                replay_checkpoint_sha = sha256_bytes(replay_checkpoint)
                replay_checkpoint_bytes = len(replay_checkpoint)
                checkpoint_sha_match = replay_checkpoint_sha == target["expected_checkpoint_sha256"]
                checkpoint_size_match = (
                    target["expected_checkpoint_bytes"] < 0
                    or replay_checkpoint_bytes == target["expected_checkpoint_bytes"]
                )
                burn_array = result["burn"]
                burn_raw = burn_array.astype("<f8", copy=False).tobytes(order="C")
                burn_sha = sha256_bytes(burn_raw)

                checkpoint_name = "fmap_step_%03d.bin" % step
                burn_name = "burn_step_%03d.f64" % step
                atomic_write_bytes(state_dir / checkpoint_name, replay_checkpoint)
                atomic_write_bytes(state_dir / burn_name, burn_raw)
                row = {
                    "step": step,
                    "day": target["day"],
                    "candidate_id": target["candidate_id"],
                    "arm": target["arm"],
                    "channels": target["channels"],
                    "directions": target["directions"],
                    "returncode": int(result["returncode"]),
                    "expected_keff": target["expected_keff"],
                    "actual_keff": actual_keff,
                    "keff_abs_diff": keff_diff,
                    "expected_form_chan": target["expected_form_chan"],
                    "actual_form_chan": actual_form_chan,
                    "form_chan_abs_diff": form_diff,
                    "metrics_match": bool(metrics_match),
                    "parent_checkpoint_sha256": parent_sha256,
                    "expected_checkpoint_sha256": target["expected_checkpoint_sha256"],
                    "replay_checkpoint_sha256": replay_checkpoint_sha,
                    "checkpoint_sha_match": bool(checkpoint_sha_match),
                    "expected_checkpoint_bytes": target["expected_checkpoint_bytes"],
                    "replay_checkpoint_bytes": replay_checkpoint_bytes,
                    "checkpoint_size_match": bool(checkpoint_size_match),
                    "burn_vector_sha256": burn_sha,
                    "elapsed_seconds": round(elapsed, 3),
                    "raw_result_gz": str((raw_dir / ("step_%03d.result.gz" % step)).relative_to(state_dir)),
                    "raw_stdout_gz": str((raw_dir / ("step_%03d.stdout.gz" % step)).relative_to(state_dir)),
                    "checkpoint_file": checkpoint_name,
                    "burn_vector_file": burn_name,
                }
                if not metrics_match:
                    progress["failure"] = {
                        "step": step,
                        "reason": "DONJON replay metric differs from the archived selected row",
                        "row": row,
                    }
                    save_outputs(state_dir, progress)
                    print(
                        "STOP: metric mismatch at step %03d: Keff diff=%.9g, FORM-CHAN diff=%.9g" %
                        (step, keff_diff, form_diff), flush=True
                    )
                    return 2

                progress["steps_data"].append(row)
                progress["completed_steps"] = step
                progress["last_checkpoint_file"] = checkpoint_name
                progress["last_checkpoint_sha256"] = replay_checkpoint_sha
                parent_checkpoint = replay_checkpoint
                save_outputs(state_dir, progress)
                print(
                    "REPLAY PASS step=%03d/180 day=%3d K=%.7f FORM-CHAN=%.4f sha=%s %s" %
                    (step, step * 2, actual_keff, actual_form_chan,
                     replay_checkpoint_sha[:16], "SHA-MATCH" if checkpoint_sha_match else "SHA-DIFF"),
                    flush=True,
                )
            except Exception as exc:
                result_raw = exp.result.read_bytes() if exp.result.is_file() else b""
                stdout_raw = "\n".join(captured_stdout).encode("utf-8", errors="replace")
                raw_dir = state_dir / "raw_output"
                raw_dir.mkdir(parents=True, exist_ok=True)
                atomic_write_bytes(raw_dir / ("step_%03d.failed.result.gz" % step), gzip.compress(result_raw, mtime=0))
                atomic_write_bytes(raw_dir / ("step_%03d.failed.stdout.gz" % step), gzip.compress(stdout_raw, mtime=0))
                progress["failure"] = {
                    "step": step,
                    "reason": repr(exc),
                    "traceback": traceback.format_exc(),
                }
                save_outputs(state_dir, progress)
                print("STOP: step %03d failed: %r" % (step, exc), file=sys.stderr, flush=True)
                return 2
            finally:
                s6.subprocess.run = real_subprocess_run

        progress["failure"] = None
        save_outputs(state_dir, progress)
        summary = build_summary(progress)
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        print("Replay archive: %s" % state_dir)
        return 0
    finally:
        s6.subprocess.run = real_subprocess_run
        restore_status = restore_paths(saved)
        atomic_write_json(state_dir / "restoration.json", restore_status)
        if any(v not in ("PASS", "restored-absent") for v in restore_status.values()):
            print("CRITICAL: DONJON file restoration failed: %r" % restore_status, file=sys.stderr, flush=True)
            raise RuntimeError("Replay restoration failed; recover using %s" % backup_dir)
        print("RESTORE PASS: all DONJON files touched by replay were restored byte-for-byte.", flush=True)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Replay the archived Round-3 selected 180-step action path")
    parser.add_argument("--source-json", default=None, help="Round-3 final results JSON; default searches root and state folder")
    parser.add_argument("--state-dir", default="stage7_round3_replay_state")
    parser.add_argument("--backup-dir", default="stage7_round3_replay_backup")
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--dry-run", action="store_true", help="validate source, inputs and one deck; no DONJON call")
    args = parser.parse_args(argv)

    root = s6.locate_root()
    source_path = resolve_results_path(root, args.source_json)
    exp = make_experiment(root, args.timeout)
    source_data = read_json(source_path)
    selected_steps = validate_round3_results(source_data, exp)
    state_dir = Path(args.state_dir)
    if not state_dir.is_absolute():
        state_dir = root / state_dir
    backup_dir = Path(args.backup_dir)
    if not backup_dir.is_absolute():
        backup_dir = root / backup_dir

    if args.dry_run:
        first = selected_steps[0]
        action = list(zip(first["channels"], first["directions"]))
        deck = exp.make_deck(1, action)
        print("DRY-RUN PASS")
        print("source JSON=%s" % source_path)
        print("source steps=%d; selected candidates=%d; actions validated=%d" %
              (len(selected_steps), len(selected_steps), len(selected_steps)))
        print("initial-state SHA256=%s" % exp.base_state_sha256)
        print("Stage-6 runner SHA256=%s" % EXPECTED_STAGE6_SHA256)
        print("first action=%s" % action)
        print("first deck lines=%d (<9999)" % len(deck.splitlines()))
        print("no DONJON calls executed")
        return 0

    return run_replay(root, source_path, args.timeout, state_dir, backup_dir)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("INTERRUPTED: working DONJON files are restored by finally; completed replay steps remain resumable.", file=sys.stderr)
        raise
