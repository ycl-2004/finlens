"""Strict Pydantic v2 schemas for the 100-question S&P 500 evaluation benchmark."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from finlens.domain.schemas import MetricUnit

EvalCategory = Literal["fundamentals_ttm", "quant_risk", "peer_compare", "filing_rag"]
EvalMode = Literal["baseline", "tools_parallel", "full_verified"]


class ExpectedMetricTarget(BaseModel):
    """Exact ground-truth numeric expectation anchored to SEC XBRL or deterministic calculation."""

    model_config = ConfigDict(extra="forbid")

    metric_key: str  # e.g. "NVDA:gross_margin_pct"
    expected_value: float
    unit: MetricUnit
    provenance_id: str


class EvalQuestion(BaseModel):
    """Single reproducible evaluation question with objective ground truth."""

    model_config = ConfigDict(extra="forbid")

    question_id: str
    category: EvalCategory
    mode: Literal["single_stock", "peer_compare", "filing_diff"]
    tickers: list[str] = Field(min_length=1, max_length=2)
    question: str = Field(min_length=1)
    expected_metrics: list[ExpectedMetricTarget] = Field(default_factory=list)
    expected_sections: list[str] = Field(default_factory=list)
    expected_keywords: list[str] = Field(default_factory=list)
    snapshot_date: date


class QuestionEvalOutcome(BaseModel):
    """Scored outcome for one question under one ablation mode."""

    model_config = ConfigDict(extra="forbid")

    question_id: str
    category: EvalCategory
    ablation_mode: EvalMode
    success: bool
    numerical_matched: int = Field(ge=0)
    numerical_total: int = Field(ge=0)
    # Distinct structured numeric claims, sorted by evidence after the run. Filing-backed: not
    # the computed figure it names, if any, but printed in the retrieved filings. Hallucinated:
    # in neither source; contradicted_claims counts those of them that name a computed figure.
    # The rest equal the computed figure they name.
    hallucinated_claims: int = Field(ge=0)
    contradicted_claims: int = Field(default=0, ge=0)
    filing_backed_claims: int = Field(default=0, ge=0)
    total_numeric_claims: int = Field(ge=0)
    # Graph modes: every post-hoc verifier finding (structured claims, prose figures, citations)
    unverified_claims: list[str] = Field(default_factory=list)
    valid_citations: int = Field(ge=0)
    total_citations: int = Field(ge=0)
    keyword_recall: float = Field(ge=0.0, le=1.0)
    verification_status: Literal["verified", "needs_revision", "flagged", "disabled"]
    revision_count: int = Field(default=0, ge=0)
    verifier_repaired: bool = False
    latency_ms: float = Field(ge=0.0)
    cost_usd: float = Field(ge=0.0)
    error: str | None = None


class ModeAggregateSummary(BaseModel):
    """Aggregated benchmark summary for one ablation mode across all evaluated questions."""

    model_config = ConfigDict(extra="forbid")

    ablation_mode: EvalMode
    total_questions: int = Field(ge=0)
    tool_success_rate_pct: float = Field(ge=0.0, le=100.0)
    numerical_accuracy_pct: float = Field(ge=0.0, le=100.0)
    numeric_hallucination_rate_pct: float = Field(ge=0.0, le=100.0)
    numeric_claims: int = Field(default=0, ge=0)
    filing_backed_claims: int = Field(default=0, ge=0)
    contradicted_claims: int = Field(default=0, ge=0)
    unsupported_claims: int = Field(default=0, ge=0)
    citation_faithfulness_pct: float = Field(ge=0.0, le=100.0)
    filing_keyword_recall_pct: float = Field(ge=0.0, le=100.0)
    verifier_repair_count: int = Field(default=0, ge=0)
    flagged_count: int = Field(default=0, ge=0)
    p50_latency_ms: float = Field(ge=0.0)
    p95_latency_ms: float = Field(ge=0.0)
    avg_cost_usd: float = Field(ge=0.0)
    total_cost_usd: float = Field(ge=0.0)
    by_category_accuracy_pct: dict[str, float] = Field(default_factory=dict)


class AblationReport(BaseModel):
    """Full 3-way ablation benchmark output persisted to JSON and Markdown."""

    model_config = ConfigDict(extra="forbid")

    generated_at: str
    dataset_name: str
    question_count: int
    issuer_count: int = Field(default=0, ge=0)
    model_fast: str
    model_strong: str
    serial_worker_p95_ms: float = Field(default=0.0, ge=0.0)
    parallel_worker_p95_ms: float = Field(default=0.0, ge=0.0)
    parallel_speedup_x: float = Field(default=1.0, ge=0.0)
    summaries: list[ModeAggregateSummary]
    outcomes: list[QuestionEvalOutcome] = Field(default_factory=list)
