"""Offline unit tests for SEC stock-split restatement and domain numeric guardrails."""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

import pytest
from pydantic import ValidationError

from finlens.domain.charts import price_history
from finlens.domain.ratios import compute_financial_ratios, compute_ttm_and_quarterly_metrics
from finlens.domain.risk import compute_risk_metrics
from finlens.domain.schemas import (
    AnnualFinancialStatement,
    DCFInputs,
    FilingSearch,
    MetricValue,
    PriceBar,
    Provenance,
    QuarterlyFinancialStatement,
    section_sort_key,
)
from finlens.domain.splits import detect_stock_splits, format_split_factor, split_multiplier
from finlens.domain.valuation import compute_dcf_valuation
from finlens.providers.sec_edgar import (
    parse_companyfacts_to_annual_statements,
    parse_companyfacts_to_quarterly_statements,
)

pytestmark = pytest.mark.unit


def _fact(
    val: float,
    *,
    end: str,
    filed: str,
    form: str = "10-K",
    start: str | None = None,
    fy: int | None = None,
    fp: str = "FY",
) -> dict[str, Any]:
    item: dict[str, Any] = {"val": val, "end": end, "filed": filed, "form": form, "fp": fp}
    if start is not None:
        item["start"] = start
    if fy is not None:
        item["fy"] = fy
    return item


def _payload(us_gaap: dict[str, Any]) -> dict[str, Any]:
    return {"facts": {"us-gaap": us_gaap}}


def test_nvda_style_split_uses_fact_filed_date_not_statement_filed_date() -> None:
    """FY2022 statement.filed_date is 2025-02-26 (from equity), yet shares/EPS were filed pre-split."""
    us_gaap = {
        "Revenues": {
            "units": {
                "USD": [
                    _fact(
                        26.9e9, start="2021-02-01", end="2022-01-30", filed="2024-02-21", fy=2022
                    ),
                    _fact(
                        27.0e9, start="2022-01-31", end="2023-01-29", filed="2025-02-26", fy=2023
                    ),
                    _fact(
                        60.9e9, start="2023-01-30", end="2024-01-28", filed="2025-02-26", fy=2024
                    ),
                    _fact(
                        130.5e9, start="2024-01-29", end="2025-01-26", filed="2025-02-26", fy=2025
                    ),
                ]
            }
        },
        "StockholdersEquity": {
            "units": {
                "USD": [
                    # Touched in FY2025 10-K (filed post-split!) so FY2022 statement.filed_date = 2025-02-26
                    _fact(26.6e9, end="2022-01-30", filed="2025-02-26", fy=2022),
                    _fact(22.1e9, end="2023-01-29", filed="2025-02-26", fy=2023),
                ]
            }
        },
        "WeightedAverageNumberOfDilutedSharesOutstanding": {
            "units": {
                "shares": [
                    # FY2024 10-K (pre-split, filed 2024-02-21) reports FY2022, FY2023, FY2024
                    _fact(
                        2_535_000_000,
                        start="2021-02-01",
                        end="2022-01-30",
                        filed="2024-02-21",
                        fy=2022,
                    ),
                    _fact(
                        2_507_000_000,
                        start="2022-01-31",
                        end="2023-01-29",
                        filed="2024-02-21",
                        fy=2023,
                    ),
                    _fact(
                        2_494_000_000,
                        start="2023-01-30",
                        end="2024-01-28",
                        filed="2024-02-21",
                        fy=2024,
                    ),
                    # FY2025 10-K (post-split, filed 2025-02-26) restates FY2023 & FY2024 only
                    _fact(
                        25_070_000_000,
                        start="2022-01-31",
                        end="2023-01-29",
                        filed="2025-02-26",
                        fy=2023,
                    ),
                    _fact(
                        24_940_000_000,
                        start="2023-01-30",
                        end="2024-01-28",
                        filed="2025-02-26",
                        fy=2024,
                    ),
                    _fact(
                        24_804_000_000,
                        start="2024-01-29",
                        end="2025-01-26",
                        filed="2025-02-26",
                        fy=2025,
                    ),
                ]
            }
        },
        "EarningsPerShareDiluted": {
            "units": {
                "USD/shares": [
                    _fact(3.85, start="2021-02-01", end="2022-01-30", filed="2024-02-21", fy=2022),
                    _fact(1.74, start="2022-01-31", end="2023-01-29", filed="2024-02-21", fy=2023),
                    _fact(0.17, start="2022-01-31", end="2023-01-29", filed="2025-02-26", fy=2023),
                    _fact(1.19, start="2023-01-30", end="2024-01-28", filed="2025-02-26", fy=2024),
                    _fact(2.94, start="2024-01-29", end="2025-01-26", filed="2025-02-26", fy=2025),
                ]
            }
        },
        # Duplicate split ratio entries must not double-multiply
        "StockholdersEquityNoteStockSplitConversionRatio1": {
            "units": {
                "pure": [
                    {"val": 10, "filed": "2024-08-28", "form": "10-Q"},
                    {"val": 10, "filed": "2025-02-26", "form": "10-K"},
                ]
            }
        },
    }

    events = detect_stock_splits(us_gaap)
    assert len(events) == 1
    assert events[0].effective_filed_date == date(2025, 2, 26)
    assert events[0].factor == pytest.approx(10.0)

    anns = parse_companyfacts_to_annual_statements(
        ticker="NVDA", cik="0001045810", payload=_payload(us_gaap), years=5
    )
    fy22 = next(a for a in anns if a.fiscal_year == 2022)
    fy23 = next(a for a in anns if a.fiscal_year == 2023)
    assert fy22.filed_date == date(2025, 2, 26)  # Aggregate date is post-split
    assert fy22.diluted_shares == pytest.approx(25_350_000_000.0)
    assert fy22.eps_diluted == pytest.approx(0.385)
    assert fy22.source_tags["diluted_shares"].endswith("(split_adj:10x)")
    assert fy22.source_tags["eps_diluted"].endswith("(split_adj:10x)")
    assert fy23.diluted_shares == pytest.approx(25_070_000_000.0)
    assert "(split_adj:" not in fy23.source_tags["diluted_shares"]


def test_mid_year_post_10k_split_without_split_tag_restates_all_annuals() -> None:
    """BKNG-style 25:1 split between 10-K and Q1 10-Q with zero conversion-ratio tags."""
    us_gaap = {
        "Revenues": {
            "units": {
                "USD": [
                    _fact(
                        21.4e9, start="2023-01-01", end="2023-12-31", filed="2026-02-20", fy=2023
                    ),
                    _fact(
                        23.7e9, start="2024-01-01", end="2024-12-31", filed="2026-02-20", fy=2024
                    ),
                    _fact(
                        25.1e9, start="2025-01-01", end="2025-12-31", filed="2026-02-20", fy=2025
                    ),
                    _fact(
                        5.0e9,
                        start="2026-01-01",
                        end="2026-03-31",
                        filed="2026-04-28",
                        form="10-Q",
                        fp="Q1",
                    ),
                ]
            }
        },
        "WeightedAverageNumberOfDilutedSharesOutstanding": {
            "units": {
                "shares": [
                    _fact(
                        36_500_000,
                        start="2023-01-01",
                        end="2023-12-31",
                        filed="2026-02-20",
                        fy=2023,
                    ),
                    _fact(
                        34_100_000,
                        start="2024-01-01",
                        end="2024-12-31",
                        filed="2026-02-20",
                        fy=2024,
                    ),
                    _fact(
                        32_600_000,
                        start="2025-01-01",
                        end="2025-12-31",
                        filed="2026-02-20",
                        fy=2025,
                    ),
                    _fact(
                        794_000_000,
                        start="2026-01-01",
                        end="2026-03-31",
                        filed="2026-04-28",
                        form="10-Q",
                        fp="Q1",
                    ),
                ]
            }
        },
        "EarningsPerShareDiluted": {
            "units": {
                "USD/shares": [
                    _fact(
                        165.57, start="2025-01-01", end="2025-12-31", filed="2026-02-20", fy=2025
                    ),
                    _fact(
                        1.36,
                        start="2026-01-01",
                        end="2026-03-31",
                        filed="2026-04-28",
                        form="10-Q",
                        fp="Q1",
                    ),
                ]
            }
        },
        # Balance-sheet instant shares on 2025-12-31 bridge FY2025 10-K to post-split Q1 2026 10-Q
        "CommonStockSharesOutstanding": {
            "units": {
                "shares": [
                    _fact(32_200_000, end="2025-12-31", filed="2026-02-20", form="10-K"),
                    _fact(805_000_000, end="2025-12-31", filed="2026-04-28", form="10-Q", fp="Q1"),
                ]
            }
        },
    }

    anns = parse_companyfacts_to_annual_statements(
        ticker="BKNG", cik="0001075531", payload=_payload(us_gaap), years=5
    )
    qs = parse_companyfacts_to_quarterly_statements(
        ticker="BKNG",
        cik="0001075531",
        payload=_payload(us_gaap),
        annual_statements=anns,
        quarters=8,
    )
    fy25 = next(a for a in anns if a.fiscal_year == 2025)
    assert fy25.diluted_shares == pytest.approx(815_000_000.0)
    assert fy25.eps_diluted == pytest.approx(6.6228)
    assert qs[-1].diluted_shares == pytest.approx(794_000_000.0)
    assert "(split_adj:" not in qs[-1].source_tags["diluted_shares"]


def test_chained_multi_splits_resolve_three_simultaneous_bases() -> None:
    """APH-style 2:1 in 2024 + 2:1 in 2026: FY2021 gets 4x, FY2022..2025 get 2x, Q3 2026 gets 1x."""
    us_gaap = {
        "Revenues": {
            "units": {
                "USD": [
                    _fact(
                        10.8e9, start="2021-01-01", end="2021-12-31", filed="2024-02-07", fy=2021
                    ),
                    _fact(
                        12.6e9, start="2022-01-01", end="2022-12-31", filed="2025-02-05", fy=2022
                    ),
                    _fact(
                        15.2e9, start="2024-01-01", end="2024-12-31", filed="2025-02-05", fy=2024
                    ),
                    _fact(
                        4.2e9,
                        start="2026-07-01",
                        end="2026-09-30",
                        filed="2026-10-30",
                        form="10-Q",
                        fp="Q3",
                    ),
                ]
            }
        },
        "WeightedAverageNumberOfDilutedSharesOutstanding": {
            "units": {
                "shares": [
                    # Filed 2024-02-07 (basis 1x)
                    _fact(
                        625_000_000,
                        start="2021-01-01",
                        end="2021-12-31",
                        filed="2024-02-07",
                        fy=2021,
                    ),
                    _fact(
                        621_000_000,
                        start="2022-01-01",
                        end="2022-12-31",
                        filed="2024-02-07",
                        fy=2022,
                    ),
                    # Filed 2025-02-05 (basis 2x)
                    _fact(
                        1_242_000_000,
                        start="2022-01-01",
                        end="2022-12-31",
                        filed="2025-02-05",
                        fy=2022,
                    ),
                    _fact(
                        1_263_000_000,
                        start="2024-01-01",
                        end="2024-12-31",
                        filed="2025-02-05",
                        fy=2024,
                    ),
                    # Filed 2025-10-29 (Q3 2025 10-Q, basis 2x)
                    _fact(
                        1_270_000_000,
                        start="2025-07-01",
                        end="2025-09-30",
                        filed="2025-10-29",
                        form="10-Q",
                        fp="Q3",
                    ),
                    # Filed 2026-10-30 (Q3 2026 10-Q, basis 4x: restates Q3 2025!)
                    _fact(
                        2_540_000_000,
                        start="2025-07-01",
                        end="2025-09-30",
                        filed="2026-10-30",
                        form="10-Q",
                        fp="Q3",
                    ),
                    _fact(
                        2_583_000_000,
                        start="2026-07-01",
                        end="2026-09-30",
                        filed="2026-10-30",
                        form="10-Q",
                        fp="Q3",
                    ),
                ]
            }
        },
        "CommonStockSharesOutstanding": {
            "units": {
                "shares": [
                    _fact(1_250_000_000, end="2024-12-31", filed="2025-02-05", form="10-K"),
                    _fact(
                        1_250_000_000, end="2024-12-31", filed="2025-10-29", form="10-Q", fp="Q3"
                    ),
                ]
            }
        },
    }

    events = detect_stock_splits(us_gaap)
    assert [(e.effective_filed_date, e.factor) for e in events] == [
        (date(2025, 2, 5), 2.0),
        (date(2026, 10, 30), 2.0),
    ]
    assert split_multiplier(date(2024, 2, 7), events) == pytest.approx(4.0)
    assert split_multiplier(date(2025, 2, 5), events) == pytest.approx(2.0)
    assert split_multiplier(date(2026, 10, 30), events) == pytest.approx(1.0)

    anns = parse_companyfacts_to_annual_statements(
        ticker="APH", cik="0000820313", payload=_payload(us_gaap), years=5
    )
    by_fy = {a.fiscal_year: a for a in anns}
    assert by_fy[2021].diluted_shares == pytest.approx(2_500_000_000.0)
    assert by_fy[2021].source_tags["diluted_shares"].endswith("(split_adj:4x)")
    assert by_fy[2022].diluted_shares == pytest.approx(2_484_000_000.0)
    assert by_fy[2022].source_tags["diluted_shares"].endswith("(split_adj:2x)")


def test_reverse_split_detected_and_spinoff_eps_restatement_ignored() -> None:
    """GE-style 1:8 reverse split detected while spinoff discontinued-ops EPS flip is ignored."""
    us_gaap = {
        "NetIncomeLoss": {
            "units": {
                "USD": [
                    _fact(
                        -6.5e9, start="2021-01-01", end="2021-12-31", filed="2022-02-11", fy=2021
                    ),
                    # Discontinued ops restatement changes NetIncomeLoss dramatically
                    _fact(
                        0.05e9, start="2022-01-01", end="2022-12-31", filed="2023-02-10", fy=2022
                    ),
                    _fact(
                        -0.23e9, start="2022-01-01", end="2022-12-31", filed="2024-02-02", fy=2022
                    ),
                ]
            }
        },
        "WeightedAverageNumberOfDilutedSharesOutstanding": {
            "units": {
                "shares": [
                    _fact(
                        8_784_000_000,
                        start="2020-01-01",
                        end="2020-12-31",
                        filed="2021-02-12",
                        fy=2020,
                    ),
                    _fact(
                        1_098_000_000,
                        start="2020-01-01",
                        end="2020-12-31",
                        filed="2022-02-11",
                        fy=2020,
                    ),
                    _fact(
                        1_101_000_000,
                        start="2022-01-01",
                        end="2022-12-31",
                        filed="2023-02-10",
                        fy=2022,
                    ),
                    _fact(
                        1_096_000_000,
                        start="2022-01-01",
                        end="2022-12-31",
                        filed="2024-02-02",
                        fy=2022,
                    ),
                ]
            }
        },
        "EarningsPerShareDiluted": {
            "units": {
                "USD/shares": [
                    _fact(0.05, start="2022-01-01", end="2022-12-31", filed="2023-02-10", fy=2022),
                    _fact(-0.21, start="2022-01-01", end="2022-12-31", filed="2024-02-02", fy=2022),
                ]
            }
        },
    }

    events = detect_stock_splits(us_gaap)
    assert [(e.effective_filed_date, e.factor) for e in events] == [(date(2022, 2, 11), 0.125)]
    assert format_split_factor(0.125) == "0.125x"


def test_eps_only_split_fallback_with_stable_net_income() -> None:
    """GOOGL-style 20:1 split inferred from EPS when earlier years omit non-dimensional shares."""
    us_gaap = {
        "NetIncomeLoss": {
            "units": {
                "USD": [
                    _fact(
                        76.0e9, start="2021-01-01", end="2021-12-31", filed="2022-02-02", fy=2021
                    ),
                    _fact(
                        76.0e9, start="2021-01-01", end="2021-12-31", filed="2023-02-03", fy=2021
                    ),
                ]
            }
        },
        "EarningsPerShareDiluted": {
            "units": {
                "USD/shares": [
                    _fact(
                        112.20, start="2021-01-01", end="2021-12-31", filed="2022-02-02", fy=2021
                    ),
                    _fact(5.61, start="2021-01-01", end="2021-12-31", filed="2023-02-03", fy=2021),
                ]
            }
        },
    }
    events = detect_stock_splits(us_gaap)
    assert [(e.effective_filed_date, e.factor) for e in events] == [(date(2023, 2, 3), 20.0)]


def _restated_year(
    shares: tuple[float, float],
    eps: tuple[float, float],
    net_income: tuple[float, float] = (80e6, 80e6),
) -> dict[str, Any]:
    """FY2023 as printed by the 10-K filed in 2024 and again by the one filed in 2025."""

    def restated(unit: str, values: tuple[float, float]) -> dict[str, Any]:
        return {
            "units": {
                unit: [
                    _fact(val, start="2023-01-01", end="2023-12-31", filed=filed, fy=2023)
                    for val, filed in zip(values, ("2024-03-01", "2025-03-01"), strict=True)
                ]
            }
        }

    return {
        "NetIncomeLoss": restated("USD", net_income),
        "WeightedAverageNumberOfDilutedSharesOutstanding": restated("shares", shares),
        "EarningsPerShareDiluted": restated("USD/shares", eps),
    }


def test_share_counts_filed_as_eps_are_no_split() -> None:
    def fact(val: float, filed: str) -> dict[str, object]:
        period = {"start": "2011-04-01", "end": "2011-06-30"}
        return {**period, "val": val, "filed": filed, "form": "10-Q"}

    filed = ("2011-08-08", "2012-08-08")  # STRL
    gaap = {
        "EarningsPerShareDiluted": {
            "units": {"USD/shares": [fact(0.25, filed[0]), fact(16_594_509.0, filed[1])]}
        },
        "NetIncomeLoss": {"units": {"USD": [fact(4.1e6, day) for day in filed]}},
    }
    assert detect_stock_splits(gaap) == []


@pytest.mark.unit
def test_recurring_stock_dividend_detected_cleanly() -> None:
    """TR-style recurring 3% stock dividend restates prior years by 1.03x each year."""
    events = detect_stock_splits(_restated_year((70_000_000, 72_100_000), (1.14, 1.11)))
    assert [e.factor for e in events] == [pytest.approx(1.03, rel=1e-4)]


@pytest.mark.parametrize(
    "shares",
    [
        (161_263, 161_263_000),  # WT: thousands tagged as shares, corrected a year later
        (12_345_000, 12_345),  # BEEM: the reverse
        (54_800_000, 58_400_000),  # TDG: shares recounted, EPS stands
        (30_000_000, 60_000_000),  # even a plain 2x is no split while EPS stands
    ],
)
def test_share_change_without_an_eps_change_is_not_a_split(shares: tuple[float, float]) -> None:
    us_gaap = _restated_year(shares, (0.77, 0.77))
    assert detect_stock_splits(us_gaap) == []
    us_gaap["Revenues"] = {
        "units": {
            "USD": [_fact(9e8, start="2023-01-01", end="2023-12-31", filed="2024-03-01", fy=2023)]
        }
    }
    (year,) = parse_companyfacts_to_annual_statements(
        ticker="ACME", cik="0000000001", payload=_payload(us_gaap), years=5
    )
    assert year.eps_diluted == 0.77
    assert year.diluted_shares == shares[1]


def test_share_ratio_without_eps_counts_only_as_a_plain_split() -> None:
    """No usable EPS: 1:20 is a split, a factor of 1,000 or an odd ratio is not."""

    def factors(new: float) -> list[float]:
        us_gaap = _restated_year((40_000_000, new), (-0.02, -0.4))
        return [e.factor for e in detect_stock_splits(us_gaap)]

    assert factors(2_000_000) == [0.05]
    assert factors(40_000) == []
    assert factors(27_800_000) == []
    assert factors(43_000_000) == []


def test_reorganization_that_restates_net_income_keeps_its_large_share_ratio() -> None:
    """SIRI-style: the merger restates net income too, so EPS follows the shares only roughly."""
    events = detect_stock_splits(
        _restated_year((3_990e6, 368e6), (0.31, 2.96), net_income=(1_213e6, 908e6))
    )
    assert [e.factor for e in events] == [pytest.approx(368 / 3990, rel=1e-4)]


def test_negative_revenue_omits_margins_and_ttm_margins() -> None:
    """Negative revenue must not flip a net loss into a positive net margin."""
    ann = AnnualFinancialStatement(
        ticker="ACME",
        cik="0000000001",
        fiscal_year=2025,
        period_end=date(2025, 12, 31),
        filed_date=date(2026, 2, 15),
        revenue=-10_000_000.0,
        gross_profit=-12_000_000.0,
        operating_income=-15_000_000.0,
        net_income=-20_000_000.0,
        operating_cash_flow=-5_000_000.0,
        capex=1_000_000.0,
    )
    summary = compute_financial_ratios([ann])
    for key in ("gross_margin_pct", "operating_margin_pct", "net_margin_pct", "fcf_margin_pct"):
        assert key not in summary.metrics

    quarter_specs: tuple[tuple[Literal["Q1", "Q2", "Q3", "Q4"], date], ...] = (
        ("Q1", date(2025, 3, 31)),
        ("Q2", date(2025, 6, 30)),
        ("Q3", date(2025, 9, 30)),
        ("Q4", date(2025, 12, 31)),
    )
    quarters = [
        QuarterlyFinancialStatement(
            ticker="ACME",
            cik="0000000001",
            fiscal_year=2025,
            fiscal_quarter=q,
            period_end=end,
            filed_date=date(2026, 2, 15),
            revenue=-2_500_000.0,
            gross_profit=-3_000_000.0,
            operating_income=-4_000_000.0,
            net_income=-5_000_000.0,
        )
        for q, end in quarter_specs
    ]
    ttm = compute_ttm_and_quarterly_metrics(quarters, latest_annual_end=date(2025, 12, 31))
    for key in ("ttm_gross_margin_pct", "ttm_operating_margin_pct", "ttm_net_margin_pct"):
        assert key not in ttm.metrics


def test_domain_guardrails_nan_duplicate_bars_section_sort_and_exit_grid() -> None:
    with pytest.raises(ValidationError):
        MetricValue(
            name="pe_ratio",
            value=float("nan"),
            unit="multiple",
            period="FY2025",
            provenance=Provenance(source="computed", identifier="x", as_of_date=date(2026, 1, 1)),
        )
    with pytest.raises(ValidationError):
        FilingSearch(q="bad\x00query")

    assert sorted(
        ["Item10", "Item2", "General", "Item1A", "Item1", "Item7A", "Item7"], key=section_sort_key
    ) == [
        "Item1",
        "Item1A",
        "Item2",
        "Item7",
        "Item7A",
        "Item10",
        "General",
    ]

    bars = [
        PriceBar(
            trade_date=date(2026, 1, 2), open=10, high=10, low=10, close=10, adj_close=10, volume=1
        ),
        PriceBar(
            trade_date=date(2026, 1, 2), open=10, high=10, low=10, close=10, adj_close=10, volume=1
        ),
        PriceBar(
            trade_date=date(2026, 1, 3), open=11, high=11, low=11, close=11, adj_close=11, volume=1
        ),
        PriceBar(
            trade_date=date(2026, 1, 4), open=12, high=12, low=12, close=12, adj_close=12, volume=1
        ),
    ]
    risk = compute_risk_metrics(ticker="ACME", bars=bars)
    assert risk.observations == 2
    hist = price_history("ACME", "1mo", bars, [])
    assert len(hist.points) == 3

    dcf = compute_dcf_valuation(
        DCFInputs(
            ticker="ACME",
            as_of_date=date(2026, 1, 1),
            base_fcf=100.0,
            wacc=0.10,
            fcf_growth_rate=0.08,
            projection_years=5,
            cash_and_equivalents=50.0,
            total_debt=20.0,
            diluted_shares=10.0,
            exit_metric="ev_fcf",
            exit_multiple=12.0,
        )
    )
    multiples = [cell.exit_multiple for cell in dcf.exit_sensitivity_grid[:5]]
    assert multiples == [9.6, 10.8, 12.0, 13.2, 14.4]
