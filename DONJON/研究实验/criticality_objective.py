#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Interim, conservative ranking for fixed-LZC CANDU-6 search experiments.

This is a research-screening comparator, not a reactor operating or safety limit.
DONJON remains the source of Keff and PPF values.
"""
from __future__ import annotations

import math
from typing import Dict, Tuple

PPF_FEASIBLE_MAX = 1.3999
KEFF_CRITICAL = 1.0


def classify(keff: float, ppf: float) -> str:
    """Classify a DONJON result under the interim research screening rule."""
    keff = float(keff)
    ppf = float(ppf)
    if not math.isfinite(keff) or not math.isfinite(ppf):
        raise ValueError("Keff and PPF must be finite numbers")
    if ppf > PPF_FEASIBLE_MAX:
        return "ppf-infeasible"
    if keff < KEFF_CRITICAL:
        return "feasible-subcritical"
    if keff == KEFF_CRITICAL:
        return "feasible-critical"
    return "feasible-supercritical-review"


def rank_key(keff: float, ppf: float) -> Tuple[int, float, float]:
    """Return a key to MAXIMIZE when comparing candidate search results.

    Priority: PPF-feasible and on/below criticality; PPF-feasible but
    supercritical (review-only); then PPF-infeasible. No numerical epsilon is
    silently introduced around Keff=1.0; add one only after solver uncertainty
    has been quantified and documented.
    """
    keff = float(keff)
    ppf = float(ppf)
    if not math.isfinite(keff) or not math.isfinite(ppf):
        raise ValueError("Keff and PPF must be finite numbers")
    if ppf <= PPF_FEASIBLE_MAX:
        if keff <= KEFF_CRITICAL:
            return (2, keff, -ppf)  # minimize 1-Keff from the subcritical side
        return (1, -(keff - KEFF_CRITICAL), -ppf)  # minimize supercritical excess
    return (0, -ppf, -abs(keff - KEFF_CRITICAL))  # PPF recovery first


def summarize(rows):
    """Summarize DONJON rows; infeasible rows are excluded from feasible means."""
    rows = list(rows)
    if not rows:
        raise ValueError("rows must not be empty")
    for row in rows:
        classify(row["keff"], row["ppf"])
    feasible = [r for r in rows if r["ppf"] <= PPF_FEASIBLE_MAX and r["keff"] <= KEFF_CRITICAL]
    supercritical = [r for r in rows if r["ppf"] <= PPF_FEASIBLE_MAX and r["keff"] > KEFF_CRITICAL]
    infeasible = [r for r in rows if r["ppf"] > PPF_FEASIBLE_MAX]
    result: Dict[str, float | int] = {
        "n_total": len(rows),
        "n_feasible_subcritical_or_critical": len(feasible),
        "n_feasible_supercritical_review": len(supercritical),
        "n_ppf_infeasible": len(infeasible),
    }
    if feasible:
        result["mean_criticality_error_feasible"] = sum(1.0 - r["keff"] for r in feasible) / len(feasible)
        best = max(feasible, key=lambda r: rank_key(r["keff"], r["ppf"]))
        result["best_feasible_keff"] = float(best["keff"])
        result["best_feasible_ppf"] = float(best["ppf"])
        result["best_feasible_criticality_error"] = float(1.0 - best["keff"])
    return result
