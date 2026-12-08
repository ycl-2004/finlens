"""Pure deterministic valuation multiples and 5-year FCFF DCF sensitivity engine."""

from __future__ import annotations

from finlens.domain.schemas import (
    AnnualFinancialStatement,
    DCFInputs,
    DCFResult,
    DCFSensitivityCell,
    MarketSnapshot,
    MetricValue,
    Provenance,
)


def _dcf_share_price(
    *,
    base_fcf: float,
    fcf_growth_rate: float,
    wacc: float,
    terminal_growth_rate: float,
    projection_years: int,
    cash_and_equivalents: float,
    total_debt: float,
    diluted_shares: float,
) -> tuple[list[float], float, float, float, float, float, float]:
    if wacc <= terminal_growth_rate:
        raise ValueError(
            f"WACC ({wacc:.4f}) must be strictly greater than terminal_growth_rate ({terminal_growth_rate:.4f})."
        )

    projected_fcfs: list[float] = []
    pv_projected = 0.0
    for year in range(1, projection_years + 1):
        fcf_t = base_fcf * ((1.0 + fcf_growth_rate) ** year)
        projected_fcfs.append(fcf_t)
        pv_projected += fcf_t / ((1.0 + wacc) ** year)

    terminal_fcf = projected_fcfs[-1] * (1.0 + terminal_growth_rate)
    terminal_value = terminal_fcf / (wacc - terminal_growth_rate)
    pv_terminal = terminal_value / ((1.0 + wacc) ** projection_years)

    enterprise_value = pv_projected + pv_terminal
    equity_value = enterprise_value + cash_and_equivalents - total_debt
    implied_price = equity_value / diluted_shares
    return (
        projected_fcfs,
        pv_projected,
        terminal_value,
        pv_terminal,
        enterprise_value,
        equity_value,
        implied_price,
    )


def compute_dcf_valuation(
    inputs: DCFInputs,
    *,
    wacc_deltas: tuple[float, ...] = (-0.01, -0.005, 0.0, 0.005, 0.01),
    tgr_deltas: tuple[float, ...] = (-0.005, -0.0025, 0.0, 0.0025, 0.005),
) -> DCFResult:
    """Run a deterministic FCFF DCF model and generate a WACC x Terminal Growth sensitivity grid."""
    (
        projected_fcfs,
        pv_projected,
        terminal_value,
        pv_terminal,
        enterprise_value,
        equity_value,
        implied_price,
    ) = _dcf_share_price(
        base_fcf=inputs.base_fcf,
        fcf_growth_rate=inputs.fcf_growth_rate,
        wacc=inputs.wacc,
        terminal_growth_rate=inputs.terminal_growth_rate,
        projection_years=inputs.projection_years,
        cash_and_equivalents=inputs.cash_and_equivalents,
        total_debt=inputs.total_debt,
        diluted_shares=inputs.diluted_shares,
    )

    upside_pct: float | None = None
    if inputs.current_price is not None and inputs.current_price > 0.0:
        upside_pct = ((implied_price - inputs.current_price) / inputs.current_price) * 100.0

    sensitivity_grid: list[DCFSensitivityCell] = []
    for dw in wacc_deltas:
        w = round(inputs.wacc + dw, 6)
        for dg in tgr_deltas:
            g = round(inputs.terminal_growth_rate + dg, 6)
            if w <= g or g < 0.0:
                continue
            _, _, _, _, _, _, cell_price = _dcf_share_price(
                base_fcf=inputs.base_fcf,
                fcf_growth_rate=inputs.fcf_growth_rate,
                wacc=w,
                terminal_growth_rate=g,
                projection_years=inputs.projection_years,
                cash_and_equivalents=inputs.cash_and_equivalents,
                total_debt=inputs.total_debt,
                diluted_shares=inputs.diluted_shares,
            )
            sensitivity_grid.append(
                DCFSensitivityCell(
                    wacc=w,
                    terminal_growth_rate=g,
                    implied_share_price=round(cell_price, 2),
                )
            )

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
                formula="sum(PV(FCF_1..N)) + PV(FCF_N*(1+g)/(WACC-g))",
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
                formula="enterprise_value + cash - total_debt",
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
        metrics=metrics,
    )


def compute_valuation_multiples(
    statement: AnnualFinancialStatement,
    market: MarketSnapshot,
) -> dict[str, MetricValue]:
    """Compute trailing valuation multiples (P/E, P/S, P/FCF, EV/EBITDA) from XBRL + market snapshot."""
    metrics: dict[str, MetricValue] = {}
    period = f"FY{statement.fiscal_year}"

    market_cap = market.market_cap
    if (
        market_cap is None
        and market.current_price is not None
        and statement.diluted_shares is not None
    ):
        market_cap = market.current_price * statement.diluted_shares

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

    ev = market.enterprise_value
    if (
        ev is None
        and market_cap is not None
        and statement.total_debt is not None
        and statement.cash_and_equivalents is not None
    ):
        ev = market_cap + statement.total_debt - statement.cash_and_equivalents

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

    return metrics
