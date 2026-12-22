"""What the report archive returns: one history row, and one whole report with its evidence."""

from __future__ import annotations

from typing import Annotated, Any, Literal, Self

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from finlens.domain.schemas import (
    AnalysisMode,
    AnalysisPlan,
    EquityResearchReport,
    MetricValue,
    NodeTraceEvent,
    RetrievedChunk,
    VerificationStatus,
)

# Kept as the text that was saved: `created_at` identifies a version of a report
Timestamp = Annotated[str, Field(json_schema_extra={"format": "date-time"})]
# Rows as they were saved. Their columns change between versions, and that must not close a report
SavedSeries = dict[str, list[dict[str, Any]]]


class RunSummary(BaseModel):
    """One row of the report history."""

    model_config = ConfigDict(extra="forbid")

    run_id: str
    created_at: Timestamp | None
    query: str
    mode: AnalysisMode
    tickers: list[str]
    verification_status: VerificationStatus | Literal["unknown"]
    revision_count: int
    refresh_count: int


class ReportRun(BaseModel):
    """A saved report, the figures and excerpts it was checked against, and the steps it took.

    A field with a default is one that reports saved by an earlier version can lack; the answer
    always carries every field.
    """

    model_config = ConfigDict(extra="ignore")

    run_id: str
    created_at: Timestamp | None = None
    started_at: Timestamp | None = None
    first_created_at: Timestamp | None = None
    query: str = ""
    enable_verifier: bool = True
    refresh_count: int = 0
    plan: AnalysisPlan | None = None
    report: EquityResearchReport | None = None
    dcf_results: dict[str, dict[str, Any]] = Field(default_factory=dict)
    annual_history: SavedSeries = Field(default_factory=dict)
    quarterly_history: SavedSeries = Field(default_factory=dict)
    price_series: SavedSeries = Field(default_factory=dict)
    ground_truth_metrics: dict[str, MetricValue] = Field(default_factory=dict)
    retrieved_chunks: list[RetrievedChunk] = Field(default_factory=list)
    trace_events: list[NodeTraceEvent] = Field(default_factory=list)
    worker_notes: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)

    @classmethod
    def read(cls, payload: dict[str, Any]) -> Self:
        try:
            return cls.model_validate(payload)
        except ValidationError as exc:
            raise HTTPException(
                409, "This report was saved in a form that this version cannot read."
            ) from exc
