"""Offline unit tests for deterministic DCF valuation and trailing multiples."""

from __future__ import annotations

from datetime import date

import pytest

from finlens.domain.schemas import AnnualFinancialStatement, DCFInputs, MarketSnapshot
from finlens.domain.valuation import compute_dcf_valuation, compute_valuation_multiples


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
