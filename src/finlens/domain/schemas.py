"""Strict Pydantic v2 data contracts shared across FinLens layers."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from finlens.domain.tickers import Ticker

AnalysisMode = Literal["single_stock", "peer_compare", "filing_diff"]
FilingType = Literal["10-K", "10-Q", "8-K"]
VerificationStatus = Literal["verified", "needs_revision", "flagged", "skipped"]
ProvenanceSource = Literal["sec_xbrl", "sec_filing", "yfinance", "nasdaq", "fred", "computed"]
MetricUnit = Literal["USD", "USD_M", "USD_B", "ratio", "pct", "shares", "multiple", "days"]

_ITEM_SORT_RE = re.compile(r"^Item(\d+)([A-Z]?)$", re.IGNORECASE)


def section_sort_key(section: str) -> tuple[int, int, str]:
    """Order SEC sections naturally: Item1, Item1A, Item1B, Item2, ..., Item15, then others."""
    match = _ITEM_SORT_RE.match(section)
    if match:
        return (0, int(match.group(1)), match.group(2).upper())
    return (1, 0, section.lower())


class Provenance(BaseModel):
    """Explicit lineage for every reported or derived financial figure."""

    model_config = ConfigDict(extra="forbid")

    source: ProvenanceSource
    identifier: str = Field(min_length=1)
    as_of_date: date
    formula: str | None = None


class MetricValue(BaseModel):
    """Single numeric metric with explicit unit, period, and provenance."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    name: str = Field(min_length=1)
    value: float
    unit: MetricUnit
    period: str = Field(min_length=1)
    provenance: Provenance


class CompanyIdentity(BaseModel):
    """Canonical SEC issuer identity."""

    model_config = ConfigDict(extra="forbid")

    ticker: str = Field(min_length=1)
    cik: str = Field(pattern=r"^\d{10}$")
    company_name: str = Field(min_length=1)


class FinancialStatement(BaseModel):
    """Normalized SEC statement. Monetary amounts are USD, except per-share EPS."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    ticker: str
    cik: str = Field(pattern=r"^\d{10}$")
    fiscal_year: int = Field(ge=1990, le=2100)
    period_end: date
    filed_date: date
    revenue: float | None = None
    gross_profit: float | None = None
    operating_income: float | None = None
    net_income: float | None = None
    operating_cash_flow: float | None = None
    capex: float | None = None
    free_cash_flow: float | None = None
    total_assets: float | None = None
    total_liabilities: float | None = None
    shareholders_equity: float | None = None
    cash_and_equivalents: float | None = None
    total_debt: float | None = None
    diluted_shares: float | None = None
    eps_diluted: float | None = None
    cost_of_revenue: float | None = None
    interest_expense: float | None = None
    current_assets: float | None = None
    current_liabilities: float | None = None
    share_based_compensation: float | None = None
    rd_expense: float | None = None
    source_tags: dict[str, str] = Field(default_factory=dict)


class AnnualFinancialStatement(FinancialStatement):
    """One fiscal year."""

    depreciation_and_amortization: float | None = None


class QuarterlyFinancialStatement(FinancialStatement):
    """Single-quarter flows and period-end balances from a 10-Q or 10-K."""

    fiscal_quarter: Literal["Q1", "Q2", "Q3", "Q4"]
    is_derived_q4: bool = False


class TTMSummary(BaseModel):
    """Trailing Twelve Months (4-quarter) and latest quarterly growth summary."""

    model_config = ConfigDict(extra="forbid")

    ticker: str
    as_of_date: date
    quarters_included: list[str] = Field(default_factory=list)
    metrics: dict[str, MetricValue] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


class PriceBar(BaseModel):
    """Single daily OHLCV market bar."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    trade_date: date
    open: float = Field(gt=0.0)
    high: float = Field(gt=0.0)
    low: float = Field(gt=0.0)
    close: float = Field(gt=0.0)
    adj_close: float = Field(gt=0.0)
    volume: int = Field(ge=0)


class MarketSnapshot(BaseModel):
    """Current market valuation context and historical price series."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    ticker: str
    as_of_date: date
    current_price: float | None = None
    market_cap: float | None = None
    enterprise_value: float | None = None
    shares_outstanding: float | None = None  # every share class
    sector: str | None = None
    industry: str | None = None
    bars: list[PriceBar] = Field(default_factory=list)


class RiskFreeRateQuote(BaseModel):
    """10-Year US Treasury risk-free rate from FRED (or explicit fallback)."""

    model_config = ConfigDict(extra="forbid")

    series_id: str = "DGS10"
    rate: float = Field(gt=0.0, lt=0.25)
    as_of_date: date
    is_fallback: bool = False
    provenance: Provenance


class RatioSummary(BaseModel):
    """Deterministic financial ratios with explicit warnings for missing inputs."""

    model_config = ConfigDict(extra="forbid")

    ticker: str
    fiscal_year: int
    as_of_date: date
    metrics: dict[str, MetricValue] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


GROWTH_MIN = -0.5
GROWTH_MAX = 1.0
ExitMetric = Literal["ev_ebitda", "ev_fcf"]
GrowthRate = Annotated[float, Field(gt=GROWTH_MIN, lt=GROWTH_MAX)]
DiscountRate = Annotated[float, Field(gt=0.02, lt=0.35)]
TerminalGrowth = Annotated[float, Field(ge=0.0, lt=0.06)]
PositiveAmount = Annotated[float, Field(gt=0.0)]


class GrowthStage(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    years: int = Field(ge=1, le=10, strict=True)
    growth_rate: GrowthRate


class DCFParameters(BaseModel):
    """Common balance sheet, discount rate, projection window and terminal method."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    ticker: Ticker
    as_of_date: date
    base_fcf: PositiveAmount
    wacc: DiscountRate
    terminal_growth_rate: TerminalGrowth | None = None
    exit_metric: ExitMetric | None = None
    exit_multiple: PositiveAmount | None = None
    terminal_ebitda: PositiveAmount | None = None
    projection_years: int = Field(default=5, ge=3, le=10, strict=True)
    cash_and_equivalents: float = Field(ge=0.0)
    total_debt: float = Field(ge=0.0)
    diluted_shares: PositiveAmount
    current_price: PositiveAmount | None = None

    @model_validator(mode="after")
    def _terminal(self) -> Self:
        if self.exit_metric is None:
            if (
                self.terminal_growth_rate is None
                or self.exit_multiple is not None
                or self.terminal_ebitda is not None
            ):
                raise ValueError(
                    "Supply terminal_growth_rate alone or select an exit_metric with exit_multiple."
                )
        elif self.exit_multiple is None or self.terminal_growth_rate is not None:
            raise ValueError("Exit valuation requires exit_multiple and no terminal_growth_rate.")
        elif (self.exit_metric == "ev_ebitda") != (self.terminal_ebitda is not None):
            raise ValueError("Supply terminal_ebitda only and always for ev_ebitda.")
        return self


class DCFInputs(DCFParameters):
    """A single rate or chronological stages covering the entire horizon."""

    fcf_growth_rate: GrowthRate | None = None
    growth_stages: list[GrowthStage] | None = Field(default=None, min_length=1, max_length=10)

    @model_validator(mode="after")
    def _growth(self) -> Self:
        if (self.fcf_growth_rate is None) == (self.growth_stages is None):
            raise ValueError("Supply exactly one of fcf_growth_rate and growth_stages.")
        if (
            self.growth_stages
            and sum(stage.years for stage in self.growth_stages) != self.projection_years
        ):
            raise ValueError("Growth stage lengths must sum to projection_years.")
        return self

    def annual_rates(self) -> list[float]:
        if self.fcf_growth_rate is not None:
            return [self.fcf_growth_rate] * self.projection_years
        return [stage.growth_rate for stage in self.growth_stages or [] for _ in range(stage.years)]


class ScenarioOverrides(BaseModel):
    """Change forecast assumptions only, keeping the base financials fixed."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    wacc: DiscountRate | None = None
    fcf_growth_rate: GrowthRate | None = None
    growth_stages: list[GrowthStage] | None = Field(default=None, min_length=1, max_length=10)
    terminal_growth_rate: TerminalGrowth | None = None
    exit_metric: ExitMetric | None = None
    exit_multiple: PositiveAmount | None = None
    terminal_ebitda: PositiveAmount | None = None

    def apply(self, base: DCFInputs) -> DCFInputs:
        changes = self.model_dump(exclude_none=True)
        if not changes:
            raise ValueError("Supply at least one scenario assumption.")
        values = base.model_dump()
        if "fcf_growth_rate" in changes or "growth_stages" in changes:
            values.update(fcf_growth_rate=None, growth_stages=None)
        if "terminal_growth_rate" in changes:
            values.update(exit_metric=None, exit_multiple=None, terminal_ebitda=None)
        elif "exit_metric" in changes and self.exit_metric != base.exit_metric:
            # A multiple in a different unit cannot be inherited.
            values.update(terminal_growth_rate=None, exit_multiple=None, terminal_ebitda=None)
        elif "exit_multiple" in changes or "terminal_ebitda" in changes:
            values.update(terminal_growth_rate=None)
        return DCFInputs.model_validate({**values, **changes})


class DCFScenarios(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base: DCFInputs
    bear: ScenarioOverrides
    bull: ScenarioOverrides


DCFSkip = Literal[
    "financial_sector",
    "missing_debt_or_cash",
    "ttm_fcf_not_positive",
    "no_fcf_or_shares",
    "no_quote",
    "no_annual_statement",
]


class ForecastSeed(BaseModel):
    """Where a forecast starts: three editable cases, or the reason the model does not apply."""

    model_config = ConfigDict(extra="forbid")
    scenarios: DCFScenarios | None = None  # a complete body for /valuation/dcf/scenarios
    skip: DCFSkip | None = None
    notes: list[str] = Field(default_factory=list)  # defaults used in place of a missing input


class ReverseDCFInputs(DCFParameters):
    current_price: PositiveAmount
    # Accept an unmodified constant-growth snapshot. Its forward rate is replaced, never fitted as a second unknown.
    fcf_growth_rate: GrowthRate | None = None
    growth_stages: None = None


class ReverseDCFResult(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    inputs: ReverseDCFInputs
    implied_growth_rate: float | None
    matched_price: float | None
    warning: str | None
    provenance: Provenance


class ExitSensitivityCell(BaseModel):
    model_config = ConfigDict(extra="forbid")
    wacc: float
    exit_multiple: float
    implied_share_price: float


class DCFSensitivityCell(BaseModel):
    """Single cell in a WACC x Terminal Growth sensitivity grid."""

    model_config = ConfigDict(extra="forbid")

    wacc: float
    terminal_growth_rate: float
    implied_share_price: float


class DCFResult(BaseModel):
    """Deterministic DCF valuation output with full sensitivity matrix."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    ticker: str
    as_of_date: date
    inputs: DCFInputs
    projected_fcfs: list[float]
    pv_projected_fcfs: float
    terminal_value: float
    pv_terminal_value: float
    enterprise_value: float
    equity_value: float
    implied_share_price: float
    upside_pct: float | None = None
    sensitivity_grid: list[DCFSensitivityCell] = Field(default_factory=list)
    exit_sensitivity_grid: list[ExitSensitivityCell] = Field(default_factory=list)
    metrics: dict[str, MetricValue] = Field(default_factory=dict)


class DCFScenarioResults(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bear: DCFResult
    base: DCFResult
    bull: DCFResult


class RiskMetrics(BaseModel):
    """Deterministic quantitative risk profile over historical returns."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    ticker: str
    benchmark: str = "SPY"
    as_of_date: date
    observations: int = Field(ge=2)
    annualized_return: float | None = None
    annualized_volatility: float
    var_95_historical: float
    var_95_parametric: float
    max_drawdown: float
    beta: float | None = None
    sharpe_ratio: float | None = None
    metrics: dict[str, MetricValue] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


class FilingChunk(BaseModel):
    """Structured SEC filing text chunk with deterministic citation anchor."""

    model_config = ConfigDict(extra="forbid")

    chunk_id: str = Field(min_length=1)
    ticker: str
    cik: str = Field(pattern=r"^\d{10}$")
    filing_type: Literal["10-K", "10-Q", "8-K"]
    filing_date: date
    section: str
    chunk_index: int = Field(ge=0)
    content: str = Field(min_length=1)
    token_count: int = Field(ge=1)


class NumericClaim(BaseModel):
    """Explicit numeric statement emitted by Synthesizer for deterministic verification."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    claim_text: str
    metric_name: str
    reported_value: float
    unit: MetricUnit
    source_metric_id: str


class CitationClaim(BaseModel):
    """Explicit SEC filing citation emitted by Synthesizer for integrity verification."""

    model_config = ConfigDict(extra="forbid")

    statement: str
    chunk_id: str


class VerificationResult(BaseModel):
    """Dual-layer Verifier output for numeric accuracy, prose audit, and citation integrity."""

    model_config = ConfigDict(extra="forbid")

    status: VerificationStatus
    numeric_pass_rate: float = Field(ge=0.0, le=1.0)
    citation_pass_rate: float = Field(ge=0.0, le=1.0)
    unverified_numeric: list[str] = Field(default_factory=list)
    unverified_prose_numeric: list[str] = Field(default_factory=list)
    unverified_citations: list[str] = Field(default_factory=list)
    revision_feedback: str = ""


DraftStatus = Literal["backed", "unbacked", "nothing_checked", "no_data"]


class DraftCheck(BaseModel):
    """What the rule-based check found in a text that FinLens did not write.

    `backed` says that every figure the check could read equals a verified figure of its company
    or one printed in the cited filing excerpts. It does not say that the text is right:
    `unread_numbers` lists the numbers the check could not read, and nothing establishes that a
    figure is the right metric or period for its sentence.
    """

    model_config = ConfigDict(extra="forbid")

    status: DraftStatus
    figures_checked: int = Field(ge=0)
    unbacked_figures: list[str] = Field(default_factory=list)
    unread_numbers: list[str] = Field(default_factory=list)
    citations_checked: int = Field(ge=0)
    unbacked_citations: list[str] = Field(default_factory=list)
    tickers_without_data: list[str] = Field(default_factory=list)
    # Sources that failed while the figures were fetched: a figure they would have backed is
    # reported as unbacked
    data_errors: list[str] = Field(default_factory=list)


class LLMCallRecord(BaseModel):
    """LLMOps telemetry record persisted per model invocation."""

    model_config = ConfigDict(extra="forbid")

    run_id: str
    node_name: str
    provider: str
    model: str
    tier: Literal["fast", "strong"]
    prompt_tokens: int = Field(ge=0)
    completion_tokens: int = Field(ge=0)
    latency_ms: float = Field(ge=0.0)
    estimated_cost_usd: float = Field(ge=0.0)
    status: Literal["ok", "error", "replayed"]
    error_message: str | None = None
    created_at: datetime


class FilingDocument(BaseModel):
    """Cleaned SEC 10-K/10-Q/8-K filing document fetched from SEC EDGAR Archives."""

    model_config = ConfigDict(extra="forbid")

    ticker: str
    cik: str = Field(pattern=r"^\d{10}$")
    accession_number: str = Field(min_length=1)
    filing_type: Literal["10-K", "10-Q", "8-K"]
    filing_date: date
    report_date: date | None = None
    primary_document: str = Field(min_length=1)
    source_url: str = Field(min_length=1)
    text: str = Field(min_length=1)


class RetrievedChunk(BaseModel):
    """SEC filing chunk paired with hybrid RRF retrieval score."""

    model_config = ConfigDict(extra="forbid")

    chunk: FilingChunk
    rrf_score: float = Field(ge=0.0)
    vector_rank: int | None = None
    bm25_rank: int | None = None


class AnalysisPlan(BaseModel):
    """Structured execution plan produced by the Planner node."""

    model_config = ConfigDict(extra="forbid")

    mode: AnalysisMode
    tickers: list[str] = Field(min_length=1, max_length=4)
    focus_questions: list[str] = Field(default_factory=list)
    rag_queries: list[str] = Field(default_factory=list)


class NodeTraceEvent(BaseModel):
    """Observability event emitted by each LangGraph node for SSE streaming and replay."""

    model_config = ConfigDict(extra="forbid")

    node: str
    status: Literal["started", "completed", "error"]
    latency_ms: float = Field(default=0.0, ge=0.0)
    summary: str = ""
    details: dict[str, object] = Field(default_factory=dict)


class EquityResearchReport(BaseModel):
    """Final verifiable equity research memo emitted by the Synthesizer + Verifier pipeline."""

    model_config = ConfigDict(extra="forbid")

    run_id: str
    mode: AnalysisMode
    tickers: list[str] = Field(min_length=1)
    as_of_date: date
    executive_summary: str = Field(min_length=1)
    report_markdown: str = Field(min_length=1)
    numeric_claims: list[NumericClaim] = Field(default_factory=list)
    citation_claims: list[CitationClaim] = Field(default_factory=list)
    verification: VerificationResult
    revision_count: int = Field(default=0, ge=0)
    disclaimer: str = (
        "For informational and educational research purposes only. "
        "Does not constitute personalized investment, legal, or tax advice."
    )


class FilingSearch(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    filing_type: FilingType | None = None
    section: str | None = Field(default=None, min_length=1, max_length=80, pattern=r"^[^\x00]+$")
    chunk_id: str | None = Field(default=None, min_length=1, max_length=200, pattern=r"^[^\x00]+$")
    q: str | None = Field(default=None, min_length=1, max_length=256, pattern=r"^[^\x00]+$")
    offset: int = Field(default=0, ge=0, le=2_147_483_647)
    limit: int = Field(default=20, ge=1, le=100)


class FilingPage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticker: str
    items: list[FilingChunk]
    total: int = Field(ge=0)
    indexed_total: int = Field(default=0, ge=0)
    available_filing_types: list[FilingType] = Field(default_factory=list)
    available_sections: list[str] = Field(default_factory=list)
    filing_dates: dict[FilingType, date] = Field(default_factory=dict)
    offset: int = Field(ge=0)
    limit: int = Field(ge=1)
