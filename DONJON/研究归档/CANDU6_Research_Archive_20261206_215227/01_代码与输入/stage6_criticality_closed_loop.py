#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 6 / Round 2: dynamic 180-step CANDU-6 criticality-constrained search.

This is a research-screening experiment for a fixed-LZC DONJON 5.0.12 model.
DONJON is the sole source of Keff/PPF and the full FMAP state. The old v16
Ridge model only proposes candidates; its dynamic-state accuracy is measured,
not assumed. BP is deliberately not applied to dynamic states because Stage 5
trained it only on the fixed initial state.

Each step branches BUDGET candidate actions from the SAME parent FMAP checkpoint.
Every candidate runs in an independent DONJON process, calculates TINST and the
full MID (FLUD/FLPOW), exports a full FMAP checkpoint, and dumps all 4560
BURN-INST values. The chosen candidate is selected by the pinned criticality
ranking and its full FMAP becomes the next step's parent state.

Default run: 180 steps x 2 days = 360 days; 6 DONJON evaluations per step.
The script is resumable after a normal interruption (Ctrl-C / exception).

Run from the DONJON root:
  python3 -m py_compile stage6_criticality_closed_loop.py
  python3 -u stage6_criticality_closed_loop.py --self-test-only
  python3 -u stage6_criticality_closed_loop.py --steps 180 --budget 6 --seed 20261205

The runner restores SetBurnup.c2m, both Candu6.x2m decks, and the original
Candu6.result byte-for-byte. It never edits v16/v17, Stage 2/3 caches, or main.
"""
from __future__ import annotations

import argparse
import ast
import csv
import hashlib
import itertools
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

NTOT = 4560
NCH = 380
POOL_SIZE = 30
MAX_POOL_COMBOS = 1400
COOLDOWN_STEPS = 6
PPF_FEASIBLE_MAX = 1.3999  # 1.4000 is ambiguous at four-decimal report precision.
KEFF_LIMIT = 1.0
EXPECTED_BASE_STATE_SHA256 = "5def67be80e094c4504e75cb7429dfbd317b954bbc6e9c1565d3d41ab3d7df52"
EXPECTED_V16_BLOB_SHA1 = "c3f6f30c271e4186006a34ebfbc860e60bd7674c"
EXPECTED_V16_CSV_BLOB_SHA1 = "efbd5d29d787a302ced70a7b68ebe04556b6472b"
FLOAT_RE = re.compile(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][-+]?\d+)?")
BVB_RE = re.compile(r"\bBVB\s+(\d+)\s+(" + FLOAT_RE.pattern + r")")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def git_blob_sha1(data: bytes) -> str:
    return hashlib.sha1(b"blob " + str(len(data)).encode("ascii") + b"\0" + data).hexdigest()


def atomic_write_bytes(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_bytes(payload)
    os.replace(temp, path)


def atomic_write_json(path: Path, obj: dict) -> None:
    payload = json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    atomic_write_bytes(path, payload)


def locate_root() -> Path:
    env_root = os.environ.get("DONJON_ROOT")
    if env_root:
        return Path(env_root).expanduser().resolve()
    cwd = Path.cwd().resolve()
    if (cwd / "rdonjon").is_file():
        return cwd
    return Path("/mnt/e/Programming/Ubuntu22/Version5.0/Donjon").resolve()


def find_first(paths: Sequence[Path], label: str) -> Path:
    for path in paths:
        if path.is_file():
            return path
    raise FileNotFoundError("Cannot find %s. Checked: %s" % (label, " ; ".join(str(p) for p in paths)))


def extract_v16_constants(source_path: Path):
    data = source_path.read_bytes()
    blob = git_blob_sha1(data)
    if blob != EXPECTED_V16_BLOB_SHA1:
        raise RuntimeError("Pinned ai_loop16.py Git blob mismatch: expected %s, got %s" %
                           (EXPECTED_V16_BLOB_SHA1, blob))
    tree = ast.parse(data.decode("utf-8"), filename=str(source_path))
    wanted = {"MEAN", "SCALE", "COEF_K", "COEF_P", "B", "HEAD", "MID", "TAIL"}
    found = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in wanted:
                    found[target.id] = ast.literal_eval(node.value)
    missing = wanted - set(found)
    if missing:
        raise RuntimeError("Pinned v16 source missing literals: %s" % sorted(missing))
    for key in ("MEAN", "SCALE", "COEF_K", "COEF_P"):
        if len(found[key]) != 20:
            raise RuntimeError("v16 %s must have 20 entries" % key)
    if len(found["B"]) != 2:
        raise RuntimeError("v16 B must have 2 entries")
    return found, sha256_bytes(data), blob


def parse_initial_burnup(text: str) -> np.ndarray:
    lines = text.splitlines()
    try:
        ib = next(i for i, line in enumerate(lines) if line.strip().startswith("INST-BVAL"))
        ip = next(i for i, line in enumerate(lines) if i > ib and line.strip().startswith("BUNDLE-POW"))
    except StopIteration as exc:
        raise RuntimeError("SetBurnup_orig.c2m lacks INST-BVAL or BUNDLE-POW sections") from exc
    raw = " ".join(lines[ib + 1:ip]).replace(";", " ")
    vals = [float(x) for x in FLOAT_RE.findall(raw)]
    if len(vals) < NTOT:
        raise RuntimeError("Initial BURN-INST parsed %d/%d values" % (len(vals), NTOT))
    arr = np.asarray(vals[:NTOT], dtype=np.float64)
    if arr.shape != (NTOT,) or not np.isfinite(arr).all():
        raise RuntimeError("Invalid/non-finite initial BURN-INST vector")
    return arr


def predict_v16(values: np.ndarray, channel_indices: Sequence[int], constants: dict) -> Tuple[float, float]:
    x = [float(values.mean()), float(values.max()), float(values.min()), float(values.std())]
    for idx in channel_indices:
        axial = values[int(idx)::NCH]
        x.extend([float(axial.mean()), float(axial.max()), float(axial.min()), float(axial.std())])
    z = (np.asarray(x, dtype=np.float64) - np.asarray(constants["MEAN"], dtype=np.float64)) / \
        np.asarray(constants["SCALE"], dtype=np.float64)
    pred_k = float(z @ np.asarray(constants["COEF_K"], dtype=np.float64) + constants["B"][0])
    pred_p = float(z @ np.asarray(constants["COEF_P"], dtype=np.float64) + constants["B"][1])
    if not math.isfinite(pred_k) or not math.isfinite(pred_p):
        raise RuntimeError("v16 proxy produced non-finite value")
    return pred_k, pred_p


def build_dynamic_pool(values: np.ndarray, last_used: Sequence[int], step: int, seed: int):
    if values.shape != (NTOT,) or not np.isfinite(values).all():
        raise RuntimeError("Dynamic burnup state must be a finite 4560-vector")
    a = np.asarray([values[(c - 1)::NCH][4:12].mean() for c in range(1, NCH + 1)], dtype=np.float64)
    b = np.asarray([values[(c - 1)::NCH][:8].mean() for c in range(1, NCH + 1)], dtype=np.float64)
    heat = np.maximum(a, b)
    signs = np.where(a >= b, 8, -8).astype(int)
    order = [int(x) for x in np.argsort(-heat)]
    top4 = tuple(sorted(order[:4]))
    top4_sum = float(heat[order[:4]].sum())
    pool = [i for i in order[:POOL_SIZE] if step - int(last_used[i]) > COOLDOWN_STEPS]
    if len(pool) < 7:
        pool = order[:POOL_SIZE]
    combos = [tuple(sorted(int(x) for x in c)) for c in itertools.combinations(pool, 4)
              if float(heat[list(c)].sum()) >= 0.72 * top4_sum]
    combos = sorted(set(combos))
    if not combos:
        combos = [tuple(sorted(pool[:4]))]
    rng = random.Random(seed * 1_000_003 + step * 97)
    if len(combos) > MAX_POOL_COMBOS:
        sampled = rng.sample(combos, MAX_POOL_COMBOS)
        # Match the v16 safeguard: retain the exact hottest-four candidate if legal.
        if top4 in combos and top4 not in sampled:
            sampled.append(top4)
        combos = sorted(sampled)
    if top4 in combos:
        hot4 = top4
    else:
        hot4 = None
    rank = {ch: pos for pos, ch in enumerate(order)}
    cool_window = None
    for combo in combos:
        if all(7 <= rank[i] <= 25 for i in combo):  # ranks 8..26, zero-based
            cool_window = combo
            break
    return heat, signs, order, pool, combos, hot4, cool_window


def make_proposals(values: np.ndarray, channels: Sequence[str], constants: dict,
                   combos: Sequence[Tuple[int, ...]], hot4, cool_window,
                   budget: int, seed: int, step: int) -> List[dict]:
    if budget < 2:
        raise ValueError("Candidate budget must be at least 2")
    scored = []
    for combo in combos:
        pk, pp = predict_v16(values, combo, constants)
        scored.append({"combo": tuple(combo), "pred_keff": pk, "pred_ppf": pp})
    by_combo = {x["combo"]: x for x in scored}
    proposals: List[dict] = []
    used = set()

    def add(combo, source):
        if combo is None or combo not in by_combo:
            return
        if combo in used:
            for row in proposals:
                if row["combo"] == combo and source not in row["proposals"]:
                    row["proposals"].append(source)
                    return
        else:
            row = dict(by_combo[combo])
            row["proposals"] = [source]
            proposals.append(row)
            used.add(combo)

    high = sorted(scored, key=lambda x: (-x["pred_keff"], x["combo"]))
    low = sorted(scored, key=lambda x: (x["pred_keff"], x["combo"]))
    target = min(budget, len(combos))
    add(high[0]["combo"], "v16-proxy-highK")
    add(low[0]["combo"], "v16-proxy-lowK")
    add(hot4, "current-hot4")
    add(cool_window, "current-cool-window")

    rng = random.Random(seed * 2_000_033 + step * 131)
    remaining = [c for c in combos if c not in used]
    rng.shuffle(remaining)
    random_id = 1
    while len(proposals) < target and remaining:
        combo = remaining.pop()
        add(combo, "random-%d" % random_id)
        random_id += 1
    if len(proposals) < target:
        raise RuntimeError("Candidate universe only produced %d/%d unique proposals at step %d" %
                           (len(proposals), target, step))
    return proposals[:target]


def seq_decl(name: str, path: Path) -> str:
    physical = str(path.resolve())
    if "'" in physical or len(physical) > 120:
        raise RuntimeError("Invalid absolute SEQ_BINARY FILE path: %s" % physical)
    return "SEQ_BINARY %s :: FILE '%s' ;\n" % (name, physical)


def inject_seq_files(head: str, input_path: Path, output_path: Path, with_input: bool) -> str:
    match = re.search(r"(?ms)^LINKED_LIST\b.*?;", head)
    if not match:
        raise RuntimeError("Cannot find LINKED_LIST declaration in pinned v16 HEAD")
    declarations = ""
    if with_input:
        declarations += seq_decl("FMSCPTI", input_path)
    declarations += seq_decl("FMSCPTO", output_path)
    return head[:match.end()] + "\n" + declarations + head[match.end():]


def tinst_block(action: Sequence[Tuple[str, int]]) -> str:
    lines = ["FMAP := TINST: FMAP ::", "          EDIT 0", "          TIME 0.8 DAY"]
    for channel, direction in action:
        lines.append("          REFUEL CHAN %s %d" % (channel, direction))
    lines.append("          TIME 1.2 DAY  ;")
    return "\n".join(lines) + "\n"


def dump_burn_block() -> str:
    return "".join("GREP: FMAP :: GETVAL 'BURN-INST' %d >>BV<< ;\nECHO \"BVB %d \" BV ;\n" %
                   (i, i) for i in range(1, NTOT + 1))


def build_deck(constants: dict, input_path: Path, output_path: Path,
               action: Sequence[Tuple[str, int]], import_state: bool) -> str:
    head = inject_seq_files(constants["HEAD"], input_path, output_path, import_state)
    importer = "FMAP := FMAP FMSCPTI ;\n" if import_state else ""
    body = (importer + tinst_block(action) + constants["MID"] + dump_burn_block()
            + "FMSCPTO := FMAP ;\n" + constants["TAIL"])
    return head + body


def extract_metrics(text: str) -> Tuple[Optional[float], Optional[float]]:
    keff = None
    positions = [m.start() for m in re.finditer(r"K-EFFECTIVE", text, flags=re.IGNORECASE)]
    for pos in reversed(positions):
        match = FLOAT_RE.search(text[pos:pos + 180])
        if match:
            keff = float(match.group(0))
            break
    ppf_values = re.findall(r"MAX/AVG\s*=\s*(" + FLOAT_RE.pattern + r")", text, flags=re.IGNORECASE)
    ppf = float(ppf_values[-1]) if ppf_values else None
    return keff, ppf


def extract_burn_vector(result_text: str) -> np.ndarray:
    got: Dict[int, float] = {}
    for line in result_text.splitlines():
        match = BVB_RE.search(line)
        if not match:
            continue
        idx = int(match.group(1))
        if idx in got:
            raise RuntimeError("Duplicate BURN-INST dump index %d" % idx)
        got[idx] = float(match.group(2))
    expected = set(range(1, NTOT + 1))
    if set(got) != expected:
        missing = sorted(expected - set(got))
        extra = sorted(set(got) - expected)
        raise RuntimeError("BURN-INST dump incomplete: %d/%d; missing=%s extra=%s" %
                           (len(got), NTOT, missing[:12], extra[:12]))
    arr = np.asarray([got[i] for i in range(1, NTOT + 1)], dtype=np.float64)
    if not np.isfinite(arr).all():
        raise RuntimeError("BURN-INST dump contains NaN/Inf")
    return arr


def classify(keff: float, ppf: float) -> str:
    if not math.isfinite(keff) or not math.isfinite(ppf):
        raise ValueError("Keff and PPF must be finite")
    if ppf > PPF_FEASIBLE_MAX:
        return "ppf-infeasible"
    if keff < KEFF_LIMIT:
        return "feasible-subcritical"
    if keff == KEFF_LIMIT:
        return "feasible-critical"
    return "feasible-supercritical-review"


def criticality_rank(row: dict) -> Tuple[int, float, float]:
    """The pinned project objective: PPF feasibility first, then approach k=1."""
    keff, ppf = float(row["keff"]), float(row["ppf"])
    if ppf <= PPF_FEASIBLE_MAX:
        if keff <= KEFF_LIMIT:
            return (2, keff, -ppf)
        return (1, -(keff - KEFF_LIMIT), -ppf)
    return (0, -ppf, -abs(keff - KEFF_LIMIT))


def snapshot(path: Path):
    return path.read_bytes() if path.is_file() else None


def restore(path: Path, payload) -> None:
    if payload is None:
        path.unlink(missing_ok=True)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)


def rankdata(values: Sequence[float]) -> np.ndarray:
    arr = np.asarray(values, dtype=np.float64)
    order = np.argsort(arr, kind="mergesort")
    ranks = np.empty(len(arr), dtype=np.float64)
    i = 0
    while i < len(arr):
        j = i + 1
        while j < len(arr) and arr[order[j]] == arr[order[i]]:
            j += 1
        ranks[order[i:j]] = (i + j - 1) / 2.0 + 1.0
        i = j
    return ranks


def spearman(x: Sequence[float], y: Sequence[float]) -> Optional[float]:
    if len(x) < 2 or len(y) != len(x):
        return None
    rx, ry = rankdata(x), rankdata(y)
    if float(np.std(rx)) == 0.0 or float(np.std(ry)) == 0.0:
        return None
    return float(np.corrcoef(rx, ry)[0, 1])


def summarize_rows(rows: Sequence[dict]) -> dict:
    if not rows:
        return {"n": 0}
    ppf_ok = [r for r in rows if float(r["ppf"]) <= PPF_FEASIBLE_MAX]
    joint = [r for r in ppf_ok if float(r["keff"]) <= KEFF_LIMIT]
    strict_sub = [r for r in ppf_ok if float(r["keff"]) < KEFF_LIMIT]
    supercrit = [r for r in ppf_ok if float(r["keff"]) > KEFF_LIMIT]
    return {
        "n": len(rows),
        "ppf_feasible": len(ppf_ok),
        "ppf_infeasible": len(rows) - len(ppf_ok),
        "joint_feasible_keff_le_1": len(joint),
        "strict_subcritical": len(strict_sub),
        "ppf_feasible_supercritical": len(supercrit),
        "mean_keff_all": float(np.mean([r["keff"] for r in rows])),
        "mean_ppf_all": float(np.mean([r["ppf"] for r in rows])),
        "max_ppf": float(max(r["ppf"] for r in rows)),
        "min_keff": float(min(r["keff"] for r in rows)),
        "max_keff": float(max(r["keff"] for r in rows)),
        "best_joint": (max(joint, key=lambda r: (r["keff"], -r["ppf"])) if joint else None),
    }


class Stage6Experiment:
    def __init__(self, root: Path, args):
        self.root = root.resolve()
        self.args = args
        self.setburn = self.root / "data" / "Candu6_proc" / "SetBurnup.c2m"
        self.backup_burn = self.root / "SetBurnup_orig.c2m"
        self.deck_data = self.root / "data" / "Candu6.x2m"
        self.deck_root = self.root / "Candu6.x2m"
        self.result = self.root / "Linux_x86_64" / "Candu6.result"
        self.rdonjon = self.root / "rdonjon"
        self.in_path = self.root / "FMSCPTI"
        self.out_path = self.root / "FMSCPTO"
        self.v16_source_path = find_first([
            self.root / "ai_loop16.py",
            self.root / "换料闭环" / "ai_loop16.py",
            self.root / "DONJON" / "换料闭环" / "ai_loop16.py",
        ], "pinned ai_loop16.py")
        self.v16_csv_path = find_first([
            self.root / "ai_loop16_v16.csv",
            self.root / "换料闭环" / "ai_loop16_v16.csv",
            self.root / "DONJON" / "换料闭环" / "ai_loop16_v16.csv",
        ], "pinned ai_loop16_v16.csv")
        self.constants, self.v16_source_sha256, self.v16_blob_sha1 = extract_v16_constants(self.v16_source_path)
        self.v16_csv_sha256 = sha256_bytes(self.v16_csv_path.read_bytes())
        self.v16_csv_blob_sha1 = git_blob_sha1(self.v16_csv_path.read_bytes())
        if self.v16_csv_blob_sha1 != EXPECTED_V16_CSV_BLOB_SHA1:
            raise RuntimeError("Pinned v16 CSV Git blob mismatch: expected %s, got %s" %
                               (EXPECTED_V16_CSV_BLOB_SHA1, self.v16_csv_blob_sha1))
        self.channels = [line.strip() for line in (self.root / "channels_list.txt").read_text(encoding="utf-8").splitlines()
                         if line.strip()]
        if len(self.channels) != NCH or len(set(self.channels)) != NCH:
            raise RuntimeError("channels_list.txt must contain exactly 380 unique channel names; got %d/%d" %
                               (len(self.channels), len(set(self.channels))))
        if any(not re.fullmatch(r"[A-Z]\d{2}", x) for x in self.channels):
            raise RuntimeError("channels_list.txt contains an invalid channel name")
        if not self.rdonjon.is_file():
            raise FileNotFoundError("Missing DONJON executable: %s" % self.rdonjon)
        if not self.backup_burn.is_file() or not self.setburn.is_file():
            raise FileNotFoundError("Missing SetBurnup_orig.c2m or data/Candu6_proc/SetBurnup.c2m")
        self.base_state = self.backup_burn.read_bytes()
        self.base_state_sha256 = sha256_bytes(self.base_state)
        if self.base_state_sha256 != EXPECTED_BASE_STATE_SHA256:
            raise RuntimeError("Initial-state SHA256 mismatch: expected %s, got %s" %
                               (EXPECTED_BASE_STATE_SHA256, self.base_state_sha256))
        self.initial_burn = parse_initial_burnup(self.base_state.decode("utf-8"))
        self.baseline = self.load_baseline()
        self.max_steps = int(args.steps)
        self.budget = int(args.budget)
        self.seed = int(args.seed)
        self.timeout = int(args.timeout)
        if not (1 <= self.max_steps <= 180):
            raise ValueError("--steps must be between 1 and 180")
        if not (2 <= self.budget <= 12):
            raise ValueError("--budget must be between 2 and 12")
        if self.timeout <= 0:
            raise ValueError("--timeout must be positive")
        raw_state_dir = Path(args.state_dir)
        self.state_dir = raw_state_dir if raw_state_dir.is_absolute() else self.root / raw_state_dir
        self.state_dir = self.state_dir.resolve()
        self.progress_path = self.state_dir / "progress.json"
        self.output_json = self.state_dir / "stage6_round2_results.json"
        self.settings = {
            "steps": self.max_steps,
            "budget": self.budget,
            "seed": self.seed,
            "timeout_seconds": self.timeout,
            "ppf_feasible_max": PPF_FEASIBLE_MAX,
            "keff_limit": KEFF_LIMIT,
            "fixed_lzc": True,
            "time_per_step_days": 2.0,
            "tinst_before_mid": True,
        }

    def load_baseline(self) -> dict:
        with self.v16_csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        if len(rows) != 180:
            raise RuntimeError("Pinned v16 baseline CSV must contain 180 data rows; got %d" % len(rows))
        parsed = []
        for step, row in enumerate(rows, start=1):
            if int(row.get("Step", -1)) != step or int(row.get("Day", -1)) != step * 2:
                raise RuntimeError("v16 baseline CSV Step/Day mismatch at row %d" % step)
            keff, ppf = float(row["Real_Keff"]), float(row["Real_PPF"])
            if not math.isfinite(keff) or not math.isfinite(ppf):
                raise RuntimeError("Non-finite baseline metric at step %d" % step)
            parsed.append({"step": step, "day": step * 2, "keff": keff, "ppf": ppf})
        summary = summarize_rows(parsed)
        summary["first_supercritical_step"] = next((r["step"] for r in parsed if r["keff"] > 1.0), None)
        summary["first_ppf_infeasible_step"] = next((r["step"] for r in parsed if r["ppf"] > PPF_FEASIBLE_MAX), None)
        summary["v16_csv_git_blob_sha1"] = self.v16_csv_blob_sha1
        return summary

    def make_deck(self, step: int, action: Sequence[Tuple[str, int]]) -> str:
        with_input = step > 1
        head = inject_seq_files(self.constants["HEAD"], self.in_path, self.out_path, with_input)
        importer = "FMAP := FMAP FMSCPTI ;\n" if with_input else ""
        deck = (head + importer + tinst_block(action) + self.constants["MID"] + dump_burn_block()
                + "FMSCPTO := FMAP ;\n" + self.constants["TAIL"])
        nlines = len(deck.splitlines())
        if nlines >= 9999:
            raise RuntimeError("DONJON deck instruction limit guard: generated %d lines (must be <9999)" % nlines)
        return deck

    def run_candidate(self, step: int, action: Sequence[Tuple[str, int]], parent_checkpoint: Optional[bytes],
                      candidate_id: int) -> dict:
        self.setburn.write_bytes(self.base_state)
        if step > 1:
            if not parent_checkpoint:
                raise RuntimeError("Step %d requires a non-empty parent FMAP checkpoint" % step)
            self.in_path.write_bytes(parent_checkpoint)
        else:
            self.in_path.unlink(missing_ok=True)
        self.out_path.unlink(missing_ok=True)
        deck = self.make_deck(step, action)
        self.deck_data.write_text(deck, encoding="utf-8")
        self.deck_root.write_text(deck, encoding="utf-8")
        self.result.unlink(missing_ok=True)
        start = time.time()
        try:
            cp = subprocess.run(["./rdonjon", "Candu6.x2m"], cwd=str(self.root),
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, errors="replace", timeout=self.timeout, check=False)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("Step %d candidate %d timed out after %ds" %
                               (step, candidate_id, self.timeout)) from exc
        elapsed = time.time() - start
        result_text = self.result.read_text(encoding="utf-8", errors="replace") if self.result.is_file() else ""
        combined = cp.stdout + "\n" + result_text
        if cp.returncode != 0:
            tail = "\n".join(combined.splitlines()[-60:])
            raise RuntimeError("DONJON step %d candidate %d exit=%d:\n%s" %
                               (step, candidate_id, cp.returncode, tail))
        keff, ppf = extract_metrics(combined)
        if keff is None or ppf is None or not math.isfinite(keff) or not math.isfinite(ppf):
            tail = "\n".join(combined.splitlines()[-60:])
            raise RuntimeError("DONJON step %d candidate %d metrics parse failed:\n%s" %
                               (step, candidate_id, tail))
        try:
            burn = extract_burn_vector(result_text)
        except Exception as exc:
            tail = "\n".join(result_text.splitlines()[-40:])
            raise RuntimeError("DONJON step %d candidate %d BURN-INST parse failed: %s\n%s" %
                               (step, candidate_id, exc, tail)) from exc
        if not self.out_path.is_file() or self.out_path.stat().st_size <= 0:
            tail = "\n".join(combined.splitlines()[-60:])
            raise RuntimeError("DONJON step %d candidate %d did not produce non-empty FMSCPTO:\n%s" %
                               (step, candidate_id, tail))
        checkpoint = self.out_path.read_bytes()
        if not checkpoint:
            raise RuntimeError("DONJON step %d candidate %d produced an empty checkpoint" % (step, candidate_id))
        return {
            "candidate_id": candidate_id,
            "keff": float(keff),
            "ppf": float(ppf),
            "class": classify(float(keff), float(ppf)),
            "seconds": round(elapsed, 3),
            "channels": [x[0] for x in action],
            "directions": [int(x[1]) for x in action],
            "returncode": int(cp.returncode),
            "burn": burn,
            "checkpoint": checkpoint,
            "checkpoint_sha256": sha256_bytes(checkpoint),
            "checkpoint_bytes": len(checkpoint),
        }

    def _state_dir_prepare(self):
        if self.args.fresh:
            if self.state_dir.exists():
                shutil.rmtree(self.state_dir)
            self.output_json.unlink(missing_ok=True)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        if self.in_path.exists() or self.out_path.exists():
            raise FileExistsError("FMSCPTI/FMSCPTO already exists; inspect it before running: %s %s" %
                                  (self.in_path, self.out_path))

    def _load_progress(self):
        if not self.progress_path.exists():
            leftovers = list(self.state_dir.glob("fmap_step_*.bin"))
            if leftovers:
                raise RuntimeError("Found orphaned Stage 6 checkpoint without progress.json; use --fresh only after review")
            return {
                "schema": "stage6-criticality-closed-loop-v1",
                "settings": self.settings,
                "base_state_sha256": self.base_state_sha256,
                "v16_source_sha256": self.v16_source_sha256,
                "v16_blob_sha1": self.v16_blob_sha1,
                "v16_csv_sha256": self.v16_csv_sha256,
                "v16_csv_blob_sha1": self.v16_csv_blob_sha1,
                "completed_steps": 0,
                "current_burn": self.initial_burn.tolist(),
                "last_used": [-999] * NCH,
                "steps_data": [],
                "checkpoint_file": None,
                "checkpoint_sha256": None,
            }, None
        data = json.loads(self.progress_path.read_text(encoding="utf-8"))
        expected = {
            "schema": "stage6-criticality-closed-loop-v1",
            "settings": self.settings,
            "base_state_sha256": self.base_state_sha256,
            "v16_source_sha256": self.v16_source_sha256,
            "v16_blob_sha1": self.v16_blob_sha1,
            "v16_csv_sha256": self.v16_csv_sha256,
            "v16_csv_blob_sha1": self.v16_csv_blob_sha1,
        }
        for key, value in expected.items():
            if data.get(key) != value:
                raise RuntimeError("Resume metadata mismatch for %s; use a separate --state-dir or explicit --fresh" % key)
        completed = int(data.get("completed_steps", -1))
        if not (0 <= completed <= self.max_steps):
            raise RuntimeError("Invalid completed_steps in progress.json")
        if len(data.get("steps_data", [])) != completed:
            raise RuntimeError("Progress ledger step count does not match completed_steps")
        parent = None
        if completed:
            cp_path = self.state_dir / str(data.get("checkpoint_file"))
            if not cp_path.is_file():
                raise FileNotFoundError("Missing persisted FMAP checkpoint: %s" % cp_path)
            parent = cp_path.read_bytes()
            digest = sha256_bytes(parent)
            if digest != data.get("checkpoint_sha256"):
                raise RuntimeError("Persisted FMAP checkpoint SHA256 mismatch")
        return data, parent

    def _persist_step(self, progress: dict, step: int, winner: dict, candidate_rows: list):
        winner_row = winner["row"]
        checkpoint = winner["checkpoint"]
        ck_name = "fmap_step_%03d.bin" % step
        ck_path = self.state_dir / ck_name
        atomic_write_bytes(ck_path, checkpoint)
        progress["completed_steps"] = step
        progress["current_burn"] = winner["burn"].tolist()
        last_used = list(progress["last_used"])
        for channel in winner_row["channels"]:
            idx = self.channels.index(channel)
            last_used[idx] = step
        progress["last_used"] = last_used
        progress["steps_data"].append({
            "step": step,
            "day": step * 2,
            "selected": dict(winner_row),
            "candidate_rows": candidate_rows,
            "n_ppf_feasible_candidates": sum(1 for r in candidate_rows if r["ppf"] <= PPF_FEASIBLE_MAX),
            "n_joint_feasible_candidates": sum(1 for r in candidate_rows
                                                if r["ppf"] <= PPF_FEASIBLE_MAX and r["keff"] <= KEFF_LIMIT),
        })
        progress["checkpoint_file"] = ck_name
        progress["checkpoint_sha256"] = sha256_bytes(checkpoint)
        atomic_write_json(self.progress_path, progress)
        # Only the newest checkpoint is needed for resume; the progress JSON is the source of truth.
        for old in self.state_dir.glob("fmap_step_*.bin"):
            if old.name != ck_name:
                old.unlink(missing_ok=True)
        print("  [CHECKPOINT] step=%d size=%d sha256=%s" %
              (step, len(checkpoint), progress["checkpoint_sha256"][:16]), flush=True)

    def _run_search(self):
        progress, parent_checkpoint = self._load_progress()
        completed = int(progress["completed_steps"])
        if completed == self.max_steps:
            print("RESUME: this run is already complete; regenerating report from saved progress.", flush=True)
            self.write_final_results(progress)
            return
        burn = np.asarray(progress["current_burn"], dtype=np.float64)
        if burn.shape != (NTOT,) or not np.isfinite(burn).all():
            raise RuntimeError("Persisted current_burn is invalid")
        last_used = [int(x) for x in progress["last_used"]]
        if len(last_used) != NCH:
            raise RuntimeError("Persisted last_used vector must have 380 entries")
        total_new_calls = 0
        print("========== Stage 6 / Round 2: dynamic criticality-constrained search ==========")
        print("DONJON root=%s" % self.root)
        print("Initial state SHA256=%s" % self.base_state_sha256)
        print("v16 source blob=%s; v16 180-step CSV blob=%s" %
              (self.v16_blob_sha1, self.v16_csv_blob_sha1))
        print("Baseline v16: PPF-feasible=%d/180; Keff<=1=%d/180; avgK=%.7f; maxPPF=%.4f; firstK>1=%s" %
              (self.baseline["ppf_feasible"], self.baseline["joint_feasible_keff_le_1"],
               self.baseline["mean_keff_all"], self.baseline["max_ppf"],
               str(self.baseline["first_supercritical_step"])))
        print("Target: 180 steps x 2 days; per-step candidate budget=%d; seed=%d; fixed LZC." %
              (self.budget, self.seed))
        print("Selection: PPF<=%.4f first; then Keff<=1 and maximize Keff from below; DONJON true values only." %
              PPF_FEASIBLE_MAX)
        print("Proxy scope: old v16 Keff/PPF Ridge scores propose actions only; dynamic validity is audited, never assumed.")
        print("Resume state: completed_steps=%d/%d" % (completed, self.max_steps), flush=True)

        for step in range(completed + 1, self.max_steps + 1):
            heat, signs, order, pool, combos, hot4, cool_window = build_dynamic_pool(
                burn, last_used, step, self.seed)
            proposals = make_proposals(burn, self.channels, self.constants, combos,
                                       hot4, cool_window, self.budget, self.seed, step)
            parent = parent_checkpoint
            evaluated = []
            winner_full = None
            print("\nSTEP %03d/%03d day=%d | pool=%d combos=%d | evaluating=%d candidates" %
                  (step, self.max_steps, step * 2, len(pool), len(combos), len(proposals)), flush=True)
            for candidate_id, proposal in enumerate(proposals, start=1):
                action = [(self.channels[i], int(signs[i])) for i in proposal["combo"]]
                # Identical parent bytes are rewritten/imported for every branch; candidates never chain into each other.
                result = self.run_candidate(step, action, parent, candidate_id)
                total_new_calls += 1
                row = {
                    "candidate_id": candidate_id,
                    "proposals": list(proposal["proposals"]),
                    "channels": result["channels"],
                    "directions": result["directions"],
                    "pred_keff": float(proposal["pred_keff"]),
                    "pred_ppf": float(proposal["pred_ppf"]),
                    "keff": result["keff"],
                    "ppf": result["ppf"],
                    "class": result["class"],
                    "seconds": result["seconds"],
                    "returncode": result["returncode"],
                    "checkpoint_bytes": result["checkpoint_bytes"],
                    "checkpoint_sha256": result["checkpoint_sha256"],
                }
                evaluated.append(row)
                # Only keep the winning FMAP bytes in memory; candidate branches all start from parent.
                if winner_full is None or criticality_rank(row) > criticality_rank(winner_full["row"]):
                    winner_full = {"row": row, "burn": result["burn"], "checkpoint": result["checkpoint"]}
                self.out_path.unlink(missing_ok=True)
                self.in_path.unlink(missing_ok=True)
                print("  cand %d %-24s K=%.7f PPF=%.4f %-28s | %s" %
                      (candidate_id, "+".join(row["proposals"]), row["keff"], row["ppf"], row["class"],
                       " ".join(row["channels"])), flush=True)
            if winner_full is None:
                raise RuntimeError("No candidate completed at step %d" % step)
            selected_row = winner_full["row"]
            # Keep all per-candidate results and the winning FMAP checkpoint; drop array/checkpoint bytes from JSON.
            self._persist_step(progress, step, winner_full, evaluated)
            parent_checkpoint = winner_full["checkpoint"]
            burn = winner_full["burn"]
            last_used = [int(x) for x in progress["last_used"]]
            total_feasible = sum(1 for r in evaluated if r["ppf"] <= PPF_FEASIBLE_MAX and r["keff"] <= 1.0)
            print("SELECT step=%03d day=%3d K=%.7f PPF=%.4f class=%s joint=%d/%d actions=%s dirs=%s" %
                  (step, step * 2, selected_row["keff"], selected_row["ppf"], selected_row["class"],
                   total_feasible, len(evaluated), " ".join(selected_row["channels"]),
                   " ".join("%+d" % d for d in selected_row["directions"])), flush=True)
            if step == min(5, self.max_steps):
                print("LIVE PIPELINE CHECK PASS after %d step(s): candidate branching, full-FMAP restart, BURN dump and metric parser completed." % step, flush=True)

        self.write_final_results(progress)

    def build_summary(self, result: dict) -> dict:
        steps_data = result["steps_data"]
        selected = [x["selected"] | {"step": x["step"], "day": x["day"]} for x in steps_data]
        all_candidates = [r | {"step": x["step"], "day": x["day"]}
                          for x in steps_data for r in x["candidate_rows"]]
        trajectory = summarize_rows(selected)
        trajectory["first_supercritical_step"] = next((r["step"] for r in selected if r["keff"] > 1.0), None)
        trajectory["first_ppf_infeasible_step"] = next((r["step"] for r in selected
                                                          if r["ppf"] > PPF_FEASIBLE_MAX), None)
        trajectory["consecutive_joint_feasible_max"] = 0
        run_len = 0
        for row in selected:
            if row["ppf"] <= PPF_FEASIBLE_MAX and row["keff"] <= 1.0:
                run_len += 1
                trajectory["consecutive_joint_feasible_max"] = max(
                    trajectory["consecutive_joint_feasible_max"], run_len)
            else:
                run_len = 0
        trajectory["best_joint_step"] = None
        joint_selected = [r for r in selected if r["ppf"] <= PPF_FEASIBLE_MAX and r["keff"] <= 1.0]
        if joint_selected:
            trajectory["best_joint_step"] = max(joint_selected, key=lambda r: (r["keff"], -r["ppf"]))
        pred_k_corrs, pred_p_corrs = [], []
        source_rows: Dict[str, list] = {}
        per_step = []
        for step_data in steps_data:
            cands = step_data["candidate_rows"]
            per_step.append({
                "step": step_data["step"],
                "pred_keff_spearman": spearman([r["pred_keff"] for r in cands], [r["keff"] for r in cands]),
                "pred_ppf_spearman": spearman([r["pred_ppf"] for r in cands], [r["ppf"] for r in cands]),
            })
            if per_step[-1]["pred_keff_spearman"] is not None:
                pred_k_corrs.append(per_step[-1]["pred_keff_spearman"])
            if per_step[-1]["pred_ppf_spearman"] is not None:
                pred_p_corrs.append(per_step[-1]["pred_ppf_spearman"])
        for row in all_candidates:
            for source in row["proposals"]:
                source_rows.setdefault(source, []).append(row)
        by_source = {}
        for source, rows in sorted(source_rows.items()):
            by_source[source] = summarize_rows(rows)
        return {
            "trajectory": trajectory,
            "baseline_v16": self.baseline,
            "candidate_evaluations": summarize_rows(all_candidates),
            "candidate_source_summary": by_source,
            "mean_within_step_pred_keff_spearman": float(np.mean(pred_k_corrs)) if pred_k_corrs else None,
            "mean_within_step_pred_ppf_spearman": float(np.mean(pred_p_corrs)) if pred_p_corrs else None,
            "within_step_correlation_n": len(pred_k_corrs),
            "selected_step_count": len(selected),
            "candidate_row_count": len(all_candidates),
        }

    def write_final_results(self, progress: dict):
        report = {
            "schema": "stage6-criticality-closed-loop-v1",
            "settings": self.settings,
            "base_state_sha256": self.base_state_sha256,
            "v16_source_sha256": self.v16_source_sha256,
            "v16_blob_sha1": self.v16_blob_sha1,
            "v16_csv_sha256": self.v16_csv_sha256,
            "v16_csv_blob_sha1": self.v16_csv_blob_sha1,
            "completed_steps": int(progress["completed_steps"]),
            "steps_data": progress["steps_data"],
        }
        report["summary"] = self.build_summary(report)
        atomic_write_json(self.output_json, report)
        root_copy = self.root / "stage6_round2_results.json"
        atomic_write_json(root_copy, report)
        self.print_report(report)

    def print_report(self, report: dict):
        summary = report["summary"]
        trajectory = summary["trajectory"]
        baseline = summary["baseline_v16"]
        print("\n========== ROUND 2 FINAL SUMMARY ==========")
        print("Completed=%d/%d; candidate evaluations=%d; DONJON calls are all fresh true calculations." %
              (report["completed_steps"], self.max_steps, summary["candidate_row_count"]))
        print("v16 baseline: PPF-feasible=%d/180; joint Keff<=1=%d/180; meanK=%.7f; maxPPF=%.4f; first K>1 step=%s" %
              (baseline["ppf_feasible"], baseline["joint_feasible_keff_le_1"], baseline["mean_keff_all"],
               baseline["max_ppf"], str(baseline["first_supercritical_step"])))
        print("Round2 trajectory: PPF-feasible=%d/%d; PPF-infeasible=%d; joint-feasible=%d/%d; strict-subcritical=%d; supercritical-review=%d" %
              (trajectory["ppf_feasible"], trajectory["n"], trajectory["ppf_infeasible"],
               trajectory["joint_feasible_keff_le_1"], trajectory["n"], trajectory["strict_subcritical"],
               trajectory["ppf_feasible_supercritical"]))
        print("Round2 meanK(all)=%.7f meanPPF(all)=%.4f; maxK=%.7f maxPPF=%.4f; first K>1=%s; first PPF>%.4f=%s; longest joint-feasible streak=%d" %
              (trajectory["mean_keff_all"], trajectory["mean_ppf_all"], trajectory["max_keff"],
               trajectory["max_ppf"], str(trajectory["first_supercritical_step"]), PPF_FEASIBLE_MAX,
               str(trajectory["first_ppf_infeasible_step"]), trajectory["consecutive_joint_feasible_max"]))
        k_corr = summary["mean_within_step_pred_keff_spearman"]
        p_corr = summary["mean_within_step_pred_ppf_spearman"]
        k_text = "NA" if k_corr is None else "%.4f" % k_corr
        p_text = "NA" if p_corr is None else "%.4f" % p_corr
        print("Dynamic within-step proxy Spearman: Keff=%s PPF=%s across %d step-wise comparisons" %
              (k_text, p_text, summary["within_step_correlation_n"]))
        print("Candidate source summary:")
        for source, stats in summary["candidate_source_summary"].items():
            print("  %-22s n=%d joint=%d/%d PPFbad=%d meanK=%.7f meanPPF=%.4f" %
                  (source, stats.get("n", 0), stats.get("joint_feasible_keff_le_1", 0), stats.get("n", 0),
                   stats.get("ppf_infeasible", 0), stats.get("mean_keff_all", float("nan")),
                   stats.get("mean_ppf_all", float("nan"))))
        print("\nSTEP_LEDGER_BEGIN")
        print("step,day,Keff,PPF,class,joint_candidates,budget,channels,directions,proposals")
        for item in report["steps_data"]:
            row = item["selected"]
            print("%d,%d,%.7f,%.4f,%s,%d,%d,%s,%s,%s" %
                  (item["step"], item["day"], row["keff"], row["ppf"], row["class"],
                   item["n_joint_feasible_candidates"], len(item["candidate_rows"]),
                   "+".join(row["channels"]), "/".join("%+d" % d for d in row["directions"]),
                   "+".join(row["proposals"])))
        print("STEP_LEDGER_END")
        print("Results JSON: %s" % self.output_json)
        print("Progress JSON: %s" % self.progress_path)
        completed = int(report.get("completed_steps", 0))
        print("Selected FMAP checkpoint: %s" %
              (self.state_dir / ("fmap_step_%03d.bin" % completed) if completed else "none"))

    def self_test(self):
        test_head = "PROCEDURE assertS ;\nLINKED_LIST GEOM MATEX FMAP ;\nMODULE TINST: ;\n"
        test_constants = {
            "HEAD": test_head,
            "MID": "LINKED_LIST CPOREFL ;\nFLUX := FLUD: SYSTEM TRACK :: EDIT 0 ;\nPOWER NEWFLUX := FLPOW: FMAP FLUX TRACK MATEX :: EDIT 2 ;\n",
            "TAIL": "GREP: FLUX :: GETVAL \"K-EFFECTIVE\" 1 >>Keff<< ;\nEND: ;\nQUIT .\n",
            "MEAN": [0.0] * 20,
            "SCALE": [1.0] * 20,
            "COEF_K": [0.001] * 20,
            "COEF_P": [0.001] * 20,
            "B": [0.99, 1.3],
        }
        test_root = Path("/tmp/stage6-self-test")
        deck = build_deck(test_constants, test_root / "FMSCPTI", test_root / "FMSCPTO",
                          [("A01", 8), ("B02", -8), ("C03", 8), ("D04", -8)], True)
        assert "SEQ_BINARY FMSCPTI :: FILE '" in deck
        assert "SEQ_BINARY FMSCPTO :: FILE '" in deck
        assert deck.index("FMAP := FMAP FMSCPTI ;") < deck.index("FMAP := TINST:")
        assert deck.index("TIME 0.8 DAY") < deck.index("REFUEL CHAN A01 8") < deck.index("TIME 1.2 DAY")
        assert deck.index("FLUX := FLUD:") < deck.index("GETVAL 'BURN-INST'") < deck.index("FMSCPTO := FMAP ;")
        assert deck.count("GETVAL 'BURN-INST'") == NTOT
        assert len(deck.splitlines()) < 9999
        dummy = np.arange(NTOT, dtype=np.float64) + 1.0
        last = [-999] * NCH
        channels = ["%s%02d" % (chr(65 + (i // 99) % 26), (i % 99) + 1) for i in range(NCH)]
        # Generate deterministic unique legal candidates for proposal uniqueness.
        _, _, _, _, combos, hot4, cool = build_dynamic_pool(dummy, last, 1, 17)
        proposals = make_proposals(dummy, channels, test_constants, combos, hot4, cool, 6, 17, 1)
        assert len(proposals) == 6 and len({x["combo"] for x in proposals}) == 6
        for p in proposals:
            assert len(p["combo"]) == 4 and len(set(p["combo"])) == 4
            pk, pp = p["pred_keff"], p["pred_ppf"]
            assert math.isfinite(pk) and math.isfinite(pp)
        values = {i: float(i) for i in range(1, NTOT + 1)}
        result_text = "\n".join("> | BVB %d %.5f" % (i, values[i]) for i in range(1, NTOT + 1))
        assert np.array_equal(extract_burn_vector(result_text), np.arange(NTOT, dtype=np.float64) + 1.0)
        assert extract_metrics("K-EFFECTIVE: 0.9999990\nMAX/AVG = 1.3999") == (0.999999, 1.3999)
        assert classify(0.9999, 1.3999) == "feasible-subcritical"
        assert classify(1.0001, 1.3999) == "feasible-supercritical-review"
        assert classify(0.9999, 1.4000) == "ppf-infeasible"
        assert criticality_rank({"keff": 0.9999, "ppf": 1.3999}) > criticality_rank({"keff": 1.0001, "ppf": 1.3999})
        print("SELF-TEST PASS: deck timing/import/export order, 4560-value dump completeness, candidate legality/diversity, objective ranking and metric parsing.")

    def run(self):
        if self.args.self_test_only:
            self.self_test()
            return
        if self.args.report_only:
            if not self.output_json.is_file():
                raise FileNotFoundError("No Stage 6 results JSON at %s" % self.output_json)
            report = json.loads(self.output_json.read_text(encoding="utf-8"))
            self.print_report(report)
            return
        if self.args.dry_run:
            self.self_test()
            _, signs, _, _, combos, hot4, cool = build_dynamic_pool(
                self.initial_burn, [-999] * NCH, 1, self.seed)
            proposals = make_proposals(self.initial_burn, self.channels, self.constants, combos,
                                       hot4, cool, self.budget, self.seed, 1)
            sample_action = [(self.channels[i], int(signs[i])) for i in proposals[0]["combo"]]
            deck = self.make_deck(1, sample_action)
            print("DRY-RUN PASS: step1 candidates=%d; deck_lines=%d; no DONJON call executed." %
                  (len(proposals), len(deck.splitlines())))
            return
        self._state_dir_prepare()
        protected_paths = (self.setburn, self.deck_data, self.deck_root, self.result)
        protected = {p: snapshot(p) for p in protected_paths}
        try:
            self._run_search()
        finally:
            self.in_path.unlink(missing_ok=True)
            self.out_path.unlink(missing_ok=True)
            restore_errors = []
            for path, payload in protected.items():
                try:
                    restore(path, payload)
                except Exception as exc:
                    restore_errors.append("%s: %s" % (path, exc))
            if restore_errors:
                print("CRITICAL: failed to restore protected files:\n" + "\n".join(restore_errors), flush=True)
                raise RuntimeError("DONJON protected-file restoration failed")
            print("RESTORE PASS: SetBurnup.c2m, data/Candu6.x2m, root Candu6.x2m and original Candu6.result restored byte-for-byte.", flush=True)


def main(argv: Optional[Sequence[str]] = None):
    parser = argparse.ArgumentParser(description="Dynamic 180-step DONJON criticality-constrained search")
    parser.add_argument("--steps", type=int, default=180, help="number of 2-day steps (max 180)")
    parser.add_argument("--budget", type=int, default=6, help="DONJON candidate evaluations per step (2..12)")
    parser.add_argument("--seed", type=int, default=20261205)
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--state-dir", default="stage6_round2_state")
    parser.add_argument("--fresh", action="store_true", help="start a new run by deleting this run's progress/checkpoint directory")
    parser.add_argument("--self-test-only", action="store_true")
    parser.add_argument("--dry-run", action="store_true", help="validate inputs and deck size without DONJON calls")
    parser.add_argument("--report-only", action="store_true", help="print the saved result report; no DONJON calls")
    args = parser.parse_args(argv)
    if args.self_test_only:
        Stage6Experiment.self_test(object.__new__(Stage6Experiment))
        return
    root = locate_root()
    experiment = Stage6Experiment(root, args)
    experiment.run()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("INTERRUPTED: protected DONJON files are restored by finally; completed steps remain resumable.", file=sys.stderr)
        raise
