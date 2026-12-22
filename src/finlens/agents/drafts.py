"""Checking a text written outside FinLens against a live snapshot and the excerpts it cites."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence

from finlens.agents.state import FinLensState
from finlens.domain.charts import statement_ledger
from finlens.domain.history import has_quote
from finlens.domain.schemas import DraftCheck, FilingChunk, MetricValue
from finlens.domain.tickers import canonical_ticker
from finlens.domain.verifier import check_draft, cited_chunk_ids

# As many companies as a comparison report takes
MAX_DRAFT_TICKERS = 4
MAX_DRAFT_CHARS = 100_000


def dated_figures(state: FinLensState) -> dict[str, MetricValue]:
    """The amounts of each year and quarter in the statement history of a snapshot."""
    return statement_ledger(
        [
            row
            for rows in (
                *state.get("annual_history", {}).values(),
                *state.get("quarterly_history", {}).values(),
            )
            for row in rows
        ]
    )


async def check_company_draft(
    draft: str,
    tickers: Sequence[str],
    *,
    snapshot: Callable[[str], Awaitable[FinLensState]],
    load_chunks: Callable[[Sequence[str]], list[FilingChunk]] | None,
) -> DraftCheck:
    """Check `draft` against fresh figures of `tickers` and the stored excerpts it cites.

    The figures are computed here and never taken from the caller. A figure of an earlier year
    or quarter is matched only where the draft names that period. An unknown ticker raises
    KeyError. A company whose data cannot be fetched is reported as without data: its figures
    then count as unbacked. A cited excerpt is read from the filing index, so `load_chunks` may
    be None only for a draft that cites none.
    """
    symbols = list(dict.fromkeys(canonical_ticker(ticker) for ticker in tickers))
    if not 1 <= len(symbols) <= MAX_DRAFT_TICKERS:
        raise ValueError(f"Name 1 to {MAX_DRAFT_TICKERS} tickers.")
    states = await asyncio.gather(*(snapshot(symbol) for symbol in symbols))
    ledger: dict[str, MetricValue] = {}
    dated: dict[str, MetricValue] = {}
    errors: list[str] = []
    for symbol, state in zip(symbols, states, strict=True):
        figures = state.get("ground_truth_metrics", {})
        ledger.update(figures)
        dated.update(dated_figures(state))
        errors.extend(state.get("errors", []))
        if not has_quote(figures, symbol):
            errors.append(f"{symbol}: no live quote, so its price, multiples and DCF are missing")
    cited = cited_chunk_ids(draft)
    if cited and load_chunks is None:
        raise ConnectionError("The filing index is not configured: citations cannot be checked.")
    chunks = await asyncio.to_thread(load_chunks, cited) if cited and load_chunks else []
    return check_draft(
        draft=draft,
        tickers=symbols,
        ground_truth_metrics=ledger,
        dated_figures=dated,
        cited_chunks=chunks,
        data_errors=errors,
    )
