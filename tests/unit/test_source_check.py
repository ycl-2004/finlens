"""The source check must notice wrong figures, not only confirm right ones."""

from __future__ import annotations

from datetime import date

import pytest

from finlens.domain.schemas import (
    AnnualFinancialStatement,
    PriceBar,
    Provenance,
    QuarterlyFinancialStatement,
    RiskFreeRateQuote,
)
from finlens.evals.source_check import (
    Comparison,
    compare_prices,
    compare_rate,
    compare_statements,
    printed_figures,
    render_source_check,
    shares_on_cover,
)
from finlens.providers.sec_statements import StatementPage

pytestmark = pytest.mark.unit

Cells = tuple[str, ...]


def _page(title: str, header: str, dates: Cells, rows: list[tuple[str, Cells]]) -> StatementPage:
    body = "".join(
        f"""<tr class="ro"><td class="pl"><a onclick="Show.showAR( this, 'defref_us-gaap_X', window );">
        {label}</a></td>"""
        + "".join(f'<td class="{"nump" if c else "text"}">{c or "&#160;"}</td>' for c in cells)
        + "</tr>"
        for label, cells in rows
    )
    days = "".join(f'<th class="th"{day}</th>' for day in dates)
    return StatementPage(
        f"""<table><tr><th class="tl"><strong>{title} - USD ($)<br> $ in Millions</strong></th>
        {header}</tr><tr>{days}</tr>{body}</table>"""
    )


def _span(count: int, text: str) -> str:
    return f'<th class="th" colspan="{count}">{text}</th>'


ANNUAL = [
    _page(
        "Statements of Income",
        _span(2, "12 Months Ended"),
        (">Dec. 31, 2025", ">Dec. 31, 2024"),
        [
            ("Net sales", ("$ 900", "$ 800")),
            ("Total revenues", ("$ 1,000", "$ 880")),
            ("Cost of sales", ("600", "500")),
            ("Income (loss) from operations", ("200", "(30)")),
            ("Consolidated net income", ("170", "150")),
            ("Consolidated net income attributable to noncontrolling interest", ("(20)", "(5)")),
            ("Consolidated net income attributable to Example", ("150", "145")),
        ],
    ),
    _page(
        "Statements of Cash Flows",
        _span(2, "12 Months Ended") + _span(1, ""),
        (">Dec. 31, 2025", ">Dec. 31, 2024", ">Dec. 31, 2023"),
        [
            ("Consolidated net income", ("170", "150", "")),
            ("Net cash provided by operating activities (Note 4)", ("300", "280", "")),
            ("Purchases of property and equipment", ("(90)", "(80)", "")),
            ("Purchases of property and equipment in accounts payable", ("7", "6", "")),
        ],
    ),
    _page(
        "Balance Sheets",
        "",
        (">Dec. 31, 2025", ">Dec. 31, 2024"),
        [
            ("Total Example shareholders’ equity", ("500", "450")),  # noqa: RUF001
            ("Total equity", ("520", "470")),
            ("Total liabilities and shareholders’ equity", ("2,000", "1,900")),  # noqa: RUF001
        ],
    ),
]
# A column of footnotes widens the second date, as on Visa's page
QUARTER = [
    _page(
        "Statements of Income",
        _span(3, "3 Months Ended") + _span(2, "9 Months Ended"),
        (">Sep. 30, 2025", ' colspan="2">Sep. 30, 2024', ">Sep. 30, 2025", ">Sep. 30, 2024"),
        [("Total revenues", ("260", "210", "730", "640"))],
    ),
    _page(
        "Statements of Cash Flows",
        _span(2, "9 Months Ended") + _span(1, "12 Months Ended"),
        (">Sep. 30, 2025", ">Sep. 30, 2024", ">Dec. 31, 2025"),
        [
            ("Net cash provided by operating activities of discontinued operations", ("9", "0")),
            ("Net cash provided by operating activities", ("210", "190", "")),
        ],
    ),
]


def test_lines_are_found_by_label_and_period() -> None:
    year, prior = date(2025, 12, 31), date(2024, 12, 31)
    found = printed_figures(ANNUAL)
    expected = {
        "revenue": (1000e6, 880e6),
        "cost_of_revenue": (600e6, 500e6),
        "gross_profit": (400e6, 380e6),
        "operating_income": (200e6, -30e6),
        "net_income": (150e6, 145e6),
        "operating_cash_flow": (300e6, 280e6),
        "capex": (90e6, 80e6),
    }
    assert found == {
        **{(field, 12, year): values[0] for field, values in expected.items()},
        **{(field, 12, prior): values[1] for field, values in expected.items()},
        ("shareholders_equity", 0, year): 500e6,
        ("shareholders_equity", 0, prior): 450e6,
    }
    end, before = date(2025, 9, 30), date(2024, 9, 30)
    assert printed_figures(QUARTER) == {
        ("revenue", 3, end): 260e6,
        ("revenue", 3, before): 210e6,
        ("revenue", 9, end): 730e6,
        ("revenue", 9, before): 640e6,
        ("operating_cash_flow", 9, end): 210e6,
        ("operating_cash_flow", 9, before): 190e6,
    }


def test_wrong_missing_and_unprinted_figures_are_told_apart() -> None:
    printed = {**printed_figures(QUARTER), **printed_figures(ANNUAL)}
    common = {"ticker": "EX", "cik": "0000000001", "filed_date": date(2026, 2, 1)}
    annual = AnnualFinancialStatement.model_validate(
        common
        | {"fiscal_year": 2025, "period_end": date(2025, 12, 31), "total_debt": 5e6}
        # Net sales instead of total revenue, and no capital expenditure
        | {"revenue": 900e6, "gross_profit": 400e6, "operating_income": 200.1e6}
        | {"net_income": 150e6, "operating_cash_flow": 300e6, "shareholders_equity": 500e6}
    )
    quarters = [
        QuarterlyFinancialStatement.model_validate(
            common
            | {"fiscal_year": 2025, "fiscal_quarter": name, "period_end": end}
            | {"revenue": revenue, "operating_cash_flow": cash}
        )
        for name, end, revenue, cash in (
            ("Q3", date(2025, 9, 30), 260e6, 70e6),
            ("Q4", date(2025, 12, 31), 270e6, 95e6),
        )
    ]
    results = {(r.item, r.period): r for r in compare_statements(printed, [annual], quarters)}
    assert results["revenue", "FY2025"].agrees is False
    assert results["operating_income", "FY2025"].agrees is True  # within rounding
    assert results["capex", "FY2025"] == Comparison("EX", "capex", "FY2025", None, 90e6)
    assert results["total_debt", "FY2025"].agrees is None
    assert results["revenue", "Q3 2025"].agrees is True
    # A fourth quarter is the year less nine months: 1,000 - 730 and 300 - 210
    assert results["revenue", "Q4 2025"].agrees is True
    assert results["operating_cash_flow", "Q4 2025"].source == 90e6
    assert results["operating_cash_flow", "Q4 2025"].agrees is False
    # Without the second quarter's filing a third cannot be derived
    assert results["operating_cash_flow", "Q3 2025"].source is None
    # The oldest quarter of a snapshot takes the nine months from the filings as well
    oldest = compare_statements(printed, [annual], quarters[1:])
    assert [r for r in oldest if r.period == "Q4 2025"] == [
        r for r in results.values() if r.period == "Q4 2025"
    ]

    report = render_source_check("2026-02-02", list(results.values()))
    assert "| EX | 7 of 9 |  |  |" in report
    assert "| EX | revenue | FY2025 | 900,000,000 | 1,000,000,000 |" in report
    assert "| EX | capex | FY2025 | none | 90,000,000 |" in report
    assert "- EX FY2025: total_debt\n- EX Q3 2025: operating_cash_flow\n" in report


def test_prices_and_share_classes() -> None:
    bars = [
        PriceBar(
            trade_date=date(2026, 12, day),
            open=1,
            high=1,
            low=1,
            close=close,
            adj_close=1,
            volume=1,
        )
        for day, close in ((10, 341.43), (11, 338.65), (14, 332.67))
    ]
    closes = {date(2026, 12, 10): 341.43, date(2026, 12, 11): 340.0}
    assert [r.agrees for r in compare_prices("EX", bars, closes)] == [True, False, None]

    cover = """<table><tr><th class="tl"><strong>Cover - USD ($)<br> shares in Thousands, $ in Millions
    </strong></th><th class="th"><div>Oct. 22, 2026</div></th></tr>""" + "".join(
        f"""<tr class="ro"><td class="pl"><a onclick="Show.showAR( this, 'defref_dei_{tag}', window );">x
        </a></td><td class="nump">{value}</td></tr>"""
        for tag, value in (
            ("EntityPublicFloat", "$ 7"),
            ("EntityCommonStockSharesOutstanding", "5,900"),
            ("EntityCommonStockSharesOutstanding", "100"),
        )
    )
    assert shares_on_cover(StatementPage(cover + "</table>")) == 6_000_000
    assert shares_on_cover(ANNUAL[0]) is None


@pytest.mark.parametrize(
    ("day", "rate", "agrees"),
    [(11, 0.0488, True), (11, 0.0487, False), (10, 0.0488, None), (9, 0.0488, None)],
)
def test_risk_free_rate_against_the_treasury(day: int, rate: float, agrees: bool | None) -> None:
    as_of = date(2026, 12, day)
    quote = RiskFreeRateQuote(
        rate=rate,
        as_of_date=as_of,
        provenance=Provenance(source="fred", identifier="fred:DGS10", as_of_date=as_of),
    )
    yields = 'Date,"2 Yr","10 Yr"\n12/11/2026,4.74,4.88\n12/10/2026,4.78,\n'
    result = compare_rate(quote, yields)
    assert result.agrees is agrees
    if agrees:
        assert "| US Treasury |  |  | 1 of 1 |" in render_source_check("2026-12-11", [result])
