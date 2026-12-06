#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 5: GA + BP single-state benchmark against the existing Stage 2 cache.

Purpose
-------
Complete the missing GA and BP arms without re-running the existing 142 DONJON
observations. Both methods use the exact v16 top-30 / 0.72 heat-sum candidate
universe, the same official initial state, the same 0.8 DAY -> REFUEL -> 1.2 DAY
physics deck, and 16 action assignments per seed (11, 22, 33).

GA uses DONJON results (or exact matching cached DONJON results) as fitness.
BP is deliberately scoped to the fixed initial state: unordered 380-channel
binary action features -> (Keff, PPF). It is cross-validated, then its Keff
prediction ranks candidates. Predicted PPF is diagnostic only and NEVER a hard
constraint; every selected action is checked by DONJON.

Run from the DONJON root after placing this script, stage2_donjon_cache.json,
and the saved Stage 3 terminal output as stage3_terminal_output.txt in the root
(or pass --cache and --stage3-output). Requires Python 3.10+ and NumPy.

    python3 -u stage5_ga_bp_benchmark.py --self-test-only
    python3 -u stage5_ga_bp_benchmark.py

The script writes stage5_ga_bp_results.json (including partial results after an
interruption), and restores all touched DONJON files byte-for-byte in finally.
It does not modify ai_loop16.py, v16/v17 outputs, the Stage 2 cache, or main.
"""

from __future__ import annotations

import argparse
import ast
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
from pathlib import Path
from typing import Dict, Iterable, List, Sequence, Tuple

import numpy as np

NTOT = 4560
NCH = 380
POOL_SIZE = 30
MAX_POOL_COMBOS = 1400
N_PER_METHOD = 16
SEEDS = (11, 22, 33)
PPF_FEASIBLE_MAX = 1.3999
PPF_BOUNDARY = 1.4000
EXPECTED_BASE_STATE_SHA256 = "5def67be80e094c4504e75cb7429dfbd317b954bbc6e9c1565d3d41ab3d7df52"
EXPECTED_V16_BLOB_SHA1 = "c3f6f30c271e4186006a34ebfbc860e60bd7674c"
FLOAT_RE = re.compile(r"[-+]?(?:\d+\.\d*|\.\d+)(?:[Ee][-+]?\d+)?")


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


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def git_blob_sha1(data: bytes) -> str:
    header = b"blob " + str(len(data)).encode("ascii") + b"\0"
    return hashlib.sha1(header + data).hexdigest()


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
        "Cannot find the pinned ai_loop16.py under the DONJON root. "
        "Put the exact v16 source in <Donjon root>/ai_loop16.py or "
        "<Donjon root>/换料闭环/ai_loop16.py."
    )


def extract_v16_constants(source_path: Path):
    data = source_path.read_bytes()
    blob_sha = git_blob_sha1(data)
    if blob_sha != EXPECTED_V16_BLOB_SHA1:
        raise RuntimeError(
            "ai_loop16.py Git blob mismatch: expected %s, got %s" %
            (EXPECTED_V16_BLOB_SHA1, blob_sha)
        )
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
        raise RuntimeError("Pinned v16 source lacks literals: %s" % sorted(missing))
    for key in ("MEAN", "SCALE", "COEF_K", "COEF_P"):
        if len(found[key]) != 20:
            raise RuntimeError("v16 %s must have 20 entries" % key)
    if len(found["B"]) != 2:
        raise RuntimeError("v16 B must have 2 entries")
    return found, sha256_bytes(data), blob_sha


def parse_burnup(text: str) -> np.ndarray:
    lines = text.splitlines()
    try:
        ib = next(i for i, line in enumerate(lines) if line.strip().startswith("INST-BVAL"))
        ip = next(i for i, line in enumerate(lines) if i > ib and line.strip().startswith("BUNDLE-POW"))
    except StopIteration as exc:
        raise RuntimeError("SetBurnup_orig.c2m lacks INST-BVAL or BUNDLE-POW") from exc
    raw = " ".join(lines[ib + 1:ip]).replace(";", " ")
    vals = [float(x) for x in FLOAT_RE.findall(raw)]
    if len(vals) < NTOT:
        raise RuntimeError("Parsed only %d/%d BURN-INST values" % (len(vals), NTOT))
    arr = np.asarray(vals[:NTOT], dtype=np.float64)
    if not np.all(np.isfinite(arr)):
        raise RuntimeError("Initial BURN-INST contains NaN/Inf")
    return arr


def build_candidate_universe(values: np.ndarray, seed: int):
    a = np.asarray([values[(c - 1)::NCH][4:12].mean() for c in range(1, NCH + 1)])
    b = np.asarray([values[(c - 1)::NCH][:8].mean() for c in range(1, NCH + 1)])
    heat = np.maximum(a, b)
    signs = np.where(a >= b, 8, -8).astype(int)
    order = [int(x) for x in np.argsort(-heat)]
    pool = order[:POOL_SIZE]
    top4 = tuple(sorted(pool[:4]))
    top4_sum = float(heat[order[:4]].sum())
    combos = [
        tuple(sorted(int(x) for x in combo))
        for combo in itertools.combinations(pool, 4)
        if float(heat[list(combo)].sum()) >= 0.72 * top4_sum
    ]
    combos = list(dict.fromkeys(combos))
    if not combos:
        combos = [top4]
    if len(combos) > MAX_POOL_COMBOS:
        combos = random.Random(seed).sample(combos, MAX_POOL_COMBOS)
    if top4 not in combos:
        combos.append(top4)
    return heat, signs, pool, combos


def predict_v16(values: np.ndarray, combo: Sequence[int], constants) -> Tuple[float, float]:
    features = [float(values.mean()), float(values.max()), float(values.min()), float(values.std())]
    for idx in combo:
        axial = values[int(idx)::NCH]
        features.extend([float(axial.mean()), float(axial.max()), float(axial.min()), float(axial.std())])
    x = np.asarray(features, dtype=np.float64)
    z = (x - np.asarray(constants["MEAN"], dtype=np.float64)) / np.asarray(constants["SCALE"], dtype=np.float64)
    pred_k = float(z @ np.asarray(constants["COEF_K"], dtype=np.float64) + constants["B"][0])
    pred_p = float(z @ np.asarray(constants["COEF_P"], dtype=np.float64) + constants["B"][1])
    return pred_k, pred_p


def rank_key(keff: float, ppf: float):
    if ppf <= PPF_FEASIBLE_MAX:
        if keff <= 1.0:
            return (2, keff, -ppf)
        return (1, -(keff - 1.0), -ppf)
    return (0, -ppf, -abs(keff - 1.0))


def action_key(combo: Sequence[int]) -> str:
    return "|".join(str(int(x)) for x in sorted(combo))


def action_features(combo: Sequence[int]) -> np.ndarray:
    x = np.zeros(NCH, dtype=np.float64)
    for idx in combo:
        x[int(idx)] = 1.0
    return x


def rankdata(values: np.ndarray) -> np.ndarray:
    values = np.asarray(values, dtype=np.float64)
    order = np.argsort(values, kind="mergesort")
    ranks = np.empty(len(values), dtype=np.float64)
    i = 0
    while i < len(order):
        j = i + 1
        while j < len(order) and values[order[j]] == values[order[i]]:
            j += 1
        avg = (i + 1 + j) / 2.0
        ranks[order[i:j]] = avg
        i = j
    return ranks


def spearman(a: np.ndarray, b: np.ndarray) -> float:
    ra, rb = rankdata(a), rankdata(b)
    if np.std(ra) == 0 or np.std(rb) == 0:
        return float("nan")
    return float(np.corrcoef(ra, rb)[0, 1])


def relu(x):
    return np.maximum(x, 0.0)


def fit_bp_model(X: np.ndarray, Y: np.ndarray, seed: int, max_epochs: int = 240):
    """One-hidden-layer BP/MLP with Adam and an internal early-stopping split."""
    rng = np.random.default_rng(seed)
    n = len(X)
    if n < 30:
        raise ValueError("BP training fold too small: %d" % n)
    order = rng.permutation(n)
    val_n = max(8, int(round(n * 0.15)))
    val_idx, train_idx = order[:val_n], order[val_n:]
    Xtr, Xval = X[train_idx], X[val_idx]
    ymean = Y[train_idx].mean(axis=0)
    yscale = Y[train_idx].std(axis=0)
    yscale = np.where(yscale < 1e-10, 1.0, yscale)
    Ytr = (Y[train_idx] - ymean) / yscale
    Yval = (Y[val_idx] - ymean) / yscale

    hidden = 64
    W1 = rng.normal(0.0, math.sqrt(2.0 / X.shape[1]), size=(X.shape[1], hidden))
    b1 = np.zeros(hidden)
    W2 = rng.normal(0.0, math.sqrt(2.0 / hidden), size=(hidden, 2))
    b2 = np.zeros(2)
    params = [W1, b1, W2, b2]
    m = [np.zeros_like(p) for p in params]
    v = [np.zeros_like(p) for p in params]
    beta1, beta2, lr, eps, wd = 0.9, 0.999, 0.002, 1e-8, 1e-4
    best_loss = float("inf")
    best_params = None
    best_epoch = 0
    patience, stale, batch_size = 30, 0, 32
    step = 0

    for epoch in range(max_epochs):
        perm = rng.permutation(len(Xtr))
        for start in range(0, len(perm), batch_size):
            ix = perm[start:start + batch_size]
            xb, yb = Xtr[ix], Ytr[ix]
            z1 = xb @ W1 + b1
            h = relu(z1)
            pred = h @ W2 + b2
            err = pred - yb
            scale = 2.0 / max(1, len(ix))
            gW2 = h.T @ err * scale + wd * W2
            gb2 = err.sum(axis=0) * scale
            gh = (err @ W2.T) * (z1 > 0)
            gW1 = xb.T @ gh * scale + wd * W1
            gb1 = gh.sum(axis=0) * scale
            grads = [gW1, gb1, gW2, gb2]
            step += 1
            for i, (p, g) in enumerate(zip(params, grads)):
                m[i] = beta1 * m[i] + (1 - beta1) * g
                v[i] = beta2 * v[i] + (1 - beta2) * (g * g)
                mh = m[i] / (1 - beta1 ** step)
                vh = v[i] / (1 - beta2 ** step)
                p -= lr * mh / (np.sqrt(vh) + eps)

        val_pred = relu(Xval @ W1 + b1) @ W2 + b2
        val_loss = float(np.mean((val_pred - Yval) ** 2) + wd * (np.sum(W1 * W1) + np.sum(W2 * W2)))
        if val_loss < best_loss - 1e-6:
            best_loss = val_loss
            best_params = [p.copy() for p in params]
            best_epoch = epoch + 1
            stale = 0
        else:
            stale += 1
            if stale >= patience:
                break

    if best_params is None:
        best_params = [p.copy() for p in params]
        best_epoch = epoch + 1
    return {"W1": best_params[0], "b1": best_params[1], "W2": best_params[2], "b2": best_params[3],
            "ymean": ymean, "yscale": yscale, "best_epoch": best_epoch, "val_loss": best_loss}


def bp_predict(model, X: np.ndarray) -> np.ndarray:
    scaled = relu(X @ model["W1"] + model["b1"]) @ model["W2"] + model["b2"]
    return scaled * model["yscale"] + model["ymean"]


def cross_validate_bp(X: np.ndarray, Y: np.ndarray, seed: int = 20261205):
    n = len(X)
    k = 5
    rng = np.random.default_rng(seed)
    order = rng.permutation(n)
    folds = np.array_split(order, k)
    oof = np.zeros_like(Y)
    models = []
    epochs = []
    for fold_id, test_idx in enumerate(folds):
        train_idx = np.setdiff1d(np.arange(n), test_idx, assume_unique=True)
        model = fit_bp_model(X[train_idx], Y[train_idx], seed + fold_id + 1)
        oof[test_idx] = bp_predict(model, X[test_idx])
        models.append(model)
        epochs.append(model["best_epoch"])
    metrics = {}
    names = ("Keff", "PPF")
    for j, name in enumerate(names):
        err = oof[:, j] - Y[:, j]
        metrics[name] = {
            "mae": float(np.mean(np.abs(err))),
            "rmse": float(np.sqrt(np.mean(err ** 2))),
            "spearman": spearman(Y[:, j], oof[:, j]),
            "true_min": float(np.min(Y[:, j])),
            "true_max": float(np.max(Y[:, j])),
            "oof_min": float(np.min(oof[:, j])),
            "oof_max": float(np.max(oof[:, j])),
        }
    metrics["folds"] = k
    metrics["n_samples"] = n
    metrics["best_epochs"] = epochs
    return models, oof, metrics


def load_stage2_cache(cache_path: Path, expected_state_sha: str, expected_v16_blob: str):
    obj = json.loads(cache_path.read_text(encoding="utf-8"))
    if obj.get("schema") != "stage2-donjon-cache-v1":
        raise RuntimeError("Unexpected Stage 2 cache schema")
    if obj.get("base_state_sha256") != expected_state_sha:
        raise RuntimeError("Stage 2 cache initial-state SHA256 does not match local initial state")
    if obj.get("v16_blob_sha1") != expected_v16_blob:
        raise RuntimeError("Stage 2 cache v16 blob SHA1 does not match pinned v16 source")
    rows = obj.get("evaluations", [])
    if len(rows) != int(obj.get("n_unique", -1)) or len(rows) != 142:
        raise RuntimeError("Expected exactly 142 unique Stage 2 cache rows; got %d" % len(rows))
    cache = {}
    for row in rows:
        channels = row.get("channels")
        if not isinstance(channels, list) or len(channels) != 4 or len(set(channels)) != 4:
            raise RuntimeError("Malformed Stage 2 cached action")
        key = tuple(sorted(channels))
        if key in cache:
            raise RuntimeError("Duplicate action in Stage 2 cache: %s" % (key,))
        cache[key] = {"keff": float(row["keff"]), "ppf": float(row["ppf"]), "cached": True,
                      "channels": list(channels), "directions": list(row.get("directions", [])), "seconds": 0.0}
    return obj, cache


def load_stage3_transcript(path: Path, expected_state_sha: str, expected_v16_blob: str, stage2_cache: Dict[tuple, dict]):
    """Parse the 158 new DONJON rows from the user's saved Stage 3 terminal output.

    This is required so the GA/BP run cannot waste calls on actions already
    measured in Stage 3. The transcript header pins the same base-state and v16
    source fingerprints; malformed or partial logs abort before DONJON runs.
    """
    text = path.read_text(encoding="utf-8", errors="replace")
    if "base state=SetBurnup_orig.c2m SHA256=" + expected_state_sha not in text:
        raise RuntimeError("Stage 3 transcript does not contain the exact pinned initial-state SHA256")
    if "Git blob=" + expected_v16_blob not in text:
        raise RuntimeError("Stage 3 transcript does not contain the exact pinned v16 Git blob SHA1")
    line_re = re.compile(
        r"^\s*DONJON\s+(\d+)\s+K=([0-9.]+)\s+PPF=([0-9.]+)\s+\S+\s+\|\s*"
        r"([A-Z]\d{2}(?:\s+[A-Z]\d{2}){3})\s+\|\s*dirs=([+-]\d+(?:\s+[+-]\d+){3})\s*$"
    )
    rows = {}
    row_ids = []
    for line in text.splitlines():
        match = line_re.match(line)
        if not match:
            continue
        run_id = int(match.group(1))
        keff = float(match.group(2))
        ppf = float(match.group(3))
        channels = match.group(4).split()
        directions = [int(x) for x in match.group(5).split()]
        if len(set(channels)) != 4 or len(directions) != 4 or any(x not in (-8, 8) for x in directions):
            raise RuntimeError("Malformed Stage 3 transcript action at DONJON line %d" % run_id)
        if not math.isfinite(keff) or not math.isfinite(ppf):
            raise RuntimeError("Non-finite Stage 3 output at DONJON line %d" % run_id)
        key = tuple(sorted(channels))
        if key in rows or key in stage2_cache:
            raise RuntimeError("Stage 3 transcript repeats a Stage 2 or Stage 3 action: %s" % (key,))
        rows[key] = {"keff": keff, "ppf": ppf, "cached": True,
                     "channels": channels, "directions": directions, "seconds": 0.0,
                     "source": "stage3-terminal-transcript"}
        row_ids.append(run_id)
    if len(rows) != 158 or sorted(row_ids) != list(range(1, 159)):
        raise RuntimeError(
            "Expected exactly 158 unique DONJON lines numbered 001..158 in Stage 3 transcript; "
            "found %d rows with IDs %s" % (len(rows), sorted(row_ids)[:8])
        )
    return rows


def build_deck(constants, channels, combo, signs):
    body = "FMAP := TINST: FMAP ::\n          EDIT 0\n          TIME 0.8 DAY\n"
    for idx in combo:
        body += "          REFUEL CHAN %s %d\n" % (channels[idx], int(signs[idx]))
    body += "          TIME 1.2 DAY  ;\n"
    return constants["HEAD"] + body + constants["MID"] + constants["TAIL"]


def extract_metrics(text: str):
    keff = None
    positions = [m.start() for m in re.finditer(r"K-EFFECTIVE", text, flags=re.IGNORECASE)]
    for pos in reversed(positions):
        match = FLOAT_RE.search(text[pos:pos + 180])
        if match:
            keff = float(match.group(0))
            break
    ppf_matches = re.findall(r"MAX/AVG\s*=\s*([0-9]+\.[0-9]+)", text, flags=re.IGNORECASE)
    ppf = float(ppf_matches[-1]) if ppf_matches else None
    return keff, ppf


def snapshot(path: Path):
    return path.read_bytes() if path.exists() else None


def restore(path: Path, data):
    if data is None:
        if path.exists():
            path.unlink()
    else:
        path.write_bytes(data)


def run_one(deck: str, base_state: bytes, candidate_id: int, channels_for_combo, timeout: int):
    SETBURN.write_bytes(base_state)
    DECK_DATA.write_text(deck, encoding="utf-8")
    DECK_ROOT.write_text(deck, encoding="utf-8")
    if RESULT.exists():
        RESULT.unlink()
    t0 = time.time()
    completed = subprocess.run(
        ["./rdonjon", "Candu6.x2m"], cwd=str(ROOT),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
        timeout=timeout, check=False,
    )
    elapsed = time.time() - t0
    result_text = RESULT.read_text(encoding="utf-8", errors="replace") if RESULT.is_file() else ""
    combined = completed.stdout + "\n" + result_text
    keff, ppf = extract_metrics(combined)
    if keff is None or ppf is None or not math.isfinite(keff) or not math.isfinite(ppf):
        tail = "\n".join(combined.splitlines()[-40:])
        raise RuntimeError("DONJON candidate %d parse failed (returncode=%s):\n%s" %
                           (candidate_id, completed.returncode, tail))
    return {"keff": keff, "ppf": ppf, "cached": False, "seconds": elapsed,
            "channels": list(channels_for_combo), "returncode": completed.returncode}


def nearest_valid_combo(raw_genes: Sequence[int], candidate_set: set, rng: random.Random, excluded=None):
    excluded = set(excluded or ())
    genes = tuple(sorted(set(int(x) for x in raw_genes)))
    if len(genes) < 4:
        remaining = [x for x in range(NCH) if x not in genes]
        genes = tuple(sorted(list(genes) + rng.sample(remaining, 4 - len(genes))))
    elif len(genes) > 4:
        genes = tuple(sorted(rng.sample(list(genes), 4)))
    if genes in candidate_set and genes not in excluded:
        return genes
    gene_set = set(genes)
    scored = []
    best = -1
    for c in candidate_set:
        if c in excluded:
            continue
        overlap = len(gene_set.intersection(c))
        if overlap > best:
            scored = [c]
            best = overlap
        elif overlap == best:
            scored.append(c)
    if not scored:
        raise RuntimeError("No unselected legal candidates remain")
    return rng.choice(scored)


def choose_parent(population: Sequence[Tuple[int, ...]], scores: Dict[Tuple[int, ...], tuple], rng: random.Random):
    sample = rng.sample(list(population), min(3, len(population)))
    return max(sample, key=lambda x: scores[x])


def initial_ga_batch(candidate_list: Sequence[Tuple[int, ...]], rng: random.Random):
    pool = list(candidate_list)
    rng.shuffle(pool)
    if len(pool) < 4:
        raise RuntimeError("GA candidate pool has fewer than four actions")
    return pool[:4]


def ga_offspring_batch(candidate_list: Sequence[Tuple[int, ...]], selected: Sequence[Tuple[int, ...]],
                       evaluations: Dict[tuple, dict], channels: Sequence[str], rng: random.Random):
    """Create four new children using only the current seed's evaluated GA pool."""
    candidate_set = set(candidate_list)
    scores = {}
    for c in selected:
        key = tuple(sorted(channels[i] for i in c))
        if key not in evaluations:
            raise RuntimeError("GA tried to evolve before the parent had a true/cached DONJON result")
        row = evaluations[key]
        scores[c] = rank_key(row["keff"], row["ppf"])
    parents = sorted(selected, key=lambda c: scores[c], reverse=True)[:max(2, min(6, len(selected)))]
    new_children = []
    selected_set = set(selected)
    attempts = 0
    while len(new_children) < 4:
        attempts += 1
        if attempts > 2000:
            remaining = [c for c in candidate_list if c not in selected_set and c not in new_children]
            if len(remaining) < 4 - len(new_children):
                raise RuntimeError("GA exhausted untested candidate pool")
            rng.shuffle(remaining)
            new_children.extend(remaining[:4 - len(new_children)])
            break
        p1 = choose_parent(parents, scores, rng)
        p2 = choose_parent(parents, scores, rng)
        genes = rng.sample(list(p1), 2) + rng.sample(list(p2), 2)
        if rng.random() < 0.35:
            pos = rng.randrange(4)
            genes[pos] = rng.choice([x for x in range(NCH) if x not in genes])
        child = nearest_valid_combo(genes, candidate_set, rng, excluded=selected_set | set(new_children))
        new_children.append(child)
    return new_children


def self_test():
    # Test the state-independent algorithm primitives without DONJON.
    candidates = [tuple(sorted(x)) for x in itertools.combinations(range(12), 4)]
    fake = {}
    channels = ["C%03d" % i for i in range(NCH)]
    for i, c in enumerate(candidates[:30]):
        fake[tuple(sorted(channels[j] for j in c))] = {"keff": 0.996 + i * 1e-5, "ppf": 1.30 + (i % 3) * 0.01}
    for seed in SEEDS:
        rng_ga = random.Random(seed)
        ga = initial_ga_batch(candidates, rng_ga)
        while len(ga) < 16:
            for i, c in enumerate(ga):
                fake.setdefault(tuple(sorted(channels[j] for j in c)), {"keff": 0.996 + i * 1e-6, "ppf": 1.31})
            ga.extend(ga_offspring_batch(candidates, ga, fake, channels, rng_ga))
        assert len(ga) == 16 and len(set(ga)) == 16
        assert all(c in set(candidates) for c in ga)
    # BP model shape, finite prediction, and output scaling.
    rng = np.random.default_rng(42)
    X = np.zeros((50, NCH), dtype=np.float64)
    for i in range(len(X)):
        X[i, rng.choice(NCH, 4, replace=False)] = 1
    Y = np.column_stack([0.996 + X[:, :10].sum(axis=1) * 1e-5,
                         1.30 + X[:, 10:20].sum(axis=1) * 0.001])
    model = fit_bp_model(X[:40], Y[:40], 7, max_epochs=60)
    pred = bp_predict(model, X[40:])
    assert pred.shape == (10, 2) and np.all(np.isfinite(pred))
    assert math.isfinite(spearman(Y[:, 0], np.r_[Y[:40, 0], pred[:, 0]]))
    assert rank_key(0.9999, 1.3999) > rank_key(1.0001, 1.30)
    print("SELF-TEST PASS: GA 16 unique legal actions/seed; BP train/predict finite; ranking constraints PASS")


def main():
    parser = argparse.ArgumentParser(description="Stage 5 GA + BP fair single-state benchmark")
    parser.add_argument("--self-test-only", action="store_true")
    parser.add_argument("--cache", type=Path, default=None, help="Stage 2 cache JSON (default: script dir or DONJON root)")
    parser.add_argument("--stage3-output", type=Path, default=None,
                        help="saved full Stage 3 terminal output; required to avoid re-running its 158 actions")
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--seeds", type=int, nargs="+", default=list(SEEDS))
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()
    if args.self_test_only:
        self_test()
        return
    if args.timeout <= 0 or len(set(args.seeds)) != len(args.seeds):
        raise ValueError("timeout must be positive and seeds unique")

    if not (ROOT / "rdonjon").is_file():
        raise FileNotFoundError("rdonjon executable not found under %s" % ROOT)
    for required in (SETBURN, BACKUP_BURN, DECK_DATA, CHANNELS_FILE, RESULT.parent):
        if not required.exists():
            raise FileNotFoundError("Required DONJON path missing: %s" % required)

    script_dir = Path(__file__).resolve().parent
    cache_path = args.cache or (script_dir / "stage2_donjon_cache.json")
    if not cache_path.is_file():
        cache_path = ROOT / "stage2_donjon_cache.json"
    if not cache_path.is_file():
        raise FileNotFoundError("stage2_donjon_cache.json not found; pass --cache <path>")
    output_path = args.output or (ROOT / "stage5_ga_bp_results.json")

    v16_path = locate_v16_source()
    constants, v16_sha256, v16_blob_sha1 = extract_v16_constants(v16_path)
    base_state = BACKUP_BURN.read_bytes()
    state_sha = sha256_bytes(base_state)
    if state_sha != EXPECTED_BASE_STATE_SHA256:
        raise RuntimeError("Initial-state SHA mismatch: expected %s, got %s" %
                           (EXPECTED_BASE_STATE_SHA256, state_sha))
    cache_obj, stage2_cache_by_names = load_stage2_cache(cache_path, state_sha, v16_blob_sha1)
    stage3_path = args.stage3_output or (ROOT / "stage3_terminal_output.txt")
    if not stage3_path.is_file():
        raise FileNotFoundError(
            "Missing stage3_terminal_output.txt. Save the complete Stage 3 terminal output "
            "you already supplied to this path (or pass --stage3-output); this prevents "
            "re-running its 158 already-computed DONJON actions."
        )
    stage3_cache_by_names = load_stage3_transcript(stage3_path, state_sha, v16_blob_sha1, stage2_cache_by_names)
    cache_by_names = dict(stage2_cache_by_names)
    cache_by_names.update(stage3_cache_by_names)
    channels = [x.strip() for x in CHANNELS_FILE.read_text(encoding="utf-8").splitlines() if x.strip()]
    if len(channels) != NCH or len(set(channels)) != NCH:
        raise RuntimeError("channels_list.txt must contain exactly 380 unique channels")
    name_to_index = {name: i for i, name in enumerate(channels)}

    # Build the BP training set from 300 already-computed, exact same-state
    # DONJON observations (142 Stage 2 + 158 Stage 3). Old BP/dataset.csv is intentionally not loaded: its
    # deck/state provenance does not match this pinned experiment.
    X = []
    Y = []
    for names, row in cache_by_names.items():
        try:
            combo = [name_to_index[n] for n in names]
        except KeyError as exc:
            raise RuntimeError("Cached channel not in pinned channels_list.txt: %s" % exc)
        X.append(action_features(combo))
        Y.append([row["keff"], row["ppf"]])
    X = np.asarray(X, dtype=np.float64)
    Y = np.asarray(Y, dtype=np.float64)
    bp_models, oof, bp_metrics = cross_validate_bp(X, Y)

    # Build each seed's exact candidate universe and reserve a BP shortlist.
    # GA actions are generated/evaluated sequentially below so measured DONJON
    # fitness genuinely feeds back into the next generation.
    pool_plans = {}
    for seed in args.seeds:
        burn_values = parse_burnup(base_state.decode("utf-8"))
        _, signs, pool, candidate_list = build_candidate_universe(burn_values, seed)
        if len(candidate_list) < N_PER_METHOD:
            raise RuntimeError("Candidate universe too small for seed %d" % seed)
        cand_X = np.asarray([action_features(c) for c in candidate_list])
        preds = np.mean(np.stack([bp_predict(m, cand_X) for m in bp_models]), axis=0)
        candidate_rank = sorted(range(len(candidate_list)), key=lambda i: (-float(preds[i, 0]), candidate_list[i]))
        bp_actions = []
        bp_pred_by_action = {}
        for idx in candidate_rank:
            c = candidate_list[idx]
            names_key = tuple(sorted(channels[i] for i in c))
            # Exclude all BP training labels: every BP shortlist candidate is
            # an unseen action, avoiding in-sample re-selection.
            if names_key in cache_by_names or c in bp_actions:
                continue
            bp_actions.append(c)
            bp_pred_by_action[c] = {"keff": float(preds[idx, 0]), "ppf": float(preds[idx, 1])}
            if len(bp_actions) == N_PER_METHOD:
                break
        if len(bp_actions) != N_PER_METHOD:
            raise RuntimeError("BP could not produce 16 unseen candidates for seed %d" % seed)
        pool_plans[seed] = {"signs": signs, "candidate_count": len(candidate_list),
                            "candidate_list": candidate_list, "bp": bp_actions,
                            "bp_predictions": bp_pred_by_action}

    print("========== Stage 5: GA + BP benchmark ==========")
    print("DONJON root=%s" % ROOT)
    print("base_state_sha256=%s; v16_blob_sha1=%s" % (state_sha, v16_blob_sha1))
    print("Known cache: Stage2=%d + Stage3=%d = %d unique; BP 5-fold OOF Keff Spearman=%.4f MAE=%.7g; PPF Spearman=%.4f MAE=%.6f" %
          (len(stage2_cache_by_names), len(stage3_cache_by_names), len(cache_by_names),
           bp_metrics["Keff"]["spearman"], bp_metrics["Keff"]["mae"],
           bp_metrics["PPF"]["spearman"], bp_metrics["PPF"]["mae"]))
    print("Seeds=%s; assignments target=%d per method/seed" % (args.seeds, N_PER_METHOD))
    print("BP ranks by predicted Keff only; predicted PPF is diagnostic; DONJON decides all PPF feasibility.")

    snapshots = {p: snapshot(p) for p in (SETBURN, DECK_DATA, DECK_ROOT, RESULT)}
    evaluations = dict(cache_by_names)
    assignments = []
    run_errors = []
    start = time.time()
    output = {
        "schema": "stage5-ga-bp-benchmark-v1",
        "source": "Stage 2 exact-state cache + parsed Stage 3 transcript + new DONJON calls",
        "initial_state_sha256": state_sha,
        "v16_blob_sha1": v16_blob_sha1,
        "v16_source_sha256": v16_sha256,
        "stage2_cache_n_unique": len(stage2_cache_by_names),
        "stage3_transcript_n_unique": len(stage3_cache_by_names),
        "known_cache_n_unique": len(cache_by_names),
        "stage3_transcript_sha256": sha256_bytes(stage3_path.read_bytes()),
        "bp_training_scope": "fixed initial state; unordered 380-d action features; not a dynamic-state model",
        "bp_cross_validation": bp_metrics,
        "seeds": list(args.seeds),
        "budget_assignments_per_method_seed": N_PER_METHOD,
        "assignments": assignments,
        "evaluations": [],
        "errors": run_errors,
    }

    def save_partial():
        output["evaluations"] = [
            {"channels": list(k), "keff": v["keff"], "ppf": v["ppf"], "cached": v["cached"],
             "seconds": v.get("seconds", 0.0), "returncode": v.get("returncode")}
            for k, v in evaluations.items()
        ]
        output["elapsed_seconds"] = time.time() - start
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")

    def evaluate_combo(combo, signs):
        key = tuple(sorted(channels[i] for i in combo))
        if key in evaluations:
            return key, evaluations[key]
        deck = build_deck(constants, channels, combo, signs)
        if deck.count(";") > 9900:
            raise RuntimeError("Generated deck exceeds CLE-2000 instruction safety guard")
        run_no = sum(1 for v in evaluations.values() if not v.get("cached")) + 1
        result = run_one(deck, base_state, run_no, [channels[i] for i in combo], args.timeout)
        result["directions"] = [int(signs[i]) for i in combo]
        evaluations[key] = result
        print("DONJON %03d K=%.7f PPF=%.4f %.1fs | %s" %
              (run_no, result["keff"], result["ppf"], result["seconds"], " ".join(result["channels"])))
        if result.get("returncode") not in (0, None):
            print("  WARNING: rdonjon returncode=%s despite parseable metrics" % result["returncode"])
        save_partial()
        return key, result

    try:
        # GA: four generations x four unique candidates. Every next batch is
        # generated only after the previous batch's real/cached fitness exists.
        for seed in args.seeds:
            plan = pool_plans[seed]
            rng_ga = random.Random(100_000 + seed)
            selected = []
            for generation in range(4):
                if generation == 0:
                    batch = initial_ga_batch(plan["candidate_list"], rng_ga)
                else:
                    batch = ga_offspring_batch(plan["candidate_list"], selected, evaluations, channels, rng_ga)
                for combo in batch:
                    if combo in selected:
                        raise RuntimeError("GA emitted a duplicate action")
                    selected.append(combo)
                    key, result = evaluate_combo(combo, plan["signs"])
                    assignments.append({"seed": seed, "method": "GA", "channels": list(key),
                                        "directions": [int(plan["signs"][i]) for i in combo],
                                        "predicted_keff": None, "predicted_ppf": None,
                                        "generation": generation + 1})
            if len(selected) != N_PER_METHOD or len(set(selected)) != N_PER_METHOD:
                raise RuntimeError("GA did not produce exactly 16 unique actions")
            print("GA seed=%d: 4 generations, 16 unique action assignments" % seed)

        # BP: one fixed 16-action unseen shortlist per seed; all labels are
        # generated by DONJON (or exact deterministic cache reuse).
        for seed in args.seeds:
            plan = pool_plans[seed]
            for combo in plan["bp"]:
                key, result = evaluate_combo(combo, plan["signs"])
                bp_pred = plan["bp_predictions"][combo]
                assignments.append({"seed": seed, "method": "BP-Keff-screen", "channels": list(key),
                                    "directions": [int(plan["signs"][i]) for i in combo],
                                    "predicted_keff": bp_pred["keff"], "predicted_ppf": bp_pred["ppf"]})
            print("BP seed=%d: 16 unseen candidates ranked by BP Keff; true DONJON labels collected" % seed)

        print("\n========== Per-seed / per-method summary ==========")
        for seed in args.seeds:
            for method in ("GA", "BP-Keff-screen"):
                rows = []
                for item in assignments:
                    if item["seed"] == seed and item["method"] == method:
                        rows.append(evaluations[tuple(sorted(item["channels"]))])
                feasible = [r for r in rows if r["ppf"] <= PPF_FEASIBLE_MAX and r["keff"] <= 1.0]
                best = max(feasible, key=lambda r: rank_key(r["keff"], r["ppf"])) if feasible else None
                print("seed=%d %-15s feasible-subcritical=%d/%d avgK=%.7f avgPPF=%.4f" %
                      (seed, method, len(feasible), len(rows),
                       float(np.mean([r["keff"] for r in rows])), float(np.mean([r["ppf"] for r in rows]))))
                if best:
                    print("  best feasible K=%.7f PPF=%.4f channels=%s" %
                          (best["keff"], best["ppf"], " ".join(best["channels"])))
                else:
                    print("  no PPF-feasible subcritical candidate in this assignment")
        new_calls = sum(1 for v in evaluations.values() if not v.get("cached"))
        print("\nNew unique DONJON calls=%d; reused Stage2+Stage3 labels=%d; wall=%.1fs" %
              (new_calls, len(cache_by_names), time.time() - start))
    except BaseException as exc:
        run_errors.append({"type": type(exc).__name__, "message": str(exc)})
        save_partial()
        raise
    finally:
        for path, data in snapshots.items():
            restore(path, data)
        print("\nRestored SetBurnup.c2m, both Candu6.x2m decks, and original Candu6.result byte-for-byte.")
    output["status"] = "completed" if not run_errors else "interrupted_or_failed"
    output["completed_at_local_runtime"] = time.strftime("%Y-%m-%d %H:%M:%S")
    save_partial()
    print("Results saved: %s" % output_path)


if __name__ == "__main__":
    main()
