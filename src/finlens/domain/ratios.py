"""Pure deterministic financial ratio calculations from normalized SEC XBRL statements."""

from __future__ import annotations

from datetime import date

from finlens.domain.schemas import (
    AnnualFinancialStatement,
    MetricUnit,
    MetricValue,
    Provenance,
    QuarterlyFinancialStatement,
    RatioSummary,
    TTMSummary,
)

# A fiscal quarter spans 12 to 16 weeks (retailers such as Kroger report a 16-week Q1), which also
# bounds the gap between two consecutive quarter ends.
MIN_QUARTER_DAYS = 70
MAX_QUARTER_DAYS = 120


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
    period = f"FY{latest.fiscal_year}"

    metrics: dict[str, MetricValue] = {}
    warnings: list[str] = []

    # Year-over-year growth and average balances need the adjacent fiscal year, not just any earlier one
    prior = ordered[-2] if len(ordered) >= 2 else None
    if prior is None or prior.fiscal_year != latest.fiscal_year - 1:
        warnings.append(
            f"No FY{latest.fiscal_year - 1} statement; {period} YoY growth omitted and "
            "return ratios use ending balances."
        )
        prior = None

    def balance_base(latest_val: float, prior_val: float | None, field: str) -> tuple[float, str]:
        """Average of the two year-end balances, or the ending balance, named as such in the
        formula, when the prior-year balance is missing or non-positive."""
        if prior_val is not None and prior_val > 0.0:
            return (latest_val + prior_val) / 2.0, f"avg_{field}"
        if prior is not None:
            warnings.append(
                f"No positive FY{prior.fiscal_year} {field}; the {period} return ratio uses the "
                "ending balance."
            )
        return latest_val, f"ending_{field}"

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
    if latest.operating_income is not None:
        metrics["operating_income_usd"] = MetricValue(
            name="operating_income_usd",
            value=latest.operating_income,
            unit="USD",
            period=period,
            provenance=Provenance(
                source="sec_xbrl",
                identifier=f"CIK{latest.cik}:{latest.source_tags.get('operating_income', 'OperatingIncomeLoss')}:{period}",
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
    if latest.cash_and_equivalents is not None:
        metrics["cash_and_equivalents_usd"] = MetricValue(
            name="cash_and_equivalents_usd",
            value=latest.cash_and_equivalents,
            unit="USD",
            period=period,
            provenance=Provenance(
                source="sec_xbrl",
                identifier=f"CIK{latest.cik}:{latest.source_tags.get('cash_and_equivalents', 'CashAndShortTermInvestments')}:{period}",
                as_of_date=latest.period_end,
            ),
        )
    if latest.total_debt is not None:
        metrics["total_debt_usd"] = MetricValue(
            name="total_debt_usd",
            value=latest.total_debt,
            unit="USD",
            period=period,
            provenance=Provenance(
                source="sec_xbrl",
                identifier=f"CIK{latest.cik}:{latest.source_tags.get('total_debt', 'TotalDebt')}:{period}",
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

    # Margins (in percentage points, e.g., 75.0 means 75.0%); require positive revenue so a
    # negative-revenue filer never reports an inverted positive margin on a net loss.
    positive_rev = latest.revenue if latest.revenue is not None and latest.revenue > 0.0 else None
    gross_margin = _safe_div(latest.gross_profit, positive_rev)
    record(
        "gross_margin_pct",
        None if gross_margin is None else gross_margin * 100.0,
        "pct",
        "(gross_profit / revenue) * 100",
        f"Missing gross_profit or non-positive revenue for {period}; gross_margin_pct omitted.",
    )

    operating_margin = _safe_div(latest.operating_income, positive_rev)
    record(
        "operating_margin_pct",
        None if operating_margin is None else operating_margin * 100.0,
        "pct",
        "(operating_income / revenue) * 100",
        f"Missing operating_income or non-positive revenue for {period}; operating_margin_pct omitted.",
    )

    net_margin = _safe_div(latest.net_income, positive_rev)
    record(
        "net_margin_pct",
        None if net_margin is None else net_margin * 100.0,
        "pct",
        "(net_income / revenue) * 100",
        f"Missing net_income or non-positive revenue for {period}; net_margin_pct omitted.",
    )

    fcf_margin = _safe_div(fcf, positive_rev)
    record(
        "fcf_margin_pct",
        None if fcf_margin is None else fcf_margin * 100.0,
        "pct",
        "(free_cash_flow / revenue) * 100",
        f"Missing FCF or non-positive revenue for {period}; fcf_margin_pct omitted.",
    )

    # Return & Leverage Ratios (guard negative equity & use average balance sheet when available)
    if latest.shareholders_equity is not None and latest.shareholders_equity > 0.0:
        equity_base, equity_label = balance_base(
            latest.shareholders_equity,
            prior.shareholders_equity if prior is not None else None,
            "shareholders_equity",
        )
        roe = _safe_div(latest.net_income, equity_base)
        record(
            "roe_pct",
            None if roe is None else roe * 100.0,
            "pct",
            f"(net_income / {equity_label}) * 100",
            f"Missing net_income for {period}; roe_pct omitted.",
        )
        debt_to_equity = _safe_div(latest.total_debt, latest.shareholders_equity)
        record(
            "debt_to_equity",
            debt_to_equity,
            "ratio",
            "total_debt / shareholders_equity",
            f"Missing total_debt for {period}; debt_to_equity omitted.",
        )
    else:
        warnings.append(
            f"Non-positive or missing shareholders_equity for {period}; roe_pct and debt_to_equity omitted."
        )

    if latest.total_assets is not None and latest.total_assets > 0.0:
        assets_base, assets_label = balance_base(
            latest.total_assets, prior.total_assets if prior is not None else None, "total_assets"
        )
        roa = _safe_div(latest.net_income, assets_base)
        record(
            "roa_pct",
            None if roa is None else roa * 100.0,
            "pct",
            f"(net_income / {assets_label}) * 100",
            f"Missing net_income for {period}; roa_pct omitted.",
        )
    else:
        warnings.append(f"Missing or non-positive total_assets for {period}; roa_pct omitted.")

    # Institutional Quality, Solvency & Capital-Efficiency Signals
    ebitda: float | None = None
    if latest.operating_income is not None and latest.depreciation_and_amortization is not None:
        ebitda = latest.operating_income + abs(latest.depreciation_and_amortization)
        record(
            "ebitda_usd",
            ebitda,
            "USD",
            "operating_income + abs(depreciation_and_amortization)",
            "",
        )
        ebitda_margin = _safe_div(ebitda, positive_rev)
        if ebitda_margin is not None:
            record(
                "ebitda_margin_pct",
                ebitda_margin * 100.0,
                "pct",
                "(ebitda / revenue) * 100",
                "",
            )

    if latest.total_debt is not None and latest.cash_and_equivalents is not None:
        net_debt = latest.total_debt - latest.cash_and_equivalents
        record("net_debt_usd", net_debt, "USD", "total_debt - cash_and_equivalents", "")
        if ebitda is not None and ebitda > 0.0:
            record("net_debt_to_ebitda", net_debt / ebitda, "ratio", "net_debt / ebitda", "")

    if latest.net_income is not None and latest.net_income > 0.0:
        if latest.operating_cash_flow is not None:
            record(
                "ocf_to_net_income",
                latest.operating_cash_flow / latest.net_income,
                "ratio",
                "operating_cash_flow / net_income",
                "",
            )
        if fcf is not None:
            record(
                "fcf_to_net_income",
                fcf / latest.net_income,
                "ratio",
                "free_cash_flow / net_income",
                "",
            )

    if (
        latest.operating_income is not None
        and latest.interest_expense is not None
        and abs(latest.interest_expense) > 0.0
    ):
        record(
            "interest_coverage",
            latest.operating_income / abs(latest.interest_expense),
            "ratio",
            "operating_income / abs(interest_expense)",
            "",
        )

    if (
        latest.current_assets is not None
        and latest.current_liabilities is not None
        and latest.current_liabilities > 0.0
    ):
        record(
            "current_ratio",
            latest.current_assets / latest.current_liabilities,
            "ratio",
            "current_assets / current_liabilities",
            "",
        )

    if (
        latest.operating_income is not None
        and latest.shareholders_equity is not None
        and latest.total_debt is not None
        and latest.cash_and_equivalents is not None
    ):
        invested_capital = (
            latest.total_debt + latest.shareholders_equity - latest.cash_and_equivalents
        )
        if invested_capital > 0.0:
            nopat = latest.operating_income * (1.0 - 0.21)  # standard 21% US statutory tax proxy
            record(
                "roic_pct",
                (nopat / invested_capital) * 100.0,
                "pct",
                "(operating_income * (1 - 0.21) / (total_debt + equity - cash)) * 100",
                "",
            )

    if latest.revenue is not None and latest.revenue > 0.0:
        if latest.capex is not None:
            record(
                "capex_intensity_pct",
                (abs(latest.capex) / latest.revenue) * 100.0,
                "pct",
                "(abs(capex) / revenue) * 100",
                "",
            )
        if latest.rd_expense is not None:
            record(
                "rd_intensity_pct",
                (abs(latest.rd_expense) / latest.revenue) * 100.0,
                "pct",
                "(abs(rd_expense) / revenue) * 100",
                "",
            )
        if latest.share_based_compensation is not None:
            record(
                "sbc_pct_of_revenue",
                (abs(latest.share_based_compensation) / latest.revenue) * 100.0,
                "pct",
                "(abs(share_based_compensation) / revenue) * 100",
                "",
            )
            if fcf is not None:
                record(
                    "sbc_adjusted_fcf_usd",
                    fcf - abs(latest.share_based_compensation),
                    "USD",
                    "free_cash_flow - abs(share_based_compensation)",
                    "",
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


def _sum_if_all_present(values: list[float | None]) -> float | None:
    if not values or any(v is None for v in values):
        return None
    return float(sum(v for v in values if v is not None))


def compute_ttm_and_quarterly_metrics(
    quarters: list[QuarterlyFinancialStatement],
    *,
    latest_annual_end: date | None = None,
) -> TTMSummary:
    """Compute Trailing Twelve Months (4-quarter) metrics plus latest QoQ and YoY quarterly growth.

    Quarters that stop before `latest_annual_end` describe a period older than the latest 10-K, so
    they yield no metrics: a gap in a filer's quarterly facts must not surface as its latest quarter.
    """
    if not quarters:
        raise ValueError("At least one QuarterlyFinancialStatement is required.")

    ordered = sorted(quarters, key=lambda q: q.period_end)
    latest = ordered[-1]
    latest_label = f"FY{latest.fiscal_year}{latest.fiscal_quarter}"
    if latest_annual_end is not None and latest.period_end < latest_annual_end:
        return TTMSummary(
            ticker=latest.ticker,
            as_of_date=latest.period_end,
            warnings=[
                f"Quarterly data ends {latest.period_end} ({latest_label}), before the latest "
                f"fiscal year-end {latest_annual_end}; quarterly and TTM metrics omitted."
            ],
        )
    metrics: dict[str, MetricValue] = {}
    warnings: list[str] = []

    def add_metric(
        name: str, val: float | None, unit: MetricUnit, period: str, formula: str, warn_msg: str
    ) -> None:
        if val is None:
            if warn_msg:
                warnings.append(warn_msg)
            return
        metrics[name] = MetricValue(
            name=name,
            value=round(val, 6),
            unit=unit,
            period=period,
            provenance=Provenance(
                source="computed",
                identifier=f"computed:{latest.ticker}:{name}:{period}",
                as_of_date=latest.period_end,
                formula=formula,
            ),
        )

    # Latest single-quarter anchor + QoQ / YoY growth
    if latest.revenue is not None:
        metrics["latest_quarter_revenue_usd"] = MetricValue(
            name="latest_quarter_revenue_usd",
            value=latest.revenue,
            unit="USD",
            period=latest_label,
            provenance=Provenance(
                source="computed" if latest.is_derived_q4 else "sec_xbrl",
                identifier=f"CIK{latest.cik}:{latest.source_tags.get('revenue', 'Revenues')}:{latest_label}",
                as_of_date=latest.period_end,
                formula="FY - (Q1 + Q2 + Q3)" if latest.is_derived_q4 else None,
            ),
        )

    if len(ordered) >= 2:
        prev_q = ordered[-2]
        gap_days = (latest.period_end - prev_q.period_end).days
        if not (MIN_QUARTER_DAYS <= gap_days <= MAX_QUARTER_DAYS):
            warnings.append(
                f"Non-contiguous quarters ({prev_q.period_end} -> {latest.period_end}, {gap_days}d); QoQ omitted."
            )
        elif latest.revenue is not None and prev_q.revenue is not None and prev_q.revenue > 0.0:
            qoq = ((latest.revenue - prev_q.revenue) / prev_q.revenue) * 100.0
            add_metric(
                "revenue_qoq_pct",
                qoq,
                "pct",
                latest_label,
                "((rev_q - rev_q_1) / rev_q_1) * 100",
                "",
            )
        else:
            warnings.append(f"Insufficient revenue history for {latest_label} QoQ growth.")

    # Same quarter one fiscal year ago (e.g. FY2026Q3 vs FY2025Q3)
    same_q_prior = next(
        (
            q
            for q in ordered[:-1]
            if q.fiscal_year == latest.fiscal_year - 1 and q.fiscal_quarter == latest.fiscal_quarter
        ),
        None,
    )
    if (
        same_q_prior is not None
        and latest.revenue is not None
        and same_q_prior.revenue is not None
        and same_q_prior.revenue > 0.0
    ):
        q_yoy = ((latest.revenue - same_q_prior.revenue) / same_q_prior.revenue) * 100.0
        add_metric(
            "quarterly_revenue_yoy_pct",
            q_yoy,
            "pct",
            latest_label,
            "((rev_q - rev_same_q_prior_year) / rev_same_q_prior_year) * 100",
            "",
        )

    # Trailing Twelve Months (requires 4 contiguous quarters spaced 70-120 days apart)
    quarters_included: list[str] = []
    if len(ordered) >= 4:
        window = ordered[-4:]
        is_contiguous = all(
            MIN_QUARTER_DAYS
            <= (window[i].period_end - window[i - 1].period_end).days
            <= MAX_QUARTER_DAYS
            for i in range(1, 4)
        )
        if not is_contiguous:
            warnings.append(
                "Last 4 quarterly filings are not contiguous (70-120d spacing); TTM omitted."
            )
            window = []
    else:
        window = []
        warnings.append(
            f"Only {len(ordered)} quarterly statement(s) available; need 4 quarters for TTM."
        )

    if window:
        quarters_included = [f"FY{q.fiscal_year}{q.fiscal_quarter}" for q in window]
        ttm_period = f"TTM_{latest_label}"

        ttm_rev = _sum_if_all_present([q.revenue for q in window])
        ttm_gp = _sum_if_all_present([q.gross_profit for q in window])
        ttm_opinc = _sum_if_all_present([q.operating_income for q in window])
        ttm_ni = _sum_if_all_present([q.net_income for q in window])
        ttm_fcf = _sum_if_all_present(
            [
                q.free_cash_flow
                if q.free_cash_flow is not None
                else (
                    q.operating_cash_flow - abs(q.capex)
                    if q.operating_cash_flow is not None and q.capex is not None
                    else None
                )
                for q in window
            ]
        )

        add_metric(
            "ttm_revenue_usd",
            ttm_rev,
            "USD",
            ttm_period,
            "sum(last_4_quarters.revenue)",
            "Missing revenue in one of the last 4 quarters; TTM revenue omitted.",
        )
        add_metric(
            "ttm_net_income_usd",
            ttm_ni,
            "USD",
            ttm_period,
            "sum(last_4_quarters.net_income)",
            "Missing net_income in one of the last 4 quarters; TTM net income omitted.",
        )
        add_metric(
            "ttm_free_cash_flow_usd",
            ttm_fcf,
            "USD",
            ttm_period,
            "sum(last_4_quarters.free_cash_flow)",
            "Missing FCF in one of the last 4 quarters; TTM FCF omitted.",
        )

        positive_ttm_rev = ttm_rev if ttm_rev is not None and ttm_rev > 0.0 else None
        ttm_gm = _safe_div(ttm_gp, positive_ttm_rev)
        add_metric(
            "ttm_gross_margin_pct",
            None if ttm_gm is None else ttm_gm * 100.0,
            "pct",
            ttm_period,
            "(ttm_gross_profit / ttm_revenue) * 100",
            "Missing gross_profit or non-positive revenue in the last 4 quarters; TTM gross margin omitted.",
        )
        ttm_om = _safe_div(ttm_opinc, positive_ttm_rev)
        add_metric(
            "ttm_operating_margin_pct",
            None if ttm_om is None else ttm_om * 100.0,
            "pct",
            ttm_period,
            "(ttm_operating_income / ttm_revenue) * 100",
            "Missing operating_income or non-positive revenue in the last 4 quarters; "
            "TTM operating margin omitted.",
        )
        ttm_nm = _safe_div(ttm_ni, positive_ttm_rev)
        add_metric(
            "ttm_net_margin_pct",
            None if ttm_nm is None else ttm_nm * 100.0,
            "pct",
            ttm_period,
            "(ttm_net_income / ttm_revenue) * 100",
            "Missing net_income or non-positive revenue in the last 4 quarters; TTM net margin omitted.",
        )
        ttm_fcfm = _safe_div(ttm_fcf, positive_ttm_rev)
        add_metric(
            "ttm_fcf_margin_pct",
            None if ttm_fcfm is None else ttm_fcfm * 100.0,
            "pct",
            ttm_period,
            "(ttm_free_cash_flow / ttm_revenue) * 100",
            "Missing FCF or non-positive revenue in the last 4 quarters; TTM FCF margin omitted.",
        )

    return TTMSummary(
        ticker=latest.ticker,
        as_of_date=latest.period_end,
        quarters_included=quarters_included,
        metrics=metrics,
        warnings=warnings,
    )
