#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""静态审计 CANDU-6 换料优化 CSV；不调用 DONJON、不修改任何文件。

推荐放在 DONJON/换料闭环/ 下执行：
    python3 audit_candu6_static.py

也可显式指定换料闭环目录：
    python3 audit_candu6_static.py /path/to/DONJON/换料闭环

只依赖 Python 标准库。PPF 超限是科研结果，不作为程序结构错误处理。
"""
from __future__ import annotations

import ast
import csv
import math
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Tuple

CAP = 1.40
TOL = 1e-4  # CSV 的 PPF 存储到 4 位小数，允许四舍五入误差


def parse_channels(raw: str) -> List[str]:
    try:
        value = ast.literal_eval(raw)
    except (ValueError, SyntaxError):
        # 兼容未使用 Python list repr 的旧 CSV
        value = raw.strip().strip("[]").replace("'", "").replace('"', "").split(",")
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"无法解析 Channels: {raw!r}")
    return [str(x).strip() for x in value if str(x).strip()]


def parse_dirs(raw: str) -> List[int]:
    try:
        return [int(x) for x in raw.split()]
    except ValueError as exc:
        raise ValueError(f"无法解析 Dirs: {raw!r}") from exc


def parse_cands(raw: str) -> List[float]:
    if not raw.strip():
        return []
    return [float(x) for x in raw.split(";") if x.strip()]


def load_csv(path: Path) -> Tuple[List[Dict[str, str]], List[str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError("CSV 缺少表头")
        rows = list(reader)
        return rows, list(reader.fieldnames)


def pearson(a: List[float], b: List[float]) -> float:
    if len(a) < 2:
        return float("nan")
    ma, mb = statistics.mean(a), statistics.mean(b)
    da = [x - ma for x in a]
    db = [x - mb for x in b]
    denom = math.sqrt(sum(x * x for x in da) * sum(x * x for x in db))
    return sum(x * y for x, y in zip(da, db)) / denom if denom else float("nan")


def inspect_trajectory(path: Path, label: str) -> Dict[str, object]:
    rows, _ = load_csv(path)
    errors: List[str] = []
    ppf: List[float] = []
    keff: List[float] = []
    occurrences: Dict[str, List[int]] = defaultdict(list)
    over_rows: List[Tuple[int, float, str, bool]] = []
    ladder_counts: Counter = Counter()

    required = {"Step", "Day", "Real_Keff", "Real_PPF", "Channels"}
    if rows and not required.issubset(rows[0]):
        missing = sorted(required - set(rows[0]))
        errors.append("缺少核心列: " + ", ".join(missing))
        return {"label": label, "rows": len(rows), "errors": errors}

    for idx, row in enumerate(rows, start=1):
        try:
            step = int(row["Step"])
            day = int(row["Day"])
            k = int(row["k"]) if row.get("k", "").strip() else None
            kval = float(row["Real_Keff"])
            pval = float(row["Real_PPF"])
            channels = parse_channels(row["Channels"])
            dirs = parse_dirs(row["Dirs"]) if row.get("Dirs", "").strip() else []
            candidate_field = row.get("Cands", "") or row.get("PoolReal", "")
            cands = parse_cands(candidate_field) if candidate_field.strip() else []
        except Exception as exc:  # noqa: BLE001 - 汇总数据格式错误
            errors.append(f"第 {idx} 行解析失败: {exc}")
            continue

        ppf.append(pval)
        keff.append(kval)
        ladder = row.get("Ladder", "").strip()
        if ladder:
            ladder_counts[ladder] += 1

        if step != idx:
            errors.append(f"行 {idx}: Step={step}，预期 {idx}")
        if day != step * 2:
            errors.append(f"Step {step}: Day={day}，预期 {step * 2}")
        if k is not None and len(channels) != k:
            errors.append(f"Step {step}: 通道数 {len(channels)} 与 k={k} 不同")
        if len(set(channels)) != len(channels):
            errors.append(f"Step {step}: 同一步存在重复通道 {channels}")
        if row.get("Dirs", "").strip():
            if len(dirs) != len(channels):
                errors.append(f"Step {step}: 方向数 {len(dirs)} 与通道数 {len(channels)} 不同")
            if any(d not in (-8, 8) for d in dirs):
                errors.append(f"Step {step}: 方向不是 ±8: {dirs}")
        for name in channels:
            occurrences[name].append(step)

        expected_n = 7 if "x7" in ladder else 3 if ladder.startswith("k4") else None
        if expected_n is not None and len(cands) != expected_n:
            errors.append(f"Step {step}: Ladder={ladder} 但候选记录有 {len(cands)} 项")
        if cands and min(abs(pval - c) for c in cands) > TOL:
            errors.append(f"Step {step}: Real_PPF={pval:.4f} 未在候选记录中找到")

        if pval > CAP:
            over_rows.append((step, pval, ladder or "legacy", bool(cands) and all(c > CAP for c in cands)))

    gaps = []
    for name, steps in occurrences.items():
        for left, right in zip(steps, steps[1:]):
            gaps.append(right - left)
    short_gaps = [g for g in gaps if g <= 6]

    summary: Dict[str, object] = {
        "label": label,
        "rows": len(rows),
        "ppf_mean": statistics.mean(ppf) if ppf else float("nan"),
        "ppf_min": min(ppf) if ppf else float("nan"),
        "ppf_max": max(ppf) if ppf else float("nan"),
        "over_count": len(over_rows),
        "over_rows": over_rows,
        "keff_first": keff[0] if keff else float("nan"),
        "keff_last": keff[-1] if keff else float("nan"),
        "keff_max": max(keff) if keff else float("nan"),
        "ladder_counts": dict(ladder_counts),
        "channel_revisit_min_gap": min(gaps) if gaps else None,
        "channel_revisit_gaps_le_6": len(short_gaps),
        "errors": errors,
        "raw_rows": rows,
    }
    return summary


def inspect_proxy(path: Path) -> Dict[str, object]:
    rows, _ = load_csv(path)
    if not rows:
        return {"n": 0, "error": "无数据"}
    kpred = [float(r["proxy_Keff"]) for r in rows]
    kreal = [float(r["real_Keff"]) for r in rows]
    ppred = [float(r["proxy_PPF"]) for r in rows]
    preal = [float(r["real_PPF"]) for r in rows]
    groups: Dict[str, List[Dict[str, str]]] = defaultdict(list)
    for row in rows:
        groups[row["step"]].append(row)

    k_correct = p_correct = pair_count = 0
    for pair in groups.values():
        if len(pair) != 2:
            continue
        a, b = pair
        pair_count += 1
        if (float(a["proxy_Keff"]) - float(b["proxy_Keff"])) * (float(a["real_Keff"]) - float(b["real_Keff"])) > 0:
            k_correct += 1
        if (float(a["proxy_PPF"]) - float(b["proxy_PPF"])) * (float(a["real_PPF"]) - float(b["real_PPF"])) > 0:
            p_correct += 1

    return {
        "n": len(rows),
        "states_with_pairs": pair_count,
        "keff_mae": statistics.mean(abs(a - b) for a, b in zip(kpred, kreal)),
        "keff_corr": pearson(kpred, kreal),
        "keff_pair_correct": f"{k_correct}/{pair_count}",
        "ppf_mae": statistics.mean(abs(a - b) for a, b in zip(ppred, preal)),
        "ppf_corr": pearson(ppred, preal),
        "ppf_pair_correct": f"{p_correct}/{pair_count}",
        "ppf_abs_error_gt_002": sum(abs(a - b) > 0.02 for a, b in zip(ppred, preal)),
        "ppf_proxy_range": (min(ppred), max(ppred)),
        "ppf_real_range": (min(preal), max(preal)),
    }


def fmt(value: object, digits: int = 6) -> str:
    return f"{value:.{digits}f}" if isinstance(value, float) else str(value)


def main() -> int:
    base = Path(sys.argv[1]).expanduser().resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parent
    specs = [
        ("v16", base / "ai_loop16_v16.csv"),
        ("v11", base / "存档" / "ai_loop11_v11.csv"),
        ("honest_baseline_30steps", base / "存档" / "honest_greedy_baseline.csv"),
    ]
    for seed in range(8):
        specs.append((f"v17_s{seed}", base / "多起点" / f"ai_loop17_s{seed}.csv"))

    summaries: Dict[str, Dict[str, object]] = {}
    structural_errors = 0
    print("CANDU-6 换料 CSV 静态审计（不调用 DONJON、不修改文件）")
    print(f"目录: {base}\n")
    for label, path in specs:
        if not path.exists():
            print(f"[SKIP] {label}: 找不到 {path}")
            continue
        try:
            summary = inspect_trajectory(path, label)
        except Exception as exc:  # noqa: BLE001
            print(f"[ERROR] {label}: 无法读取: {exc}")
            structural_errors += 1
            continue
        summaries[label] = summary
        errs = summary["errors"]
        structural_errors += len(errs)
        print(f"[{ 'OK' if not errs else 'FAIL' }] {label}: rows={summary['rows']}, "
              f"PPF mean/min/max={fmt(summary.get('ppf_mean'))}/"
              f"{fmt(summary.get('ppf_min'))}/{fmt(summary.get('ppf_max'))}, "
              f">{CAP:.2f}={summary.get('over_count')}, "
              f"Keff first/last/max={fmt(summary.get('keff_first'),7)}/"
              f"{fmt(summary.get('keff_last'),7)}/{fmt(summary.get('keff_max'),7)}")
        print(f"      Ladder={summary.get('ladder_counts') or '不适用/旧版未记录'}, "
              f"min channel revisit gap={summary.get('channel_revisit_min_gap')}, "
              f"gaps ≤6 steps={summary.get('channel_revisit_gaps_le_6')}")
        for step, value, ladder, all_over in summary.get("over_rows", []):
            print(f"      EXCEED: step={step}, PPF={value:.4f}, {ladder}, "
                  f"all tested candidates >{CAP:.2f}={all_over}")
        for err in errs[:10]:
            print(f"      ERROR: {err}")
        if len(errs) > 10:
            print(f"      ... 另有 {len(errs)-10} 项结构错误")

    if "v16" in summaries and "v17_s0" in summaries:
        left = summaries["v16"]["raw_rows"]
        right = summaries["v17_s0"]["raw_rows"]
        same = len(left) == len(right) and all(dict(a) == dict(b) for a, b in zip(left, right))
        print(f"\nv16 与 v17_s0 逐行逐列完全一致: {same}")

    proxy_path = base / "proxy_check.csv"
    if proxy_path.exists():
        try:
            proxy = inspect_proxy(proxy_path)
            print("\n代理对账（只针对文件中的 hot4/cool4 配对样本，不代表完整候选空间）：")
            print(f"  n={proxy['n']}, states={proxy['states_with_pairs']}")
            print(f"  Keff MAE={proxy['keff_mae']:.7g}, corr={proxy['keff_corr']:.4f}, "
                  f"pair order={proxy['keff_pair_correct']}")
            print(f"  PPF  MAE={proxy['ppf_mae']:.6f}, corr={proxy['ppf_corr']:.4f}, "
                  f"pair order={proxy['ppf_pair_correct']}, |error|>0.02="
                  f"{proxy['ppf_abs_error_gt_002']}/{proxy['n']}")
            print(f"  PPF proxy range={proxy['ppf_proxy_range']}, "
                  f"DONJON range={proxy['ppf_real_range']}")
        except Exception as exc:  # noqa: BLE001
            print(f"\n[ERROR] proxy_check.csv: {exc}")
            structural_errors += 1

    print("\n解释：超限行属于结果，不等同 CSV 格式错误；本脚本不会把它们隐藏。")
    print(f"结构错误总数: {structural_errors}")
    return 1 if structural_errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
