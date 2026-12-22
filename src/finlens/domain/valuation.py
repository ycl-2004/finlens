"""Pure deterministic valuation multiples and 5-year FCFF DCF sensitivity engine."""

from __future__ import annotations

import math
from typing import Literal, NamedTuple

from finlens.domain.schemas import (
    GROWTH_MAX,
    GROWTH_MIN,
    AnnualFinancialStatement,
    DCFInputs,
    DCFParameters,
    DCFResult,
    DCFScenarioResults,
    DCFScenarios,
    DCFSensitivityCell,
    DCFSkip,
    ExitSensitivityCell,
    ForecastSeed,
    MarketSnapshot,
    MetricValue,
    Provenance,
    ProvenanceSource,
    RatioSummary,
    ReverseDCFInputs,
    ReverseDCFResult,
    ScenarioOverrides,
    TTMSummary,
)

EQUITY_RISK_PREMIUM = 0.05
DEFAULT_DCF_BETA = 1.1
DCF_WACC_BOUNDS = (0.07, 0.145)
DCF_GROWTH_BOUNDS = (0.04, 0.18)
DEFAULT_DCF_GROWTH = 0.10
DCF_TERMINAL_GROWTH = 0.025
# How far the default bear and bull cases move from base. WACC moves as far as the sensitivity grid
SCENARIO_GROWTH_STEP = 0.03
SCENARIO_WACC_STEP = 0.01
_FINANCIAL_SECTORS = {"financial services", "financials"}


class DCFPlan(NamedTuple):
    """DCF assumptions for one company, or the reason the model does not apply."""

    inputs: DCFInputs | None
    wacc_formula: str
    growth_formula: str
    notes: list[str]  # skipped model or defaulted input, for the report ledger
    skip: DCFSkip | None = None  # set exactly when there are no inputs


def derive_dcf_inputs(
    *,
    ticker: str,
    latest: AnnualFinancialStatement,
    market: MarketSnapshot,
    risk_free_rate: float,
    beta: float | None,
    ratios: RatioSummary | None = None,
    ttm: TTMSummary | None = None,
) -> DCFPlan:
    """Choose the DCF assumptions every entry point shares (report, API snapshot, CLI snapshot).

    Use annual FCF only when TTM is absent. Non-positive TTM stops valuation. Shares are the live count, so a
    split after the 10-K does not distort the implied price. The discount rate is a CAPM cost of
    equity on the Blume-adjusted beta; growth is half the historical revenue CAGR. Both are clamped,
    and every default is stated in `notes` and in the formula strings.
    """
    wacc_low, wacc_high = DCF_WACC_BOUNDS
    growth_low, growth_high = DCF_GROWTH_BOUNDS
    wacc_formula = (
        f"rf + blume_beta * {EQUITY_RISK_PREMIUM} (clamped {wacc_low:.0%}-{wacc_high:.1%})"
    )
    growth_formula = f"clamp(0.5 * historical_revenue_cagr, {growth_low:.0%}, {growth_high:.0%})"
    notes: list[str] = []
    if market.sector is None:
        notes.append(
            "The company's sector is unavailable, so a bank or insurer, which a DCF does not suit, "
            "would not be recognized."
        )

    def skipped(skip: DCFSkip, reason: str) -> DCFPlan:
        return DCFPlan(None, wacc_formula, growth_formula, [reason], skip)

    if (market.sector or "").lower() in _FINANCIAL_SECTORS:
        return skipped(
            "financial_sector",
            "FCFF DCF skipped for Financial Services issuer (use P/E, P/B, ROE).",
        )
    if latest.total_debt is None or latest.cash_and_equivalents is None:
        # Unknown debt or cash is never coerced to 0: it would silently overstate the implied price
        return skipped(
            "missing_debt_or_cash",
            "FCFF DCF skipped because total debt or cash is missing from the latest 10-K XBRL.",
        )

    ttm_fcf = (
        ttm.metrics["ttm_free_cash_flow_usd"].value
        if ttm is not None and "ttm_free_cash_flow_usd" in ttm.metrics
        else None
    )
    if ttm_fcf is not None and ttm_fcf <= 0:
        return skipped(
            "ttm_fcf_not_positive",
            "DCF skipped because TTM free cash flow is non-positive. "
            "An older annual figure cannot establish a positive starting cash flow.",
        )
    fy_fcf = latest.free_cash_flow
    if fy_fcf is None and latest.operating_cash_flow is not None and latest.capex is not None:
        fy_fcf = latest.operating_cash_flow - abs(latest.capex)
    base_fcf = ttm_fcf if ttm_fcf is not None else fy_fcf
    if ttm_fcf is None and base_fcf is not None:
        notes.append(
            f"DCF uses FY{latest.fiscal_year} free cash flow because TTM FCF is unavailable."
        )

    shares = market.shares_outstanding
    if (
        shares is None
        and market.market_cap is not None
        and market.current_price is not None
        and market.current_price > 0.0
    ):
        shares = market.market_cap / market.current_price
    if shares is None:
        shares = latest.diluted_shares
        if shares is not None:
            notes.append(
                f"DCF uses FY{latest.fiscal_year} diluted shares because live shares are unavailable."
            )

    if base_fcf is None or base_fcf <= 0.0 or shares is None or shares <= 0.0:
        return skipped(
            "no_fcf_or_shares",
            "FCFF DCF skipped because base FCF or diluted shares is non-positive/missing.",
        )

    if beta is None:
        blume_beta = DEFAULT_DCF_BETA
        wacc_formula = (
            f"rf + {DEFAULT_DCF_BETA} * {EQUITY_RISK_PREMIUM} (default beta: no beta vs SPY could "
            f"be computed; clamped {wacc_low:.0%}-{wacc_high:.1%})"
        )
        notes.append(
            f"DCF WACC uses a default beta of {DEFAULT_DCF_BETA} because no beta vs SPY could be "
            "computed."
        )
    else:
        blume_beta = (2.0 / 3.0) * beta + (1.0 / 3.0)
    wacc = round(
        min(max(risk_free_rate + blume_beta * EQUITY_RISK_PREMIUM, wacc_low), wacc_high), 4
    )

    cagr = next(
        (
            mv.value
            for name, mv in (ratios.metrics if ratios else {}).items()
            if name.endswith("_cagr_pct")
        ),
        None,
    )
    if cagr is None:
        fcf_growth = DEFAULT_DCF_GROWTH
        growth_formula = f"default {DEFAULT_DCF_GROWTH:.0%} (no multi-year revenue CAGR available)"
        notes.append(
            f"DCF growth uses a default of {DEFAULT_DCF_GROWTH:.0%} because no multi-year revenue "
            "CAGR is available."
        )
    else:
        fcf_growth = round(min(max(cagr / 100.0 * 0.5, growth_low), growth_high), 4)

    inputs = DCFInputs(
        ticker=ticker,
        as_of_date=market.as_of_date,
        base_fcf=base_fcf,
        fcf_growth_rate=fcf_growth,
        wacc=wacc,
        terminal_growth_rate=DCF_TERMINAL_GROWTH,
        cash_and_equivalents=latest.cash_and_equivalents,
        total_debt=latest.total_debt,
        diluted_shares=shares,
        current_price=market.current_price,
    )
    return DCFPlan(inputs, wacc_formula, growth_formula, notes)


def default_scenarios(base: DCFInputs) -> DCFScenarios:
    """Bear and bull around a constant-growth base: slower growth at a higher discount, and reverse."""
    if base.fcf_growth_rate is None:
        raise ValueError("Default scenarios need a constant fcf_growth_rate.")
    growth, wacc = base.fcf_growth_rate, base.wacc
    return DCFScenarios(
        base=base,
        bear=ScenarioOverrides(
            fcf_growth_rate=round(growth - SCENARIO_GROWTH_STEP, 4),
            wacc=round(wacc + SCENARIO_WACC_STEP, 4),
        ),
        bull=ScenarioOverrides(
            fcf_growth_rate=round(growth + SCENARIO_GROWTH_STEP, 4),
            wacc=round(wacc - SCENARIO_WACC_STEP, 4),
        ),
    )


def forecast_seed(plan: DCFPlan) -> ForecastSeed:
    """What a forecast page needs from a plan, in place of reading it out of the worker notes."""
    return ForecastSeed(
        scenarios=None if plan.inputs is None else default_scenarios(plan.inputs),
        skip=plan.skip,
        notes=plan.notes,
    )


class _Projection(NamedTuple):
    flows: list[float]
    pv_flows: float
    terminal: float
    pv_terminal: float
    enterprise: float
    equity: float
    price: float


def _project(
    inputs: DCFParameters, rates: list[float], wacc: float, terminal: float
) -> _Projection:
    flows = []
    fcf = inputs.base_fcf
    for rate in rates:
        fcf *= 1 + rate
        flows.append(fcf)
    pv_flows = sum(v / (1 + wacc) ** year for year, v in enumerate(flows, start=1))
    if inputs.exit_metric == "ev_fcf":
        terminal_value = fcf * terminal
    elif inputs.terminal_ebitda is not None:
        terminal_value = inputs.terminal_ebitda * terminal
    else:
        if wacc <= terminal:
            raise ValueError("WACC must be strictly greater than terminal_growth_rate.")
        terminal_value = fcf * (1 + terminal) / (wacc - terminal)
    pv_terminal = terminal_value / (1 + wacc) ** inputs.projection_years
    enterprise = pv_flows + pv_terminal
    equity = max(enterprise + inputs.cash_and_equivalents - inputs.total_debt, 0.0)
    price = equity / inputs.diluted_shares
    if not all(math.isfinite(v) for v in (terminal_value, enterprise, equity, price)):
        raise ValueError("Projection exceeds the supported numeric range.")
    return _Projection(flows, pv_flows, terminal_value, pv_terminal, enterprise, equity, price)


def _terminal_parameter(inputs: DCFParameters) -> float:
    if inputs.terminal_growth_rate is not None:
        return inputs.terminal_growth_rate
    assert inputs.exit_multiple is not None
    return inputs.exit_multiple


def reverse_dcf(inputs: ReverseDCFInputs) -> ReverseDCFResult:
    """Solve for one constant annual FCF growth rate at fixed spot, WACC and terminal assumptions."""
    terminal = _terminal_parameter(inputs)

    def price(rate: float) -> float:
        return _project(inputs, [rate] * inputs.projection_years, inputs.wacc, terminal).price

    # Monotone with positive base FCF. The standard library has no scalar root solver.
    lo, hi = math.nextafter(GROWTH_MIN, GROWTH_MAX), math.nextafter(GROWTH_MAX, GROWTH_MIN)
    spot = inputs.current_price
    rate = matched = None
    warning = None
    if price(lo) <= spot <= price(hi):
        for _ in range(64):
            mid = (lo + hi) / 2
            if price(mid) < spot:
                lo = mid
            else:
                hi = mid
        candidate = (lo + hi) / 2
        check = price(candidate)
        if math.isclose(check, spot, rel_tol=1e-9, abs_tol=1e-7):
            rate, matched = candidate, check
        else:
            warning = "The implied rate could not reproduce the supplied price."
    else:
        warning = (
            f"No FCF growth between {GROWTH_MIN:.0%} and {GROWTH_MAX:.0%} a year explains this price "
            "under these assumptions."
        )
    return ReverseDCFResult(
        inputs=inputs,
        implied_growth_rate=rate,
        matched_price=matched,
        warning=warning,
        provenance=Provenance(
            source="computed",
            identifier=f"computed:{inputs.ticker}:reverse_dcf:{inputs.as_of_date}",
            as_of_date=inputs.as_of_date,
            formula="solve DCF_share_price(constant_annual_FCF_growth) = current_price",
        ),
    )


def compute_scenarios(request: DCFScenarios) -> DCFScenarioResults:
    return DCFScenarioResults(
        bear=compute_dcf_valuation(request.bear.apply(request.base)),
        base=compute_dcf_valuation(request.base),
        bull=compute_dcf_valuation(request.bull.apply(request.base)),
    )


def compute_dcf_valuation(
    inputs: DCFInputs,
    *,
    wacc_deltas: tuple[float, ...] = (-0.01, -0.005, 0.0, 0.005, 0.01),
    tgr_deltas: tuple[float, ...] = (-0.005, -0.0025, 0.0, 0.0025, 0.005),
) -> DCFResult:
    """Discount a compounded growth path and stress only the selected terminal method."""
    rates = inputs.annual_rates()
    terminal = _terminal_parameter(inputs)
    (
        projected_fcfs,
        pv_projected,
        terminal_value,
        pv_terminal,
        enterprise_value,
        equity_value,
        implied_price,
    ) = _project(inputs, rates, inputs.wacc, terminal)
    upside_pct = None
    if inputs.current_price is not None:
        upside_pct = ((implied_price - inputs.current_price) / inputs.current_price) * 100.0
        if not math.isfinite(upside_pct):
            raise ValueError("Upside exceeds the supported numeric range.")

    sensitivity_grid: list[DCFSensitivityCell] = []
    exit_grid: list[ExitSensitivityCell] = []
    for dw in wacc_deltas:
        w = inputs.wacc if dw == 0 else round(inputs.wacc + dw, 6)
        if inputs.exit_multiple is not None:
            if w <= 0.0:
                continue
            for factor in (0.8, 0.9, 1.0, 1.1, 1.2):
                multiple = round(terminal * factor, 4)
                price = _project(inputs, rates, w, multiple).price
                exit_grid.append(
                    ExitSensitivityCell(
                        wacc=w, exit_multiple=multiple, implied_share_price=round(price, 2)
                    )
                )
            continue
        for dg in tgr_deltas:
            g = terminal if dg == 0 else round(terminal + dg, 6)
            if w <= g or g < 0.0:
                continue
            price = _project(inputs, rates, w, g).price
            sensitivity_grid.append(
                DCFSensitivityCell(
                    wacc=w, terminal_growth_rate=g, implied_share_price=round(price, 2)
                )
            )

    terminal_formula = {
        "ev_ebitda": "EBITDA_N * exit_multiple",
        "ev_fcf": "FCF_N * exit_multiple",
        None: "FCF_N*(1+g)/(WACC-g)",
    }[inputs.exit_metric]
    period = f"DCF_{inputs.projection_years}Y"
    metrics: dict[str, MetricValue] = {
        "dcf_enterprise_value_usd": MetricValue(
            name="dcf_enterprise_value_usd",
            value=round(enterprise_value, 2),
            unit="USD",
            period=period,
            provenance=Provenance(
                source="computed",
                identifier=f"computed:{inputs.ticker}:dcf_ev:{inputs.as_of_date.isoformat()}",
                as_of_date=inputs.as_of_date,
                formula=f"sum(PV(FCF_1..N)) + PV({terminal_formula})",
            ),
        ),
        "dcf_equity_value_usd": MetricValue(
            name="dcf_equity_value_usd",
            value=round(equity_value, 2),
            unit="USD",
            period=period,
            provenance=Provenance(
                source="computed",
                identifier=f"computed:{inputs.ticker}:dcf_equity:{inputs.as_of_date.isoformat()}",
                as_of_date=inputs.as_of_date,
                formula="max(enterprise_value + cash - total_debt, 0)",
            ),
        ),
        "dcf_implied_share_price_usd": MetricValue(
            name="dcf_implied_share_price_usd",
            value=round(implied_price, 2),
            unit="USD",
            period=period,
            provenance=Provenance(
                source="computed",
                identifier=f"computed:{inputs.ticker}:dcf_price:{inputs.as_of_date.isoformat()}",
                as_of_date=inputs.as_of_date,
                formula="equity_value / diluted_shares",
            ),
        ),
    }
    if upside_pct is not None:
        metrics["dcf_upside_pct"] = MetricValue(
            name="dcf_upside_pct",
            value=round(upside_pct, 2),
            unit="pct",
            period=period,
            provenance=Provenance(
                source="computed",
                identifier=f"computed:{inputs.ticker}:dcf_upside:{inputs.as_of_date.isoformat()}",
                as_of_date=inputs.as_of_date,
                formula="((implied_share_price - current_price) / current_price) * 100",
            ),
        )

    return DCFResult(
        inputs=inputs,
        ticker=inputs.ticker,
        as_of_date=inputs.as_of_date,
        projected_fcfs=[round(v, 2) for v in projected_fcfs],
        pv_projected_fcfs=round(pv_projected, 2),
        terminal_value=round(terminal_value, 2),
        pv_terminal_value=round(pv_terminal, 2),
        enterprise_value=round(enterprise_value, 2),
        equity_value=round(equity_value, 2),
        implied_share_price=round(implied_price, 2),
        upside_pct=None if upside_pct is None else round(upside_pct, 2),
        sensitivity_grid=sensitivity_grid,
        exit_sensitivity_grid=exit_grid,
        metrics=metrics,
    )


def market_cap_metric(
    market: MarketSnapshot, value: float, source: ProvenanceSource, formula: str | None = None
) -> MetricValue:
    """Keep the source of a market-cap observation explicit, including bulk quotes."""
    return MetricValue(
        name="market_cap_usd",
        value=round(value, 2),
        unit="USD",
        period="SPOT",
        provenance=Provenance(
            source=source,
            identifier=f"{source}:{market.ticker}:market_cap:{market.as_of_date.isoformat()}",
            as_of_date=market.as_of_date,
            formula=formula,
        ),
    )


def quote_metrics(
    market: MarketSnapshot, market_source: Literal["yfinance", "nasdaq"] = "yfinance"
) -> dict[str, MetricValue]:
    """The price and the market cap of the quote itself: they need no financial statement."""
    metrics: dict[str, MetricValue] = {}
    if market.current_price is not None:
        metrics["current_price_usd"] = MetricValue(
            name="current_price_usd",
            value=round(market.current_price, 2),
            unit="USD",
            period="SPOT",
            provenance=Provenance(
                source=market_source,
                identifier=f"{market_source}:{market.ticker}:current_price:{market.as_of_date.isoformat()}",
                as_of_date=market.as_of_date,
            ),
        )
    if market.market_cap is not None and market.market_cap > 0.0:
        metrics["market_cap_usd"] = market_cap_metric(
            market, market.market_cap, market_source, None
        )
    return metrics


def compute_valuation_multiples(
    statement: AnnualFinancialStatement,
    market: MarketSnapshot,
    *,
    ttm: TTMSummary | None = None,
    risk_free_rate: float | None = None,
    market_source: Literal["yfinance", "nasdaq"] = "yfinance",
) -> dict[str, MetricValue]:
    """Compute FY & TTM valuation multiples, yields, and EV/Sales/FCF/P-B ratios."""
    metrics = quote_metrics(market, market_source)
    period = f"FY{statement.fiscal_year}"

    market_cap = (
        market.market_cap if market.market_cap is not None and market.market_cap > 0.0 else None
    )
    if (
        market_cap is None
        and market.current_price is not None
        and market.current_price > 0.0
        and statement.diluted_shares is not None
        and statement.diluted_shares > 0.0
    ):
        market_cap = market.current_price * statement.diluted_shares
        metrics["market_cap_usd"] = market_cap_metric(
            market, market_cap, "computed", "current_price * diluted_shares"
        )

    if market_cap is not None and statement.net_income is not None and statement.net_income > 0.0:
        metrics["pe_ratio"] = MetricValue(
            name="pe_ratio",
            value=round(market_cap / statement.net_income, 2),
            unit="multiple",
            period=period,
            provenance=Provenance(
                source="computed",
                identifier=f"computed:{statement.ticker}:pe_ratio:{period}",
                as_of_date=market.as_of_date,
                formula="market_cap / net_income",
            ),
        )

    if market_cap is not None and statement.revenue is not None and statement.revenue > 0.0:
        metrics["ps_ratio"] = MetricValue(
            name="ps_ratio",
            value=round(market_cap / statement.revenue, 2),
            unit="multiple",
            period=period,
            provenance=Provenance(
                source="computed",
                identifier=f"computed:{statement.ticker}:ps_ratio:{period}",
                as_of_date=market.as_of_date,
                formula="market_cap / revenue",
            ),
        )

    fcf = statement.free_cash_flow
    if fcf is None and statement.operating_cash_flow is not None and statement.capex is not None:
        fcf = statement.operating_cash_flow - abs(statement.capex)
    if market_cap is not None and fcf is not None and fcf > 0.0:
        metrics["p_fcf_ratio"] = MetricValue(
            name="p_fcf_ratio",
            value=round(market_cap / fcf, 2),
            unit="multiple",
            period=period,
            provenance=Provenance(
                source="computed",
                identifier=f"computed:{statement.ticker}:p_fcf_ratio:{period}",
                as_of_date=market.as_of_date,
                formula="market_cap / free_cash_flow",
            ),
        )

    # EV is built from the market cap above and SEC balance-sheet debt and cash, so it moves with the
    # same price as P/E and P/S. Yahoo's enterpriseValue is not reconciled with its own marketCap
    # (NVDA on 2026-12-10: EV $3,142B above a $3,032B market cap despite net cash) and is used only
    # when SEC debt or cash is missing. Unknown debt is never coerced to 0.
    ev: float | None = None
    ev_formula: str | None = None
    if (
        market_cap is not None
        and statement.cash_and_equivalents is not None
        and statement.total_debt is not None
    ):
        ev = market_cap + statement.total_debt - statement.cash_and_equivalents
        ev_formula = "market_cap + total_debt - cash_and_equivalents"
    elif market.enterprise_value is not None:
        ev = market.enterprise_value

    if ev is not None:
        ev_source: ProvenanceSource = market_source if ev_formula is None else "computed"
        metrics["enterprise_value_usd"] = MetricValue(
            name="enterprise_value_usd",
            value=round(ev, 2),
            unit="USD",
            period="SPOT",
            provenance=Provenance(
                source=ev_source,
                identifier=f"{ev_source}:{statement.ticker}:enterprise_value:{market.as_of_date.isoformat()}",
                as_of_date=market.as_of_date,
                formula=ev_formula,
            ),
        )

    ebitda: float | None = None
    if (
        statement.operating_income is not None
        and statement.depreciation_and_amortization is not None
    ):
        ebitda = statement.operating_income + abs(statement.depreciation_and_amortization)

    if ev is not None and ebitda is not None and ebitda > 0.0:
        metrics["ev_ebitda"] = MetricValue(
            name="ev_ebitda",
            value=round(ev / ebitda, 2),
            unit="multiple",
            period=period,
            provenance=Provenance(
                source="computed",
                identifier=f"computed:{statement.ticker}:ev_ebitda:{period}",
                as_of_date=market.as_of_date,
                formula="enterprise_value / (operating_income + depreciation_and_amortization)",
            ),
        )

    if ev is not None and statement.revenue is not None and statement.revenue > 0.0:
        metrics["ev_sales"] = MetricValue(
            name="ev_sales",
            value=round(ev / statement.revenue, 2),
            unit="multiple",
            period=period,
            provenance=Provenance(
                source="computed",
                identifier=f"computed:{statement.ticker}:ev_sales:{period}",
                as_of_date=market.as_of_date,
                formula="enterprise_value / revenue",
            ),
        )

    if ev is not None and fcf is not None and fcf > 0.0:
        metrics["ev_fcf"] = MetricValue(
            name="ev_fcf",
            value=round(ev / fcf, 2),
            unit="multiple",
            period=period,
            provenance=Provenance(
                source="computed",
                identifier=f"computed:{statement.ticker}:ev_fcf:{period}",
                as_of_date=market.as_of_date,
                formula="enterprise_value / free_cash_flow",
            ),
        )

    if (
        market_cap is not None
        and statement.shareholders_equity is not None
        and statement.shareholders_equity > 0.0
    ):
        metrics["pb_ratio"] = MetricValue(
            name="pb_ratio",
            value=round(market_cap / statement.shareholders_equity, 2),
            unit="multiple",
            period=period,
            provenance=Provenance(
                source="computed",
                identifier=f"computed:{statement.ticker}:pb_ratio:{period}",
                as_of_date=market.as_of_date,
                formula="market_cap / shareholders_equity",
            ),
        )

    # TTM trailing multiples & FCF/Earnings Yield vs 10Y Treasury spread
    ttm_rev = (
        ttm.metrics["ttm_revenue_usd"].value if ttm and "ttm_revenue_usd" in ttm.metrics else None
    )
    ttm_ni = (
        ttm.metrics["ttm_net_income_usd"].value
        if ttm and "ttm_net_income_usd" in ttm.metrics
        else None
    )
    ttm_fcf = (
        ttm.metrics["ttm_free_cash_flow_usd"].value
        if ttm and "ttm_free_cash_flow_usd" in ttm.metrics
        else None
    )

    if market_cap is not None and market_cap > 0.0:
        if ttm_ni is not None and ttm_ni > 0.0:
            metrics["ttm_pe_ratio"] = MetricValue(
                name="ttm_pe_ratio",
                value=round(market_cap / ttm_ni, 2),
                unit="multiple",
                period="TTM",
                provenance=Provenance(
                    source="computed",
                    identifier=f"computed:{statement.ticker}:ttm_pe_ratio:TTM",
                    as_of_date=market.as_of_date,
                    formula="market_cap / ttm_net_income",
                ),
            )
            earnings_yield_pct = (ttm_ni / market_cap) * 100.0
            metrics["earnings_yield_pct"] = MetricValue(
                name="earnings_yield_pct",
                value=round(earnings_yield_pct, 2),
                unit="pct",
                period="TTM",
                provenance=Provenance(
                    source="computed",
                    identifier=f"computed:{statement.ticker}:earnings_yield_pct:TTM",
                    as_of_date=market.as_of_date,
                    formula="(ttm_net_income / market_cap) * 100",
                ),
            )
            if risk_free_rate is not None:
                metrics["equity_yield_spread_vs_10y_pct"] = MetricValue(
                    name="equity_yield_spread_vs_10y_pct",
                    value=round(earnings_yield_pct - (risk_free_rate * 100.0), 2),
                    unit="pct",
                    period="TTM",
                    provenance=Provenance(
                        source="computed",
                        identifier=f"computed:{statement.ticker}:equity_yield_spread_vs_10y:TTM",
                        as_of_date=market.as_of_date,
                        formula="earnings_yield_pct - (risk_free_rate * 100)",
                    ),
                )
        if ttm_rev is not None and ttm_rev > 0.0:
            metrics["ttm_ps_ratio"] = MetricValue(
                name="ttm_ps_ratio",
                value=round(market_cap / ttm_rev, 2),
                unit="multiple",
                period="TTM",
                provenance=Provenance(
                    source="computed",
                    identifier=f"computed:{statement.ticker}:ttm_ps_ratio:TTM",
                    as_of_date=market.as_of_date,
                    formula="market_cap / ttm_revenue",
                ),
            )
        ref_fcf = ttm_fcf if ttm_fcf is not None else fcf
        if ref_fcf is not None and ref_fcf > 0.0:
            if ttm_fcf is not None:
                metrics["ttm_p_fcf_ratio"] = MetricValue(
                    name="ttm_p_fcf_ratio",
                    value=round(market_cap / ttm_fcf, 2),
                    unit="multiple",
                    period="TTM",
                    provenance=Provenance(
                        source="computed",
                        identifier=f"computed:{statement.ticker}:ttm_p_fcf_ratio:TTM",
                        as_of_date=market.as_of_date,
                        formula="market_cap / ttm_free_cash_flow",
                    ),
                )
            metrics["fcf_yield_pct"] = MetricValue(
                name="fcf_yield_pct",
                value=round((ref_fcf / market_cap) * 100.0, 2),
                unit="pct",
                period="TTM" if ttm_fcf is not None else period,
                provenance=Provenance(
                    source="computed",
                    identifier=f"computed:{statement.ticker}:fcf_yield_pct:{'TTM' if ttm_fcf is not None else period}",
                    as_of_date=market.as_of_date,
                    formula="(free_cash_flow / market_cap) * 100",
                ),
            )

    return metrics
