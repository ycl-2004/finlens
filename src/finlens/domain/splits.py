"""Deterministic stock-split detection and share/EPS restatement from SEC companyfacts.

Under US GAAP (ASC 260), a post-split 10-K or 10-Q retroactively restates diluted share counts
and per-share figures only for the comparative periods printed in that filing. Earlier fiscal
years or quarters that no longer appear in comparative tables retain their pre-split basis.

This module infers split boundaries purely from cross-filing restatements within SEC `us-gaap`
companyfacts (no external market API needed) and adjusts each per-share/share-count fact using
that fact's own `filed` date rather than the parent statement's aggregate `filed_date`.

A share count also changes between filings when a company corrects its units (thousands tagged as
shares) or recounts. Only a split moves EPS the opposite way while net income stands still, so EPS
decides wherever both filings print it. Without EPS, a change counts only when it is a plain split
ratio and not a factor of 1,000.
"""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from collections.abc import Iterator, Sequence
from datetime import date
from itertools import combinations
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
_NET_INCOME_TAGS = ("ProfitLoss", "NetIncomeLoss")  # the later tag wins on the same filing date
_SPLIT_RATIO_TAG = "StockholdersEquityNoteStockSplitConversionRatio1"

_SHARE_NO_SPLIT_TOL = 0.015
_SMALL_RATIO_BAND = 0.25
_HINT_SNAP_TOL = 0.015
_CANONICAL_SNAP_TOL = 0.005
_UNIT_SCALE = 1000.0
_MIN_EPS = 0.10  # below this, rounding to the cent hides the ratio
_LARGE_RATIO = 2.0
_REORGANIZATION_TOL = 0.25
_MAX_EPS_RATIO = 100_000.0  # `STRL` filed share counts as EPS in 2012: no split is this large
_CONFIRMED_TOL = 0.05

type _Period = tuple[date | None, date]
type _ByPeriod = dict[_Period, dict[date, float]]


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
    confirmed: bool  # a share ratio that EPS followed, or a large EPS ratio


def _parse_iso_date(raw: object) -> date | None:
    if not isinstance(raw, str) or len(raw) < 10:
        return None
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        return None


def _entries(us_gaap: dict[str, Any], tag: str, unit: str) -> Iterator[dict[str, Any]]:
    tag_obj = us_gaap.get(tag)
    entries = tag_obj.get("units", {}).get(unit) if isinstance(tag_obj, dict) else None
    for item in entries if isinstance(entries, list) else ():
        if not isinstance(item, dict):
            continue
        val = item.get("val")
        if isinstance(val, int | float) and not isinstance(val, bool) and math.isfinite(val):
            yield item


def _by_period(us_gaap: dict[str, Any], tag: str, unit: str, *, instant: bool = False) -> _ByPeriod:
    """Map `(start, end)` -> `{filed_date: value}` over periodic filings. Instants have no start."""
    result: _ByPeriod = defaultdict(dict)
    for item in _entries(us_gaap, tag, unit):
        if str(item.get("form", "")) not in _PERIODIC_FORMS:
            continue
        start, end, filed = (_parse_iso_date(item.get(key)) for key in ("start", "end", "filed"))
        if end is None or filed is None or (start is None and not instant):
            continue
        result[(None if instant else start, end)][filed] = float(item["val"])
    return result


def _net_income_by_period(us_gaap: dict[str, Any]) -> _ByPeriod:
    result: _ByPeriod = defaultdict(dict)
    for tag in _NET_INCOME_TAGS:
        for period, by_filed in _by_period(us_gaap, tag, "USD").items():
            result[period].update(by_filed)
    return result


def _net_income_unchanged(by_filed: dict[date, float], old: date, new: date) -> bool:
    """True when both filings print net income for the period and it did not materially change."""
    if old not in by_filed or new not in by_filed:
        return False
    v_old, v_new = by_filed[old], by_filed[new]
    return abs(v_new - v_old) <= 0.01 * max(abs(v_old), abs(v_new))


def _extract_declared_hints(us_gaap: dict[str, Any]) -> list[float]:
    """Read declared split conversion ratios solely as snapping hints (never for counting)."""
    values = {float(item["val"]) for item in _entries(us_gaap, _SPLIT_RATIO_TAG, "pure")}
    return sorted(v for v in values if v > 0.0 and abs(v - 1.0) > 1e-6)


class _EpsRatio(NamedTuple):
    """Old over new EPS for one period in two filings: the share ratio if net income stood still."""

    period: _Period
    filed_old: date
    filed_new: date
    ratio: float
    tolerance: float
    stable: bool  # net income for the period is the same in both filings


def _eps_ratios(us_gaap: dict[str, Any]) -> Iterator[_EpsRatio]:
    net_income = _net_income_by_period(us_gaap)
    for tag in _EPS_TAGS:
        for period, by_filed in _by_period(us_gaap, tag, "USD/shares").items():
            for (old, v_old), (new, v_new) in combinations(sorted(by_filed.items()), 2):
                smaller = min(abs(v_old), abs(v_new))
                larger = max(abs(v_old), abs(v_new))
                if v_old * v_new > 0.0 and _MIN_EPS <= smaller >= larger / _MAX_EPS_RATIO:
                    stable = _net_income_unchanged(net_income.get(period, {}), old, new)
                    tolerance = max(0.02, 0.015 / smaller)
                    yield _EpsRatio(period, old, new, v_old / v_new, tolerance, stable)


def _is_large(ratio: float) -> bool:
    return not 1.0 / _LARGE_RATIO < ratio < _LARGE_RATIO


def _is_unit_correction(ratio: float) -> bool:
    """A change by 1,000 or 1,000,000: shares tagged in thousands or millions in one filing."""
    power = round(math.log(ratio, _UNIT_SCALE))
    return power != 0 and abs(ratio / _UNIT_SCALE**power - 1.0) <= _SHARE_NO_SPLIT_TOL


def _confirmed_by_eps(ratio: float, evidence: Sequence[_EpsRatio]) -> bool | None:
    """True when EPS for the same period moved with the shares, False when it did not, else None."""
    stable = [e for e in evidence if e.stable]
    agreeing = [e for e in stable if abs(ratio / e.ratio - 1.0) <= e.tolerance]
    if stable and not agreeing:
        return False
    if any(abs(e.ratio - 1.0) > e.tolerance for e in agreeing):
        return True
    # A reorganization restates net income along with the shares, so EPS follows only roughly.
    if not stable and _is_large(ratio):
        return any(abs(ratio / e.ratio - 1.0) <= _REORGANIZATION_TOL for e in evidence) or None
    return None


def extract_split_observations(us_gaap: dict[str, Any]) -> list[RatioObservation]:
    """Cross-filing share ratios that EPS does not contradict, and the EPS ratios themselves."""
    evidence: dict[tuple[_Period, date, date], list[_EpsRatio]] = defaultdict(list)
    observations: list[RatioObservation] = []
    for eps in _eps_ratios(us_gaap):
        evidence[(eps.period, eps.filed_old, eps.filed_new)].append(eps)
        if eps.stable:
            observations.append(
                RatioObservation(
                    eps.filed_old,
                    eps.filed_new,
                    eps.ratio,
                    2,
                    eps.tolerance,
                    confirmed=_is_large(eps.ratio),
                )
            )
    for priority, tags in enumerate((_DURATION_SHARE_TAGS, _INSTANT_SHARE_TAGS)):
        for tag in tags:
            periods = _by_period(us_gaap, tag, "shares", instant=priority == 1)
            for period, by_filed in periods.items():
                positive = sorted((filed, v) for filed, v in by_filed.items() if v > 0.0)
                for (old, v_old), (new, v_new) in combinations(positive, 2):
                    ratio = v_new / v_old
                    confirmed = _confirmed_by_eps(ratio, evidence.get((period, old, new), []))
                    if confirmed is False or (confirmed is None and _is_unit_correction(ratio)):
                        continue
                    observations.append(
                        RatioObservation(
                            old,
                            new,
                            ratio,
                            priority,
                            _SHARE_NO_SPLIT_TOL,
                            confirmed=bool(confirmed),
                        )
                    )
    return observations


def _split_ratio(raw: float, declared_hints: Sequence[float]) -> float | None:
    """Snap an empirical ratio to a declared hint or a plain split ratio, None when neither is close."""
    plain = [c for n in range(2, 101) for c in (float(n), 1.0 / n)]
    rational = [
        c for p, q in ((3, 2), (5, 2), (4, 3), (5, 3), (5, 4), (6, 5)) for c in (p / q, q / p)
    ]
    for candidates, tolerance in (
        ([c for hint in declared_hints for c in (hint, 1.0 / hint)], _HINT_SNAP_TOL),
        (plain, _CANONICAL_SNAP_TOL),
        (rational, _CANONICAL_SNAP_TOL),
    ):
        nearest = min(candidates, key=lambda c: abs(raw - c) / c, default=None)
        if nearest is not None and abs(raw - nearest) / nearest <= tolerance:
            return round(nearest, 6)
    return None


def _event_factor(entries: Sequence[RatioObservation], hints: Sequence[float]) -> float:
    """The split factor behind ratios over one unresolved span, 1.0 when they do not show a split."""
    best = min(obs.priority for obs in entries)
    top = [obs for obs in entries if obs.priority == best]
    ratio = statistics.median(obs.ratio for obs in top)
    if abs(ratio - 1.0) <= max(obs.tolerance for obs in top):
        return 1.0
    snapped = _split_ratio(ratio, hints)
    if any(obs.confirmed and abs(obs.ratio / ratio - 1.0) <= _CONFIRMED_TOL for obs in top):
        return snapped if snapped is not None else round(ratio, 6)
    small = 1.0 / (1.0 + _SMALL_RATIO_BAND) < ratio < 1.0 + _SMALL_RATIO_BAND
    return 1.0 if snapped is None or small else snapped


def solve_stock_splits(
    observations: Sequence[RatioObservation],
    declared_hints: Sequence[float] = (),
) -> list[SplitEvent]:
    """Solve chronological filing-boundary split factors from cross-filing ratio edges."""
    dates = sorted({d for obs in observations for d in (obs.filed_old, obs.filed_new)})
    index_of = {d: idx for idx, d in enumerate(dates)}
    edges = [(range(index_of[o.filed_old], index_of[o.filed_new]), o) for o in observations]
    known: dict[int, float] = {}

    # Steps that a share ratio flags as changed: directly when the span is one step
    changed = [steps for steps, o in edges if o.priority <= 1 and abs(o.ratio - 1.0) > o.tolerance]
    disputed_single = {steps[0] for steps in changed if len(steps) == 1}
    disputed = {s for steps in changed for s in steps}

    # Pass 1: anchor stable (no-split) steps from priority-0, then priority-1, then priority-2.
    for priority, excluded in (
        (0, disputed_single),
        (1, disputed),
        (2, disputed),
    ):
        for steps, obs in edges:
            if obs.priority == priority and abs(obs.ratio - 1.0) <= obs.tolerance:
                for s in steps:
                    if s not in excluded:
                        known[s] = 1.0

    # Pass 2: iterative peeling over remaining unresolved step spans.
    while True:
        groups: dict[tuple[int, ...], list[RatioObservation]] = defaultdict(list)
        for steps, obs in edges:
            open_steps = tuple(s for s in steps if s not in known)
            if open_steps:
                resolved = math.prod(known[s] for s in steps if s in known)
                groups[open_steps].append(obs._replace(ratio=obs.ratio / resolved))
        if not groups:
            break
        # Smallest unresolved span first, then higher-priority data, then the earliest step.
        span = min(groups, key=lambda g: (len(g), min(obs.priority for obs in groups[g]), g[0]))
        # When >1 step has no distinguishing interior overlap, the transition right after
        # the last pre-split filing is span[0] (post-split filings share the new basis).
        known.update(dict.fromkeys(span, 1.0))
        known[span[0]] = _event_factor(groups[span], declared_hints)

    return [
        SplitEvent(effective_filed_date=dates[s + 1], factor=factor)
        for s, factor in sorted(known.items())
        if abs(factor - 1.0) > 1e-6
    ]


def detect_stock_splits(us_gaap: dict[str, Any]) -> list[SplitEvent]:
    """Detect stock split boundaries from SEC `companyfacts["facts"]["us-gaap"]`."""
    if not isinstance(us_gaap, dict):
        return []
    return solve_stock_splits(extract_split_observations(us_gaap), _extract_declared_hints(us_gaap))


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
