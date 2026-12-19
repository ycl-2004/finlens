"""Company-level SEC coverage, market screening metrics and query contracts."""

from __future__ import annotations

from calendar import monthrange
from datetime import date, datetime
from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    FiniteFloat,
    PrivateAttr,
    StringConstraints,
    computed_field,
    model_validator,
)

from finlens.domain.ratios import compute_financial_ratios, compute_ttm_and_quarterly_metrics
from finlens.domain.schemas import (
    AnnualFinancialStatement,
    CompanyIdentity,
    MarketSnapshot,
    MetricUnit,
    MetricValue,
    QuarterlyFinancialStatement,
)
from finlens.domain.valuation import compute_valuation_multiples, market_cap_metric

Coverage = Literal["full", "partial", "stale", "none"]
CORE_FIELDS = (
    "revenue",
    "operating_income",
    "net_income",
    "operating_cash_flow",
    "capex",
    "shareholders_equity",
    "cash_and_equivalents",
    "total_debt",
)
# Names match the detailed analysis, including the distinction between FY and TTM.
SCREEN_METRICS: dict[str, MetricUnit] = {
    "market_cap_usd": "USD",
    "pe_ratio": "multiple",
    "ttm_pe_ratio": "multiple",
    "ps_ratio": "multiple",
    "revenue_usd": "USD",
    "net_income_usd": "USD",
    "free_cash_flow_usd": "USD",
    "gross_margin_pct": "pct",
    "operating_margin_pct": "pct",
    "net_margin_pct": "pct",
    "revenue_yoy_pct": "pct",
    "roe_pct": "pct",
    "debt_to_equity": "ratio",
    "ttm_revenue_usd": "USD",
    "ttm_net_income_usd": "USD",
    "ttm_gross_margin_pct": "pct",
}


class CompanySummary(CompanyIdentity):
    """One row per CIK. The primary SEC ticker supplies Nasdaq market data."""

    tickers: list[str] = Field(min_length=1)
    sector: str | None
    industry: str | None
    coverage: Coverage
    reasons: list[str]
    latest_fy_end: date | None
    ttm_available: bool | None
    as_of_date: date
    metrics: dict[str, FiniteFloat | None]


class CompanyMatch(CompanySummary):
    matched_ticker: str | None = None


class CompanyDetail(CompanyMatch):
    metric_details: dict[str, MetricValue]

    @computed_field
    def warnings(self) -> list[str]:
        """Explain missing screening data separately from the SEC coverage tier."""
        warnings = []
        if self.sector is None or self.industry is None:
            warnings.append("Nasdaq classification incomplete for the primary ticker.")
        if self.metrics.get("market_cap_usd") is None:
            warnings.append("No positive Nasdaq market cap for the primary ticker.")
        if self.coverage in ("none", "stale"):
            warnings.append("No current readable SEC 10-K. Financial metrics omitted.")
        else:
            for name in ("net_income_usd", "ttm_net_income_usd"):
                income = self.metrics.get(name)
                if income is not None and income <= 0:
                    warnings.append(f"Non-positive {name}. Corresponding P/E omitted.")
            missing = [k for k, v in self.metrics.items() if v is None]
            if missing:
                warnings.append("Unavailable metrics: " + ", ".join(missing))
        return warnings


class CompanyPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[CompanyMatch]
    total: int
    offset: int
    limit: int
    as_of_date: date


class CompanyCategories(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total: int
    ticker_count: int
    as_of_date: date
    coverage: dict[Coverage, int]
    sectors: dict[str, int]
    industries: dict[str, int]
    metric_units: dict[str, MetricUnit]
    metric_counts: dict[str, int]


class MetricCondition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metric: str
    op: Literal["lt", "lte", "eq", "gte", "gt"]
    value: FiniteFloat


Category = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=160, pattern=r"^[^\x00]+$"),
]


class CompanyFilters(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    q: str = Field(default="", max_length=120, pattern=r"^[^\x00]*$")
    coverage: list[Coverage] = Field(default_factory=list, max_length=4)
    sector: list[Category] = Field(default_factory=list, max_length=50)
    industry: list[Category] = Field(default_factory=list, max_length=200)
    ttm_available: bool | None = None
    filter: list[str] = Field(
        default_factory=list,
        max_length=32,
        description="Repeat metric:operator:number, e.g. pe_ratio:lt:20 or gross_margin_pct:gt:60. Operators: lt, lte, eq, gte, gt.",
    )
    _conditions: list[MetricCondition] = PrivateAttr(default_factory=list)

    @model_validator(mode="after")
    def _parse_filters(self) -> Self:
        conditions = []
        for spec in self.filter:
            parts = spec.split(":")
            if len(parts) != 3 or parts[0] not in SCREEN_METRICS:
                raise ValueError(
                    "Expected metric:operator:number using a metric from /api/companies/categories."
                )
            metric, op, value = parts
            conditions.append(
                MetricCondition.model_validate({"metric": metric, "op": op, "value": value})
            )
        self._conditions = conditions
        return self

    @property
    def conditions(self) -> list[MetricCondition]:
        return self._conditions


class CompanyQuery(CompanyFilters):
    sort_by: str = Field(
        default="relevance", description="relevance, ticker, company_name, or a screening metric"
    )
    order: Literal["asc", "desc"] = "asc"
    limit: int = Field(default=25, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=2_147_483_647)

    @model_validator(mode="after")
    def _validate_sort(self) -> Self:
        if self.sort_by not in {"relevance", "ticker", "company_name", *SCREEN_METRICS}:
            raise ValueError("Invalid sort_by field.")
        return self


def is_current(period_end: date, as_of: date) -> bool:
    """Within 18 calendar months before the snapshot, clipping month ends."""
    year, month = divmod(as_of.year * 12 + as_of.month - 1 - 18, 12)
    return period_end >= date(year, month + 1, min(as_of.day, monthrange(year, month + 1)[1]))


def screen_company(
    *,
    identity: CompanyIdentity,
    tickers: list[str],
    annuals: list[AnnualFinancialStatement],
    quarters: list[QuarterlyFinancialStatement],
    market: MarketSnapshot,
    no_annual_reason: str = "us_gaap_no_10k_annual",
) -> CompanyDetail:
    """Compute the same ratios as analysis, excluding expired financials from screening."""
    ordered_annuals = sorted(annuals, key=lambda s: s.fiscal_year)
    latest = ordered_annuals[-1] if ordered_annuals else None
    current = latest is not None and is_current(latest.period_end, market.as_of_date)
    ttm = (
        compute_ttm_and_quarterly_metrics(quarters, latest_annual_end=latest.period_end)
        if latest and current and quarters
        else None
    )
    ttm_available = (
        None
        if not current
        else (ttm is not None and {"ttm_revenue_usd", "ttm_net_income_usd"} <= ttm.metrics.keys())
    )
    details: dict[str, MetricValue] = {}
    reasons = []
    coverage: Coverage
    if latest is None:
        coverage = "none"
        reasons.append(no_annual_reason)
    elif not current:
        coverage = "stale"
        reasons.append("latest_10k_older_than_18m")
    else:
        reasons.extend(f"missing:{key}" for key in CORE_FIELDS if getattr(latest, key) is None)
        if len(ordered_annuals) < 3:
            reasons.append("under_3_years")
        if not ttm_available:
            reasons.append("no_ttm")
        coverage = "partial" if reasons else "full"
        details.update(compute_financial_ratios(ordered_annuals).metrics)
        if ttm is not None:
            details.update(ttm.metrics)
        details.update(compute_valuation_multiples(latest, market, ttm=ttm, market_source="nasdaq"))
    if not current and market.market_cap is not None and market.market_cap > 0.0:
        details["market_cap_usd"] = market_cap_metric(market, market.market_cap, "nasdaq")
    return CompanyDetail(
        **identity.model_dump(),
        tickers=tickers,
        sector=market.sector,
        industry=market.industry,
        coverage=coverage,
        reasons=reasons,
        latest_fy_end=latest.period_end if latest else None,
        ttm_available=ttm_available,
        as_of_date=market.as_of_date,
        metrics={k: details[k].value if k in details else None for k in SCREEN_METRICS},
        metric_details={k: details[k] for k in SCREEN_METRICS if k in details},
    )


class CatalogState(BaseModel):
    model_config = ConfigDict(extra="forbid")
    as_of_date: date | None = None
    companies: int = 0
    checked_at: datetime | None = None
    # "<hash of the calculation rules>-<hash of the company directories>"
    directory_hash: str | None = Field(default=None, exclude=True)
    facts_modified: str | None = Field(default=None, exclude=True)
