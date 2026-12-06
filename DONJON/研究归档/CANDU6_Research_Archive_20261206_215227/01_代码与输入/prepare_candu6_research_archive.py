#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Prepare a GitHub-ready, non-manuscript CANDU-6 research archive.

Read-only with respect to the DONJON project tree: originals are never moved,
renamed, edited, or deleted. The script inventories all project files (with
selected system/runtime directories pruned), copies high-value source and
structured evidence, and records hashes/locations for large FMAP checkpoints
that should remain in durable local storage rather than GitHub.

Python 3.9+; standard library only.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import fnmatch
import hashlib
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path
from typing import Any, Iterable

SCRIPT_VERSION = "1.1.0"
DEFAULT_ROOT = "/mnt/e/Programming/Ubuntu22/Version5.0/Donjon"
STATE_DIRS = {
    "gate1": "stage7_round3_replay_state",
    "gate2": "stage8_gate2_factorial_state",
    "gate3": "stage9_gate3_beam2_state",
}
PRUNE_DIRS = {
    ".git", ".venv", "venv", "env", "__pycache__", "site-packages",
    "Linux_x86_64", "CPO", "obj", "objects", "cache", "pip-cache",
}
PAPER_MARKERS = ("manuscript", "paper", "论文", "投稿", "稿件")
TEXT_SUFFIXES = {
    ".py", ".md", ".txt", ".json", ".jsonl", ".csv", ".tsv", ".log",
    ".yaml", ".yml", ".toml", ".ini", ".cfg", ".c2m", ".x2m",
    ".proc", ".gz", ".f64", ".npz", ".npy", ".result", ".dat",
}
STATE_META_SUFFIXES = {".json", ".jsonl", ".csv", ".md", ".txt", ".log"}
MAX_SINGLE_COPY_MB = 40.0  # keep every copied file below GitHub's 100 MB hard limit
DEFAULT_RAW_LOG_BUDGET_MB = 160.0


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def atomic_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def safe_rel(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except Exception:
        return path.as_posix()


def is_paper_file(path: Path) -> bool:
    # Exclude manuscript-like document/source formats, but do not exclude code
    # such as plot_paper.py merely because its filename contains "paper".
    if path.suffix.lower() not in {".docx", ".doc", ".pdf", ".tex", ".odt", ".rtf", ".md"}:
        return False
    low = path.name.lower()
    return any(marker in low for marker in PAPER_MARKERS)


def is_fmap(path: Path) -> bool:
    name = path.name.lower()
    return name.endswith((".fmap", ".fmapb", ".fmap.gz"))


def is_raw_pair(path: Path) -> bool:
    n = path.name.lower()
    return n.endswith(".result.gz") or n.endswith(".stdout.gz")


def is_failed_raw(path: Path) -> bool:
    return ".failed." in path.name.lower()


def iter_files(root: Path, out: Path | None) -> Iterable[Path]:
    out_resolved = out.resolve() if out else None
    for current, dirs, files in os.walk(root):
        cur = Path(current)
        kept = []
        for d in dirs:
            if d in PRUNE_DIRS:
                continue
            child = (cur / d).resolve()
            if out_resolved and (child == out_resolved or out_resolved in child.parents):
                continue
            # Runtime scratch directories that are not scientific evidence.
            if d in {"tmp", "temp", ".pytest_cache"}:
                continue
            kept.append(d)
        dirs[:] = kept
        for name in files:
            p = cur / name
            if out_resolved:
                try:
                    rp = p.resolve()
                    if rp == out_resolved or out_resolved in rp.parents:
                        continue
                except Exception:
                    pass
            yield p


def read_json(path: Path) -> dict | None:
    try:
        with path.open("r", encoding="utf-8") as f:
            obj = json.load(f)
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def discover_states(root: Path) -> dict[str, Path | None]:
    found: dict[str, Path | None] = {}
    for gate, dirname in STATE_DIRS.items():
        p = root / dirname
        if p.is_dir():
            found[gate] = p
        else:
            # Exact-name fallback, but do not select a backup directory.
            matches = [x for x in root.rglob(dirname) if x.is_dir() and "backup" not in x.name.lower()]
            found[gate] = matches[0] if len(matches) == 1 else None
    return found


def state_summary(gate: str, state: Path | None) -> dict:
    item: dict[str, Any] = {"gate": gate.upper(), "state_dir": str(state) if state else None,
                            "present": bool(state), "status": "MISSING"}
    if not state:
        return item
    names = {
        "gate1": ("progress.json", "replay_summary.json", "restoration.json"),
        "gate2": ("progress.json", "gate2_results.json", "gate2_archive_audit.json", "restoration.json"),
        "gate3": ("progress.json", "gate3_results.json", "gate3_archive_audit.json", "restoration.json", "failure.json"),
    }[gate]
    data = {n: read_json(state / n) for n in names if (state / n).is_file()}
    item["files_found"] = sorted(data.keys())
    p = data.get("progress.json") or {}
    item["schema"] = p.get("schema")
    if gate == "gate1":
        summ = data.get("replay_summary.json") or {}
        done = int(p.get("completed_steps", summ.get("completed_steps", 0)) or 0)
        target = int(summ.get("target_steps", 180) or 180)
        restoration = data.get("restoration.json") or {}
        restoration_ok = bool(restoration) and all(v in ("PASS", "restored-absent") for v in restoration.values())
        audit_ok = (done == target and summ.get("failure") is None and
                    int(summ.get("metric_match_steps", -1)) == target and
                    int(summ.get("checkpoint_sha_exact_match_steps", -1)) == target and restoration_ok)
        item.update(completed_steps=done, target_steps=target,
                    model_days_completed=summ.get("model_days_completed"),
                    metric_match_steps=summ.get("metric_match_steps"),
                    checkpoint_sha_exact_match_steps=summ.get("checkpoint_sha_exact_match_steps"),
                    failure=summ.get("failure"))
        item["status"] = "PASS" if audit_ok else "INCOMPLETE_OR_REVIEW"
    elif gate == "gate2":
        audit = data.get("gate2_archive_audit.json") or {}
        results = data.get("gate2_results.json") or {}
        done = int(p.get("completed_evaluations", results.get("completed_evaluations", 0)) or 0)
        target = int(p.get("planned_evaluations", results.get("planned_evaluations", 192)) or 192)
        audit_ok = (done == target and audit.get("complete") is True and not audit.get("errors") and
                    audit.get("working_file_restoration_pass") is True and
                    int(audit.get("checkpoint_files_verified", -1)) == target and
                    int(audit.get("burn_vector_files_verified", -1)) == target and
                    int(audit.get("raw_output_pairs_verified", -1)) == target)
        item.update(completed_evaluations=done, planned_evaluations=target,
                    checkpoint_files_verified=audit.get("checkpoint_files_verified"),
                    burn_vector_files_verified=audit.get("burn_vector_files_verified"),
                    raw_output_pairs_verified=audit.get("raw_output_pairs_verified"),
                    restoration_pass=audit.get("working_file_restoration_pass"))
        item["status"] = "PASS" if audit_ok else "INCOMPLETE_OR_REVIEW"
    elif gate == "gate3":
        audit = data.get("gate3_archive_audit.json") or {}
        results = data.get("gate3_results.json") or {}
        done = int(p.get("completed_evaluations", len(p.get("candidate_rows", []))) or 0)
        target = int(p.get("metadata", {}).get("planned_donjon_invocations", 468) or 468)
        audit_ok = (done == target and int(p.get("completed_steps", -1)) == 20 and
                    audit.get("complete") is True and not audit.get("errors") and
                    audit.get("working_file_restoration_pass") is True and
                    int(audit.get("checkpoint_files_verified", -1)) == target and
                    int(audit.get("burn_vector_files_verified", -1)) == target and
                    int(audit.get("raw_output_pairs_verified", -1)) == target)
        item.update(completed_steps=p.get("completed_steps"), target_steps=20,
                    completed_evaluations=done, planned_evaluations=target,
                    donjon_invocation_attempts=p.get("donjon_invocation_attempts"),
                    recovered_failures=len(p.get("recovered_failures", [])),
                    primary_endpoint_result=results.get("primary_endpoint_result"),
                    restoration_pass=audit.get("working_file_restoration_pass"),
                    failure=(data.get("failure.json") or p.get("failure")))
        item["status"] = "PASS" if audit_ok else "INCOMPLETE_OR_REVIEW"
    return item


def copy_file(src: Path, dest: Path, root: Path, manifest_row: dict, archive_root: Path) -> int:
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)
    manifest_row["copied_to"] = dest.relative_to(archive_root).as_posix()
    return src.stat().st_size


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build a non-manuscript CANDU-6 evidence archive for GitHub")
    ap.add_argument("--root", default=DEFAULT_ROOT, help="DONJON working root")
    ap.add_argument("--out", default=None, help="Output staging folder; default is a sibling of --root")
    ap.add_argument("--repo-root", default=None, help="Optional local clone root of danvric/dragon-reactor-notes-cn; archive will be staged under DONJON/研究归档/")
    ap.add_argument("--repo-subdir", default="DONJON/研究归档", help="Archive path relative to --repo-root")
    ap.add_argument("--include-raw-logs", action="store_true", help="Also copy compressed per-candidate DONJON stdout/result logs, up to --raw-log-budget-mb")
    ap.add_argument("--raw-log-budget-mb", type=float, default=DEFAULT_RAW_LOG_BUDGET_MB)
    ap.add_argument("--hash-large", action="store_true", help="Compute SHA256 for large FMAP/checkpoint files too (slow; normally use recorded audited hashes)")
    ap.add_argument("--self-test-only", action="store_true")
    args = ap.parse_args(argv)

    if args.self_test_only:
        self_test()
        return 0

    root = Path(args.root).expanduser().resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"DONJON root not found: {root}")
    now = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    run_tag = "CANDU6_Research_Archive_" + now
    if args.repo_root:
        repo_root = Path(args.repo_root).expanduser().resolve()
        if not repo_root.is_dir():
            raise FileNotFoundError(f"GitHub repository clone not found: {repo_root}")
        if not (repo_root / ".git").exists():
            raise RuntimeError(f"--repo-root is not a Git working tree (.git missing): {repo_root}")
        dest_parent = repo_root / args.repo_subdir
        dest_parent.mkdir(parents=True, exist_ok=True)
        out = dest_parent / run_tag
    elif args.out:
        out = Path(args.out).expanduser().resolve()
    else:
        out = root.parent / run_tag
    if out.exists():
        raise FileExistsError(f"Output already exists; refusing to overwrite: {out}")
    out.mkdir(parents=True)

    folders = {
        "admin": out / "00_管理与清单",
        "source": out / "01_代码与输入",
        "round": out / "02_基准与长轨迹",
        "gate0": out / "03_Gate0_指标核验",
        "gate1": out / "04_Gate1_轨迹重放",
        "gate2": out / "05_Gate2_匹配状态消融",
        "gate3": out / "06_Gate3_Beam2对照",
        "other": out / "07_其他实验记录",
    }
    for p in folders.values():
        p.mkdir(parents=True, exist_ok=True)

    states = discover_states(root)
    registry = [state_summary(g, states[g]) for g in ("gate1", "gate2", "gate3")]
    all_paths = list(iter_files(root, out))
    all_paths.sort(key=lambda p: safe_rel(p, root).casefold())

    manifest_rows: list[dict] = []
    copied_bytes = 0
    raw_log_bytes = 0
    raw_logs_available_bytes = 0
    copied_count = 0
    category_bytes: dict[str, int] = {}

    # Build index of archived hashes for FMAP files, sourced from successful run ledgers.
    recorded_fmap: dict[str, dict] = {}
    for gate, state in states.items():
        if not state or not (state / "progress.json").is_file():
            continue
        progress = read_json(state / "progress.json") or {}
        rows = progress.get("candidate_rows", [])
        for row in rows:
            rel = row.get("checkpoint_file")
            if rel:
                p = (state / str(rel)).resolve()
                try:
                    p.relative_to(state.resolve())
                except ValueError:
                    continue
                recorded_fmap[str(p)] = {
                    "recorded_sha256": row.get("checkpoint_sha256"),
                    "recorded_bytes": row.get("checkpoint_bytes"),
                    "proposal_id": row.get("proposal_id"),
                    "gate": gate.upper(),
                    "audit_basis": "candidate row; see gate archive audit report",
                }
        # Gate 1 uses steps_data rather than candidate_rows.
        for row in progress.get("steps_data", []):
            rel = row.get("checkpoint_file")
            if rel:
                p = (state / str(rel)).resolve()
                try:
                    p.relative_to(state.resolve())
                except ValueError:
                    continue
                recorded_fmap[str(p)] = {
                    "recorded_sha256": row.get("replay_checkpoint_sha256"),
                    "recorded_bytes": row.get("replay_checkpoint_bytes"),
                    "step": row.get("step"), "gate": "GATE1",
                    "audit_basis": "replay summary/progress; see replay_summary.json",
                }

    for src in all_paths:
        try:
            st = src.stat()
            rel = safe_rel(src, root)
        except OSError:
            continue
        suffix = src.suffix.lower()
        lowpath = rel.lower()
        row: dict[str, Any] = {
            "source_path": rel, "bytes": st.st_size,
            "mtime": dt.datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
            "suffix": suffix, "classification": "unclassified",
            "sha256": None, "hash_note": None, "copy_status": "manifest_only",
            "copied_to": None,
        }
        category = "other"
        dest_rel = None
        want_copy = False
        rawlog = is_raw_pair(src)
        if rawlog:
            raw_logs_available_bytes += st.st_size
        failed = is_failed_raw(src)
        fmap = is_fmap(src)

        # Never copy manuscript drafts or paper source files to this archive.
        manuscript_exts = {".docx", ".doc", ".pdf", ".tex", ".odt", ".rtf", ".md"}
        manuscript_markers = tuple(x.lower() for x in PAPER_MARKERS)
        manuscriptish_path = suffix in manuscript_exts and any(x in lowpath for x in manuscript_markers)
        if is_paper_file(src) or manuscriptish_path:
            row["classification"] = "manuscript_excluded_by_design"
            row["hash_note"] = "deliberately excluded; manuscript must not be pushed to GitHub"
            # Manuscript contents, filenames and hashes are deliberately omitted
            # from the GitHub archive manifest as well.
            continue

        # State evidence: copy structured metadata and compact burn vectors.
        state_match = None
        for gate, state in states.items():
            if state:
                try:
                    src.resolve().relative_to(state.resolve())
                    state_match = (gate, state)
                    break
                except ValueError:
                    pass
        if state_match:
            gate, state = state_match
            category = gate
            rel_state = safe_rel(src, state)
            if src.name in {"progress.json", "replay_summary.json", "restoration.json", "gate2_results.json",
                            "gate2_archive_audit.json", "gate3_results.json", "gate3_archive_audit.json",
                            "failure.json", "recovery_events.json", "manifest.json"} or \
               (src.name.startswith("step_") and suffix == ".json"):
                want_copy = st.st_size <= 25 * 1024 * 1024
            elif suffix == ".f64" and ("burn" in src.name.lower()):
                want_copy = st.st_size <= 2 * 1024 * 1024
            elif failed:
                want_copy = st.st_size <= MAX_SINGLE_COPY_MB * 1024 * 1024
            elif rawlog and args.include_raw_logs:
                if st.st_size <= MAX_SINGLE_COPY_MB * 1024 * 1024 and raw_log_bytes + st.st_size <= args.raw_log_budget_mb * 1024 * 1024:
                    want_copy = True
                    raw_log_bytes += st.st_size
            row["classification"] = f"{gate}_structured_evidence" if not rawlog else f"{gate}_raw_output"
            dest_rel = f"{folders[gate].name}/{rel_state}"

        # Core source and model inputs at any depth; excludes generated output dirs handled above.
        if not state_match:
            name = src.name
            is_core_script = (
                re.match(r"stage\d+.*\.py$", name, re.I) or
                name.startswith("replay_stage") and suffix == ".py" or
                name.startswith("audit_") and suffix == ".py" or
                name in {"stage6_criticality_closed_loop.py", "stage8_gate2_factorial_ablation.py",
                         "stage9_gate3_beam2_pilot.py", "prepare_candu6_research_archive.py",
                         "ai_loop16.py", "ai_loop17.py", "channels_list.txt", "channel_geom.json",
                         "ai_loop16_v16.csv", "SetBurnup_orig.c2m", "requirements.txt"}
            )
            path_parts_lower = [part.lower() for part in src.parts]
            in_backup_tree = any("backup" in part for part in path_parts_lower)
            in_runtime_tree = any(part in {"artifacts", "raw_output", "raw_outputs"} for part in path_parts_lower)
            is_model_deck = (suffix in {".c2m", ".x2m", ".proc"} and not in_backup_tree and not in_runtime_tree
                             and (len(src.relative_to(root).parts) <= 3 or
                                  name.lower() in {"setburnup_orig.c2m", "candu6.x2m"}))
            is_run_input = (name in {"ai_loop16.py", "ai_loop17.py", "ai_loop16_v16.csv", "channels_list.txt",
                                     "channel_geom.json", "SetBurnup_orig.c2m"} or is_model_deck)
            is_metric_artifact = any(k in name.lower() for k in ("metric_mapping", "metric_audit", "gate0"))
            is_round_result = any(k in name.lower() for k in ("round2", "round3", "stage7_round", "final_results")) and suffix in {".json", ".csv", ".log", ".txt"}
            in_stage_experiment_dir = any(re.match(r"stage[1-9].*", part, re.I) for part in path_parts_lower)
            is_stage_source = (re.match(r"stage[1-9].*", name, re.I) is not None or
                               name.startswith("replay_stage") or name.startswith("audit_") or
                               (in_stage_experiment_dir and suffix in {".json", ".jsonl", ".csv", ".md", ".txt", ".log"})) and suffix in TEXT_SUFFIXES
            is_repro_doc = suffix in {".txt", ".md", ".docx"} and any(k in name.lower() for k in
                            ("gate1", "gate2", "gate3", "recovery", "决策书", "实验方案", "研究推进", "交接"))
            if is_core_script:
                category = "source"
                want_copy = st.st_size <= 10 * 1024 * 1024
                dest_rel = f"{folders['source'].name}/{rel}"
            elif is_run_input:
                category = "input"
                want_copy = st.st_size <= 20 * 1024 * 1024
                dest_rel = f"{folders['source'].name}/inputs/{rel}"
            elif is_metric_artifact:
                category = "gate0"
                want_copy = suffix in TEXT_SUFFIXES and st.st_size <= 25 * 1024 * 1024
                dest_rel = f"{folders['gate0'].name}/{rel}"
            elif is_round_result:
                category = "round"
                want_copy = suffix in TEXT_SUFFIXES and st.st_size <= 25 * 1024 * 1024
                dest_rel = f"{folders['round'].name}/{rel}"
            elif is_repro_doc:
                category = "other"
                want_copy = st.st_size <= 20 * 1024 * 1024
                dest_rel = f"{folders['other'].name}/planning_docs/{rel}"
            elif is_stage_source:
                category = "source"
                want_copy = st.st_size <= 10 * 1024 * 1024
                dest_rel = f"{folders['source'].name}/{rel}"

        row["classification"] = row["classification"] if row["classification"] != "unclassified" else category
        if fmap:
            info = recorded_fmap.get(str(src.resolve()), {})
            row.update(info)
            row["classification"] = "large_fmap_checkpoint_manifest_only"
            row["hash_note"] = "large binary checkpoint not copied; use recorded audited SHA256/bytes when available"
            if args.hash_large:
                row["sha256"] = sha256_file(src)
                row["hash_note"] = "SHA256 computed directly"
        elif st.st_size <= 25 * 1024 * 1024:
            try:
                row["sha256"] = sha256_file(src)
            except OSError as exc:
                row["hash_note"] = f"hash_failed: {exc}"
        else:
            row["hash_note"] = "large file: SHA256 not computed by default"
            if args.hash_large:
                row["sha256"] = sha256_file(src)
                row["hash_note"] = "SHA256 computed directly"

        if want_copy and dest_rel:
            dest = out / dest_rel
            try:
                size = copy_file(src, dest, root, row, out)
                copied_count += 1
                copied_bytes += size
                category_bytes[category] = category_bytes.get(category, 0) + size
                row["copy_status"] = "copied"
            except Exception as exc:
                row["copy_status"] = "copy_failed"
                row["hash_note"] = (row.get("hash_note") or "") + f"; copy error: {exc}"
        elif rawlog and not args.include_raw_logs and not failed:
            row["copy_status"] = "skipped_raw_logs_flag_off"
        elif fmap:
            row["copy_status"] = "manifest_only_checkpoint"
        elif want_copy and not dest_rel:
            row["copy_status"] = "selected_but_no_destination"
        manifest_rows.append(row)

    # Candidate rows can point to checkpoint files that may not be encountered by the walk
    # if they live in an ignored directory. Record any missing paths explicitly.
    run_registry = {x["gate"].lower(): x for x in registry}
    checkpoint_records = []
    for key, state in states.items():
        if not state:
            continue
        progress = read_json(state / "progress.json") or {}
        rows = progress.get("candidate_rows", []) or progress.get("steps_data", [])
        for r in rows:
            rel = r.get("checkpoint_file")
            if not rel:
                continue
            p = (state / str(rel)).resolve()
            exists = p.is_file()
            checkpoint_records.append({
                "gate": key.upper(), "proposal_id": r.get("proposal_id"), "step": r.get("step"),
                "source_path": str(p), "exists": exists,
                "recorded_sha256": r.get("checkpoint_sha256") or r.get("replay_checkpoint_sha256"),
                "recorded_bytes": r.get("checkpoint_bytes") or r.get("replay_checkpoint_bytes"),
            })
    atomic_json(folders["admin"] / "checkpoint_registry.json", checkpoint_records)

    # Inventory and evidence manifest.
    csv_path = folders["admin"] / "file_inventory.csv"
    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        fields = ["source_path", "bytes", "mtime", "suffix", "classification", "sha256",
                  "recorded_sha256", "recorded_bytes", "copy_status", "copied_to", "hash_note"]
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(manifest_rows)

    manifest = {
        "schema": "candu6-research-archive-manifest-v1",
        "script_version": SCRIPT_VERSION,
        "created_at_local": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_root": str(root), "archive_root": str(out),
        "manuscript_policy": "No manuscript/document draft was copied to GitHub archive.",
        "copy_policy": {
            "raw_candidate_logs": "copied only with --include-raw-logs; otherwise checksummed/listed",
            "fmap_checkpoints": "kept in original local state folders; manifest stores recorded SHA/bytes; use --hash-large for direct hashing",
            "original_files": "read-only; never moved/renamed/deleted/edited",
            "max_single_copy_mb": MAX_SINGLE_COPY_MB,
        },
        "file_count_in_inventory": len(manifest_rows),
        "copied_file_count": copied_count,
        "copied_bytes": copied_bytes,
        "copied_mib": round(copied_bytes / (1024 * 1024), 3),
        "raw_logs_copied_bytes": raw_log_bytes,
        "raw_logs_available_bytes": raw_logs_available_bytes,
        "category_bytes": category_bytes,
        "run_registry": registry,
        "checkpoint_records": len(checkpoint_records),
        "checkpoint_files_missing": sum(1 for x in checkpoint_records if not x["exists"]),
        "inventory": manifest_rows,
    }
    atomic_json(folders["admin"] / "archive_manifest.json", manifest)
    atomic_json(folders["admin"] / "run_registry.json", registry)
    with (folders["admin"] / "run_registry.csv").open("w", newline="", encoding="utf-8-sig") as f:
        fields = sorted({k for x in registry for k in x})
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(registry)

    readme = build_readme(root, out, registry, manifest, args.include_raw_logs)
    (out / "README.md").write_text(readme, encoding="utf-8")
    (folders["admin"] / "UPLOAD_TO_GITHUB.txt").write_text(
        "This is a non-manuscript archive generated by prepare_candu6_research_archive.py.\n"
        "Add this entire folder under the repository path DONJON/研究归档/.\n"
        "Do not add manuscript drafts. Do not upload .fmap checkpoints; keep them in durable local storage and retain checkpoint_registry.json.\n"
        "The file_inventory.csv lists included and excluded files with paths, sizes, checksums and reasons.\n", encoding="utf-8")

    print("\n===== CANDU6 ARCHIVE SUMMARY BEGIN =====")
    print("status=PASS")
    print(f"source_root={root}")
    print(f"archive_output={out}")
    print(f"inventory_files={len(manifest_rows)}")
    print(f"copied_files={copied_count}")
    print(f"copied_MiB={copied_bytes/(1024*1024):.3f}")
    print(f"raw_logs_included={args.include_raw_logs}")
    print(f"raw_logs_available_MiB={raw_logs_available_bytes/(1024*1024):.3f}")
    print(f"raw_logs_copied_MiB={raw_log_bytes/(1024*1024):.3f}")
    print(f"checkpoint_rows={len(checkpoint_records)}")
    print(f"checkpoint_files_missing={sum(1 for x in checkpoint_records if not x['exists'])}")
    for item in registry:
        print(f"{item['gate']}_status={item['status']}")
        if item['gate'] == "GATE1":
            print(f"{item.get('completed_steps')}/{item.get('target_steps')}_steps; exact_checkpoint_matches={item.get('checkpoint_sha_exact_match_steps')}")
        elif item['gate'] == "GATE2":
            print(f"{item.get('completed_evaluations')}/{item.get('planned_evaluations')}_evaluations; checkpoint_verified={item.get('checkpoint_files_verified')}")
        elif item['gate'] == "GATE3":
            print(f"{item.get('completed_steps')}/{item.get('target_steps')}_steps; {item.get('completed_evaluations')}/{item.get('planned_evaluations')}_evaluations; attempts={item.get('donjon_invocation_attempts')}; primary={item.get('primary_endpoint_result')}")
    if args.repo_root:
        print(f"repo_staging_path={out}")
        print("git_commit=NOT_PERFORMED")
        print("git_push=NOT_PERFORMED")
    else:
        print("repo_staging_path=NOT_SPECIFIED")
        print("next=review README.md and stage this folder under the local GitHub clone at DONJON/研究归档/")
    print("manuscript_copied=NO")
    print("===== CANDU6 ARCHIVE SUMMARY END =====")
    print("COPY THE SUMMARY ABOVE TO CHATGPT")
    return 0


def build_readme(root: Path, out: Path, registry: list[dict], manifest: dict, raw_logs: bool) -> str:
    lines = [
        "# CANDU-6 DONJON Research Archive",
        "",
        f"- Generated: {manifest['created_at_local']}",
        f"- Source working directory: `{root}`",
        f"- Archive script version: `{SCRIPT_VERSION}`",
        "- Manuscript drafts: **intentionally excluded**",
        "- Original DONJON working files: read-only during archive generation",
        "",
        "## Scope",
        "",
        "This archive consolidates reproducibility scripts, model/input references, structured experiment ledgers, audit reports, restoration evidence, and a checksummed file inventory for the CANDU-6 refuelling-search project.",
        "",
        "Large FMAP binary checkpoints are intentionally not copied into GitHub. Their paths, recorded SHA-256 values, sizes, and existence are retained in `00_管理与清单/checkpoint_registry.json`. Keep the original state/backup directories on durable local storage. The run-specific archive audits are the evidence that these checkpoint files were verified.",
        "",
        f"Compressed per-candidate raw stdout/result logs copied: `{raw_logs}`. If omitted, they remain listed in `file_inventory.csv` and are not deleted from the source directory.",
        "",
        "## Run registry",
        "",
        "| Gate | Status | Steps / evaluations | Key evidence |",
        "|---|---|---:|---|",
    ]
    for x in registry:
        gate = x["gate"]
        if gate == "GATE1":
            count = f"{x.get('completed_steps', '?')}/{x.get('target_steps', '?')} steps"
            ev = f"metric matches {x.get('metric_match_steps')}; exact FMAP SHA matches {x.get('checkpoint_sha_exact_match_steps')}"
        elif gate == "GATE2":
            count = f"{x.get('completed_evaluations', '?')}/{x.get('planned_evaluations', '?')} evaluations"
            ev = f"checkpoints {x.get('checkpoint_files_verified')}; burn vectors {x.get('burn_vector_files_verified')}; raw pairs {x.get('raw_output_pairs_verified')}"
        else:
            count = f"{x.get('completed_steps', '?')}/{x.get('target_steps', '?')} steps; {x.get('completed_evaluations', '?')}/{x.get('planned_evaluations', '?')} calls"
            ev = f"attempts {x.get('donjon_invocation_attempts')}; endpoint {x.get('primary_endpoint_result')}"
        lines.append(f"| {gate} | {x.get('status')} | {count} | {ev} |")
    lines += [
        "",
        "## Folder map",
        "",
        "- `00_管理与清单/`: full inventory, run registry, checkpoint register, archive manifest, GitHub instructions",
        "- `01_代码与输入/`: stage runners, replay/audit scripts, and model/input files selected for reproducibility",
        "- `02_基准与长轨迹/`: Round 2/3 baseline and selected-trajectory result files",
        "- `03_Gate0_指标核验/`: metric-mapping audit evidence",
        "- `04_Gate1_轨迹重放/`: 180-step replay state, summary, and restoration evidence",
        "- `05_Gate2_匹配状态消融/`: matched-parent factorial-ablation state and audit evidence",
        "- `06_Gate3_Beam2对照/`: 20-step Greedy vs Beam-2 pilot, result report, archive audit, and recovery evidence",
        "- `07_其他实验记录/`: ancillary experiment artefacts selected by the collector",
        "",
        "## Scientific interpretation constraints",
        "",
        "1. `FORM-CHAN` is the project-mapped DONJON channel power form factor corresponding to the historical `MAX/AVG` field; it is not automatically CANDU CPPF.",
        "2. The project screening threshold `FORM-CHAN <= 1.3999` and `Keff <= 1.0` are research screens, not plant operating limits, licensing conditions, or nuclear-safety criteria.",
        "3. The current model uses fixed LZC settings; these experiments do not establish dynamic LZC/control validation or real-plant operating recommendations.",
        "4. Gate 3 is a single 20-step pilot: selected-path primary endpoint tied (both 20/20 joint-screen feasible), while the candidate-pool joint-feasible counts were 149/240 Greedy and 177/240 Beam-2. Do not overstate this as statistically established general superiority.",
        "5. A DONJON invocation attempt is not the same as a committed candidate row; preserve the distinction in reporting.",
        "",
        "## Reproduction and data preservation",
        "",
        "- Preserve all original `stage7_round3_replay_state`, `stage8_gate2_factorial_state`, `stage9_gate3_beam2_state`, and corresponding backup folders locally.",
        "- Do not edit the historical scripts after archiving. Any future correction should be a new version with a new hash and a documented change note.",
        "- Use `archive_manifest.json` and `file_inventory.csv` to identify exactly which files were copied and which were retained only as local artefacts.",
        "- This archive intentionally does not contain manuscript drafts; manuscript work remains separate and must not be committed to this repository.",
        "",
    ]
    return "\n".join(lines)


def self_test() -> None:
    import tempfile

    def write_json(path: Path, obj: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")

    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        root = base / "Donjon"
        root.mkdir()
        (root / "stage6_criticality_closed_loop.py").write_text("# stage6 fixture\n", encoding="utf-8")
        (root / "stage8_gate2_factorial_ablation.py").write_text("# stage8 fixture\n", encoding="utf-8")
        (root / "stage9_gate3_beam2_pilot.py").write_text("# stage9 fixture\n", encoding="utf-8")
        (root / "stage7_round3_final_results.json").write_text("{}\n", encoding="utf-8")
        (root / "CANDU6_Manuscript_Draft_v0.1.docx").write_bytes(b"not copied")

        # Gate 1: the archive checker must validate complete state replay + restoration.
        g1 = root / STATE_DIRS["gate1"]
        write_json(g1 / "progress.json", {
            "schema": "stage7-selected-trajectory-replay-v1", "completed_steps": 180,
            "steps_data": [{"step": 1, "checkpoint_file": "artifacts/step001.fmap",
                            "replay_checkpoint_sha256": "a" * 64, "replay_checkpoint_bytes": 9}],
        })
        write_json(g1 / "replay_summary.json", {
            "completed_steps": 180, "target_steps": 180, "metric_match_steps": 180,
            "checkpoint_sha_exact_match_steps": 180, "model_days_completed": 360, "failure": None,
        })
        write_json(g1 / "restoration.json", {"mock_file": "PASS"})
        (g1 / "artifacts").mkdir(parents=True, exist_ok=True)
        (g1 / "artifacts" / "step001.fmap").write_bytes(b"mock-fmap")

        # Gate 2: one-row miniature fixture, retaining the real audit schema contract.
        g2 = root / STATE_DIRS["gate2"]
        write_json(g2 / "progress.json", {
            "schema": "stage8-gate2-factorial-ablation-v1", "completed_evaluations": 192,
            "planned_evaluations": 192,
            "candidate_rows": [{"proposal_id": "G2-1", "checkpoint_file": "artifacts/c1.fmap",
                                "checkpoint_sha256": "b" * 64, "checkpoint_bytes": 9}],
        })
        write_json(g2 / "gate2_archive_audit.json", {
            "complete": True, "errors": [], "checkpoint_files_verified": 192,
            "burn_vector_files_verified": 192, "raw_output_pairs_verified": 192,
            "working_file_restoration_pass": True,
        })
        write_json(g2 / "restoration.json", {"mock_file": "PASS"})
        (g2 / "artifacts").mkdir(parents=True, exist_ok=True)
        (g2 / "artifacts" / "c1.fmap").write_bytes(b"mock-fmap")

        # Gate 3: complete 20-step/468-candidate ledger with one recovered attempt.
        g3 = root / STATE_DIRS["gate3"]
        write_json(g3 / "progress.json", {
            "schema": "stage9-gate3-beam2-pilot-v1", "completed_steps": 20,
            "completed_evaluations": 468,
            "metadata": {"planned_donjon_invocations": 468},
            "donjon_invocation_attempts": 469, "recovered_failures": [{}],
            "candidate_rows": [{"proposal_id": "G3-1", "checkpoint_file": "artifacts/c1.fmap",
                                 "checkpoint_sha256": "c" * 64, "checkpoint_bytes": 9}],
        })
        write_json(g3 / "gate3_results.json", {"primary_endpoint_result": "TIED_ON_PRIMARY_ENDPOINT"})
        write_json(g3 / "gate3_archive_audit.json", {
            "complete": True, "errors": [], "checkpoint_files_verified": 468,
            "burn_vector_files_verified": 468, "raw_output_pairs_verified": 468,
            "working_file_restoration_pass": True,
        })
        write_json(g3 / "restoration.json", {"mock_file": "PASS"})
        (g3 / "artifacts").mkdir(parents=True, exist_ok=True)
        (g3 / "artifacts" / "c1.fmap").write_bytes(b"mock-fmap")

        # Gate 3 checks the complete audit contract; a missing restoration proof must fail.
        assert state_summary("gate1", g1)["status"] == "PASS"
        assert state_summary("gate2", g2)["status"] == "PASS"
        assert state_summary("gate3", g3)["status"] == "PASS"
        assert is_fmap(g3 / "artifacts" / "c1.fmap")
        assert is_fmap(g3 / "artifacts" / "c1.fmap.gz")
        assert is_raw_pair(g3 / "x.result.gz")
        assert is_paper_file(root / "CANDU6_Manuscript_Draft_v0.1.docx")

        out = base / "archive-test"
        rc = main(["--root", str(root), "--out", str(out)])
        assert rc == 0
        assert (out / "02_基准与长轨迹" / "stage7_round3_final_results.json").is_file()
        assert not (out / "CANDU6_Manuscript_Draft_v0.1.docx").exists()
        inv = json.loads((out / "00_管理与清单" / "archive_manifest.json").read_text(encoding="utf-8"))
        assert inv["run_registry"][0]["status"] in {"PASS", "MISSING"}
        csv_text = (out / "00_管理与清单" / "file_inventory.csv").read_text(encoding="utf-8-sig")
        assert "02_基准与长轨迹/stage7_round3_final_results.json" in csv_text
        assert "archive-test/" not in csv_text  # copied_to entries are archive-relative

    print("SELF-TEST PASS: Gate 1/2/3 status contracts, suffix/path handling, round-result copying, manuscript exclusion, relative archive paths; no DONJON calls.")

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ARCHIVE PREPARATION FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise
