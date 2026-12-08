"""Pure deterministic financial ratio calculations from normalized SEC XBRL statements."""

from __future__ import annotations

from finlens.domain.schemas import (
    AnnualFinancialStatement,
    MetricUnit,
    MetricValue,
    Provenance,
    RatioSummary,
)


def _safe_div(numerator: float | None, denominator: float | None) -> float | None:
    if numerator is None or denominator is None or denominator == 0.0:
        return None
    return numerator / denominator


def _make_metric(
    *,
    ticker: str,
    name: str,
    value: float,
    unit: MetricUnit,
    period: str,
    as_of_date: AnnualFinancialStatement,
    formula: str,
) -> MetricValue:
    return MetricValue(
        name=name,
        value=round(value, 6),
        unit=unit,
        period=period,
        provenance=Provenance(
            source="computed",
            identifier=f"computed:{ticker}:{name}:{period}",
            as_of_date=as_of_date.period_end,
            formula=formula,
        ),
    )


def compute_financial_ratios(statements: list[AnnualFinancialStatement]) -> RatioSummary:
    """Compute profitability, growth, cash-flow, and leverage ratios from annual statements.

    Statements may be passed in any order; the latest fiscal year is used as the primary period.
    """
    if not statements:
        raise ValueError("At least one AnnualFinancialStatement is required to compute ratios.")

    ordered = sorted(statements, key=lambda s: s.fiscal_year)
    latest = ordered[-1]
    prior = ordered[-2] if len(ordered) >= 2 else None
    period = f"FY{latest.fiscal_year}"

    metrics: dict[str, MetricValue] = {}
    warnings: list[str] = []

    def record(
        name: str, val: float | None, unit: MetricUnit, formula: str, missing_msg: str
    ) -> None:
        if val is None:
            warnings.append(missing_msg)
            return
        metrics[name] = _make_metric(
            ticker=latest.ticker,
            name=name,
            value=val,
            unit=unit,
            period=period,
            as_of_date=latest,
            formula=formula,
        )

    # Raw anchor metrics (for downstream Verifier cross-checks)
    if latest.revenue is not None:
        metrics["revenue_usd"] = MetricValue(
            name="revenue_usd",
            value=latest.revenue,
            unit="USD",
            period=period,
            provenance=Provenance(
                source="sec_xbrl",
                identifier=f"CIK{latest.cik}:{latest.source_tags.get('revenue', 'Revenues')}:{period}",
                as_of_date=latest.period_end,
            ),
        )
    if latest.net_income is not None:
        metrics["net_income_usd"] = MetricValue(
            name="net_income_usd",
            value=latest.net_income,
            unit="USD",
            period=period,
            provenance=Provenance(
                source="sec_xbrl",
                identifier=f"CIK{latest.cik}:{latest.source_tags.get('net_income', 'NetIncomeLoss')}:{period}",
                as_of_date=latest.period_end,
            ),
        )

    # Free Cash Flow (explicit or derived OCF - abs(CapEx))
    fcf = latest.free_cash_flow
    if fcf is None and latest.operating_cash_flow is not None and latest.capex is not None:
        fcf = latest.operating_cash_flow - abs(latest.capex)
    record(
        "free_cash_flow_usd",
        fcf,
        "USD",
        "operating_cash_flow - abs(capex)",
        f"Missing operating cash flow or CapEx for {period}; FCF omitted.",
    )

    # Margins (in percentage points, e.g., 75.0 means 75.0%)
    gross_margin = _safe_div(latest.gross_profit, latest.revenue)
    record(
        "gross_margin_pct",
        None if gross_margin is None else gross_margin * 100.0,
        "pct",
        "(gross_profit / revenue) * 100",
        f"Missing gross_profit or revenue for {period}; gross_margin_pct omitted.",
    )

    operating_margin = _safe_div(latest.operating_income, latest.revenue)
    record(
        "operating_margin_pct",
        None if operating_margin is None else operating_margin * 100.0,
        "pct",
        "(operating_income / revenue) * 100",
        f"Missing operating_income or revenue for {period}; operating_margin_pct omitted.",
    )

    net_margin = _safe_div(latest.net_income, latest.revenue)
    record(
        "net_margin_pct",
        None if net_margin is None else net_margin * 100.0,
        "pct",
        "(net_income / revenue) * 100",
        f"Missing net_income or revenue for {period}; net_margin_pct omitted.",
    )

    fcf_margin = _safe_div(fcf, latest.revenue)
    record(
        "fcf_margin_pct",
        None if fcf_margin is None else fcf_margin * 100.0,
        "pct",
        "(free_cash_flow / revenue) * 100",
        f"Missing FCF or revenue for {period}; fcf_margin_pct omitted.",
    )

    # Return & Leverage Ratios
    roe = _safe_div(latest.net_income, latest.shareholders_equity)
    record(
        "roe_pct",
        None if roe is None else roe * 100.0,
        "pct",
        "(net_income / shareholders_equity) * 100",
        f"Missing net_income or shareholders_equity for {period}; roe_pct omitted.",
    )

    roa = _safe_div(latest.net_income, latest.total_assets)
    record(
        "roa_pct",
        None if roa is None else roa * 100.0,
        "pct",
        "(net_income / total_assets) * 100",
        f"Missing net_income or total_assets for {period}; roa_pct omitted.",
    )

    debt_to_equity = _safe_div(latest.total_debt, latest.shareholders_equity)
    record(
        "debt_to_equity",
        debt_to_equity,
        "ratio",
        "total_debt / shareholders_equity",
        f"Missing total_debt or shareholders_equity for {period}; debt_to_equity omitted.",
    )

    # YoY Growth Ratios
    if prior is not None:
        if latest.revenue is not None and prior.revenue is not None and prior.revenue > 0.0:
            rev_yoy = ((latest.revenue - prior.revenue) / prior.revenue) * 100.0
            record(
                "revenue_yoy_pct",
                rev_yoy,
                "pct",
                "((revenue_t - revenue_t_1) / revenue_t_1) * 100",
                "",
            )
        else:
            warnings.append(f"Insufficient revenue history for {period} YoY growth.")

        if (
            latest.net_income is not None
            and prior.net_income is not None
            and prior.net_income > 0.0
        ):
            ni_yoy = ((latest.net_income - prior.net_income) / prior.net_income) * 100.0
            record(
                "net_income_yoy_pct",
                ni_yoy,
                "pct",
                "((net_income_t - net_income_t_1) / net_income_t_1) * 100",
                "",
            )
        else:
            warnings.append(f"Insufficient positive net_income history for {period} YoY growth.")

    # Multi-Year Revenue CAGR (when >= 3 years available)
    if len(ordered) >= 3:
        first = ordered[0]
        span_years = latest.fiscal_year - first.fiscal_year
        if (
            span_years > 0
            and latest.revenue is not None
            and first.revenue is not None
            and latest.revenue > 0.0
            and first.revenue > 0.0
        ):
            cagr = ((latest.revenue / first.revenue) ** (1.0 / span_years) - 1.0) * 100.0
            record(
                f"revenue_{span_years}y_cagr_pct",
                cagr,
                "pct",
                f"((revenue_FY{latest.fiscal_year} / revenue_FY{first.fiscal_year}) ** (1 / {span_years}) - 1) * 100",
                "",
            )

    return RatioSummary(
        ticker=latest.ticker,
        fiscal_year=latest.fiscal_year,
        as_of_date=latest.period_end,
        metrics=metrics,
        warnings=warnings,
    )
