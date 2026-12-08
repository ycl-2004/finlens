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
