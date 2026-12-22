"""Pure deterministic Dual-Layer Verifier auditing structured claims, prose numbers, and SEC citations."""

from __future__ import annotations

import math
import re
from collections.abc import Collection, Iterator, Mapping, Sequence
from typing import Literal, NamedTuple

from finlens.domain.attribution import issuer_passages
from finlens.domain.schemas import (
    CitationClaim,
    DraftCheck,
    DraftStatus,
    FilingChunk,
    MetricUnit,
    MetricValue,
    NumericClaim,
    VerificationResult,
)

_USD_SCALE: dict[MetricUnit, float] = {
    "USD": 1.0,
    "USD_M": 1_000_000.0,
    "USD_B": 1_000_000_000.0,
}

# SEC chunk ids inside prose, e.g. [NVDA:10-K:2026-02-25:Item1A:000], also several in one bracket.
# Quotation marks and Markdown around an id are no part of it.
_INLINE_CHUNK_RE = re.compile(
    r"(?<![A-Za-z0-9.\-])([A-Z0-9.\-]+:(?:10-K|10-Q|8-K|FAKE):[^\s\[\](),;|*`'\u2019]+)",
    re.IGNORECASE,
)
_BRACKET_RE = re.compile(r"\[([^\[\]\n]*)\]")
# A chunk number whose id is cut short: "[NVDA:10-K:2026-02-25:Item1A:000, 001]"
_LOOSE_CHUNK_NUMBER_RE = re.compile(r"(?:^|[\s:,;])\d{3}(?=$|[\s,;])")

# Financial figures in prose: dollar amounts ($215.94B, $120.0M, $68.85), percentages (71.07%), multiples (26.32x)
# How prose and filings mark a percentage ("12%", "12 percent") and a multiple ("2.5x", or U+00D7 in place of the x)
_PCT_MARK = r"(?:%|\s?percent\b)"
_MULTIPLE_MARK = r"(?:x(?![A-Za-z0-9_])|\u00d7)"
# A number as prose prints it: "304,344", "215.94", "71"
_NUMBER = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
# The words that scale a dollar amount, English and Chinese, a longer Chinese one before its part
_SCALE_WORDS = "trillion|billion|million|thousand|万亿|千亿|百亿|亿|千万|百万|万"
_SCALE_MARK = rf"(?:{_SCALE_WORDS}|[tbm]n|[TBMK])(?![A-Za-z0-9_])"
# What a multiple written as "times" is a multiple of: "25 times earnings" is a figure,
# "missed estimates 3 times" is a count
_MULTIPLE_OF = (
    r"(?:(?:its|the|trailing|forward|ttm|annual|estimated)\s+)*"
    r"(?:earnings|sales|revenues?|book(?: value)?|ebitda|ebit|(?:free )?cash flow|fcf)"
)
# Numbers glued to letters ("MI350X", "FY2026") are names, not figures. Only Latin letters count:
# Chinese is written without spaces around a figure.
_UNGLUED = r"(?<![A-Za-z0-9_.,])"


def _signed(group: str) -> str:
    """An optional minus before a figure: a hyphen, en dash or U+2212, but not one joining a
    range such as "2%-3%"."""
    return rf"(?:(?<![A-Za-z0-9_%)])(?P<{group}>[-\u2013\u2212]))?"


_PROSE_FIN_NUM_RE = re.compile(
    "|".join(
        (
            # $215.94B, $120.0 million, $68.85
            _signed("sign") + rf"\$(?P<dnum>{_NUMBER})(?:\s*(?P<dsuf>{_SCALE_MARK}))?",
            # 71.07%, 12 percent
            _signed("psign") + _UNGLUED + rf"(?P<pnum>{_NUMBER})" + _PCT_MARK,
            # 26.32x
            _signed("xsign") + _UNGLUED + r"(?P<xnum>\d+(?:\.\d+)?)" + _MULTIPLE_MARK,
            # USD 315.94 billion
            _signed("usign") + rf"\bUSD\s?(?P<unum>{_NUMBER})(?:\s*(?P<usuf>{_SCALE_MARK}))?",
            # 315.94 billion dollars, and Chinese prose: 3159 亿美元
            _signed("wsign")
            + r"(?<![A-Za-z0-9_.,$])"
            + rf"(?P<wnum>{_NUMBER})\s*(?P<wsuf>{_SCALE_WORDS})?\s*"
            + r"(?:(?:US\s+)?dollars\b|USD\b|美元|美金)",
            # 48.5 times, 25 times earnings
            _signed("tsign")
            + _UNGLUED
            + rf"(?P<tnum>\d+\.\d+|\d+(?=\s+times\s+{_MULTIPLE_OF}\b))\s+times\b",
            # 48.5 倍
            _signed("bsign") + _UNGLUED + r"(?P<bnum>\d+(?:\.\d+)?)\s*倍",
        )
    ),
    re.IGNORECASE,
)
# The named groups above by the unit they state
_DOLLAR_GROUPS = (("sign", "dnum", "dsuf"), ("usign", "unum", "usuf"), ("wsign", "wnum", "wsuf"))
_MULTIPLE_GROUPS = (("xsign", "xnum"), ("tsign", "tnum"), ("bsign", "bnum"))

# Chinese prose ends a sentence without a space after the stop. The full-width ; ! ? are spelled
# by code point: in source they read as the ASCII marks.
_ZH_STOPS = "。" + "".join(map(chr, (0xFF1B, 0xFF01, 0xFF1F)))
# Where a sentence ends. "vs." does not end one.
_SENTENCE_END = rf"(?:(?<!\bvs)\.|[;!?])(?=\s)|\n|[{_ZH_STOPS}]"

# 95% and 99% are confidence levels, not figures, in a sentence or table row about tail risk:
# "95% one-day historical VaR", "1-day CVaR, 95%", "the 95% expected shortfall". So is the rest
# of one: "the worst 5% of days". A percentage is never exempt just for being a round number.
_TAIL_RISK_RE = re.compile(
    r"\b(?:c?var|value[ -]at[ -]risk|expected shortfall|confidence|tail|parametric"
    r"|(?:\d+|one|ten|single)[- ]day)\b|置信|风险价值|尾部",
    re.IGNORECASE,
)
_WORST_BEFORE_RE = re.compile(r"(?:\bworst\s+|最差的?\s*)$", re.IGNORECASE)
# The other half of a sentence is not about tail risk for sharing the sentence:
# "Gross margin was 95% while VaR was 3.20%"
_TAIL_RISK_SCOPE_RE = re.compile(_SENTENCE_END + r"|\b(?:while|whereas|but)\b", re.IGNORECASE)

_SCALE_FACTOR = {
    "thousand": 1_000.0,
    "million": 1_000_000.0,
    "billion": 1_000_000_000.0,
    "trillion": 1_000_000_000_000.0,
    "万": 1e4,
    "百万": 1e6,
    "千万": 1e7,
    "亿": 1e8,
    "百亿": 1e10,
    "千亿": 1e11,
    "万亿": 1e12,
}
# The scale word each suffix stands for; a scale word stands for itself
_SCALE_BY_SUFFIX = {
    "k": "thousand",
    "m": "million",
    "b": "billion",
    "t": "trillion",
    "mn": "million",
    "bn": "billion",
    "tn": "trillion",
    **{scale: scale for scale in _SCALE_FACTOR},
}
# A scale printed right after a figure in filing text: "$1.3 billion", "$1.3B"
_STATED_SCALE_RE = re.compile(
    r"\s*(thousand|million|billion|trillion|[KMBT](?![A-Za-z]))\b", re.IGNORECASE
)
# A number as filings print it: "304,344", "1.3", "2025"
_FILING_NUMBER_RE = re.compile(r"(?<![\w.,])(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?!\d|[.,]\d)")
# A statement table's unit declaration: "(In millions, except per share data)"
_TABLE_SCALE_RE = re.compile(r"\bin (thousand|million|billion)s\b", re.IGNORECASE)
# What follows "except" in a declaration is the unit of the exceptions, not of the table:
# "(In millions, except number of shares, which are reflected in thousands)"
_SCALE_EXCEPTION_RE = re.compile(r"\bexcept\b[^()]{0,120}$", re.IGNORECASE)


class ProseFigure(NamedTuple):
    """A financial figure found in report prose."""

    snippet: str
    value: float
    unit: MetricUnit
    number: str  # digits exactly as written, e.g. "304,344"
    scale: str | None  # dollar scale word ("million", ...) or None when printed unscaled
    start: int  # position of the figure in the prose
    end: int


# Direction words that let prose state a negative metric as a magnitude ("52.22% below")
_DECLINE_CUES = (
    r"below|beneath|under|lower|down|downside|drawdowns?|declines?|declined|decreases?|decreased"
    r"|loss|losses|lose|loses|losing|lost|fell|drops?|dropped|negative|(?:expected )?shortfall"
    r"|c?var|net[- ]cash"
    r"|value[- ]at[- ]risk"
    r"|outflows?|discounts?|gap|deficits?"
)
_RISE_CUES = r"above|higher|up|upside|gains?|rose|rises?|increases?|increased"
# The same in Chinese prose, where no space or word boundary sets a cue apart
_ZH_DECLINE_CUES = (
    "下降|下跌|下滑|减少|下行|回落|缩水|萎缩|亏损|损失|跌幅|降幅|低于|不及|折价|缺口|赤字"
    "|流出|为负|回撤|风险价值|净现金"
)
_ZH_RISE_CUES = "上升|上涨|增长|增加|提升|高于|超过|涨幅|增幅|上行|溢价"
_DIRECTION_CUE_RE = re.compile(
    rf"\b(?:(?P<decline>{_DECLINE_CUES})|(?P<rise>{_RISE_CUES}))\b"
    rf"|(?P<zh_decline>{_ZH_DECLINE_CUES})|(?P<zh_rise>{_ZH_RISE_CUES})",
    re.IGNORECASE,
)
# Metrics that are a loss by definition and never positive. Prose gives their size, with or
# without a word for the direction: "the parametric estimate of 3.52%".
_LOSS_METRIC_RE = re.compile(r"^(?:c?var_|max_drawdown|dist_from_52w_high)")
# Ratios of one amount to another. Prose may give them in percent: a `fcf_to_net_income` of
# 0.7349 as "73.49% of net income". A beta or a Sharpe ratio is no share of anything.
_SHARE_METRIC_RE = re.compile(r"_to_")
# A direction word only describes figures in its own sentence
_SENTENCE_END_RE = re.compile(_SENTENCE_END, re.IGNORECASE)
# Chinese prose puts the word right before the figure: "下降了 17.79%", "增长约 5%". "降至 17%"
# gives a level, not a change.
_ZH_BEFORE_FIGURE = r"(?:了)?\s*(?:约|大约|近|将近)?\s*$"
# A fall stated on the figure itself: "fell 17.79%", "a decline of 17.79%", "17.79% downside"
_FALL_BEFORE_RE = re.compile(
    r"\b(?:fell|dropped|declined|decreased|shrank|contracted|down|lost|negative"
    r"|(?:decline|decrease|drop|fall|contraction)\s+of)\s+(?:by\s+)?"
    r"(?:(?:about|roughly|approximately|nearly|around)\s+)?(?:an?\s+)?$"
    r"|(?:下降|下跌|下滑|减少|回落|缩水|萎缩|亏损|跌|降)" + _ZH_BEFORE_FIGURE,
    re.IGNORECASE,
)
# A rise stated on the figure itself: "grew 5.00%", "growth of 5.00%"
_RISE_BEFORE_RE = re.compile(
    r"\b(?:grew|rose|increased|expanded|climbed|gained"
    r"|(?:growth|increase|rise|gain|expansion)\s+of)\s+(?:by\s+)?"
    r"(?:(?:about|roughly|approximately|nearly|around)\s+)?(?:an?\s+)?$"
    r"|(?:增长|上升|上涨|增加|提升|扩大|涨|升)" + _ZH_BEFORE_FIGURE,
    re.IGNORECASE,
)
_FALL_AFTER_RE = re.compile(
    r"\s+(?:decline|decrease|drop|fall|contraction|downside|below|lower)\b"
    r"|\s*的?(?:跌幅|降幅|下行空间|下跌空间)",
    re.IGNORECASE,
)
# Metrics whose sign is their direction: a positive value cannot back a stated fall
_CHANGE_METRIC_RE = re.compile(
    r"(?:_yoy_pct|_qoq_pct|_cagr_pct|upside_pct|_return_pct|_vs_sma200_pct)$"
)
# Words for a loss that is measured, not for a direction: "a 19.73% return with a drawdown of
# 34.11%" does not say that the return was negative
_RISK_CUE_RE = re.compile(
    r"drawdowns?|c?var|value[- ]at[- ]risk|expected shortfall|回撤|风险价值", re.IGNORECASE
)
# A year is no amount: "2026" heading a column "(In millions)" is not $2,026 million
_YEAR_RE = re.compile(r"(?:19|20)\d\d")


def normalize_and_compare_metric(
    *,
    reported_val: float,
    reported_unit: MetricUnit,
    actual_val: float,
    actual_unit: MetricUnit,
    rel_tolerance: float = 0.005,
    pct_abs_tolerance: float = 0.05,
) -> tuple[bool, float, float, str] | None:
    """Compare reported vs actual with unit scaling, sign agreement, and anti-100x-scale guards.

    Returns (passed, rel_diff, abs_diff, common_unit) or None if units are incompatible.
    """
    if reported_unit == actual_unit:
        rep_v, act_v, common_unit = reported_val, actual_val, actual_unit
    elif reported_unit in _USD_SCALE and actual_unit in _USD_SCALE:
        rep_v = reported_val * _USD_SCALE[reported_unit]
        act_v = actual_val * _USD_SCALE[actual_unit]
        common_unit = "USD"
    elif {reported_unit, actual_unit} == {"ratio", "multiple"}:
        # Both are plain numbers: an interest coverage of 12.87 is also written "12.87x"
        rep_v, act_v, common_unit = reported_val, actual_val, actual_unit
    else:
        return None

    # Enforce sign agreement when actual is non-trivial (blocks +0.02% vs -0.02% sign-flip bypass)
    if act_v != 0.0 and rep_v != 0.0 and (act_v > 0.0) != (rep_v > 0.0):
        abs_diff = abs(rep_v - act_v)
        rel_diff = abs_diff / max(abs(act_v), 1e-9)
        return False, rel_diff, abs_diff, common_unit

    abs_diff = abs(rep_v - act_v)
    if abs(act_v) < 1e-9:
        # Handle true zero metrics (e.g. 0.0 debt_to_equity) without blowing up rel_diff
        return abs_diff <= 1e-3, abs_diff, abs_diff, common_unit

    rel_diff = abs_diff / abs(act_v)
    if common_unit == "pct":
        # Guard against 100x decimal-vs-pct mistakes on tiny percentages (e.g. 0.04% vs 0.0004%)
        if abs(act_v) < 1.0 and rel_diff > 0.25:
            return False, rel_diff, abs_diff, common_unit
        ok = abs_diff <= pct_abs_tolerance or rel_diff <= rel_tolerance
    else:
        ok = rel_diff <= rel_tolerance
    return ok, rel_diff, abs_diff, common_unit


def _is_confidence_level(text: str, value: float, start: int, end: int) -> bool:
    if value not in (95.0, 99.0) and not (
        value in (5.0, 1.0) and _WORST_BEFORE_RE.search(text, max(0, start - 12), start)
    ):
        return False
    before = list(_TAIL_RISK_SCOPE_RE.finditer(text, max(0, start - 400), start))
    after = _TAIL_RISK_SCOPE_RE.search(text, end, end + 400)
    return bool(
        _TAIL_RISK_RE.search(
            text,
            before[-1].end() if before else max(0, start - 400),
            after.start() if after else end + 400,
        )
    )


def _extract_prose_financial_figures(text: str) -> list[ProseFigure]:
    found: list[ProseFigure] = []
    for m in _PROSE_FIN_NUM_RE.finditer(text):
        snippet = m.group(0).strip()
        groups = m.groupdict()
        dollars = next((names for names in _DOLLAR_GROUPS if groups[names[1]]), None)
        multiple = next((names for names in _MULTIPLE_GROUPS if groups[names[1]]), None)
        if dollars:
            sign, number, suffix = (groups[name] for name in dollars)
            scale = _SCALE_BY_SUFFIX.get((suffix or "").lower())
            val = float(number.replace(",", "")) * (_SCALE_FACTOR[scale] if scale else 1.0)
            found.append(
                ProseFigure(snippet, -val if sign else val, "USD", number, scale, *m.span())
            )
        elif groups["pnum"]:
            val = float(groups["pnum"].replace(",", ""))
            if groups["psign"]:
                val = -val
            if _is_confidence_level(text, val, m.start(), m.end()):
                continue
            found.append(ProseFigure(snippet, val, "pct", groups["pnum"], None, *m.span()))
        elif multiple:
            sign, number = (groups[name] for name in multiple)
            val = float(number)
            found.append(
                ProseFigure(snippet, -val if sign else val, "multiple", number, None, *m.span())
            )
    return found


def _half_unit(number: str) -> float:
    """Half of the last printed digit: the display rounding a figure written as `number` allows."""
    return 0.5 * 10.0 ** -_decimals(number)


def _significant_digits(number: str) -> int:
    return len(number.replace(",", "").replace(".", "").lstrip("0"))


def _decimals(number: str) -> int:
    return len(number.partition(".")[2])


def _decline_cue(text: str, fig: ProseFigure, *, risk_words: bool = True) -> str | None:
    """The word by which prose gives a negative metric as a magnitude: "52.22% below the current
    price", "an 88.07% downside", "VaR of 2.01%". Within the figure's sentence the nearest cue
    decides: the first one right after it, else the last one before it. Without `risk_words` a
    drawdown or a VaR is passed over: neither says which way a return went."""

    def cues(start: int, end: int) -> list[re.Match[str]]:
        found = _DIRECTION_CUE_RE.finditer(text, start, end)
        return [m for m in found if risk_words or not _RISK_CUE_RE.fullmatch(m.group())]

    def decline(cue: re.Match[str]) -> str | None:
        return cue.group("decline") or cue.group("zh_decline")

    after_end = fig.end + 25
    sentence_end = _SENTENCE_END_RE.search(text, fig.end, after_end)
    if sentence_end:
        after_end = sentence_end.start()
    after = cues(fig.end, after_end)
    if after:
        return decline(after[0])
    before_start = max(0, fig.start - 60)
    sentence_starts = list(_SENTENCE_END_RE.finditer(text, before_start, fig.start))
    if sentence_starts:
        before_start = sentence_starts[-1].end()
    before = cues(before_start, fig.start)
    return decline(before[-1]) if before else None


def _fall_stated_on_figure(text: str, fig: ProseFigure) -> bool:
    """The words next to the figure call it a fall ("revenue fell 17.79%", "17.79% downside"),
    unlike a level that merely sits near a direction word ("margin of 42.1%, down from 45%")."""
    return bool(
        _FALL_BEFORE_RE.search(text, max(0, fig.start - 40), fig.start)
        or _FALL_AFTER_RE.match(text, fig.end)
    )


def _negative_readings(
    text: str, fig: ProseFigure, ledger_values: Sequence[MetricValue]
) -> list[MetricValue]:
    """The metrics whose negative value a figure written without a minus may state."""
    if _RISE_BEFORE_RE.search(text, max(0, fig.start - 40), fig.start):
        return []
    cue = _decline_cue(text, fig)
    if cue is None:
        return [mv for mv in ledger_values if _LOSS_METRIC_RE.match(mv.name)]
    # "A negative return of 8.66%, a drawdown of 34.65%": the figure has a direction of its own
    if _RISK_CUE_RE.fullmatch(cue) and not (
        _fall_stated_on_figure(text, fig) or _decline_cue(text, fig, risk_words=False)
    ):
        return [mv for mv in ledger_values if not _CHANGE_METRIC_RE.search(mv.name)]
    return list(ledger_values)


def _declared_scales(text: str, end: int) -> list[str]:
    """Table units declared in `text` before `end`, in order."""
    return [
        m.group(1).lower()
        for m in _TABLE_SCALE_RE.finditer(text, 0, end)
        if not _SCALE_EXCEPTION_RE.search(text, max(0, m.start() - 130), m.start())
    ]


def _table_scale(chunk: FilingChunk, pos: int, chunks: Sequence[FilingChunk]) -> str | None:
    """Unit declared for the table holding a figure: in its own chunk before it, or else in the
    nearest earlier retrieved chunk of the same filing section (tables split across chunks)."""
    before = _declared_scales(chunk.content, pos)
    if before:
        return before[-1]
    earlier = sorted(
        (
            c
            for c in chunks
            if (c.ticker, c.filing_type, c.filing_date, c.section)
            == (chunk.ticker, chunk.filing_type, chunk.filing_date, chunk.section)
            and c.chunk_index < chunk.chunk_index
        ),
        key=lambda c: c.chunk_index,
        reverse=True,
    )
    for c in earlier:
        found = _declared_scales(c.content, len(c.content))
        if found:
            return found[-1]
    return None


def _figure_in_filings(fig: ProseFigure, chunks: Sequence[FilingChunk]) -> bool:
    """True when the retrieved filing text prints the same amount.

    Filings print "304,344" under an "(In millions)" header where prose says "$304,344 million" or
    "$304.344B", so each filed number is read at its own scale (a scale word right after it, else
    the table's declared unit). The prose figure must match it exactly, or, when it has at least
    three significant digits, to within its last printed digit. A wrong scale stays unbacked.
    """
    if fig.unit != "USD":
        mark = _PCT_MARK if fig.unit == "pct" else rf"(?:{_MULTIPLE_MARK}|\s?times\b)"
        pattern = re.compile(rf"(?<![\d.,]){re.escape(fig.number)}\s?{mark}", re.IGNORECASE)
        return any(pattern.search(c.content) for c in chunks)
    precise = fig.scale is not None and _significant_digits(fig.number) >= 3
    tolerance = _half_unit(fig.number) * _SCALE_FACTOR.get(fig.scale or "", 1.0)
    for chunk in chunks:
        text = chunk.content
        for m in _FILING_NUMBER_RE.finditer(text):
            same_digits = m.group(0) == fig.number
            stated = _STATED_SCALE_RE.match(text, m.end())
            if fig.scale is None:
                # Unscaled prose dollars ("$68.85") must be printed as dollars ("$ 68.85")
                if same_digits and not stated and text[: m.start()].rstrip().endswith("$"):
                    return True
                continue
            if not (same_digits or precise) or (not stated and _YEAR_RE.fullmatch(m.group(0))):
                continue
            scale = (
                _SCALE_BY_SUFFIX[stated.group(1).lower()]
                if stated
                else _table_scale(chunk, m.start(), chunks)
            )
            if scale is None:
                continue
            if same_digits and scale == fig.scale:
                return True
            filed = float(m.group(0).replace(",", "")) * _SCALE_FACTOR[scale]
            if precise and abs(abs(fig.value) - filed) <= tolerance:
                return True
    return False


def _value_in_ledger(
    val: float,
    fig: ProseFigure,
    ledger_values: Sequence[MetricValue],
    rel_tolerance: float,
    pct_abs_tolerance: float,
    *,
    stated_fall: bool = False,
) -> bool:
    unit = fig.unit
    # A figure states its metric to the last digit it prints: "0.24x" for 0.2438, "18%" for
    # 17.79. A tolerance alone would let "61.24%" pass for any of some 80 metrics near it. One
    # significant digit ("1x", "6%") is too coarse to identify a metric, unless two decimals
    # pin it down ("0.09x" for 0.091): it has to come within the tolerance.
    fine = _significant_digits(fig.number) >= 2 or _decimals(fig.number) >= 2
    rounding = _half_unit(fig.number) * _SCALE_FACTOR.get(fig.scale or "", 1.0)
    for mv in ledger_values:
        if stated_fall and mv.value > 0.0 and _CHANGE_METRIC_RE.search(mv.name):
            continue  # "revenue fell 17.79%" is not backed by revenue growth of +17.79%
        actual, actual_unit = mv.value, mv.unit
        if unit == "pct" and mv.unit == "ratio" and _SHARE_METRIC_RE.search(mv.name):
            actual, actual_unit = mv.value * 100.0, "pct"
        cmp = normalize_and_compare_metric(
            reported_val=val,
            reported_unit=unit,
            actual_val=actual,
            actual_unit=actual_unit,
            rel_tolerance=max(
                rel_tolerance, 0.01
            ),  # allow 1% display rounding in prose (e.g. $215.9B)
            pct_abs_tolerance=max(pct_abs_tolerance, 0.10),
        )
        if cmp is None:
            continue
        is_near = cmp[0]
        if fine:
            is_rounded = abs(val - actual * _USD_SCALE.get(actual_unit, 1.0)) <= (
                rounding * (1 + 1e-6) + 1e-9
            )
            # Dollars keep the 1% as well: "$3.0 trillion" is no rounding of $3.04 trillion
            is_near = is_rounded and (is_near or unit != "USD")
        if is_near:
            return True
    return False


def _figure_matches_ledger_or_chunks(
    *,
    fig: ProseFigure,
    text: str,
    ledger_values: Sequence[MetricValue],
    chunks: Sequence[FilingChunk],
    rel_tolerance: float,
    pct_abs_tolerance: float,
) -> bool:
    # 1. A verified MetricValue in the ground-truth ledger; a stated decline ("52.22% below")
    # is compared as the negative value it describes. Structured claims keep the strict sign check.
    stated_fall = fig.unit == "pct" and fig.value > 0 and _fall_stated_on_figure(text, fig)
    if _value_in_ledger(
        fig.value, fig, ledger_values, rel_tolerance, pct_abs_tolerance, stated_fall=stated_fall
    ):
        return True
    if fig.value > 0:
        negatives = _negative_readings(text, fig, ledger_values)
        if _value_in_ledger(-fig.value, fig, negatives, rel_tolerance, pct_abs_tolerance):
            return True

    # 2. The same number at the same scale in the retrieved SEC filing text
    return _figure_in_filings(fig, chunks)


def cited_chunk_ids(prose: str) -> list[str]:
    """The chunk ids written into the prose, in order, each once."""
    ids = (m.group(1).rstrip(".:_") for m in _INLINE_CHUNK_RE.finditer(prose))
    return list(dict.fromkeys(ids))


def _inline_citation_findings(prose: str, valid_chunk_ids: Collection[str]) -> Iterator[str]:
    """What is wrong with the chunk ids written into the prose."""
    for inline_id in cited_chunk_ids(prose):
        if inline_id not in valid_chunk_ids:
            yield f"Fabricated inline prose citation '[{inline_id}]' not in retrieved chunks."
    for bracket in _BRACKET_RE.finditer(prose):
        rest, ids = _INLINE_CHUNK_RE.subn("", bracket.group(1))
        if ids and _LOOSE_CHUNK_NUMBER_RE.search(rest):
            yield f"Shortened citation '{bracket.group(0)}': write the full id of every excerpt."


def _metric_lookup(ground_truth_metrics: Mapping[str, MetricValue]) -> dict[str, MetricValue]:
    """Ledger metrics by key and by provenance identifier: a claim may name either."""
    lookup: dict[str, MetricValue] = dict(ground_truth_metrics)
    for mv in ground_truth_metrics.values():
        lookup[mv.provenance.identifier] = mv
    return lookup


def relabel_raw_dollar_claims(
    numeric_claims: Sequence[NumericClaim], ground_truth_metrics: Mapping[str, MetricValue]
) -> tuple[list[NumericClaim], int]:
    """Give the ledger's unit to claims that state its raw dollar figure as millions or billions.

    The ledger states dollars unscaled. A claim that copies such a value and calls it `USD_B`
    names the right figure under the wrong unit, a slip of labelling and not of arithmetic.
    Returns the claims and how many were relabelled.
    """
    lookup = _metric_lookup(ground_truth_metrics)
    relabelled = 0
    claims: list[NumericClaim] = []
    for claim in numeric_claims:
        actual = lookup.get(claim.source_metric_id)
        if (
            actual is not None
            and actual.unit == "USD"
            and claim.unit in ("USD_M", "USD_B")
            and math.isclose(claim.reported_value, actual.value, rel_tol=1e-6, abs_tol=0.005)
        ):
            claim = claim.model_copy(update={"unit": "USD"})
            relabelled += 1
        claims.append(claim)
    return claims, relabelled


def _distinct_claims(numeric_claims: Sequence[NumericClaim]) -> list[NumericClaim]:
    seen: set[tuple[str, float, str]] = set()
    distinct: list[NumericClaim] = []
    for claim in numeric_claims:
        sig = (claim.source_metric_id, round(claim.reported_value, 6), claim.unit)
        if sig not in seen:
            seen.add(sig)
            distinct.append(claim)
    return distinct


ClaimVerdict = Literal["verified", "unknown_metric", "contradicted"]


def _judge_claim(
    claim: NumericClaim,
    lookup: Mapping[str, MetricValue],
    rel_tolerance: float,
    pct_abs_tolerance: float,
) -> tuple[ClaimVerdict, str]:
    """Compare one structured claim with the ledger metric it names; the text explains a failure."""
    actual_mv = lookup.get(claim.source_metric_id)
    if actual_mv is None:
        return (
            "unknown_metric",
            f"Unknown source_metric_id '{claim.source_metric_id}' for claim '{claim.claim_text}'.",
        )
    cmp = normalize_and_compare_metric(
        reported_val=claim.reported_value,
        reported_unit=claim.unit,
        actual_val=actual_mv.value,
        actual_unit=actual_mv.unit,
        rel_tolerance=rel_tolerance,
        pct_abs_tolerance=pct_abs_tolerance,
    )
    if cmp is None:
        return (
            "contradicted",
            f"Unit mismatch on '{claim.source_metric_id}': reported unit '{claim.unit}' "
            f"vs verified unit '{actual_mv.unit}'.",
        )
    ok, rel_diff, abs_diff, _ = cmp
    if ok:
        return "verified", ""
    return (
        "contradicted",
        f"Numeric mismatch on '{claim.source_metric_id}' ({claim.metric_name}): "
        f"reported {claim.reported_value} {claim.unit} vs verified {actual_mv.value} "
        f"{actual_mv.unit} (rel_err={rel_diff * 100:.2f}%, abs_diff={abs_diff:.4f}).",
    )


def _quoted_from_filings(claim: NumericClaim, chunks: Sequence[FilingChunk]) -> bool:
    """True when the retrieved filings print every figure the claim's text states.

    A count carries no currency, percent or multiple mark to be read by ("939 warehouses"): the
    number in the text that equals the claim's value must then be printed with the same digits.
    """
    figures = _extract_prose_financial_figures(claim.claim_text)
    if figures:
        return all(_figure_in_filings(fig, chunks) for fig in figures)
    stated = {
        m.group(0)
        for m in _FILING_NUMBER_RE.finditer(claim.claim_text)
        if float(m.group(0).replace(",", "")) == claim.reported_value
    }
    return any(
        m.group(0) in stated for chunk in chunks for m in _FILING_NUMBER_RE.finditer(chunk.content)
    )


class ClaimAudit(NamedTuple):
    """Where a report's distinct structured numeric claims stand against the evidence."""

    verified: int  # equals the ledger metric it names
    filing_backed: int  # not the ledger's figure, but the retrieved filings print what it states
    contradicted: int  # names a ledger metric, differs from it, and no retrieved filing prints it
    unsupported: int  # names no ledger metric, and no retrieved filing prints it

    @property
    def total(self) -> int:
        return sum(self)

    @property
    def untraceable(self) -> int:
        """Claims that neither source of evidence stands behind."""
        return self.contradicted + self.unsupported


def audit_numeric_claims(
    *,
    numeric_claims: Sequence[NumericClaim],
    ground_truth_metrics: Mapping[str, MetricValue],
    retrieved_chunks: Sequence[FilingChunk],
    rel_tolerance: float = 0.005,
    pct_abs_tolerance: float = 0.05,
) -> ClaimAudit:
    """Sort a finished report's structured claims by the evidence that backs them.

    `verify_report_claims` holds the writer to the ledger: a claim must name a ledger metric and
    equal it. This asks the wider question of whether a stated number exists in the evidence at
    all, so a figure quoted from a retrieved filing (another period's revenue, a count the ledger
    does not hold) is backed too. A figure the writer worked out itself is in neither source.
    """
    lookup = _metric_lookup(ground_truth_metrics)
    counts = dict.fromkeys(ClaimAudit._fields, 0)
    for claim in _distinct_claims(numeric_claims):
        verdict, _ = _judge_claim(claim, lookup, rel_tolerance, pct_abs_tolerance)
        if verdict == "verified":
            counts["verified"] += 1
        elif _quoted_from_filings(claim, retrieved_chunks):
            counts["filing_backed"] += 1
        elif verdict == "contradicted":
            counts["contradicted"] += 1
        else:
            counts["unsupported"] += 1
    return ClaimAudit(**counts)


# A fiscal year as prose names it: "FY2024", "fiscal 2024", "2024 财年", "FY24". A number with a
# sign, separator or decimals around it is an amount.
_YEAR_NAMED_RE = re.compile(r"(?<![\d.,$])(?:19|20)\d\d(?![\d%]|[.,]\d)")
_SHORT_YEAR_NAMED_RE = re.compile(r"\bFY\s?'?(\d\d)(?!\d)", re.IGNORECASE)
_QUARTER_NAMED_RE = re.compile(
    r"(?<![A-Za-z])Q(?P<q>[1-4])(?!\d)|(?<![\d.,])(?P<nq>[1-4])Q(?![A-Za-z])"
    r"|\b(?P<word>first|second|third|fourth)[\s-]quarter\b|第?(?P<zh>[一二三四1-4])季",
    re.IGNORECASE,
)
_QUARTER_BY_WORD = {
    **{word: n for n, word in enumerate(("first", "second", "third", "fourth"), 1)},
    **{word: n for n, word in enumerate("一二三四", 1)},
}
# The period of a dated figure, as `statement_period` writes it
_DATED_PERIOD_RE = re.compile(r"FY(\d{4})(?:Q([1-4]))?$")


def _words_around(text: str, fig: ProseFigure) -> str:
    """The sentence a figure stands in. For a table cell, its row and the header row of the
    table: either may name the period of the cell."""
    line_start = text.rfind("\n", 0, fig.start) + 1
    line_end = text.find("\n", fig.end)
    line_end = len(text) if line_end < 0 else line_end
    if text[line_start:line_end].lstrip().startswith("|"):
        head = line_start
        while head > 0:
            above = text.rfind("\n", 0, head - 1) + 1
            if not text[above:head].lstrip().startswith("|"):
                break
            head = above
        return text[head : text.find("\n", head)] + "\n" + text[line_start:line_end]
    stops = list(_SENTENCE_END_RE.finditer(text, line_start, fig.start))
    stop = _SENTENCE_END_RE.search(text, fig.end, line_end)
    return text[stops[-1].end() if stops else line_start : stop.start() if stop else line_end]


def _dated_evidence(dated: Sequence[MetricValue], words: str) -> list[MetricValue]:
    """The figures of earlier periods that `words` name: by fiscal year, and a quarter's
    figure by its quarter as well.

    A company has some 300 of them. Held against all of them at once, one wrong amount in six
    printed like "$31.4B" would equal one by chance.
    """
    years = {int(m.group()) for m in _YEAR_NAMED_RE.finditer(words)}
    years |= {2000 + int(m.group(1)) for m in _SHORT_YEAR_NAMED_RE.finditer(words)}
    quarters = set()
    for m in _QUARTER_NAMED_RE.finditer(words):
        word = (m.group("q") or m.group("nq") or m.group("word") or m.group("zh")).lower()
        quarters.add(_QUARTER_BY_WORD.get(word) or int(word))
    named = []
    for mv in dated:
        period = _DATED_PERIOD_RE.match(mv.period)
        if (
            period
            and int(period.group(1)) in years
            and (period.group(2) is None or int(period.group(2)) in quarters)
        ):
            named.append(mv)
    return named


def covered(ground_truth_metrics: Mapping[str, MetricValue]) -> set[str]:
    """The companies the ledger holds a figure of their own for. A Treasury rate is nobody's."""
    return {
        key.partition(":")[0]
        for key, mv in ground_truth_metrics.items()
        if mv.name != "risk_free_rate_pct"
    }


class _ProseAudit(NamedTuple):
    findings: list[str]  # one line per figure that nothing backs
    checked: int  # figures read in the prose and compared with the evidence
    misattributed: bool  # a figure is backed, but for another company of the comparison


def _audit_prose(
    prose: str,
    required_tickers: Sequence[str],
    ground_truth_metrics: Mapping[str, MetricValue],
    retrieved_chunks: Sequence[FilingChunk],
    rel_tolerance: float,
    pct_abs_tolerance: float,
    dated_figures: Mapping[str, MetricValue] | None = None,
) -> _ProseAudit:
    """Compare every figure the prose states with the ledger and the retrieved filings.

    A figure of `dated_figures` backs one only where the words around it name its period.
    """
    findings: list[str] = []
    checked = 0
    # An empty ledger backs nothing: every prose figure must then come from the retrieved filings
    tickers = list(required_tickers) or sorted(
        {key.split(":")[0] for key in ground_truth_metrics if "_vs_" not in key.split(":")[0]}
    )
    peer = len(tickers) > 1
    # In a comparison a figure is checked against its own company's evidence. A spread between
    # two companies ("NVDA_vs_AMD:...") backs a figure stated about either.
    evidence: dict[str | None, tuple[list[MetricValue], list[FilingChunk]]] = {
        ticker: (
            [
                mv
                for key, mv in ground_truth_metrics.items()
                if ticker in key.partition(":")[0].split("_vs_")
            ],
            [c for c in retrieved_chunks if c.ticker == ticker],
        )
        for ticker in (tickers if peer else ())
    }
    everything = (list(ground_truth_metrics.values()), list(retrieved_chunks))
    dated_figures = dated_figures or {}
    dated = {
        ticker: [mv for key, mv in dated_figures.items() if key.partition(":")[0] == ticker]
        for ticker in (tickers if peer else ())
    }
    misattributed = False
    for passage in issuer_passages(prose, tickers):
        figures = [
            fig
            for fig in _extract_prose_financial_figures(passage.context)
            if passage.start <= fig.start < passage.end
        ]
        checked += len(figures)
        for fig in figures:

            def backed(
                ticker: str | None, fig: ProseFigure = fig, text: str = passage.context
            ) -> bool:
                ledger_vals, chunks = evidence.get(ticker, everything)
                earlier = dated.get(ticker) if ticker else None
                named = _dated_evidence(
                    list(dated_figures.values()) if earlier is None else earlier,
                    _words_around(text, fig),
                )
                return _figure_matches_ledger_or_chunks(
                    fig=fig,
                    text=text,
                    ledger_values=[*ledger_vals, *named],
                    chunks=chunks,
                    rel_tolerance=rel_tolerance,
                    pct_abs_tolerance=pct_abs_tolerance,
                )

            # A figure stated about no company in particular has to hold for each of them
            owners = [passage.owner] if passage.owner or not peer else tickers
            if all(backed(owner) for owner in owners):
                continue
            if passage.alternative and backed(passage.alternative):
                continue
            finding = f"Unbacked prose figure '{fig.snippet}'"
            if peer:
                finding += f" for {passage.owner or 'an unnamed issuer'}"
            finding += " not matched to verified ledger or retrieved SEC filings."
            holders = [ticker for ticker in tickers if backed(ticker)] if peer else []
            if holders:
                misattributed = True
                finding += f" It is backed for {' and '.join(holders)}."
            findings.append(finding)
    return _ProseAudit(findings, checked, misattributed)


def verify_report_claims(
    *,
    numeric_claims: Sequence[NumericClaim],
    citation_claims: Sequence[CitationClaim],
    ground_truth_metrics: Mapping[str, MetricValue],
    retrieved_chunks: Sequence[FilingChunk],
    report_markdown: str = "",
    executive_summary: str = "",
    revision_count: int = 0,
    max_revisions: int = 2,
    rel_tolerance: float = 0.005,
    pct_abs_tolerance: float = 0.05,
    require_claims_when_evidence_present: bool = False,
    required_tickers: Sequence[str] = (),
) -> VerificationResult:
    """Deterministically verify structured claims, prose financial figures, and SEC citations ($0 LLM).

    A company in `required_tickers` without a single ledger metric is an evidence gap: the report
    is flagged at once, because a revision cannot supply data the tools did not return.
    """
    lookup = _metric_lookup(ground_truth_metrics)
    unique_claims = _distinct_claims(numeric_claims)
    unverified_numeric: list[str] = []
    numeric_passed = 0
    for claim in unique_claims:
        verdict, finding = _judge_claim(claim, lookup, rel_tolerance, pct_abs_tolerance)
        if verdict == "verified":
            numeric_passed += 1
        else:
            unverified_numeric.append(finding)

    covered_tickers = covered(ground_truth_metrics)
    if require_claims_when_evidence_present and covered_tickers and not unique_claims:
        unverified_numeric.append(
            "Report omitted structured `numeric_claims` despite non-empty verified metrics ledger."
        )

    # Layer 1B: Prose-level numeric audit (blocks smuggling hallucinated numbers outside JSON sidecar)
    full_prose = f"{executive_summary}\n{report_markdown}".strip()
    prose = _audit_prose(
        full_prose,
        required_tickers,
        ground_truth_metrics,
        retrieved_chunks,
        rel_tolerance,
        pct_abs_tolerance,
    )
    unverified_prose_numeric = prose.findings
    misattributed = prose.misattributed

    # Layer 2: Structured + inline prose citation audit
    valid_chunk_ids = {c.chunk_id for c in retrieved_chunks}
    unverified_citations: list[str] = []
    citation_passed = 0

    for cite in citation_claims:
        if cite.chunk_id in valid_chunk_ids:
            citation_passed += 1
        else:
            unverified_citations.append(
                f"Fabricated or unretrieved citation chunk_id '{cite.chunk_id}' "
                f"for statement '{cite.statement[:80]}'."
            )

    for msg in _inline_citation_findings(full_prose, valid_chunk_ids):
        if msg not in unverified_citations:
            unverified_citations.append(msg)

    if require_claims_when_evidence_present and retrieved_chunks and not citation_claims:
        unverified_citations.append(
            "Report omitted structured `citation_claims` despite retrieved SEC filing chunks."
        )

    evidence_gaps = [
        f"No verified metrics for {ticker}: the data tools returned nothing, so no figure about "
        "it can be checked."
        for ticker in required_tickers
        if ticker not in covered_tickers
    ]

    total_numeric_checks = len(unique_claims) + len(unverified_prose_numeric) + len(evidence_gaps)
    if total_numeric_checks > 0:
        numeric_rate = numeric_passed / total_numeric_checks
    elif require_claims_when_evidence_present and ground_truth_metrics:
        numeric_rate = 0.0
    else:
        numeric_rate = 1.0

    total_cite_checks = len(citation_claims) + sum(
        1 for err in unverified_citations if err.startswith("Fabricated inline")
    )
    if total_cite_checks > 0:
        citation_rate = citation_passed / total_cite_checks
    elif require_claims_when_evidence_present and retrieved_chunks:
        citation_rate = 0.0
    else:
        citation_rate = 1.0

    fixable = bool(unverified_numeric or unverified_prose_numeric or unverified_citations)
    if not fixable and not evidence_gaps:
        return VerificationResult(
            status="verified",
            numeric_pass_rate=round(numeric_rate, 4),
            citation_pass_rate=round(citation_rate, 4),
            unverified_numeric=[],
            unverified_prose_numeric=[],
            unverified_citations=[],
            revision_feedback="",
        )

    feedback_lines = [
        "Verification failed. Fix ONLY the discrepancies listed below using the exact verified values and chunk_ids:"
    ]
    for gap in evidence_gaps:
        feedback_lines.append(f"- [EVIDENCE] {gap} State that it is unavailable.")
    for err in unverified_numeric:
        feedback_lines.append(f"- [NUMERIC] {err}")
    for err in unverified_prose_numeric:
        feedback_lines.append(f"- [PROSE_NUMERIC] {err}")
    if unverified_prose_numeric:
        feedback_lines.append(
            "For each [PROSE_NUMERIC] figure: delete it, with its sentence if nothing is left to "
            "say, or put the ledger figure in its place. Do not write another computed or example "
            "figure instead."
        )
    if misattributed:
        feedback_lines.append(
            "A figure that is backed for another company is right but reads as a statement about "
            "the wrong one: keep it, and put that company's ticker in the same clause, before "
            "the figure."
        )
    for err in unverified_citations:
        feedback_lines.append(f"- [CITATION] {err}")
    if unverified_citations and valid_chunk_ids:
        sample_ids = ", ".join(sorted(valid_chunk_ids)[:8])
        feedback_lines.append(f"Valid retrieved chunk_ids include: {sample_ids}")

    status: Literal["needs_revision", "flagged"] = (
        "needs_revision" if fixable and revision_count < max_revisions else "flagged"
    )
    return VerificationResult(
        status=status,
        numeric_pass_rate=round(numeric_rate, 4),
        citation_pass_rate=round(citation_rate, 4),
        unverified_numeric=[*evidence_gaps, *unverified_numeric],
        unverified_prose_numeric=unverified_prose_numeric,
        unverified_citations=unverified_citations,
        revision_feedback="\n".join(feedback_lines),
    )


# Numbers that look like an amount or a ratio but carry no mark the prose check reads: one with
# decimals, thousands separators or a scale word ("315.94 billion", "2.489", "13,377", "3159 亿"),
# and a share spelled in Chinese ("六成", "百分之七十"). A year, a count and the digits of a name
# ("FY2026", "10-K") are no figures.
_UNREAD_NUMBER_RE = re.compile(
    r"(?<![A-Za-z0-9_.,$])"
    rf"(?:\d{{1,3}}(?:,\d{{3}})+(?:\.\d+)?|\d+\.\d+|\d+(?=\s*(?:{_SCALE_WORDS})|[tbm]n\b|[TBMK]\b))"
    rf"(?:\s*(?:{_SCALE_WORDS})|[tbm]n|[TBMK])?(?![A-Za-z0-9_]|[.,]\d)"
    r"|百分之[零一二三四五六七八九十百千两点\d.]+|[一二三四五六七八九十两半]+成[一二三四五六七八九半]?",
    re.IGNORECASE,
)


def unread_numbers(prose: str) -> list[str]:
    """The numbers in `prose` that the check passes over, each once, as written."""
    read = [(fig.start, fig.end) for fig in _extract_prose_financial_figures(prose)]
    found = (
        m.group(0).strip()
        for m in _UNREAD_NUMBER_RE.finditer(prose)
        if not any(start < m.end() and m.start() < end for start, end in read)
    )
    return list(dict.fromkeys(found))


def check_draft(
    *,
    draft: str,
    tickers: Sequence[str],
    ground_truth_metrics: Mapping[str, MetricValue],
    cited_chunks: Sequence[FilingChunk],
    dated_figures: Mapping[str, MetricValue] | None = None,
    data_errors: Sequence[str] = (),
    rel_tolerance: float = 0.005,
    pct_abs_tolerance: float = 0.05,
) -> DraftCheck:
    """Check a text that FinLens did not write against the ledger and the excerpts it cites.

    Where `verify_report_claims` holds a report to its structured claims and sends it back, this
    answers for any text: how many figures it read, which of them nothing backs, and which
    numbers it could not read. A text none of whose figures it can read is `nothing_checked`,
    never backed. `cited_chunks` are the stored excerpts of the ids the draft cites: an id
    without one is reported. `dated_figures` are the amounts of each earlier year and quarter:
    one backs a figure only in a sentence, table row or table header that names its fiscal
    year, and its quarter if it is a quarter's.
    """
    without_data = [ticker for ticker in tickers if ticker not in covered(ground_truth_metrics)]
    prose = _audit_prose(
        draft,
        tickers,
        ground_truth_metrics,
        cited_chunks,
        rel_tolerance,
        pct_abs_tolerance,
        dated_figures,
    )
    unbacked_citations = list(
        _inline_citation_findings(draft, {chunk.chunk_id for chunk in cited_chunks})
    )
    citations = len(cited_chunk_ids(draft))
    status: DraftStatus
    if tickers and len(without_data) == len(tickers):
        status = "no_data"
    elif prose.findings or unbacked_citations:
        status = "unbacked"
    elif prose.checked == 0 and citations == 0:
        status = "nothing_checked"
    else:
        status = "backed"
    return DraftCheck(
        status=status,
        figures_checked=prose.checked,
        unbacked_figures=prose.findings,
        unread_numbers=unread_numbers(draft),
        citations_checked=citations,
        unbacked_citations=unbacked_citations,
        tickers_without_data=without_data,
        data_errors=list(data_errors),
    )
