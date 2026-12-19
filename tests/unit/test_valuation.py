"""Offline unit tests for deterministic DCF valuation and trailing multiples."""

from __future__ import annotations

from datetime import date

import pytest

from finlens.domain.schemas import AnnualFinancialStatement, DCFInputs, MarketSnapshot
from finlens.domain.valuation import (
    compute_dcf_valuation,
    compute_valuation_multiples,
    derive_dcf_inputs,
    forecast_seed,
)


@pytest.mark.unit
def test_dcf_valuation_closed_form_and_sensitivity_monotonicity() -> None:
    inputs = DCFInputs(
        ticker="ACME",
        as_of_date=date(2025, 3, 1),
        base_fcf=100.0,
        fcf_growth_rate=0.10,
        wacc=0.10,
        terminal_growth_rate=0.02,
        projection_years=5,
        cash_and_equivalents=50.0,
        total_debt=20.0,
        diluted_shares=10.0,
        current_price=180.0,
    )
    res = compute_dcf_valuation(inputs)

    # When FCF growth == WACC == 10%, PV of each projected year equals base_fcf (100) -> PV sum = 500
    assert res.pv_projected_fcfs == pytest.approx(500.0, rel=1e-6)
    expected_fcf_5 = 100.0 * (1.10**5)
    expected_tv = expected_fcf_5 * 1.02 / (0.10 - 0.02)
    expected_pv_tv = expected_tv / (1.10**5)
    expected_ev = 500.0 + expected_pv_tv
    expected_eq = expected_ev + 50.0 - 20.0
    expected_price = expected_eq / 10.0

    assert res.enterprise_value == pytest.approx(expected_ev, abs=0.05)
    assert res.equity_value == pytest.approx(expected_eq, abs=0.05)
    assert res.implied_share_price == pytest.approx(expected_price, abs=0.02)
    assert len(res.sensitivity_grid) == 25

    # Higher WACC at fixed terminal growth must strictly decrease implied price
    same_tgr = sorted(
        [c for c in res.sensitivity_grid if c.terminal_growth_rate == pytest.approx(0.02)],
        key=lambda c: c.wacc,
    )
    prices = [c.implied_share_price for c in same_tgr]
    assert prices == sorted(prices, reverse=True)


@pytest.mark.unit
def test_dcf_rejects_wacc_less_than_or_equal_terminal_growth() -> None:
    inputs = DCFInputs(
        ticker="ACME",
        as_of_date=date(2025, 3, 1),
        base_fcf=100.0,
        fcf_growth_rate=0.05,
        wacc=0.03,
        terminal_growth_rate=0.03,
        cash_and_equivalents=0,
        total_debt=0,
        diluted_shares=10.0,
    )
    with pytest.raises(ValueError, match="strictly greater"):
        compute_dcf_valuation(inputs)


@pytest.mark.unit
def test_valuation_multiples() -> None:
    stmt = AnnualFinancialStatement(
        ticker="NVDA",
        cik="0001045810",
        fiscal_year=2025,
        period_end=date(2025, 1, 26),
        filed_date=date(2025, 2, 26),
        revenue=100_000.0,
        operating_income=50_000.0,
        net_income=40_000.0,
        free_cash_flow=35_000.0,
        depreciation_and_amortization=10_000.0,
        cash_and_equivalents=20_000.0,
        total_debt=10_000.0,
    )
    market = MarketSnapshot(
        ticker="NVDA",
        as_of_date=date(2025, 3, 1),
        current_price=100.0,
        market_cap=1_000_000.0,
    )
    multiples = compute_valuation_multiples(stmt, market)
    assert multiples["pe_ratio"].value == pytest.approx(25.0)
    assert multiples["ps_ratio"].value == pytest.approx(10.0)
    assert multiples["p_fcf_ratio"].value == pytest.approx(28.57, abs=0.01)
    # EV = 1,000,000 + 10,000 - 20,000 = 990,000; EBITDA = 50,000 + 10,000 = 60,000 -> 16.5x
    assert multiples["ev_ebitda"].value == pytest.approx(16.5)


@pytest.mark.unit
def test_enterprise_value_omitted_when_debt_unknown() -> None:
    stmt = AnnualFinancialStatement(
        ticker="ACME",
        cik="0000000001",
        fiscal_year=2025,
        period_end=date(2025, 12, 31),
        filed_date=date(2026, 2, 20),
        revenue=100_000.0,
        operating_income=50_000.0,
        free_cash_flow=35_000.0,
        depreciation_and_amortization=10_000.0,
        cash_and_equivalents=20_000.0,
        total_assets=500_000.0,
        total_debt=None,
    )
    market = MarketSnapshot(
        ticker="ACME",
        as_of_date=date(2026, 3, 1),
        current_price=100.0,
        market_cap=1_000_000.0,
    )
    multiples = compute_valuation_multiples(stmt, market)
    for key in ("enterprise_value_usd", "ev_ebitda", "ev_sales", "ev_fcf"):
        assert key not in multiples


def _ev_statement(*, total_debt: float | None) -> AnnualFinancialStatement:
    return AnnualFinancialStatement(
        ticker="NVDA",
        cik="0001045810",
        fiscal_year=2026,
        period_end=date(2026, 1, 25),
        filed_date=date(2026, 2, 25),
        revenue=100_000.0,
        operating_income=50_000.0,
        net_income=40_000.0,
        free_cash_flow=35_000.0,
        depreciation_and_amortization=10_000.0,
        cash_and_equivalents=20_000.0,
        total_debt=total_debt,
        diluted_shares=10_000.0,
    )


@pytest.mark.unit
def test_enterprise_value_uses_balance_sheet_over_yahoo_figure() -> None:
    # Yahoo's EV (1.1M) is above its own market cap despite net cash; the ledger must not use it
    market = MarketSnapshot(
        ticker="NVDA",
        as_of_date=date(2026, 12, 10),
        current_price=100.0,
        market_cap=1_000_000.0,
        enterprise_value=1_100_000.0,
    )
    multiples = compute_valuation_multiples(_ev_statement(total_debt=10_000.0), market)
    ev = multiples["enterprise_value_usd"]
    assert ev.value == pytest.approx(990_000.0)
    assert ev.provenance.source == "computed"
    assert ev.provenance.formula == "market_cap + total_debt - cash_and_equivalents"
    assert multiples["ev_sales"].value == pytest.approx(9.9)


@pytest.mark.unit
def test_enterprise_value_falls_back_to_yahoo_when_debt_unknown() -> None:
    market = MarketSnapshot(
        ticker="NVDA",
        as_of_date=date(2026, 12, 10),
        current_price=100.0,
        market_cap=1_000_000.0,
        enterprise_value=1_100_000.0,
    )
    multiples = compute_valuation_multiples(_ev_statement(total_debt=None), market)
    ev = multiples["enterprise_value_usd"]
    assert ev.value == pytest.approx(1_100_000.0)
    assert ev.provenance.source == "yfinance"
    assert ev.provenance.formula is None


@pytest.mark.unit
def test_market_cap_provenance_follows_its_source() -> None:
    from_yahoo = compute_valuation_multiples(
        _ev_statement(total_debt=10_000.0),
        MarketSnapshot(
            ticker="NVDA", as_of_date=date(2026, 12, 10), current_price=100.0, market_cap=990_000.0
        ),
    )["market_cap_usd"]
    assert from_yahoo.provenance.source == "yfinance"
    assert from_yahoo.provenance.formula is None

    computed = compute_valuation_multiples(
        _ev_statement(total_debt=10_000.0),
        MarketSnapshot(ticker="NVDA", as_of_date=date(2026, 12, 10), current_price=100.0),
    )["market_cap_usd"]
    assert computed.value == pytest.approx(1_000_000.0)
    assert computed.provenance.source == "computed"
    assert computed.provenance.formula == "current_price * diluted_shares"


@pytest.mark.unit
def test_dcf_limited_liability_floor_no_current_price_and_grid_filtering() -> None:
    # Debt vastly exceeds enterprise value + cash -> equity value floors at $0.00
    distressed = DCFInputs(
        ticker="DEBT",
        as_of_date=date(2026, 3, 1),
        base_fcf=10.0,
        fcf_growth_rate=0.02,
        wacc=0.10,
        terminal_growth_rate=0.0025,  # small TGR so negative delta cells (< 0) are filtered out
        projection_years=5,
        cash_and_equivalents=5.0,
        total_debt=10_000.0,
        diluted_shares=10.0,
        current_price=None,
    )
    res = compute_dcf_valuation(distressed)
    assert res.equity_value == 0.0
    assert res.implied_share_price == 0.0
    assert res.upside_pct is None
    assert "dcf_upside_pct" not in res.metrics
    # tgr_deltas (-0.005) yields -0.0025 < 0 -> must be filtered out (4 of 5 TGR columns * 5 WACC = 20)
    assert len(res.sensitivity_grid) == 20
    assert all(
        c.terminal_growth_rate >= 0.0 and c.wacc > c.terminal_growth_rate
        for c in res.sensitivity_grid
    )


@pytest.mark.unit
def test_dcf_inputs_strict_schema_validation() -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        DCFInputs(
            ticker="ACME",
            as_of_date=date(2026, 3, 1),
            base_fcf=-10.0,
            fcf_growth_rate=0.05,
            wacc=0.10,
            terminal_growth_rate=0.025,
            cash_and_equivalents=0,
            total_debt=0,
            diluted_shares=10.0,
        )
    with pytest.raises(ValidationError):
        DCFInputs.model_validate(
            {
                "ticker": "ACME",
                "as_of_date": "2026-03-01",
                "base_fcf": 10.0,
                "fcf_growth_rate": 0.05,
                "wacc": 0.10,
                "terminal_growth_rate": 0.025,
                "cash_and_equivalents": 0,
                "total_debt": 0,
                "diluted_shares": 10.0,
                "unexpected_field": 123,
            }
        )


@pytest.mark.unit
def test_valuation_multiples_ttm_yields_spread_pb_and_loss_making_guards() -> None:
    from finlens.domain.schemas import MetricValue, Provenance, TTMSummary

    stmt = AnnualFinancialStatement(
        ticker="ACME",
        cik="0000000001",
        fiscal_year=2025,
        period_end=date(2025, 12, 31),
        filed_date=date(2026, 2, 20),
        revenue=200_000.0,
        operating_income=50_000.0,
        net_income=40_000.0,
        operating_cash_flow=60_000.0,
        capex=-10_000.0,  # FCF derived as 50,000
        shareholders_equity=250_000.0,
        cash_and_equivalents=50_000.0,
        total_debt=100_000.0,
    )
    market = MarketSnapshot(
        ticker="ACME",
        as_of_date=date(2026, 3, 1),
        current_price=50.0,
        market_cap=1_000_000.0,
    )
    prov = Provenance(source="computed", identifier="ttm:test", as_of_date=date(2026, 2, 20))
    ttm = TTMSummary(
        ticker="ACME",
        as_of_date=date(2026, 2, 20),
        quarters_included=["FY2025Q1", "FY2025Q2", "FY2025Q3", "FY2025Q4"],
        metrics={
            "ttm_revenue_usd": MetricValue(
                name="ttm_revenue_usd", value=250_000.0, unit="USD", period="TTM", provenance=prov
            ),
            "ttm_net_income_usd": MetricValue(
                name="ttm_net_income_usd", value=50_000.0, unit="USD", period="TTM", provenance=prov
            ),
            "ttm_free_cash_flow_usd": MetricValue(
                name="ttm_free_cash_flow_usd",
                value=80_000.0,
                unit="USD",
                period="TTM",
                provenance=prov,
            ),
        },
    )
    multiples = compute_valuation_multiples(stmt, market, ttm=ttm, risk_free_rate=0.04)

    assert multiples["pb_ratio"].value == pytest.approx(4.0)
    # EV = 1,000,000 + 100,000 - 50,000 = 1,050,000; FCF = 50,000 -> EV/FCF = 21.0
    assert multiples["ev_fcf"].value == pytest.approx(21.0)
    assert multiples["ttm_pe_ratio"].value == pytest.approx(20.0)
    assert multiples["ttm_ps_ratio"].value == pytest.approx(4.0)
    assert multiples["ttm_p_fcf_ratio"].value == pytest.approx(12.5)
    assert multiples["earnings_yield_pct"].value == pytest.approx(5.0)
    assert multiples["equity_yield_spread_vs_10y_pct"].value == pytest.approx(1.0)
    assert multiples["fcf_yield_pct"].value == pytest.approx(8.0)
    assert multiples["fcf_yield_pct"].period == "TTM"

    # Loss-making / negative-equity company must omit meaningless negative multiples
    loss_stmt = AnnualFinancialStatement(
        ticker="LOSS",
        cik="0000000002",
        fiscal_year=2025,
        period_end=date(2025, 12, 31),
        filed_date=date(2026, 2, 20),
        revenue=100_000.0,
        operating_income=-20_000.0,
        net_income=-30_000.0,
        free_cash_flow=-15_000.0,
        depreciation_and_amortization=5_000.0,
        shareholders_equity=-50_000.0,
        cash_and_equivalents=10_000.0,
        total_debt=20_000.0,
    )
    loss_multiples = compute_valuation_multiples(loss_stmt, market)
    for omitted in ("pe_ratio", "p_fcf_ratio", "ev_ebitda", "ev_fcf", "pb_ratio", "fcf_yield_pct"):
        assert omitted not in loss_multiples
    assert loss_multiples["ps_ratio"].value == pytest.approx(10.0)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("statement", "market", "skip"),
    [
        ({}, {"sector": "Financial Services"}, "financial_sector"),
        ({"total_debt": None}, {}, "missing_debt_or_cash"),
        ({"free_cash_flow": -5e9}, {}, "no_fcf_or_shares"),
        ({}, {}, None),
    ],
)
def test_forecast_seed_names_the_reason_when_the_model_does_not_apply(
    statement: dict[str, object], market: dict[str, object], skip: str | None
) -> None:
    latest = AnnualFinancialStatement.model_validate(
        {
            "ticker": "ACME",
            "cik": "0000000001",
            "fiscal_year": 2025,
            "period_end": "2025-12-31",
            "filed_date": "2026-02-15",
            "free_cash_flow": 5e9,
            "cash_and_equivalents": 2e9,
            "total_debt": 1e9,
            **statement,
        }
    )
    quote = MarketSnapshot.model_validate(
        {
            "ticker": "ACME",
            "as_of_date": "2026-12-18",
            "current_price": 100.0,
            "shares_outstanding": 1e9,
            "bars": [],
            **market,
        }
    )
    seed = forecast_seed(
        derive_dcf_inputs(ticker="ACME", latest=latest, market=quote, risk_free_rate=0.04, beta=1.0)
    )
    assert seed.skip == skip
    assert (seed.scenarios is None) == (skip is not None)
    assert seed.notes
    if skip is None:
        # Without a sector the check for banks and insurers cannot work, and the page has to say so
        assert any("sector is unavailable" in note for note in seed.notes)
