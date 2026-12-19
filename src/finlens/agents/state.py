"""LangGraph state contract with parallel fan-out reducers."""

from __future__ import annotations

import operator
from typing import Annotated, TypedDict

from finlens.domain.schemas import (
    AnalysisPlan,
    CitationClaim,
    DCFResult,
    EquityResearchReport,
    ForecastSeed,
    MetricValue,
    NodeTraceEvent,
    NumericClaim,
    RetrievedChunk,
    VerificationResult,
)


def _merge_metric_dicts(
    left: dict[str, MetricValue],
    right: dict[str, MetricValue],
) -> dict[str, MetricValue]:
    merged = dict(left)
    merged.update(right)
    return merged


def _merge_dcf_dicts(
    left: dict[str, DCFResult],
    right: dict[str, DCFResult],
) -> dict[str, DCFResult]:
    merged = dict(left)
    merged.update(right)
    return merged


def _merge_list_dicts(
    left: dict[str, list[dict[str, object]]],
    right: dict[str, list[dict[str, object]]],
) -> dict[str, list[dict[str, object]]]:
    merged = dict(left)
    merged.update(right)
    return merged


class FinLensState(TypedDict, total=False):
    """Typed LangGraph state flowing through Planner -> Parallel Workers -> Synthesizer -> Verifier."""

    run_id: str
    query: str
    requested_tickers: list[str]
    requested_mode: str | None
    enable_verifier: bool

    # Planner output
    plan: AnalysisPlan

    # Parallel fan-out worker outputs (merged safely across concurrent branches)
    ground_truth_metrics: Annotated[dict[str, MetricValue], _merge_metric_dicts]
    dcf_results: Annotated[dict[str, DCFResult], _merge_dcf_dicts]
    forecasts: dict[str, ForecastSeed]  # written by the fundamentals worker alone
    annual_history: Annotated[dict[str, list[dict[str, object]]], _merge_list_dicts]
    quarterly_history: Annotated[dict[str, list[dict[str, object]]], _merge_list_dicts]
    price_series: Annotated[dict[str, list[dict[str, object]]], _merge_list_dicts]
    retrieved_chunks: Annotated[list[RetrievedChunk], operator.add]
    worker_notes: Annotated[list[str], operator.add]

    # Synthesizer draft fields
    executive_summary: str
    report_markdown: str
    numeric_claims: list[NumericClaim]
    citation_claims: list[CitationClaim]

    # Verifier & loop control
    revision_count: int
    # Set when a revision attempt failed: the previous draft is kept and finalized, never re-revised
    synthesis_failed: bool
    verification: VerificationResult
    final_report: EquityResearchReport

    # Observability
    trace_events: Annotated[list[NodeTraceEvent], operator.add]
    errors: Annotated[list[str], operator.add]


def data_tool_errors(state: FinLensState) -> list[str]:
    """Errors the data workers recorded; a failed rewrite attempt by the writer is not one."""
    return [e for e in state.get("errors") or [] if not e.startswith("synthesizer(")]
