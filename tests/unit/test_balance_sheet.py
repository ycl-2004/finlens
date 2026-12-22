"""Total debt and cash from printed balance sheets: which lines count, and how the sheets are read."""

from __future__ import annotations

import csv
import io
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from zipfile import ZipFile

import httpx
import pytest

from finlens.domain.balance_sheet import BalanceSheet, StatementLine, cash_lines, debt_lines
from finlens.domain.schemas import AnnualFinancialStatement
from finlens.providers.screening import iter_companies
from finlens.providers.sec_edgar import (
    SecEdgarProvider,
    TaggedDebt,
    settles_debt,
    tagged_debt,
    with_printed_cash,
    with_printed_debt,
)
from finlens.providers.sec_statements import (
    BALANCE_SHEET_TITLE,
    StatementPage,
    data_set_quarters,
    page_balance_sheet,
    read_balance_sheets,
    statement_pages,
)

pytestmark = pytest.mark.unit

YEAR_END = date(2025, 12, 31)

Row = tuple[str, str, float | None]  # tag ("~" marks the company's own), label, amount


def _sheet(*rows: Row) -> list[StatementLine]:
    return [
        StatementLine(tag.removeprefix("~"), tag.startswith("~"), label, value)
        for tag, label, value in [
            ("AvailableForSaleSecuritiesDebtSecurities", "Debt securities", 50.0),
            ("Assets", "Total assets", 1000.0),
            *rows,
            ("LiabilitiesAndStockholdersEquity", "Total liabilities and equity", 1000.0),
        ]
    ]


@pytest.mark.parametrize(
    ("rows", "total"),
    [
        # Standard tags and the company's own, TSLA
        (
            [
                ("AccountsPayableCurrent", "Accounts payable", 130.0),
                ("~LongTermDebtAndFinanceLeasesCurrent", "Current portion of debt", 16.0),
                ("~LongTermDebtAndFinanceLeasesNoncurrent", "Debt and finance leases", 67.0),
            ],
            83.0,
        ),
        # Car dealers borrow against their stock, TITN
        (
            [
                ("~FloorplanPayable", "Floorplan payable", 553.8),
                ("LongTermDebtNoncurrent", "Long-term debt", 158.6),
            ],
            712.4,
        ),
        # No line says debt
        (
            [
                ("OperatingLeaseLiabilityNoncurrent", "Lease liability (Note 7)", 60.0),
                ("AccruedLiabilitiesCurrent", "Accrued liabilities - Note 3", 9.0),
                ("~AdvancesFromCustomers", "Advances from customers", 1.0),
                ("InterestPayableCurrent", "Accrued interest on convertible notes", 1.0),
                ("CapitalizationLongtermDebtAndEquity", "Total capitalization", 900.0),
            ],
            0.0,
        ),
        # The label wins over a wrong tag: CRMD files its notes as deferred taxes, INTI its
        # operating leases as debt
        (
            [
                ("DeferredTaxLiabilitiesOther", "Convertible senior notes, net of deferred", 144.6),
                ("LongTermDebtAndCapitalLeaseObligations", "Operating lease obligations", 36.9),
            ],
            144.6,
        ),
        # A subtotal is not counted again, and a total replaces lines it knows more about
        (
            [
                ("ShortTermBorrowings", "Short-term borrowings", 13.0),
                ("LongTermDebt", "Long-term debt", 73.0),
                ("DebtLongtermAndShorttermCombinedAmount", "Total borrowings", 86.0),
            ],
            86.0,
        ),
        (
            [
                ("~MortgageNotes", "Mortgage notes payable, net", 82.0),
                ("~MortgagesHeldForSale", "Notes on properties held for sale, trading", 10.0),
                ("~TotalMortgageNotes", "Total mortgage notes payable", 92.0),
            ],
            92.0,
        ),
        # Gross, deduction and net of the same debt, WTRG
        (
            [
                ("DebtInstrumentCarryingAmountNoncurrent", "Long-term debt", 8160.0),
                ("DeferredFinanceCostsNoncurrentNet", "Less: debt issuance costs", 50.0),
                ("LongTermDebtNoncurrent", "Long-term debt, net", 8110.0),
                ("LongTermDebtCurrent", "Current portion of long-term debt", 22.0),
            ],
            8132.0,
        ),
        # "Less" takes the current part out of a figure that includes it
        (
            [
                ("LongTermDebtCurrent", "Current portion of long-term debt", 10.0),
                ("LongTermDebt", "Long-term debt", 100.0),
                ("LongTermDebtCurrent", "Less: current portion of long-term debt", 10.0),
            ],
            100.0,
        ),
        # Amounts that happen to equal the lines above are no subtotal, NOVT
        (
            [
                ("AccountsPayableCurrent", "Accounts payable", 174.1),
                ("LongTermDebtCurrent", "Current portion of long-term debt", 38.3),
                ("LongTermDebtNoncurrent", "Long-term debt", 212.4),
            ],
            250.7,
        ),
        # The current part printed first has nothing to be taken out of yet, DGX
        (
            [
                ("LongTermDebtCurrent", "Less: Current portion of long-term debt", 5.0),
                ("LongTermDebtAndCapitalLeaseObligations", "Long-term debt", 52.0),
            ],
            57.0,
        ),
        # Rounded parts miss a "total" by a little, and it can have a single part
        (
            [
                ("ShortTermBorrowings", "Short-term borrowings", 13.4),
                ("LongTermDebt", "Long-term debt", 73.4),
                ("DebtLongtermAndShorttermCombinedAmount", "Total borrowings", 86.9),
            ],
            86.8,
        ),
        (
            [
                ("~MortgageNotes", "Mortgage notes", 82.0),
                ("LongTermDebt", "Total debt", 82.0),
            ],
            82.0,
        ),
        # Without that word a near miss is a line of its own
        (
            [
                ("~TermLoan", "Term loan", 10.0),
                ("~Revolver", "Revolver", 20.0),
                ("SeniorNotes", "Senior notes", 31.0),
            ],
            61.0,
        ),
        # A net figure after its costs, with or without a minus sign, and an unrelated line between
        (
            [
                ("LineOfCredit", "Credit facility", 50.0),
                ("OtherReceivables", "Receivable from affiliates", 4.0),
                ("UnsecuredDebt", "Unsecured notes", 99.0),
                ("DeferredFinanceCostsNet", "Deferred financing costs", -8.0),
                ("LongTermDebt", "Net borrowings", 141.0),
            ],
            141.0,
        ),
        (
            [
                ("SubordinatedDebt", "Principal amount", 50.0),
                ("UnamortizedDebtIssuanceExpense", "Unamortized debt issuance costs", 3.0),
                ("~SubordinatedDebtNet", "Total subordinated notes less issuance costs", 47.0),
            ],
            47.0,
        ),
        # One line printed twice
        (
            [
                ("LongTermDebt", "Notes of consolidated entities", 30.0),
                ("OtherLiabilities", "Other liabilities", 5.0),
                ("LongTermDebt", "Notes of consolidated entities", 30.0),
            ],
            30.0,
        ),
        # Loans a bank has made are assets, RJF
        (
            [
                ("FinancingReceivableExcludingAccruedInterest", "Loans, net", 597.0),
                ("SeniorNotes", "Senior notes payable", 43.0),
            ],
            43.0,
        ),
        # Names for debt that do not say debt, and what a net figure leaves out
        (
            [
                ("~Participation", "Term participation facility", 3.0),
                ("~FullRecourse", "Full recourse (less deferred financing costs of $4)", 10.0),
                ("~LongTerm", "Long-term debt (includes $9 of deposits)", 70.0),
                ("~Convertible", "Convertible debt and conversion feature (Note 3)", 16.0),
                ("~Feature", "Conversion feature of convertible notes", 2.0),
            ],
            99.0,
        ),
        # Repurchase agreements count only beside a credit or warehouse line
        ([("~Repurchase", "Securities sold under agreements to repurchase", 40.0)], 0.0),
        ([("~Warehouse", "Warehouse lines and loan repurchase facilities", 40.0)], 40.0),
        # More debt than liabilities means a line was misread
        (
            [
                ("LongTermDebt", "Long-term debt", 90.0),
                ("Liabilities", "Total liabilities", 50.0),
            ],
            None,
        ),
        # A printed debt line without its amount leaves the total open
        ([("LongTermDebt", "Debt, net", None)], None),
    ],
)
def test_debt_lines_add_up_what_the_sheet_prints(rows: Sequence[Row], total: float | None) -> None:
    lines = debt_lines(_sheet(*rows))
    if total is None:
        assert lines is None
    else:
        assert lines is not None
        assert sum(line.value or 0.0 for line in lines) == pytest.approx(total)


@pytest.mark.parametrize(
    ("rows", "total"),
    [
        ([("Cash", "Cash and cash equivalents", 10.6)], 10.6),
        # NVDA files its securities under a tag of its own
        (
            [("Cash", "Cash and cash equivalents", 10.6), ("~Sec", "Marketable securities", 52.0)],
            62.6,
        ),
        # KO prints two lines of them, and their total
        (
            [
                ("Cash", "Cash and cash equivalents", 10.3),
                ("OtherShortTermInvestments", "Short-term investments", 3.6),
                ("Sum", "Total cash, cash equivalents and short-term investments", 13.9),
                ("MarketableSecurities", "Marketable securities", 1.9),
                ("Receivables", "Trade accounts receivable", 3.5),
            ],
            15.8,
        ),
        # The total comes after a single line whose label does not repeat it
        (
            [("Cash", "Cash and cash equivalents", 256.8), ("Sum", "Total cash", 256.9)],
            256.8,
        ),
        # Money of customers, tied-up money, and a debt security that is a loan
        (
            [
                ("Cash", "Cash and cash equivalents", 5.0),
                ("Restricted", "Restricted cash", 1.0),
                ("~Users", "Cash reserved for users", 2.0),
                ("~Margin", "Cash and cash equivalent margin deposits", 76.0),
                ("~Loans", "Held for investment (net of allowances)", 7.0),
                ("Accrued", "Accrued investment income", 0.4),
            ],
            5.0,
        ),
        # A utility prints its long-term investments first
        ([("Other", "Other investments", 119.0), ("Cash", "Cash", 110.0)], 110.0),
        ([("Receivables", "Accounts receivable", 5.0)], None),
        ([("Cash", "Cash", None)], None),
    ],
)
def test_cash_lines_add_up_cash_and_short_term_investments(
    rows: list[Row], total: float | None
) -> None:
    current = [StatementLine(tag, False, label, value) for tag, label, value in rows]
    sheet = [*current, StatementLine("AssetsCurrent", False, "Total current assets", 500.0)]
    lines = cash_lines([*sheet, StatementLine("LongTermInvestments", False, "Investments", 9.0)])
    assert (lines and sum(line.value or 0.0 for line in lines)) == (total and pytest.approx(total))
    assert cash_lines(current) is None  # nothing says where current assets end


@pytest.mark.parametrize(
    ("tagged", "printed", "expected", "source"),
    [
        (10.6, 62.6, 62.6, "Cash+Securities"),
        (None, 62.6, 62.6, "Cash+Securities"),
        (62.6, 62.6, 62.6, "tagged"),
        (70.0, 62.6, 70.0, "tagged"),  # a part folded into another line, RTX
    ],
)
def test_printed_cash_only_adds_to_the_tagged_figure(
    tagged: float | None, printed: float, expected: float, source: str
) -> None:
    lines = [
        StatementLine("Cash", False, "Cash", 10.6),
        StatementLine("Securities", True, "Marketable securities", printed - 10.6),
        StatementLine("AssetsCurrent", False, "Total current assets", 500.0),
    ]
    statement = _statement(None).model_copy(
        update={
            "cash_and_equivalents": tagged,
            "source_tags": {"cash_and_equivalents": "tagged"},
        }
    )
    read = with_printed_cash(statement, BalanceSheet(YEAR_END, lines))
    assert read.cash_and_equivalents == pytest.approx(expected)
    assert read.source_tags["cash_and_equivalents"] == source
    assert with_printed_cash(statement, BalanceSheet(date(2024, 12, 31), lines)) == statement


def test_a_sheet_without_total_assets_settles_nothing() -> None:
    assert debt_lines([StatementLine("LongTermDebt", False, "Debt", 5.0)]) is None


def _statement(
    total_debt: float | None, current_liabilities: float = 200.0
) -> AnnualFinancialStatement:
    return AnnualFinancialStatement(
        ticker="TEST",
        cik="0000000001",
        fiscal_year=2025,
        period_end=YEAR_END,
        filed_date=date(2026, 2, 1),
        total_debt=total_debt,
        current_liabilities=current_liabilities,
        source_tags={} if total_debt is None else {"total_debt": "tagged"},
    )


def _payload(**tags: float) -> dict[str, object]:
    """A `companyfacts` payload whose one 10-K files these year-end amounts."""
    return {
        "facts": {
            "us-gaap": {
                tag: {
                    "units": {
                        "USD": [
                            {
                                "end": YEAR_END.isoformat(),
                                "val": value,
                                "form": "10-K",
                                "fp": "FY",
                                "fy": 2025,
                                "filed": "2026-02-01",
                                "accn": "0000000001-26-000001",
                            }
                        ]
                    }
                }
                for tag, value in tags.items()
            }
        }
    }


@pytest.mark.parametrize(
    ("rows", "tagged", "filed", "total", "source"),
    [
        # The sheet knows the company's own tags
        (
            [("ShortTermBorrowings", "Borrowings", 138.0), ("~LongTerm", "Term loans", 501.0)],
            None,
            {"ShortTermBorrowings": 138.0},
            639.0,
            "ShortTermBorrowings+LongTerm",
        ),
        # No debt printed and none tagged: zero, not unknown
        ([], None, {}, 0.0, "BalanceSheetWithoutDebt"),
        # No debt printed, but a tag shows some: still unknown
        ([], None, {"ShortTermBorrowings": 63.0}, None, None),
        ([], 12.0, {"LongTermDebt": 12.0}, 12.0, "tagged"),
        # The part due within a year sits inside accrued liabilities, AMZN
        (
            [("LongTermDebtNoncurrent", "Long-term debt", 656.0)],
            688.0,
            {"LongTermDebtNoncurrent": 656.0, "LongTermDebtCurrent": 32.0},
            688.0,
            "tagged",
        ),
        # More than all current liabilities cannot be a hidden current part, NEOG
        (
            [("LongTermDebtNoncurrent", "Non-current debt", 794.0)],
            1594.0,
            {"LongTermDebtNoncurrent": 794.0},
            794.0,
            "LongTermDebtNoncurrent",
        ),
        ([("LongTermDebt", "Debt, net", None)], 7.0, {}, 7.0, "tagged"),
        # The data sets turned the sign of one line, RRC
        (
            [("LongTermLineOfCredit", "Bank debt", -106.7), ("SeniorNotes", "Notes", 1091.6)],
            1198.3,
            {"LongTermLineOfCredit": 106.7, "SeniorNotes": 1091.6},
            1198.3,
            "tagged",
        ),
        # An amount is unknown, and the rest is more than the tagged total already
        (
            [("LongTermDebt", "Debt, net", None), ("NotesPayable", "Notes payable", 8.7)],
            0.6,
            {"LongTermDebt": 0.6},
            None,
            None,
        ),
    ],
)
def test_printed_debt_replaces_the_tagged_total_where_it_settles_it(
    rows: list[Row],
    tagged: float | None,
    filed: dict[str, float],
    total: float | None,
    source: str | None,
) -> None:
    # The data sets round a fiscal year end to the month end
    sheet = BalanceSheet(date(2026, 1, 3), _sheet(*rows))
    tags = tagged_debt(_payload(**filed), YEAR_END)
    statement = with_printed_debt(_statement(tagged), sheet, tags)
    assert statement.total_debt == total
    assert statement.source_tags.get("total_debt") == source


def test_a_sheet_of_another_year_is_ignored() -> None:
    sheet = BalanceSheet(date(2024, 12, 31), _sheet(("LongTermDebt", "Debt", 5.0)))
    assert not settles_debt(sheet, _statement(7.0))
    assert with_printed_debt(_statement(7.0), sheet, TaggedDebt(None, [])).total_debt == 7.0


def _page_row(element: str, label: str, *cells: str, kind: str = "ro") -> str:
    link = (
        f"""<a class="a" onclick="Show.showAR( this, 'defref_{element}', window );">{label}</a>"""
    )
    values = "".join(
        f'<td class="{"nump" if cell.strip() else "text"}">{cell or "&#160;"}<span></span></td>'
        for cell in cells
    )
    return f'<tr class="{kind}"><td class="pl">{link}</td><td class="fn"><sup>[1]</sup></td>{values}</tr>'


PAGE = f"""<html><body><table class="report">
<tr><th class="tl" colspan="2"><div><strong>Balance Sheets - USD ($)<br> $ in Thousands</strong></div>
</th><th class="th"><div>Dec. 31, 2025</div></th><th class="th"><div>Dec. 31, 2024</div></th></tr>
{_page_row("us-gaap_AssetsAbstract", "<strong>Assets</strong>", "", "")}
{_page_row("us-gaap_Assets", "Total assets", "$ 2,885,888", "2,832,105")}
{_page_row("us-gaap_LongTermDebtCurrent", "Current portion of debt", "", "20,896")}
{_page_row("abc_TermLoans", "Term loans", "1,000", "900")}
{_page_row("us-gaap_StockholdersEquity", "Total deficit", "(277,328)", "1")}
{_page_row("us-gaap_LiabilitiesAndStockholdersEquity", "Total", "2,885,888", "2,832,105")}
{_page_row("us-gaap_DebtTypeAxis=abc_VehicleMember", "Vehicle debt", "", "", kind="rh")}
{_page_row("us-gaap_LongTermDebt", "Debt, net", "400,000", "1")}
{_page_row("us-gaap_DebtTypeAxis=abc_OtherMember", "Other debt", "", "", kind="rh")}
{_page_row("us-gaap_LongTermDebt", "Debt, net", "$ 66,136", "2")}
{_page_row("us-gaap_LongTermDebt", "The same debt under another label", "$ 66,136", "2")}
{_page_row("dei_LegalEntityAxis=abc_UtilityMember", "Subsidiary", "", "", kind="rh")}
{_page_row("us-gaap_LongTermDebtNoncurrent", "Long-term debt", "20,651", "1")}
{_page_row("us-gaap_Assets", "Total assets", "5", "5")}
</table><table class="authRefData"><tr><td class="pl">Definition</td></tr></table></body></html>"""


def test_statement_page_reads_scale_signs_and_lines_printed_in_parts() -> None:
    page = StatementPage(PAGE)
    assert page.columns == [YEAR_END, date(2024, 12, 31)]
    sheet = page_balance_sheet(page, YEAR_END)
    assert sheet is not None
    assert {line.tag: line.value for line in sheet.lines} == {
        "Assets": 2_885_888e3,
        "LongTermDebt": 466_136e3,
        "LongTermDebtCurrent": 0.0,
        "TermLoans": 1_000e3,
        "StockholdersEquity": -277_328e3,
        "LiabilitiesAndStockholdersEquity": 2_885_888e3,
    }
    lines = debt_lines(sheet.lines)
    assert lines is not None
    assert [(line.tag, line.custom) for line in lines] == [
        ("LongTermDebt", False),
        ("TermLoans", True),
    ]
    assert page_balance_sheet(page, date(2023, 12, 31)) is None


SUMMARY = """<?xml version="1.0"?><FilingSummary><MyReports>
<Report><ShortName>Cover</ShortName><HtmlFileName>R1.htm</HtmlFileName><MenuCategory>Cover</MenuCategory></Report>
<Report><ShortName>Statements of Income</ShortName><HtmlFileName>R2.htm</HtmlFileName><MenuCategory>Statements</MenuCategory></Report>
<Report><ShortName>Balance Sheets</ShortName><HtmlFileName>R3.htm</HtmlFileName><MenuCategory>Statements</MenuCategory></Report>
<Report><ShortName>Balance Sheets (Parenthetical)</ShortName><HtmlFileName>R4.htm</HtmlFileName><MenuCategory>Statements</MenuCategory></Report>
<Report><ShortName>Statements of Condition</ShortName><HtmlFileName>R5.htm</HtmlFileName><MenuCategory>Statements</MenuCategory></Report>
<Report><ShortName>Statement of Assets and Liabilities</ShortName><HtmlFileName>R6.htm</HtmlFileName><MenuCategory>Statements</MenuCategory></Report>
<Report><ShortName>All Reports</ShortName><MenuCategory>Statements</MenuCategory></Report>
</MyReports></FilingSummary>"""


def test_filing_summary_names_the_balance_sheet_pages() -> None:
    assert statement_pages(SUMMARY, BALANCE_SHEET_TITLE) == ["R3.htm", "R5.htm", "R6.htm"]


@pytest.mark.parametrize("archive_status", [200, 404])
async def test_company_statements_take_debt_from_the_newest_10k(archive_status: int) -> None:
    tags = {"LongTermDebt": 9.0, "Assets": 1.0}
    requested = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("company_tickers.json"):
            return httpx.Response(200, json={"0": {"cik_str": 1, "ticker": "TEST", "title": "T"}})
        if "companyfacts" in path:
            return httpx.Response(200, json=_payload(**tags))
        requested.append(path)
        text = SUMMARY if path.endswith("FilingSummary.xml") else PAGE
        return httpx.Response(archive_status, text=text)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        sec = SecEdgarProvider(user_agent="FinLens test", rate_limit_rps=1000, client=client)
        _, annuals, _ = await sec.fetch_all_statements("TEST")

    folder = "/Archives/edgar/data/1/000000000126000001/"
    if archive_status == 200:
        assert requested == [folder + "FilingSummary.xml", folder + "R3.htm"]
        assert annuals[-1].total_debt == 467_136e3
        assert annuals[-1].source_tags["total_debt"] == "LongTermDebt+TermLoans"
    else:  # the tagged figure stands when the archive does not answer
        assert requested == [folder + "FilingSummary.xml"]
        assert annuals[-1].total_debt == 9.0
        assert annuals[-1].source_tags["total_debt"] == "LongTermDebt"


async def test_cash_the_tags_miss_is_read_from_the_filings_of_the_year_and_the_quarters_since() -> (
    None
):
    """NVDA tags its cash alone: its securities stand under a tag of its own."""

    def filed(form: str, end: str, accession: str, **flow: object) -> dict[str, object]:
        fp = "FY" if form == "10-K" else "Q1"
        return {"end": end, "form": form, "fp": fp, "filed": end, "accn": accession, **flow}

    year, quarter = "0000000001-26-000001", "0000000001-26-000002"
    balances = [filed("10-K", "2025-12-31", year), filed("10-Q", "2026-03-31", quarter)]
    flows = [
        {**filed("10-K", "2025-12-31", year, start="2025-01-01"), "val": 100.0},
        {**filed("10-Q", "2025-09-30", quarter, start="2025-07-01"), "val": 25.0},
        {**filed("10-Q", "2026-03-31", quarter, start="2026-01-01"), "val": 30.0},
    ]
    gaap = {
        "Assets": {"units": {"USD": [{**row, "val": 900.0} for row in balances]}},
        "CashAndCashEquivalentsAtCarryingValue": {
            "units": {"USD": [{**row, "val": 10.0} for row in balances]}
        },
        "Revenues": {"units": {"USD": flows}},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("company_tickers.json"):
            return httpx.Response(200, json={"0": {"cik_str": 1, "ticker": "TEST", "title": "T"}})
        if "companyfacts" in path:
            return httpx.Response(200, json={"facts": {"us-gaap": gaap}})
        if path.endswith("FilingSummary.xml"):
            return httpx.Response(200, text=SUMMARY)
        day, securities = ("Dec. 31, 2025", "52")
        if quarter.replace("-", "") in path:
            day, securities = ("Mar. 31, 2026", "68")
        rows = [
            ("us-gaap_CashAndCashEquivalentsAtCarryingValue", "Cash and cash equivalents", "10"),
            ("abc_MarketableSecurities", "Marketable securities", securities),
            ("us-gaap_AssetsCurrent", "Total current assets", "500"),
            ("us-gaap_Assets", "Total assets", "900"),
        ]
        page = (
            '<html><body><table class="report"><tr><th class="tl"><strong>Balance Sheets - USD '
            f'($)</strong></th><th class="th"><div>{day}</div></th></tr>'
            + "".join(_page_row(*row) for row in rows)
            + "</table></body></html>"
        )
        return httpx.Response(200, text=page)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        sec = SecEdgarProvider(user_agent="FinLens test", rate_limit_rps=1000, client=client)
        _, annuals, quarters = await sec.fetch_all_statements("TEST")
    assert annuals[-1].cash_and_equivalents == 62.0
    assert [(q.period_end.isoformat(), q.cash_and_equivalents) for q in quarters][-1] == (
        "2026-03-31",
        78.0,
    )
    assert quarters[0].cash_and_equivalents is None


def _tsv(rows: list[dict[str, str]]) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, rows[0], delimiter="\t", lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def write_data_set(
    path: Path, *, cik: str, form: str, period: str, filed: str, lines: Sequence[Row]
) -> None:
    """One filing in the layout of SEC's Financial Statement Data Sets."""
    filing = f"{cik.zfill(10)}-26-{filed}"
    pre, num = [], []
    for number, (tag, label, value) in enumerate(lines):
        name, version = tag.removeprefix("~"), filing if tag.startswith("~") else "us-gaap/2025"
        pre.append(
            {"adsh": filing, "report": "2", "line": str(number), "stmt": "BS", "inpth": "0"}
            | {"tag": name, "version": version, "plabel": label, "negating": "0"}
        )
        fact = {"adsh": filing, "tag": name, "version": version, "qtrs": "0", "uom": "USD"}
        fact |= {"ddate": period, "segments": "", "coreg": "", "value": ""}
        if value is None:  # filed only by type of lender
            num.append(fact | {"segments": "DebtType=Vehicle;", "value": "7"})
        else:
            num.append(fact | {"value": f"{value:.4f}" if value else ""})
            num.append(fact | {"ddate": "20201231", "value": "1"})
    with ZipFile(path, "w") as archive:
        submission = {"adsh": filing, "cik": cik, "form": form, "period": period, "filed": filed}
        archive.writestr("sub.txt", _tsv([submission]))
        archive.writestr("pre.txt", _tsv(pre))
        archive.writestr("num.txt", _tsv(num))


def test_data_sets_keep_the_newest_10k_of_each_company(tmp_path: Path) -> None:
    old: list[Row] = [("Assets", "Total assets", 5.0)]
    new: list[Row] = [
        ("Assets", "Total assets", 9.0),
        ("~TermLoan", "Term loan", 3.0),
        ("LongTermDebt", "Debt", None),
        ("NotesPayable", "Notes payable", 0.0),
    ]
    filings = [
        ("2025q4.zip", "10-K", "20241231", "20251101", old),
        ("2026q1.zip", "10-K", "20251231", "20260201", new),
        ("2026q2.zip", "10-Q", "20260331", "20260501", old),
    ]
    for name, form, period, filed, lines in filings:
        write_data_set(tmp_path / name, cik="1", form=form, period=period, filed=filed, lines=lines)
    sheets = read_balance_sheets(sorted(tmp_path.iterdir()))
    assert list(sheets) == ["0000000001"]
    assert sheets["0000000001"] == BalanceSheet(
        YEAR_END,
        [
            StatementLine("Assets", False, "Total assets", 9.0),
            StatementLine("TermLoan", True, "Term loan", 3.0),
            StatementLine("LongTermDebt", False, "Debt", None),
            StatementLine("NotesPayable", False, "Notes payable", 0.0),
        ],
    )


def test_bulk_import_takes_debt_from_the_data_sets(
    screening_files: Path, caplog: pytest.LogCaptureFixture
) -> None:
    as_of = date(2025, 3, 1)
    tagged = next(iter_companies(screening_files, as_of)).metric_details["debt_to_equity"]
    assert "No SEC statement data sets" in caplog.text
    caplog.clear()
    write_data_set(
        screening_files / "2025q1.zip",
        cik="1045810",
        form="10-K",
        period="20250131",  # NVIDIA's year ended on the 26th
        filed="20250226",
        lines=[("Assets", "Total assets", 111_601e6), ("~TermLoan", "Term loan", 79_327e6)],
    )
    printed = next(iter_companies(screening_files, as_of)).metric_details["debt_to_equity"]
    assert not caplog.text
    assert printed.value == 1.0  # equity is 79,327 million
    assert tagged.value != printed.value


@pytest.mark.parametrize("data_set", ["none", "open", "settled"])
def test_bulk_import_reads_the_10k_when_the_data_sets_do_not_settle_debt(
    screening_files: Path, data_set: str
) -> None:
    if data_set != "none":
        amount = 79_327e6 if data_set == "settled" else None
        write_data_set(
            screening_files / "2025q1.zip",
            cik="1045810",
            form="10-K",
            period="20250131",
            filed="20250226",
            lines=[("Assets", "Total assets", 111_601e6), ("~TermLoan", "Term loan", amount)],
        )
    page = PAGE.replace("Dec. 31, 2025", "Jan. 26, 2025").replace("Thousands", "Millions")
    requested = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(request.url.path.rsplit("/", 1)[1])
        return httpx.Response(200, text=SUMMARY if requested[-1].endswith(".xml") else page)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    sec = SecEdgarProvider(user_agent="FinLens test", rate_limit_rps=1000, client=client)
    companies = list(iter_companies(screening_files, date(2025, 3, 1), sec))
    assert sorted(company.ticker for company in companies) == ["NV", "NVB", "NVDA", "XYZ"]
    nvidia = next(company for company in companies if company.ticker == "NVDA")
    ratio = nvidia.metric_details["debt_to_equity"].value
    if data_set == "settled":
        assert not requested
        assert ratio == 1.0
    else:
        assert requested == ["FilingSummary.xml", "R3.htm"]
        assert ratio == pytest.approx(467_136 / 79_327, abs=1e-4)


def test_data_set_quarters_count_back_from_the_last_completed_one() -> None:
    assert list(data_set_quarters(date(2026, 2, 3), 3)) == [(2025, 4), (2025, 3), (2025, 2)]
    assert next(data_set_quarters(date(2026, 12, 15), 1)) == (2026, 3)
