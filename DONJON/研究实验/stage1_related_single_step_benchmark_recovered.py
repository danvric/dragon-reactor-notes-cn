#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""One-step, equal-state DONJON benchmark for candidate-search strategies.

All candidate actions are evaluated from the exact same initial BURN-INST and
BUND-PW arrays. Each evaluation performs one 0.8 d -> refuel -> 1.2 d TINST
step, rebuilds the material/flux calculation, and obtains Keff + channel PPF
from DONJON. No multi-step restart is used here, so this experiment is
independent of the unresolved full-state handoff discrepancy.

Strategies (16 candidates each):
  1) v16 Ridge-ranked candidate pool (including forced hot4/cool-window and
     the original v16 step-1 action);
  2) random candidates from the same constrained top-30 pool;
  3) uniform random candidates from all 380 channels;
  4) fixed-cardinality binary PSO (8 particles x 2 generations).

Overlapping candidate actions are evaluated only once and reused across groups.
No logs, CSVs, model files, or state files are created. All runtime input
files and the original Candu6.result are restored byte-for-byte at exit.
"""

from __future__ import annotations

import ast
import csv
import itertools
import math
import random
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict, Iterable, List, Sequence, Tuple

import numpy as np

NTOT = 4560
N_CHANNELS = 380
BUNDLES_PER_CHANNEL = 12
K_REFUEL = 4
GROUP_BUDGET = 16
POOL_SIZE = 30
PPF_LIMIT = 1.400
# PPF is printed to four decimals; 1.4000 is therefore treated as boundary-ambiguous.
ROBUST_PPF_LIMIT = 1.3999
DONJON_TIMEOUT = 120
SEED = 20261205
FLOAT = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[EeDd][-+]?\d+)?"
FLOAT_RE = re.compile(FLOAT)

# Exact v16 Ridge constants, transcribed from DONJON/换料闭环/ai_loop16.py.
MEAN = np.array([
    4022.96, 10366.6, 5.06829, 2639.11, 5932.4, 8480.44, 1304.82, 2063.65, 5939.49, 8600.51,
    1307.48, 2091.78, 5828.67, 8362.46, 1280.23, 2037.88, 6082.15, 8603.72, 1339.41, 2067.89,
], dtype=float)
SCALE = np.array([
    118.044, 366.239, 1.81673, 96.325, 1821.44, 1749.98, 567.979, 396.433, 1752.03, 1570.84,
    550.903, 328.242, 1973.11, 1808.05, 578.022, 354.817, 1581.41, 1393.6, 500.23, 211.261,
], dtype=float)
COEF_K = np.array([
    -0.00112291, -0.000418813, 3.50689e-05, -0.000659613, 5.66995e-05, 3.54342e-05,
    8.45196e-05, -7.67127e-06, -3.63229e-05, 8.26079e-05, 0.000107211, -2.97519e-05,
    -9.26857e-06, -7.66505e-05, 8.22141e-05, 4.33331e-05, -3.51274e-05, 3.97244e-06,
    8.77803e-05, -1.76072e-05,
], dtype=float)
COEF_P = np.array([
    0.00798683, -0.000303867, 0.00745515, 0.0121138, -0.00346296, 0.00365799,
    0.00125266, -0.00237664, -0.00106501, 0.0115966, 0.00691339, -0.00599781,
    0.0051215, -0.00283353, 0.00212579, 0.000841588, 0.00118701, 0.00161259,
    -0.00462852, 0.00212511,
], dtype=float)
BIAS = np.array([0.9922808408737183, 1.3457566499710083], dtype=float)


def find_root() -> Path:
    cwd = Path.cwd()
    if (cwd / "rdonjon").is_file():
        return cwd
    fallback = Path("/mnt/e/Programming/Ubuntu22/Version5.0/Donjon")
    if (fallback / "rdonjon").is_file():
        return fallback
    raise RuntimeError("找不到 rdonjon；请先进入 DONJON 根目录。")


ROOT = find_root()
TEMPLATE = ROOT / "SetBurnup_orig.c2m"
SETBURN = ROOT / "data" / "Candu6_proc" / "SetBurnup.c2m"
DECK_DATA = ROOT / "data" / "Candu6.x2m"
DECK_ROOT = ROOT / "Candu6.x2m"
RESULT = ROOT / "Linux_x86_64" / "Candu6.result"
CHANNELS_FILE = ROOT / "channels_list.txt"
DEFAULT_CSV = ROOT / "ai_loop16_v16.csv"

HEAD = """PROCEDURE assertS SetModel SetReflPro SetDevPro
          SetFuelMap SetBurnup SetDevice SetDetect ;
LINKED_LIST GEOM MATEX TRACK DEVICE MACRO FMAP NEWFLUX
            MACROFUEL MACROFUEL2 MACRO3 SYSTEM FLUX POWER DETECT ;
MODULE DSET: CRE: MACINI: TRIVAT: TRIVAA: NEWMAC: DETECT:
       FLUD: FLPOW: TINST: DELETE: GREP: END:   ;
REAL Keff ;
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

STAGE_DECL = """LINKED_LIST CPOREFL ;
SEQ_ASCII CELNAT REFL ;
LINKED_LIST GT ADJ ZCR STRUC ;
SEQ_ASCII GTUBEB RODB ZCPOB MATSTRB ;
LINKED_LIST CPOFUEL ;
SEQ_ASCII CELNAT ;
CPOREFL := REFL ;
GT := GTUBEB ;
STRUC := MATSTRB ;
ZCR := ZCPOB ;
ADJ := RODB ;
CPOFUEL := CELNAT ;
"""

STAGE_CALC_PREFIX = """MACRO := SetReflPro CPOREFL ;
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
SYSTEM := TRIVAA: MACRO3 TRACK :: EDIT 0 ;
MACRO3 := DELETE: MACRO3 ;
MACRO := DELETE: MACRO ;
"""

FLUD_COLD = """FLUX := FLUD: SYSTEM TRACK :: EDIT 0 EXTE 100 1.E-6 ;
SYSTEM := DELETE: SYSTEM ;
"""

STAGE_CALC_SUFFIX = """POWER NEWFLUX FMAP := FLPOW: FMAP FLUX TRACK MATEX :: EDIT 2 PTOT 2061.4 ;
DETECT := DETECT: DETECT NEWFLUX TRACK GEOM :: EDIT 5 REF 0 TIME 0.25 SIMEX ;
POWER := DELETE: POWER ;
NEWFLUX := DELETE: NEWFLUX ;
"""

METRIC = """GREP: FLUX :: GETVAL "K-EFFECTIVE" 1 >>Keff<< ;
ECHO "STEP_KEFF_1 " Keff ;
"""

TAIL = """DEVICE MATEX TRACK GEOM DETECT FLUX FMAP
FMAP := DELETE: DEVICE MATEX TRACK GEOM DETECT FLUX FMAP ;
END: ;
QUIT .
"""


def section_bounds(lines: Sequence[str], key: str) -> Tuple[int, int]:
    hits = [i for i, line in enumerate(lines) if line.strip().startswith(key)]
    if len(hits) != 1:
        raise RuntimeError(f"模板中应恰好有一个 {key} 段，实际找到 {len(hits)} 个")
    start = hits[0]
    if key == "INST-BVAL":
        ends = [i for i in range(start + 1, len(lines)) if lines[i].strip().startswith("BUNDLE-POW")]
        if len(ends) != 1:
            raise RuntimeError("模板中找不到唯一的 BUNDLE-POW 段")
        return start, ends[0] - 1
    end = start + 1
    while end < len(lines) and ";" not in lines[end]:
        end += 1
    if end >= len(lines):
        raise RuntimeError("BUNDLE-POW 段缺少结束分号")
    return start, end


def parse_template_array(lines: Sequence[str]) -> List[float]:
    values: List[float] = []
    for line in lines:
        line = line.split("*", 1)[0].replace(";", " ")
        values.extend(float(x.replace("D", "E").replace("d", "e")) for x in FLOAT_RE.findall(line))
    return values


def read_template_arrays(template_text: str) -> Tuple[List[float], List[float]]:
    lines = template_text.splitlines()
    ib, eb = section_bounds(lines, "INST-BVAL")
    ip, ep = section_bounds(lines, "BUNDLE-POW")
    burn = parse_template_array(lines[ib + 1:eb + 1])
    power = parse_template_array(lines[ip + 1:ep + 1])
    if len(burn) != NTOT or len(power) != NTOT:
        raise RuntimeError(f"模板数组数量错误：BURN={len(burn)}/{NTOT}; POWER={len(power)}/{NTOT}")
    return burn, power


def format_rows(values: Sequence[float], semicolon: bool = False) -> List[str]:
    if len(values) != NTOT:
        raise RuntimeError(f"状态数组必须有 {NTOT} 项，当前 {len(values)} 项")
    rows = []
    for start in range(0, NTOT, 5):
        row = "  " + "".join("%12.5f" % float(x) for x in values[start:start + 5])
        if semicolon and start + 5 >= NTOT:
            row += "    ;"
        rows.append(row)
    return rows


def make_setburn_text(template_text: str, burn: Sequence[float], power: Sequence[float]) -> str:
    lines = template_text.splitlines()
    ib, _ = section_bounds(lines, "INST-BVAL")
    ip, ep = section_bounds(lines, "BUNDLE-POW")
    new_lines = (lines[:ib + 1] + format_rows(burn, False)
                 + lines[ip:ip + 1] + format_rows(power, True) + lines[ep + 1:])
    return "\n".join(new_lines) + "\n"


def read_channels(path: Path) -> List[str]:
    names = [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if len(names) != N_CHANNELS or len(set(names)) != N_CHANNELS:
        raise RuntimeError(f"channels_list.txt 应有 {N_CHANNELS} 个唯一通道名，实际 {len(names)}")
    return names


def read_first_csv_action(path: Path, names: Sequence[str]) -> Tuple[Tuple[int, ...], List[int]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        row = next(csv.DictReader(handle), None)
    if not row:
        raise RuntimeError("动作 CSV 没有数据行")
    channels = ast.literal_eval(row["Channels"])
    directions = [int(x) for x in re.findall(r"[+-]?\d+", row["Dirs"])]
    index = {name: i for i, name in enumerate(names)}
    try:
        ids = tuple(index[str(name)] for name in channels)
    except KeyError as exc:
        raise RuntimeError(f"CSV 通道名不在 channels_list.txt：{exc}") from exc
    if len(ids) != K_REFUEL or len(set(ids)) != K_REFUEL or len(directions) != K_REFUEL:
        raise RuntimeError(f"CSV 第一步动作格式异常：channels={channels}, dirs={directions}")
    if any(d not in (-8, 8) for d in directions):
        raise RuntimeError(f"CSV 换料方向异常：{directions}")
    return ids, directions


def predictor(state: np.ndarray, candidate_in_v16_order: Sequence[int]) -> Tuple[float, float]:
    features = [float(state.mean()), float(state.max()), float(state.min()), float(state.std())]
    for channel_index in candidate_in_v16_order:
        values = state[channel_index::N_CHANNELS]
        features.extend([float(values.mean()), float(values.max()), float(values.min()), float(values.std())])
    z = (np.asarray(features, dtype=float) - MEAN) / SCALE
    return float(z @ COEF_K + BIAS[0]), float(z @ COEF_P + BIAS[1])


def score(keff: float, ppf: float) -> float:
    # Keep the original PSO objective for a like-for-like historical baseline.
    if ppf > PPF_LIMIT:
        return keff - 50.0 * (ppf - PPF_LIMIT)
    return keff - 0.005 * (ppf - 1.0)


def build_action_block(candidate: Sequence[int], names: Sequence[str], directions: Sequence[int]) -> str:
    lines = ["FMAP := TINST: FMAP ::", "          EDIT 0", "          TIME 0.8 DAY"]
    for channel_index in candidate:
        lines.append(f"          REFUEL CHAN {names[channel_index]} {directions[channel_index]}")
    lines.append("          TIME 1.2 DAY  ;")
    return "\n".join(lines) + "\n"


def build_candidate_deck(candidate: Sequence[int], names: Sequence[str], directions: Sequence[int]) -> str:
    return "\n".join([
        HEAD,
        STAGE_DECL,
        build_action_block(candidate, names, directions),
        STAGE_CALC_PREFIX,
        FLUD_COLD,
        STAGE_CALC_SUFFIX,
        METRIC,
        TAIL,
    ])


def parse_keff(text: str) -> float:
    hits = list(re.finditer(r"(?:>\|\s*)?STEP_KEFF_1\s+(" + FLOAT + r")", text, re.I))
    if hits:
        return float(hits[-1].group(1).replace("D", "E").replace("d", "e"))
    # Fallback to the last explicit K-EFFECTIVE value if the ECHO marker differs.
    hits = list(re.finditer(r"K-EFFECTIVE[^\n]*?(" + FLOAT + r")", text, re.I))
    if hits:
        return float(hits[-1].group(1).replace("D", "E").replace("d", "e"))
    raise RuntimeError("没有解析到 Keff")


def parse_ppf(text: str) -> float:
    headers = list(re.finditer(r"CHANNEL[- ]POWER FORM FACTOR", text, re.I))
    values = []
    for i, hit in enumerate(headers):
        end = headers[i + 1].start() if i + 1 < len(headers) else min(len(text), hit.start() + 1800)
        match = re.search(r"MAX/AVG\s*=\s*(" + FLOAT + r")", text[hit.start():end], re.I)
        if match:
            values.append(float(match.group(1).replace("D", "E").replace("d", "e")))
    # The same report may appear in Candu6.result and stdout; collapse exact repeats.
    if len(values) > 1 and all(abs(x - values[0]) <= 1e-12 for x in values[1:]):
        values = values[:1]
    if len(values) != 1:
        raise RuntimeError(f"PPF 解析数量错误：得到 {values}")
    return values[0]


def spearman(a: Sequence[float], b: Sequence[float]) -> float:
    if len(a) < 3:
        return float("nan")

    def ranks(values: Sequence[float]) -> np.ndarray:
        order = np.argsort(values)
        result = np.empty(len(values), dtype=float)
        i = 0
        while i < len(order):
            j = i + 1
            while j < len(order) and values[order[j]] == values[order[i]]:
                j += 1
            result[order[i:j]] = (i + j - 1) / 2.0 + 1.0
            i = j
        return result

    ra, rb = ranks(a), ranks(b)
    if np.std(ra) == 0 or np.std(rb) == 0:
        return float("nan")
    return float(np.corrcoef(ra, rb)[0, 1])


class DonjonRunner:
    def __init__(self, template_text: str, initial_burn: Sequence[float], initial_power: Sequence[float], names: Sequence[str], directions: Sequence[int]):
        self.template_text = template_text
        self.initial_burn = list(initial_burn)
        self.initial_power = list(initial_power)
        self.names = names
        self.directions = directions
        self.cache: Dict[Tuple[int, ...], Dict[str, float]] = {}
        self.calls = 0

    def evaluate(self, key: Tuple[int, ...], label: str = "candidate") -> Dict[str, float]:
        key = tuple(sorted(key))
        if key in self.cache:
            return self.cache[key]
        SETBURN.write_text(make_setburn_text(self.template_text, self.initial_burn, self.initial_power), encoding="utf-8")
        deck = build_candidate_deck(key, self.names, self.directions)
        DECK_DATA.write_text(deck, encoding="utf-8")
        DECK_ROOT.write_text(deck, encoding="utf-8")
        if RESULT.exists():
            RESULT.unlink()
        started = time.time()
        proc = subprocess.run(
            ["./rdonjon", "Candu6.x2m"], cwd=str(ROOT),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, errors="replace", timeout=DONJON_TIMEOUT, check=False,
        )
        elapsed = time.time() - started
        result_text = RESULT.read_text(encoding="utf-8", errors="replace") if RESULT.exists() else ""
        combined = result_text + "\n" + proc.stdout
        if proc.returncode != 0:
            tail = "\n".join(proc.stdout.splitlines()[-25:])
            raise RuntimeError(f"DONJON失败（{label}, rc={proc.returncode}）：\n{tail}")
        try:
            keff, ppf = parse_keff(combined), parse_ppf(combined)
        except Exception as exc:
            tail = "\n".join(combined.splitlines()[-45:])
            raise RuntimeError(f"解析失败（{label}）：{exc}\n末尾输出：\n{tail}") from exc
        result = {"keff": keff, "ppf": ppf, "seconds": elapsed, "score": score(keff, ppf)}
        self.cache[key] = result
        self.calls += 1
        names = " ".join(self.names[i] for i in key)
        print(f"  DONJON {self.calls:03d} [{label:<20}] Keff={keff:.7f} PPF={ppf:.4f}  {names}  {elapsed:.1f}s", flush=True)
        return result


def unique_keys(candidates: Iterable[Sequence[int]]) -> List[Tuple[int, ...]]:
    output: List[Tuple[int, ...]] = []
    seen = set()
    for candidate in candidates:
        key = tuple(sorted(int(x) for x in candidate))
        if len(key) != K_REFUEL or len(set(key)) != K_REFUEL:
            continue
        if key not in seen:
            seen.add(key)
            output.append(key)
    return output


def make_v16_groups(state: np.ndarray, names: Sequence[str], csv_action: Sequence[int], dis: np.ndarray, order: Sequence[int]):
    pool = list(order[:POOL_SIZE])
    top4 = tuple(pool[:4])
    top4_heat = float(dis[list(top4)].sum())
    combos = [tuple(c) for c in itertools.combinations(pool, K_REFUEL)
              if float(dis[list(c)].sum()) >= 0.72 * top4_heat]
    if not combos:
        combos = [top4]
    sampled = combos if len(combos) <= 1400 else random.Random(1).sample(combos, 1400)  # v16 step=1
    if top4 in combos and top4 not in sampled:
        sampled.append(top4)

    scored = []
    pred_map: Dict[Tuple[int, ...], Tuple[float, float]] = {}
    for candidate in sampled:
        pk, pp = predictor(state, candidate)
        key = tuple(sorted(candidate))
        scored.append((pp, pk, candidate))
        pred_map[key] = (pk, pp)
    scored.sort(key=lambda x: x[0])

    picks = [entry[2] for entry in scored[:12]]
    coolwin = None
    rank = {channel: position for position, channel in enumerate(order)}
    for entry in scored:
        candidate = entry[2]
        if all(8 <= rank[channel] <= 26 for channel in candidate):
            coolwin = candidate
            break

    head: List[Tuple[int, ...]] = []
    for candidate in ([picks[0]] if picks else []) + [top4, coolwin] + picks[1:]:
        if candidate is not None:
            key = tuple(sorted(candidate))
            if key not in head:
                head.append(key)
    for _, _, candidate in scored:
        key = tuple(sorted(candidate))
        if key not in head:
            head.append(key)
        if len(head) >= GROUP_BUDGET:
            break

    csv_key = tuple(sorted(csv_action))
    pred_map[csv_key] = predictor(state, csv_action)
    if csv_key not in head:
        if len(head) >= GROUP_BUDGET:
            head[-1] = csv_key
        else:
            head.append(csv_key)
    head = unique_keys(head)[:GROUP_BUDGET]
    while len(head) < GROUP_BUDGET:
        for _, _, candidate in scored:
            key = tuple(sorted(candidate))
            if key not in head:
                head.append(key)
                break
        else:
            raise RuntimeError("v16候选池无法凑足16个唯一候选")
    return head, sampled, pred_map, top4


def make_binary_pso_group(runner: DonjonRunner, rng: random.Random) -> List[Tuple[int, ...]]:
    particle_count = 8
    dimensions = N_CHANNELS
    positions = [set(rng.sample(range(dimensions), K_REFUEL)) for _ in range(particle_count)]
    velocities = [[rng.uniform(-1.0, 1.0) for _ in range(dimensions)] for _ in range(particle_count)]
    personal_best = [set(position) for position in positions]
    personal_scores = [-math.inf] * particle_count
    global_best: set[int] | None = None
    global_score = -math.inf
    chosen: List[Tuple[int, ...]] = []

    for generation in range(2):
        print(f"\n[Binary PSO generation {generation + 1}/2]")
        for particle in range(particle_count):
            key = tuple(sorted(positions[particle]))
            if key in chosen:
                # Avoid wasting a particle on a duplicate; replace it with a fresh valid set.
                for _ in range(100):
                    replacement = set(rng.sample(range(dimensions), K_REFUEL))
                    replacement_key = tuple(sorted(replacement))
                    if replacement_key not in chosen:
                        positions[particle] = replacement
                        personal_best[particle] = set(replacement)
                        personal_scores[particle] = -math.inf
                        key = replacement_key
                        break
            chosen.append(key)
            result = runner.evaluate(key, label=f"binary-PSO-g{generation + 1}")
            value = result["score"]
            if value > personal_scores[particle]:
                personal_scores[particle] = value
                personal_best[particle] = set(positions[particle])
            if value > global_score:
                global_score = value
                global_best = set(positions[particle])

        if generation == 0:
            assert global_best is not None
            for particle in range(particle_count):
                current = positions[particle]
                pbest = personal_best[particle]
                for channel in range(dimensions):
                    x = 1.0 if channel in current else 0.0
                    p = 1.0 if channel in pbest else 0.0
                    g = 1.0 if channel in global_best else 0.0
                    r1, r2 = rng.random(), rng.random()
                    velocities[particle][channel] = (
                        0.6 * velocities[particle][channel]
                        + 1.5 * r1 * (p - x)
                        + 1.5 * r2 * (g - x)
                    )
                # Cardinality projection: retain exactly four channels with the
                # highest updated inclusion velocities.
                positions[particle] = set(sorted(range(dimensions),
                                                 key=lambda ch: velocities[particle][ch],
                                                 reverse=True)[:K_REFUEL])

    output = unique_keys(chosen)[:GROUP_BUDGET]
    if len(output) != GROUP_BUDGET:
        raise RuntimeError(f"Binary PSO 只生成了 {len(output)} 个唯一候选，要求 {GROUP_BUDGET} 个")
    return output


def summarize_group(name: str, keys: Sequence[Tuple[int, ...]], cache: Dict[Tuple[int, ...], Dict[str, float]], names: Sequence[str]) -> None:
    rows = [(key, cache[key]) for key in keys]
    feasible = [(key, result) for key, result in rows if result["ppf"] <= ROBUST_PPF_LIMIT]
    boundary = [(key, result) for key, result in rows if abs(result["ppf"] - PPF_LIMIT) < 1e-12]
    if feasible:
        best_key, best_result = max(feasible, key=lambda item: (item[1]["keff"], -item[1]["ppf"]))
        status = "best feasible"
    else:
        best_key, best_result = min(rows, key=lambda item: (item[1]["ppf"], -item[1]["keff"]))
        status = "no feasible candidate; minimum PPF"
    avg_k = sum(result["keff"] for _, result in rows) / len(rows)
    avg_p = sum(result["ppf"] for _, result in rows) / len(rows)
    print(f"\n[{name}] 候选={len(rows)}; 稳健可行(PPF≤{ROBUST_PPF_LIMIT:.4f})={len(feasible)}/{len(rows)}; 边界值1.4000={len(boundary)}; 平均Keff={avg_k:.7f}; 平均PPF={avg_p:.4f}")
    print(f"  {status}: Keff={best_result['keff']:.7f}; PPF={best_result['ppf']:.4f}; 通道={' '.join(names[i] for i in best_key)}")


def main() -> None:
    if len(sys.argv) > 2:
        raise RuntimeError("用法：python3 -u phase2_initial_state_algorithm_benchmark.py [ai_loop16_v16.csv]")
    csv_path = Path(sys.argv[1]) if len(sys.argv) == 2 else DEFAULT_CSV
    if not csv_path.is_absolute():
        csv_path = ROOT / csv_path

    required = (ROOT / "rdonjon", TEMPLATE, SETBURN, DECK_DATA, DECK_ROOT, RESULT.parent, CHANNELS_FILE, csv_path)
    for path in required:
        if not path.exists():
            raise RuntimeError(f"缺少必要文件：{path}")

    names = read_channels(CHANNELS_FILE)
    name_to_index = {name: i for i, name in enumerate(names)}
    csv_action, csv_dirs = read_first_csv_action(csv_path, names)
    template_text = TEMPLATE.read_text(encoding="utf-8", errors="replace")
    initial_burn, initial_power = read_template_arrays(template_text)
    state = np.asarray(initial_burn, dtype=float)

    # Same heat/direction rule as v16: A=layers 5-12, B=layers 1-8.
    heat_a = np.array([state[c::N_CHANNELS][4:12].mean() for c in range(N_CHANNELS)])
    heat_b = np.array([state[c::N_CHANNELS][:8].mean() for c in range(N_CHANNELS)])
    dis = np.maximum(heat_a, heat_b)
    directions = [8 if heat_a[c] >= heat_b[c] else -8 for c in range(N_CHANNELS)]
    order = list(np.argsort(-dis))
    hot4 = tuple(order[:K_REFUEL])

    mismatches = []
    for index, direction in zip(csv_action, csv_dirs):
        if directions[index] != direction:
            mismatches.append((names[index], direction, directions[index]))

    print("========== 第一阶段算法对比：同一初始状态单步真算 ==========")
    print(f"DONJON根目录：{ROOT}")
    print("统一物理条件：初始官方状态；每个候选独立重置；0.8 DAY → REFUEL ×4 → 1.2 DAY；每个候选重新计算 FLUD + FLPOW")
    print("不依赖多步状态续算；所有候选共享完全相同的初始 BURN-INST / BUND-PW")
    print(f"比较方法：v16-Ridge排序、v16候选池随机、全380通道随机、固定4通道Binary PSO（8粒子×2代）")
    print(f"每种方法 {GROUP_BUDGET} 个候选；相同候选跨方法只计算一次；PPF目标线={PPF_LIMIT:.3f}；稳健可行判定≤{ROBUST_PPF_LIMIT:.4f}（1.4000按显示精度视为边界）")
    print(f"v16原始step1动作：{' '.join(names[i] for i in csv_action)}; CSV方向={csv_dirs}")
    print(f"本次按v16当前状态方向规则计算：{[directions[i] for i in csv_action]}")
    if mismatches:
        raise RuntimeError(f"CSV方向与GitHub v16代码的当前燃耗场方向规则不一致，停止以避免不公平比较：{mismatches}")
    print(f"初始状态最热4通道：{' '.join(names[i] for i in hot4)}")

    backups = {path: path.read_bytes() if path.exists() else None
               for path in (SETBURN, DECK_DATA, DECK_ROOT, RESULT)}
    runner = DonjonRunner(template_text, initial_burn, initial_power, names, directions)
    rng = random.Random(SEED)

    try:
        # PSO needs actual DONJON objective feedback between generations.
        pso_group = make_binary_pso_group(runner, rng)

        v16_group, v16_pool, pred_map, _ = make_v16_groups(state, names, csv_action, dis, order)
        if len(v16_pool) < GROUP_BUDGET:
            raise RuntimeError(f"v16候选池只有 {len(v16_pool)} 个，无法满足每组 {GROUP_BUDGET} 个候选")
        pool_random = unique_keys(rng.sample(v16_pool, GROUP_BUDGET))
        while len(pool_random) < GROUP_BUDGET:
            pool_random = unique_keys(pool_random + rng.sample(v16_pool, GROUP_BUDGET - len(pool_random)))
        global_random = unique_keys([rng.sample(range(N_CHANNELS), K_REFUEL) for _ in range(GROUP_BUDGET * 3)])
        while len(global_random) < GROUP_BUDGET:
            global_random = unique_keys(global_random + [rng.sample(range(N_CHANNELS), K_REFUEL)])
        global_random = global_random[:GROUP_BUDGET]

        groups = {
            "v16-Ridge排序": v16_group,
            "v16池内随机": pool_random,
            "全380通道随机": global_random,
            "Binary PSO": pso_group,
        }
        for method, candidates in groups.items():
            if len(candidates) != GROUP_BUDGET:
                raise RuntimeError(f"{method} 候选数错误：{len(candidates)}/{GROUP_BUDGET}")

        union = unique_keys(key for group in groups.values() for key in group)
        missing = [key for key in union if key not in runner.cache]
        print(f"\n========== 其余候选真算：{len(missing)} 次（PSO已完成 {runner.calls} 次） ==========")
        for index, key in enumerate(missing, 1):
            runner.evaluate(key, label=f"candidate-{index:02d}/{len(missing):02d}")

        print("\n========== 方法比较 ==========")
        for name, keys in groups.items():
            summarize_group(name, keys, runner.cache, names)

        # Assess the exact v16 predictor only on the 16 actions it ranked.
        predicted_ppf, actual_ppf = [], []
        predicted_keff, actual_keff = [], []
        for key in v16_group:
            if key not in pred_map:
                continue
            pk, pp = pred_map[key]
            predicted_keff.append(pk)
            predicted_ppf.append(pp)
            actual_keff.append(runner.cache[key]["keff"])
            actual_ppf.append(runner.cache[key]["ppf"])
        if predicted_ppf:
            mae_p = sum(abs(a - b) for a, b in zip(predicted_ppf, actual_ppf)) / len(actual_ppf)
            mae_k = sum(abs(a - b) for a, b in zip(predicted_keff, actual_keff)) / len(actual_keff)
            rho_p = spearman(predicted_ppf, actual_ppf)
            rho_k = spearman(predicted_keff, actual_keff)
            predicted_best = min(range(len(predicted_ppf)), key=lambda i: predicted_ppf[i])
            actual_rank = 1 + sum(value < actual_ppf[predicted_best] for value in actual_ppf)
            print("\n[v16 Ridge 预测诊断，仅限本次初始状态候选]")
            print(f"  Keff MAE={mae_k:.6g}; Spearman={rho_k:.3f}")
            print(f"  PPF  MAE={mae_p:.6g}; Spearman={rho_p:.3f}")
            print(f"  预测PPF第一名的真实PPF排名={actual_rank}/{len(actual_ppf)}")

        print("\n========== 最终完整候选表 ==========")
        for method, keys in groups.items():
            print(f"\n-- {method} --")
            for rank, key in enumerate(keys, 1):
                result = runner.cache[key]
                flag = ("ROBUST_OK" if result["ppf"] <= ROBUST_PPF_LIMIT else
                    "BOUNDARY" if abs(result["ppf"] - PPF_LIMIT) < 1e-12 else "OVER_LIMIT")
                print(f"{rank:02d} {flag:<10} K={result['keff']:.7f} PPF={result['ppf']:.4f} | {' '.join(names[i] for i in key)}")

        print("\n========== 批次汇总 ==========")
        print(f"DONJON实际调用={runner.calls}; 方法数={len(groups)}; 每方法候选数={GROUP_BUDGET}; 全部候选唯一并集={len(union)}")
        print("注意：这是初始状态下的单步算法筛选实验，不构成360天动态闭环结论，也不把PPF<=1.4解释为机组安全许可。")
    finally:
        for path, data in backups.items():
            if data is None:
                if path.exists():
                    path.unlink()
            else:
                path.write_bytes(data)
        print("\n已逐字节恢复 SetBurnup.c2m、两个 deck 和原始 Candu6.result。")


if __name__ == "__main__":
    try:
        main()
    except subprocess.TimeoutExpired as exc:
        print(f"DONJON运行超时：{exc}", file=sys.stderr)
        raise SystemExit(2)
    except Exception as exc:
        print(f"\n程序终止：{type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1)
