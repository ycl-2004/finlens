"""Deterministic stock-split detection and share/EPS restatement from SEC companyfacts.

Under US GAAP (ASC 260), a post-split 10-K or 10-Q retroactively restates diluted share counts
and per-share figures only for the comparative periods printed in that filing. Earlier fiscal
years or quarters that no longer appear in comparative tables retain their pre-split basis.

This module infers split boundaries purely from cross-filing restatements within SEC `us-gaap`
companyfacts (no external market API needed) and adjusts each per-share/share-count fact using
that fact's own `filed` date rather than the parent statement's aggregate `filed_date`.
"""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from collections.abc import Sequence
from datetime import date
from fractions import Fraction
from typing import Any, NamedTuple

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat

_PERIODIC_FORMS = frozenset({"10-K", "10-K/A", "10-Q", "10-Q/A"})
_DURATION_SHARE_TAGS = (
    "WeightedAverageNumberOfDilutedSharesOutstanding",
    "WeightedAverageNumberOfSharesOutstandingBasic",
    "WeightedAverageNumberOfShareOutstandingBasicAndDiluted",
)
_INSTANT_SHARE_TAGS = (
    "CommonStockSharesIssued",
    "CommonStockSharesOutstanding",
)
_EPS_TAGS = (
    "EarningsPerShareDiluted",
    "EarningsPerShareBasic",
    "EarningsPerShareBasicAndDiluted",
)
_NET_INCOME_TAGS = ("NetIncomeLoss", "ProfitLoss")
_SPLIT_RATIO_TAG = "StockholdersEquityNoteStockSplitConversionRatio1"

_SHARE_NO_SPLIT_TOL = 0.015
_SMALL_RATIO_BAND = 0.25
_HINT_SNAP_TOL = 0.015
_CANONICAL_SNAP_TOL = 0.005


class SplitEvent(BaseModel):
    """A stock split reflected starting on `effective_filed_date`.

    Any share-count fact filed strictly before `effective_filed_date` is multiplied by `factor`
    (and any per-share amount divided by `factor`) to align with later filings.
    """

    model_config = ConfigDict(extra="forbid")

    effective_filed_date: date
    factor: FiniteFloat = Field(gt=0.0)


class RatioObservation(NamedTuple):
    """Cross-filing ratio between two periodic filings reporting the same underlying period."""

    filed_old: date
    filed_new: date
    ratio: float
    priority: int  # 0: duration shares, 1: instant shares, 2: EPS (with stable net income)
    tolerance: float


def _parse_iso_date(raw: object) -> date | None:
    if not isinstance(raw, str) or len(raw) < 10:
        return None
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        return None


def _net_income_by_period(us_gaap: dict[str, Any]) -> dict[tuple[date, date], dict[date, float]]:
    """Map `(start, end)` -> `{filed_date: net_income}` for stability gating."""
    result: dict[tuple[date, date], dict[date, float]] = defaultdict(dict)
    for tag in _NET_INCOME_TAGS:
        tag_obj = us_gaap.get(tag)
        if not isinstance(tag_obj, dict):
            continue
        entries = tag_obj.get("units", {}).get("USD", [])
        if not isinstance(entries, list):
            continue
        for item in entries:
            if not isinstance(item, dict) or str(item.get("form", "")) not in _PERIODIC_FORMS:
                continue
            start_dt = _parse_iso_date(item.get("start"))
            end_dt = _parse_iso_date(item.get("end"))
            filed_dt = _parse_iso_date(item.get("filed"))
            val = item.get("val")
            if (
                start_dt is None
                or end_dt is None
                or filed_dt is None
                or isinstance(val, bool)
                or not isinstance(val, int | float)
                or not math.isfinite(val)
            ):
                continue
            period_map = result[(start_dt, end_dt)]
            # Prefer primary tag NetIncomeLoss if already recorded for this filing date
            if filed_dt not in period_map or tag == _NET_INCOME_TAGS[0]:
                period_map[filed_dt] = float(val)
    return result


def _net_income_unchanged(
    ni_map: dict[tuple[date, date], dict[date, float]],
    period: tuple[date, date],
    filed_old: date,
    filed_new: date,
    *,
    require_present: bool,
) -> bool:
    """Return True when net income for `period` did not materially change between filings."""
    by_filed = ni_map.get(period)
    if not by_filed or filed_old not in by_filed or filed_new not in by_filed:
        return not require_present
    v_old = by_filed[filed_old]
    v_new = by_filed[filed_new]
    if v_old == 0.0 and v_new == 0.0:
        return True
    denom = max(abs(v_old), abs(v_new))
    return denom > 0.0 and abs(v_new - v_old) / denom <= 0.01


def _extract_declared_hints(us_gaap: dict[str, Any]) -> list[float]:
    """Read declared split conversion ratios solely as snapping hints (never for counting)."""
    tag_obj = us_gaap.get(_SPLIT_RATIO_TAG)
    if not isinstance(tag_obj, dict):
        return []
    entries = tag_obj.get("units", {}).get("pure", [])
    if not isinstance(entries, list):
        return []
    hints: set[float] = set()
    for item in entries:
        if not isinstance(item, dict):
            continue
        val = item.get("val")
        if (
            isinstance(val, int | float)
            and not isinstance(val, bool)
            and math.isfinite(val)
            and val > 0.0
            and abs(val - 1.0) > 1e-6
        ):
            hints.add(float(val))
    return sorted(hints)


def extract_split_observations(
    us_gaap: dict[str, Any],
) -> tuple[list[RatioObservation], list[float]]:
    """Extract cross-filing share/EPS ratio observations and declared split ratio hints."""
    observations: list[RatioObservation] = []
    ni_map = _net_income_by_period(us_gaap)

    # Priority 0: duration weighted-average share counts
    for tag in _DURATION_SHARE_TAGS:
        tag_obj = us_gaap.get(tag)
        if not isinstance(tag_obj, dict):
            continue
        entries = tag_obj.get("units", {}).get("shares", [])
        if not isinstance(entries, list):
            continue
        by_period: dict[tuple[date, date], dict[date, float]] = defaultdict(dict)
        for item in entries:
            if not isinstance(item, dict) or str(item.get("form", "")) not in _PERIODIC_FORMS:
                continue
            start_dt = _parse_iso_date(item.get("start"))
            end_dt = _parse_iso_date(item.get("end"))
            filed_dt = _parse_iso_date(item.get("filed"))
            val = item.get("val")
            if (
                start_dt is None
                or end_dt is None
                or filed_dt is None
                or isinstance(val, bool)
                or not isinstance(val, int | float)
                or not math.isfinite(val)
                or val <= 0.0
            ):
                continue
            by_period[(start_dt, end_dt)][filed_dt] = float(val)

        for period, by_filed in by_period.items():
            ordered = sorted(by_filed.items())
            for i in range(len(ordered)):
                f_old, v_old = ordered[i]
                for j in range(i + 1, len(ordered)):
                    f_new, v_new = ordered[j]
                    ratio = v_new / v_old
                    if (
                        abs(ratio - 1.0) > _SHARE_NO_SPLIT_TOL
                        and abs(ratio - 1.0) < _SMALL_RATIO_BAND
                        and not _net_income_unchanged(
                            ni_map, period, f_old, f_new, require_present=False
                        )
                    ):
                        continue
                    observations.append(
                        RatioObservation(
                            filed_old=f_old,
                            filed_new=f_new,
                            ratio=ratio,
                            priority=0,
                            tolerance=_SHARE_NO_SPLIT_TOL,
                        )
                    )

    # Priority 1: instant balance-sheet share counts (bridges 10-K to post-split 10-Q)
    for tag in _INSTANT_SHARE_TAGS:
        tag_obj = us_gaap.get(tag)
        if not isinstance(tag_obj, dict):
            continue
        entries = tag_obj.get("units", {}).get("shares", [])
        if not isinstance(entries, list):
            continue
        by_end: dict[date, dict[date, float]] = defaultdict(dict)
        for item in entries:
            if not isinstance(item, dict) or str(item.get("form", "")) not in _PERIODIC_FORMS:
                continue
            end_dt = _parse_iso_date(item.get("end"))
            filed_dt = _parse_iso_date(item.get("filed"))
            val = item.get("val")
            if (
                end_dt is None
                or filed_dt is None
                or isinstance(val, bool)
                or not isinstance(val, int | float)
                or not math.isfinite(val)
                or val <= 0.0
            ):
                continue
            by_end[end_dt][filed_dt] = float(val)

        for by_filed in by_end.values():
            ordered = sorted(by_filed.items())
            for i in range(len(ordered)):
                f_old, v_old = ordered[i]
                for j in range(i + 1, len(ordered)):
                    f_new, v_new = ordered[j]
                    observations.append(
                        RatioObservation(
                            filed_old=f_old,
                            filed_new=f_new,
                            ratio=v_new / v_old,
                            priority=1,
                            tolerance=_SHARE_NO_SPLIT_TOL,
                        )
                    )

    # Priority 2: EPS fallback (strictly gated on same sign, >= $0.10 magnitude, stable net income)
    for tag in _EPS_TAGS:
        tag_obj = us_gaap.get(tag)
        if not isinstance(tag_obj, dict):
            continue
        entries = tag_obj.get("units", {}).get("USD/shares", [])
        if not isinstance(entries, list):
            continue
        by_period = defaultdict(dict)
        for item in entries:
            if not isinstance(item, dict) or str(item.get("form", "")) not in _PERIODIC_FORMS:
                continue
            start_dt = _parse_iso_date(item.get("start"))
            end_dt = _parse_iso_date(item.get("end"))
            filed_dt = _parse_iso_date(item.get("filed"))
            val = item.get("val")
            if (
                start_dt is None
                or end_dt is None
                or filed_dt is None
                or isinstance(val, bool)
                or not isinstance(val, int | float)
                or not math.isfinite(val)
            ):
                continue
            by_period[(start_dt, end_dt)][filed_dt] = float(val)

        for period, by_filed in by_period.items():
            ordered = sorted(by_filed.items())
            for i in range(len(ordered)):
                f_old, v_old = ordered[i]
                for j in range(i + 1, len(ordered)):
                    f_new, v_new = ordered[j]
                    if v_old * v_new <= 0.0:
                        continue
                    min_abs = min(abs(v_old), abs(v_new))
                    if min_abs < 0.10:
                        continue
                    if not _net_income_unchanged(
                        ni_map, period, f_old, f_new, require_present=True
                    ):
                        continue
                    ratio = v_old / v_new
                    tol = max(0.02, 0.015 / min_abs)
                    observations.append(
                        RatioObservation(
                            filed_old=f_old,
                            filed_new=f_new,
                            ratio=ratio,
                            priority=2,
                            tolerance=tol,
                        )
                    )

    return observations, _extract_declared_hints(us_gaap)


def _snap_split_factor(raw: float, declared_hints: Sequence[float]) -> float:
    """Snap an empirical split ratio to a declared hint or clean rational split when close."""
    hint_candidates: list[float] = []
    for hint in declared_hints:
        if hint > 0.0:
            hint_candidates.append(hint)
            hint_candidates.append(1.0 / hint)

    best_hint: float | None = None
    best_hint_err = _HINT_SNAP_TOL
    for cand in hint_candidates:
        err = abs(raw - cand) / cand
        if err <= best_hint_err:
            best_hint_err = err
            best_hint = cand
    if best_hint is not None:
        return round(best_hint, 6)

    # Canonical forward integer splits (2:1 .. 100:1) and reverse splits (1:2 .. 1:100)
    best_int: float | None = None
    best_int_err = _CANONICAL_SNAP_TOL
    for n in range(2, 101):
        for cand in (float(n), 1.0 / n):
            err = abs(raw - cand) / cand
            if err <= best_int_err:
                best_int_err = err
                best_int = cand
    if best_int is not None:
        return round(best_int, 6)

    # Small rational splits (e.g., 3:2 = 1.5, 4:3, 5:4, 5:2)
    best_frac: float | None = None
    best_frac_err = _CANONICAL_SNAP_TOL
    for p in range(2, 11):
        for q in range(2, 11):
            if math.gcd(p, q) != 1:
                continue
            cand = float(Fraction(p, q))
            err = abs(raw - cand) / cand
            if err <= best_frac_err:
                best_frac_err = err
                best_frac = cand
    if best_frac is not None:
        return round(best_frac, 6)

    return round(raw, 6)


def solve_stock_splits(
    observations: Sequence[RatioObservation],
    declared_hints: Sequence[float] = (),
) -> list[SplitEvent]:
    """Solve chronological filing-boundary split factors from cross-filing ratio edges."""
    if not observations:
        return []

    dates = sorted(
        {obs.filed_old for obs in observations} | {obs.filed_new for obs in observations}
    )
    if len(dates) < 2:
        return []
    index_of = {d: idx for idx, d in enumerate(dates)}

    edges: list[tuple[int, int, float, int, float]] = []
    for obs in observations:
        if obs.filed_old < obs.filed_new and obs.ratio > 0.0 and math.isfinite(obs.ratio):
            edges.append(
                (
                    index_of[obs.filed_old],
                    index_of[obs.filed_new],
                    obs.ratio,
                    obs.priority,
                    obs.tolerance,
                )
            )
    if not edges:
        return []

    known: dict[int, float] = {}

    # Guard adjacent steps that a direct span-1 share observation already flags as non-1.
    disputed_single_steps = {
        i for i, j, ratio, prio, tol in edges if prio <= 1 and j == i + 1 and abs(ratio - 1.0) > tol
    }
    share_disputed_steps = {
        s
        for i, j, ratio, prio, tol in edges
        if prio <= 1 and abs(ratio - 1.0) > tol
        for s in range(i, j)
    }

    # Pass 1: anchor stable (no-split) steps from priority-0, then priority-1, then priority-2.
    for i, j, ratio, prio, tol in edges:
        if prio == 0 and abs(ratio - 1.0) <= tol:
            for s in range(i, j):
                if s not in disputed_single_steps:
                    known[s] = 1.0

    for i, j, ratio, prio, tol in edges:
        if prio == 1 and abs(ratio - 1.0) <= tol:
            for s in range(i, j):
                if s not in disputed_single_steps and s not in share_disputed_steps:
                    known.setdefault(s, 1.0)

    for i, j, ratio, prio, tol in edges:
        if prio == 2 and abs(ratio - 1.0) <= tol:
            for s in range(i, j):
                if s not in share_disputed_steps:
                    known.setdefault(s, 1.0)

    # Pass 2: iterative peeling over remaining unresolved step spans.
    total_steps = len(dates) - 1
    for _ in range(total_steps):
        groups: dict[tuple[int, ...], list[tuple[int, float, float]]] = defaultdict(list)
        for i, j, ratio, prio, tol in edges:
            open_steps = tuple(s for s in range(i, j) if s not in known)
            if not open_steps:
                continue
            known_prod = math.prod(known[s] for s in range(i, j) if s in known)
            if known_prod <= 0.0:
                continue
            groups[open_steps].append((prio, ratio / known_prod, tol))

        if not groups:
            break

        # Choose smallest unresolved span, preferring higher-priority data, then earliest step.
        best_span = min(
            groups.keys(),
            key=lambda span: (
                len(span),
                min(item[0] for item in groups[span]),
                span[0],
            ),
        )
        entries = groups[best_span]
        best_prio = min(item[0] for item in entries)
        top_entries = [item for item in entries if item[0] == best_prio]
        med = statistics.median(item[1] for item in top_entries)
        eff_tol = max(item[2] for item in top_entries)

        if abs(med - 1.0) <= eff_tol:
            for s in best_span:
                known[s] = 1.0
        else:
            factor = _snap_split_factor(med, declared_hints)
            # When >1 step has no distinguishing interior overlap, the transition right after
            # the last pre-split filing is best_span[0] (post-split filings share the new basis).
            split_step = best_span[0]
            known[split_step] = factor
            for s in best_span[1:]:
                known[s] = 1.0

    return [
        SplitEvent(effective_filed_date=dates[s + 1], factor=factor)
        for s, factor in sorted(known.items())
        if abs(factor - 1.0) > 1e-6
    ]


def detect_stock_splits(us_gaap: dict[str, Any]) -> list[SplitEvent]:
    """Detect stock split boundaries from SEC `companyfacts["facts"]["us-gaap"]`."""
    if not isinstance(us_gaap, dict):
        return []
    observations, hints = extract_split_observations(us_gaap)
    return solve_stock_splits(observations, hints)


def split_multiplier(fact_filed_date: date, events: Sequence[SplitEvent]) -> float:
    """Cumulative share multiplier to restate a fact filed on `fact_filed_date` to latest basis."""
    mult = 1.0
    for event in events:
        if fact_filed_date < event.effective_filed_date:
            mult *= event.factor
    return mult


def format_split_factor(factor: float) -> str:
    """Compact human-readable split multiplier label for provenance tags (e.g. `10x`, `1.5x`)."""
    rounded = round(factor, 4)
    if rounded.is_integer():
        return f"{int(rounded)}x"
    return f"{rounded:g}x"
