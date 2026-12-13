"""Strict Pydantic v2 data contracts shared across FinLens layers."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

AnalysisMode = Literal["single_stock", "peer_compare", "filing_diff"]
VerificationStatus = Literal["verified", "needs_revision", "flagged", "skipped"]
ProvenanceSource = Literal["sec_xbrl", "sec_filing", "yfinance", "nasdaq", "fred", "computed"]
MetricUnit = Literal["USD", "USD_M", "USD_B", "ratio", "pct", "shares", "multiple", "days"]


class Provenance(BaseModel):
    """Explicit lineage for every reported or derived financial figure."""

    model_config = ConfigDict(extra="forbid")

    source: ProvenanceSource
    identifier: str = Field(min_length=1)
    as_of_date: date
    formula: str | None = None


class MetricValue(BaseModel):
    """Single numeric metric with explicit unit, period, and provenance."""

    model_config = ConfigDict(extra="forbid")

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


class AnnualFinancialStatement(BaseModel):
    """Normalized annual US-GAAP financial statement facts for one fiscal year."""

    model_config = ConfigDict(extra="forbid")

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
    depreciation_and_amortization: float | None = None
    cost_of_revenue: float | None = None
    interest_expense: float | None = None
    current_assets: float | None = None
    current_liabilities: float | None = None
    share_based_compensation: float | None = None
    rd_expense: float | None = None
    source_tags: dict[str, str] = Field(default_factory=dict)


class QuarterlyFinancialStatement(BaseModel):
    """Normalized single-quarter US-GAAP financial facts (from 10-Q or derived Q4)."""

    model_config = ConfigDict(extra="forbid")

    ticker: str
    cik: str = Field(pattern=r"^\d{10}$")
    fiscal_year: int = Field(ge=1990, le=2100)
    fiscal_quarter: Literal["Q1", "Q2", "Q3", "Q4"]
    period_end: date
    filed_date: date
    is_derived_q4: bool = False
    revenue: float | None = None
    gross_profit: float | None = None
    operating_income: float | None = None
    net_income: float | None = None
    operating_cash_flow: float | None = None
    capex: float | None = None
    free_cash_flow: float | None = None
    cash_and_equivalents: float | None = None
    total_debt: float | None = None
    shareholders_equity: float | None = None
    eps_diluted: float | None = None
    depreciation_and_amortization: float | None = None
    source_tags: dict[str, str] = Field(default_factory=dict)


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

    model_config = ConfigDict(extra="forbid")

    ticker: str
    as_of_date: date
    current_price: float | None = None
    market_cap: float | None = None
    enterprise_value: float | None = None
    shares_outstanding: float | None = None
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


class DCFInputs(BaseModel):
    """Explicit assumptions driving a 5-year FCFF Discounted Cash Flow model."""

    model_config = ConfigDict(extra="forbid")

    ticker: str
    as_of_date: date
    base_fcf: float = Field(gt=0.0)
    fcf_growth_rate: float = Field(gt=-0.5, lt=1.0)
    wacc: float = Field(gt=0.02, lt=0.35)
    terminal_growth_rate: float = Field(ge=0.0, lt=0.06)
    projection_years: int = Field(default=5, ge=3, le=10)
    cash_and_equivalents: float = Field(default=0.0, ge=0.0)
    total_debt: float = Field(default=0.0, ge=0.0)
    diluted_shares: float = Field(gt=0.0)
    current_price: float | None = Field(default=None, gt=0.0)


class DCFSensitivityCell(BaseModel):
    """Single cell in a WACC x Terminal Growth sensitivity grid."""

    model_config = ConfigDict(extra="forbid")

    wacc: float
    terminal_growth_rate: float
    implied_share_price: float


class DCFResult(BaseModel):
    """Deterministic DCF valuation output with full sensitivity matrix."""

    model_config = ConfigDict(extra="forbid")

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
    metrics: dict[str, MetricValue] = Field(default_factory=dict)


class RiskMetrics(BaseModel):
    """Deterministic quantitative risk profile over historical returns."""

    model_config = ConfigDict(extra="forbid")

    ticker: str
    benchmark: str = "SPY"
    as_of_date: date
    observations: int = Field(ge=2)
    annualized_return: float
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

    model_config = ConfigDict(extra="forbid")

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
