"""Offline unit tests for pure deterministic financial ratio calculations."""

from __future__ import annotations

from datetime import date

import pytest

from finlens.domain.ratios import compute_financial_ratios, compute_ttm_and_quarterly_metrics
from finlens.domain.schemas import AnnualFinancialStatement, QuarterlyFinancialStatement


def _sample_statements() -> list[AnnualFinancialStatement]:
    return [
        AnnualFinancialStatement(
            ticker="NVDA",
            cik="0001045810",
            fiscal_year=2023,
            period_end=date(2023, 1, 29),
            filed_date=date(2023, 2, 24),
            revenue=26_974_000_000.0,
            gross_profit=15_356_000_000.0,
            operating_income=4_224_000_000.0,
            net_income=4_368_000_000.0,
            operating_cash_flow=5_641_000_000.0,
            capex=1_833_000_000.0,
            total_assets=41_182_000_000.0,
            shareholders_equity=22_101_000_000.0,
        ),
        AnnualFinancialStatement(
            ticker="NVDA",
            cik="0001045810",
            fiscal_year=2024,
            period_end=date(2024, 1, 28),
            filed_date=date(2024, 2, 21),
            revenue=60_922_000_000.0,
            gross_profit=44_301_000_000.0,
            operating_income=32_972_000_000.0,
            net_income=29_760_000_000.0,
            operating_cash_flow=28_090_000_000.0,
            capex=1_069_000_000.0,
            total_assets=65_728_000_000.0,
            shareholders_equity=42_978_000_000.0,
        ),
        AnnualFinancialStatement(
            ticker="NVDA",
            cik="0001045810",
            fiscal_year=2025,
            period_end=date(2025, 1, 26),
            filed_date=date(2025, 2, 26),
            revenue=130_497_000_000.0,
            gross_profit=97_858_000_000.0,
            operating_income=81_453_000_000.0,
            net_income=72_880_000_000.0,
            operating_cash_flow=64_089_000_000.0,
            capex=3_236_000_000.0,
            total_assets=111_601_000_000.0,
            shareholders_equity=79_327_000_000.0,
            total_debt=8_463_000_000.0,
            source_tags={"revenue": "Revenues", "net_income": "NetIncomeLoss"},
        ),
    ]


@pytest.mark.unit
def test_compute_financial_ratios_accuracy_and_provenance() -> None:
    summary = compute_financial_ratios(_sample_statements())

    assert summary.fiscal_year == 2025
    assert summary.metrics["free_cash_flow_usd"].value == pytest.approx(60_853_000_000.0)
    assert summary.metrics["gross_margin_pct"].value == pytest.approx(74.988697, rel=1e-4)
    assert summary.metrics["operating_margin_pct"].value == pytest.approx(62.417527, rel=1e-4)
    assert summary.metrics["net_margin_pct"].value == pytest.approx(55.848027, rel=1e-4)
    assert summary.metrics["fcf_margin_pct"].value == pytest.approx(46.631723, rel=1e-4)
    # Average equity = (79.327B + 42.978B) / 2 = 61.1525B -> ROE = 72.880B / 61.1525B = 119.1775%
    assert summary.metrics["roe_pct"].value == pytest.approx(119.177466, rel=1e-4)
    assert summary.metrics["ocf_to_net_income"].value == pytest.approx(
        64_089.0 / 72_880.0, rel=1e-4
    )
    assert summary.metrics["debt_to_equity"].value == pytest.approx(0.106685, rel=1e-4)
    assert summary.metrics["revenue_yoy_pct"].value == pytest.approx(114.203408, rel=1e-4)
    assert summary.metrics["revenue_2y_cagr_pct"].value == pytest.approx(119.951034, rel=1e-4)
    assert summary.metrics["revenue_usd"].provenance.source == "sec_xbrl"
    assert "Revenues" in summary.metrics["revenue_usd"].provenance.identifier


@pytest.mark.unit
def test_missing_fields_emit_warnings_never_silent_zeros() -> None:
    sparse = AnnualFinancialStatement(
        ticker="TEST",
        cik="0000000001",
        fiscal_year=2025,
        period_end=date(2025, 12, 31),
        filed_date=date(2026, 2, 1),
        revenue=1_000_000.0,
    )
    summary = compute_financial_ratios([sparse])

    assert "gross_margin_pct" not in summary.metrics
    assert "debt_to_equity" not in summary.metrics
    assert len(summary.warnings) >= 5


@pytest.mark.unit
def test_compute_ttm_and_quarterly_growth_metrics() -> None:
    quarters = [
        QuarterlyFinancialStatement(
            ticker="NVDA",
            cik="0001045810",
            fiscal_year=2024,
            fiscal_quarter="Q4",
            period_end=date(2024, 1, 28),
            filed_date=date(2024, 2, 21),
            revenue=22_103_000_000.0,
            gross_profit=16_791_000_000.0,
            net_income=12_285_000_000.0,
            free_cash_flow=11_217_000_000.0,
        ),
        QuarterlyFinancialStatement(
            ticker="NVDA",
            cik="0001045810",
            fiscal_year=2025,
            fiscal_quarter="Q1",
            period_end=date(2024, 4, 28),
            filed_date=date(2024, 5, 29),
            revenue=26_044_000_000.0,
            gross_profit=20_406_000_000.0,
            net_income=14_881_000_000.0,
            free_cash_flow=14_976_000_000.0,
        ),
        QuarterlyFinancialStatement(
            ticker="NVDA",
            cik="0001045810",
            fiscal_year=2025,
            fiscal_quarter="Q2",
            period_end=date(2024, 7, 28),
            filed_date=date(2024, 8, 28),
            revenue=30_040_000_000.0,
            gross_profit=22_574_000_000.0,
            net_income=16_599_000_000.0,
            free_cash_flow=13_512_000_000.0,
        ),
        QuarterlyFinancialStatement(
            ticker="NVDA",
            cik="0001045810",
            fiscal_year=2025,
            fiscal_quarter="Q3",
            period_end=date(2024, 10, 27),
            filed_date=date(2024, 11, 20),
            revenue=35_082_000_000.0,
            gross_profit=26_156_000_000.0,
            net_income=19_309_000_000.0,
            free_cash_flow=16_814_000_000.0,
        ),
        QuarterlyFinancialStatement(
            ticker="NVDA",
            cik="0001045810",
            fiscal_year=2025,
            fiscal_quarter="Q4",
            period_end=date(2025, 1, 26),
            filed_date=date(2025, 2, 26),
            is_derived_q4=True,
            revenue=39_331_000_000.0,
            gross_profit=28_722_000_000.0,
            net_income=22_091_000_000.0,
            free_cash_flow=15_551_000_000.0,
        ),
    ]

    ttm = compute_ttm_and_quarterly_metrics(quarters)
    assert ttm.quarters_included == ["FY2025Q1", "FY2025Q2", "FY2025Q3", "FY2025Q4"]
    assert ttm.metrics["ttm_revenue_usd"].value == pytest.approx(130_497_000_000.0)
    assert ttm.metrics["ttm_free_cash_flow_usd"].value == pytest.approx(60_853_000_000.0)
    assert ttm.metrics["ttm_gross_margin_pct"].value == pytest.approx(74.988697, rel=1e-4)
    # QoQ: (39.331B - 35.082B) / 35.082B * 100 = 12.1116%
    assert ttm.metrics["revenue_qoq_pct"].value == pytest.approx(12.111624, rel=1e-4)
    # Quarterly YoY: (39.331B - 22.103B) / 22.103B * 100 = 77.9442%
    assert ttm.metrics["quarterly_revenue_yoy_pct"].value == pytest.approx(77.94417, rel=1e-4)
    # Derived Q4 must carry computed provenance with formula
    latest_q = ttm.metrics["latest_quarter_revenue_usd"]
    assert latest_q.provenance.source == "computed"
    assert latest_q.provenance.formula == "FY - (Q1 + Q2 + Q3)"
    # These quarters carry no operating income: the margin is omitted with a stated reason
    assert "ttm_operating_margin_pct" not in ttm.metrics
    assert any("TTM operating margin omitted" in w for w in ttm.warnings)


@pytest.mark.unit
def test_compute_financial_ratios_institutional_signals_and_unsorted_input() -> None:
    fy24 = AnnualFinancialStatement(
        ticker="ACME",
        cik="0000000042",
        fiscal_year=2024,
        period_end=date(2024, 12, 31),
        filed_date=date(2025, 2, 20),
        revenue=800.0,
        net_income=80.0,
        total_assets=1_000.0,
        shareholders_equity=500.0,
    )
    fy25 = AnnualFinancialStatement(
        ticker="ACME",
        cik="0000000042",
        fiscal_year=2025,
        period_end=date(2025, 12, 31),
        filed_date=date(2026, 2, 20),
        revenue=1_000.0,
        gross_profit=600.0,
        operating_income=250.0,
        net_income=160.0,
        operating_cash_flow=240.0,
        capex=-40.0,  # negative cash-outflow sign must be normalized via abs()
        depreciation_and_amortization=50.0,
        interest_expense=-10.0,
        rd_expense=120.0,
        share_based_compensation=30.0,
        total_assets=1_400.0,
        current_assets=450.0,
        current_liabilities=150.0,
        shareholders_equity=700.0,
        cash_and_equivalents=200.0,
        total_debt=350.0,
    )
    # Deliberately pass newest first to verify sorting
    summary = compute_financial_ratios([fy25, fy24])

    assert summary.fiscal_year == 2025
    assert summary.metrics["free_cash_flow_usd"].value == pytest.approx(200.0)
    assert summary.metrics["ebitda_usd"].value == pytest.approx(300.0)
    assert summary.metrics["ebitda_margin_pct"].value == pytest.approx(30.0)
    assert summary.metrics["net_debt_usd"].value == pytest.approx(150.0)
    assert summary.metrics["net_debt_to_ebitda"].value == pytest.approx(0.5)
    assert summary.metrics["fcf_to_net_income"].value == pytest.approx(1.25)
    assert summary.metrics["interest_coverage"].value == pytest.approx(25.0)
    assert summary.metrics["current_ratio"].value == pytest.approx(3.0)
    # ROIC = 250 * 0.79 / (350 + 700 - 200) * 100 = 197.5 / 850 * 100 = 23.235294%
    assert summary.metrics["roic_pct"].value == pytest.approx(23.235294, rel=1e-4)
    assert summary.metrics["capex_intensity_pct"].value == pytest.approx(4.0)
    assert summary.metrics["rd_intensity_pct"].value == pytest.approx(12.0)
    assert summary.metrics["sbc_pct_of_revenue"].value == pytest.approx(3.0)
    assert summary.metrics["sbc_adjusted_fcf_usd"].value == pytest.approx(170.0)
    # ROA = 160 / avg(1000, 1400) = 160 / 1200 = 13.3333%
    assert summary.metrics["roa_pct"].value == pytest.approx(13.333333, rel=1e-4)
    assert summary.metrics["net_income_yoy_pct"].value == pytest.approx(100.0)


@pytest.mark.unit
def test_ratios_guard_empty_negative_equity_negative_prior_ni_and_negative_ic() -> None:
    with pytest.raises(ValueError, match="At least one"):
        compute_financial_ratios([])

    prior_loss = AnnualFinancialStatement(
        ticker="LOSS",
        cik="0000000009",
        fiscal_year=2024,
        period_end=date(2024, 12, 31),
        filed_date=date(2025, 2, 15),
        revenue=500.0,
        net_income=-50.0,
    )
    negative_eq = AnnualFinancialStatement(
        ticker="LOSS",
        cik="0000000009",
        fiscal_year=2025,
        period_end=date(2025, 12, 31),
        filed_date=date(2026, 2, 15),
        revenue=600.0,
        operating_income=100.0,
        net_income=40.0,
        shareholders_equity=-200.0,
        total_assets=0.0,
        total_debt=100.0,
        cash_and_equivalents=500.0,  # invested_capital = 100 - 200 - 500 < 0
    )
    summary = compute_financial_ratios([prior_loss, negative_eq])

    assert "roe_pct" not in summary.metrics
    assert "debt_to_equity" not in summary.metrics
    assert "roa_pct" not in summary.metrics
    assert "roic_pct" not in summary.metrics
    assert "net_income_yoy_pct" not in summary.metrics
    assert any("shareholders_equity" in w for w in summary.warnings)
    assert any("total_assets" in w for w in summary.warnings)
    assert any("net_income" in w for w in summary.warnings)


@pytest.mark.unit
def test_ttm_edge_cases_non_contiguous_short_history_and_derived_fcf() -> None:
    with pytest.raises(ValueError, match="At least one"):
        compute_ttm_and_quarterly_metrics([])

    # Only 2 contiguous quarters -> QoQ computed, TTM omitted with warning
    two_q = [
        QuarterlyFinancialStatement(
            ticker="ACME",
            cik="0000000001",
            fiscal_year=2025,
            fiscal_quarter="Q1",
            period_end=date(2025, 3, 31),
            filed_date=date(2025, 5, 1),
            revenue=100.0,
        ),
        QuarterlyFinancialStatement(
            ticker="ACME",
            cik="0000000001",
            fiscal_year=2025,
            fiscal_quarter="Q2",
            period_end=date(2025, 6, 30),
            filed_date=date(2025, 8, 1),
            revenue=120.0,
        ),
    ]
    short_ttm = compute_ttm_and_quarterly_metrics(two_q)
    assert short_ttm.quarters_included == []
    assert short_ttm.metrics["revenue_qoq_pct"].value == pytest.approx(20.0)
    assert short_ttm.metrics["latest_quarter_revenue_usd"].provenance.source == "sec_xbrl"
    assert any("need 4 quarters" in w for w in short_ttm.warnings)

    # Non-contiguous 4 quarters (gap of 180 days) -> both QoQ and TTM omitted with warnings
    gapped = [
        QuarterlyFinancialStatement(
            ticker="ACME",
            cik="0000000001",
            fiscal_year=2024,
            fiscal_quarter="Q1",
            period_end=date(2024, 3, 31),
            filed_date=date(2024, 5, 1),
            revenue=100.0,
        ),
        QuarterlyFinancialStatement(
            ticker="ACME",
            cik="0000000001",
            fiscal_year=2024,
            fiscal_quarter="Q2",
            period_end=date(2024, 6, 30),
            filed_date=date(2024, 8, 1),
            revenue=110.0,
        ),
        QuarterlyFinancialStatement(
            ticker="ACME",
            cik="0000000001",
            fiscal_year=2024,
            fiscal_quarter="Q3",
            period_end=date(2024, 9, 30),
            filed_date=date(2024, 11, 1),
            revenue=120.0,
        ),
        QuarterlyFinancialStatement(
            ticker="ACME",
            cik="0000000001",
            fiscal_year=2025,
            fiscal_quarter="Q1",
            period_end=date(2025, 3, 31),
            filed_date=date(2025, 5, 1),
            revenue=150.0,
        ),
    ]
    gapped_ttm = compute_ttm_and_quarterly_metrics(gapped)
    assert gapped_ttm.quarters_included == []
    assert "revenue_qoq_pct" not in gapped_ttm.metrics
    assert "ttm_revenue_usd" not in gapped_ttm.metrics
    assert any("Non-contiguous" in w for w in gapped_ttm.warnings)
    assert any("not contiguous" in w for w in gapped_ttm.warnings)

    # 4 contiguous quarters where FCF is derived from OCF - abs(capex) and one quarter lacks net_income
    from typing import Literal

    q_schedule: list[tuple[Literal["Q1", "Q2", "Q3", "Q4"], date]] = [
        ("Q1", date(2025, 3, 31)),
        ("Q2", date(2025, 6, 30)),
        ("Q3", date(2025, 9, 30)),
        ("Q4", date(2025, 12, 31)),
    ]
    derived_fcf_q = [
        QuarterlyFinancialStatement(
            ticker="ACME",
            cik="0000000001",
            fiscal_year=2025,
            fiscal_quarter=q_label,
            period_end=dt,
            filed_date=dt,
            revenue=100.0,
            operating_income=30.0,
            net_income=None if q_label == "Q2" else 20.0,
            operating_cash_flow=25.0,
            capex=-5.0,
        )
        for q_label, dt in q_schedule
    ]
    ttm = compute_ttm_and_quarterly_metrics(derived_fcf_q)
    assert ttm.metrics["ttm_free_cash_flow_usd"].value == pytest.approx(80.0)
    assert ttm.metrics["ttm_operating_margin_pct"].value == pytest.approx(30.0)
    assert ttm.metrics["ttm_fcf_margin_pct"].value == pytest.approx(20.0)
    assert "ttm_net_income_usd" not in ttm.metrics
    assert any("TTM net income omitted" in w for w in ttm.warnings)


@pytest.mark.unit
def test_return_ratios_name_the_balance_they_use_and_yoy_needs_the_adjacent_year() -> None:
    fy2023, fy2024, fy2025 = _sample_statements()

    # Adjacent prior year: average balances, stated as such
    adjacent = compute_financial_ratios([fy2024, fy2025])
    assert adjacent.metrics["roe_pct"].provenance.formula == (
        "(net_income / avg_shareholders_equity) * 100"
    )
    assert adjacent.metrics["roa_pct"].provenance.formula == "(net_income / avg_total_assets) * 100"
    assert "revenue_yoy_pct" in adjacent.metrics

    # FY2024 missing: a FY2023 -> FY2025 change is not year-over-year and FY2023 is not the opening balance
    gap = compute_financial_ratios([fy2023, fy2025])
    assert "revenue_yoy_pct" not in gap.metrics
    assert "net_income_yoy_pct" not in gap.metrics
    assert gap.metrics["roe_pct"].value == pytest.approx(72.880 / 79.327 * 100.0, rel=1e-6)
    assert gap.metrics["roe_pct"].provenance.formula == (
        "(net_income / ending_shareholders_equity) * 100"
    )
    assert gap.metrics["roa_pct"].value == pytest.approx(72.880 / 111.601 * 100.0, rel=1e-6)
    assert any("No FY2024 statement" in w for w in gap.warnings)

    # A single year says the same instead of silently labelling an ending balance as an average
    single = compute_financial_ratios([fy2025])
    assert single.metrics["roe_pct"].provenance.formula == (
        "(net_income / ending_shareholders_equity) * 100"
    )
    assert any("No FY2024 statement" in w for w in single.warnings)

    # Negative prior-year equity cannot be averaged: ending balance, with its own warning
    deficit = compute_financial_ratios(
        [fy2024.model_copy(update={"shareholders_equity": -5_000_000_000.0}), fy2025]
    )
    assert deficit.metrics["roe_pct"].value == pytest.approx(72.880 / 79.327 * 100.0, rel=1e-6)
    assert deficit.metrics["roa_pct"].provenance.formula == "(net_income / avg_total_assets) * 100"
    assert any("No positive FY2024 shareholders_equity" in w for w in deficit.warnings)


@pytest.mark.unit
def test_quarters_that_stop_before_the_latest_fiscal_year_end_yield_no_metrics() -> None:
    def quarter(year: int, label: str, end: date) -> QuarterlyFinancialStatement:
        return QuarterlyFinancialStatement(
            ticker="JPM",
            cik="0000019617",
            fiscal_year=year,
            fiscal_quarter=label,  # type: ignore[arg-type]
            period_end=end,
            filed_date=end,
            revenue=24_000_000_000.0,
        )

    quarters = [quarter(2014, "Q2", date(2014, 6, 30)), quarter(2014, "Q3", date(2014, 9, 30))]

    # Without the annual anchor the last filed quarter is reported as it stands
    assert "latest_quarter_revenue_usd" in compute_ttm_and_quarterly_metrics(quarters).metrics

    stale = compute_ttm_and_quarterly_metrics(quarters, latest_annual_end=date(2025, 12, 31))
    assert stale.metrics == {}
    assert stale.quarters_included == []
    assert stale.warnings == [
        "Quarterly data ends 2014-09-30 (FY2014Q3), before the latest fiscal year-end 2025-12-31; "
        "quarterly and TTM metrics omitted."
    ]

    # A quarter ending on or after the fiscal year-end is current
    current = compute_ttm_and_quarterly_metrics(quarters, latest_annual_end=date(2014, 9, 30))
    assert "latest_quarter_revenue_usd" in current.metrics
