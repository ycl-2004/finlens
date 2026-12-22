"""Async SEC EDGAR XBRL provider with fair-access rate limiting and GAAP tag normalization."""

from __future__ import annotations

import asyncio
import itertools
import logging
import math
import re
import threading
import time
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, date, datetime
from email.utils import parsedate_to_datetime
from typing import Any, Literal, NamedTuple
from xml.etree import ElementTree

import httpx

from finlens.domain.balance_sheet import TOTAL_ASSETS_TAG, BalanceSheet, cash_lines, debt_lines
from finlens.domain.ratios import MAX_QUARTER_DAYS, MIN_QUARTER_DAYS
from finlens.domain.schemas import (
    AnnualFinancialStatement,
    CompanyIdentity,
    FinancialStatement,
    QuarterlyFinancialStatement,
)
from finlens.domain.splits import (
    SplitEvent,
    detect_stock_splits,
    format_split_factor,
    split_multiplier,
)
from finlens.domain.tickers import canonical_ticker
from finlens.providers.sec_statements import (
    ANNUAL_FORMS,
    BALANCE_SHEET_TITLE,
    SEC_ARCHIVE_URL,
    StatementPage,
    page_balance_sheet,
    statement_pages,
)

logger = logging.getLogger(__name__)

SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SEC_COMPANYFACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"

_CONTRACT_REVENUE_TAG = "RevenueFromContractWithCustomerExcludingAssessedTax"
_TOTAL_REVENUE_TAG = "Revenues"
_GOODS_COST_TAG = "CostOfGoodsAndServicesSold"
_TOTAL_COST_TAG = "CostOfRevenue"
# Cash only where the company reports current assets: insurers file their bonds under these too
_CURRENT_SECURITIES_TAGS = (
    "DebtSecuritiesAvailableForSaleExcludingAccruedInterestCurrent",
    "DebtSecuritiesCurrent",
    "OtherShortTermInvestments",
    "HeldToMaturitySecuritiesCurrent",
    "DebtSecuritiesHeldToMaturityAmortizedCostAfterAllowanceForCreditLossCurrent",
)

# Ordered US-GAAP fallback chains: (field_name, expected_unit, is_flow_metric, tag_priority_list)
_GAAP_TAG_SPECS: tuple[tuple[str, str, bool, tuple[str, ...]], ...] = (
    (
        "revenue",
        "USD",
        True,
        (
            _CONTRACT_REVENUE_TAG,
            _TOTAL_REVENUE_TAG,
            "SalesRevenueNet",
            "RevenueFromContractWithCustomerIncludingAssessedTax",
            "RevenuesNetOfInterestExpense",  # banks and brokers
        ),
    ),
    ("gross_profit", "USD", True, ("GrossProfit",)),
    ("operating_income", "USD", True, ("OperatingIncomeLoss",)),
    ("net_income", "USD", True, ("NetIncomeLoss", "ProfitLoss")),
    (
        "operating_cash_flow",
        "USD",
        True,
        (
            "NetCashProvidedByUsedInOperatingActivities",
            "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
        ),
    ),
    (
        "capex",
        "USD",
        True,
        (
            "PaymentsToAcquirePropertyPlantAndEquipment",
            "PaymentsToAcquireProductiveAssets",
        ),
    ),
    ("total_assets", "USD", False, ("Assets",)),
    ("total_liabilities", "USD", False, ("Liabilities",)),
    (
        "shareholders_equity",
        "USD",
        False,
        (
            "StockholdersEquity",
            "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
        ),
    ),
    (
        "cash_and_equivalents",
        "USD",
        False,
        (
            "CashCashEquivalentsAndShortTermInvestments",
            "CashAndCashEquivalentsAtCarryingValue",
        ),
    ),
    (
        "short_term_investments",
        "USD",
        False,
        (
            "MarketableSecuritiesCurrent",
            "ShortTermInvestments",
            "AvailableForSaleSecuritiesDebtSecuritiesCurrent",
            *_CURRENT_SECURITIES_TAGS,
        ),
    ),
    (
        "diluted_shares",
        "shares",
        True,
        (
            "WeightedAverageNumberOfDilutedSharesOutstanding",
            "WeightedAverageNumberOfShareOutstandingBasicAndDiluted",
        ),
    ),
    (
        "eps_diluted",
        "USD/shares",
        True,
        (
            "EarningsPerShareDiluted",
            "EarningsPerShareBasicAndDiluted",
        ),
    ),
    (
        "cost_of_revenue",
        "USD",
        True,
        (
            _GOODS_COST_TAG,
            _TOTAL_COST_TAG,
            "CostOfGoodsSold",
        ),
    ),
    (
        "interest_expense",
        "USD",
        True,
        (
            "InterestExpense",
            "InterestExpenseDebt",
            "InterestExpenseNonoperating",
        ),
    ),
    ("current_assets", "USD", False, ("AssetsCurrent",)),
    ("current_liabilities", "USD", False, ("LiabilitiesCurrent",)),
    (
        "share_based_compensation",
        "USD",
        True,
        (
            "ShareBasedCompensation",
            "AllocatedShareBasedCompensationExpense",
        ),
    ),
    (
        "rd_expense",
        "USD",
        True,
        ("ResearchAndDevelopmentExpense",),
    ),
)


def _parse_iso_date(raw: Any) -> date | None:
    if not isinstance(raw, str) or len(raw) < 10:
        return None
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        return None


def _is_full_year_fact(item: dict[str, Any], *, is_flow: bool) -> bool:
    form = str(item.get("form", ""))
    if form not in ANNUAL_FORMS:
        return False

    end_dt = _parse_iso_date(item.get("end"))
    if end_dt is None:
        return False

    if not is_flow:
        # Balance sheet instant fact filed on a 10-K
        return str(item.get("fp", "")) in {"FY", ""}

    start_dt = _parse_iso_date(item.get("start"))
    if start_dt is not None:
        duration_days = (end_dt - start_dt).days
        return 330 <= duration_days <= 390

    return str(item.get("fp", "")) == "FY"


def _fiscal_period_anchor(end_dt: date) -> tuple[int, int]:
    """(year, month) a period end belongs to.

    52/53-week fiscal periods ending Jan 1-7 belong to the prior December, so annual labels and
    quarterly fiscal-year inference share one calendar.
    """
    if end_dt.month == 1 and end_dt.day <= 7:
        return end_dt.year - 1, 12
    return end_dt.year, end_dt.month


def _fiscal_year_from_fact(item: dict[str, Any]) -> int | None:
    end_dt = _parse_iso_date(item.get("end"))
    if end_dt is not None:
        return _fiscal_period_anchor(end_dt)[0]
    fy = item.get("fy")
    if isinstance(fy, int):
        return fy
    return None


def _fiscal_label_shift(us_gaap: dict[str, Any]) -> int:
    """-1 for a company that names a fiscal year after the year before the one it ends in, else 0.

    `HD` calls the year to 2026-02-01 fiscal 2025, `NVDA` the one to 2026-01-25 fiscal 2026. SEC
    repeats the company's own label in `fy`, but there it is the label of the filing: only the
    first report of a date speaks of its year. Single labels are wrong at some companies, so the
    10-Ks of the last five years decide together. Where they are divided (`CRWD`, `CNM`), the
    10-Qs do, which alone would not be enough: some carry the calendar year (`CRVL`).
    """
    first_reports: dict[str, dict[date, tuple[str, int]]] = {"10-K": {}, "10-Q": {}}
    for item in us_gaap.get(TOTAL_ASSETS_TAG, {}).get("units", {}).get("USD", []):
        end, label = _parse_iso_date(item.get("end")), item.get("fy")
        reports = first_reports.get(str(item.get("form")))
        if reports is None or end is None or not isinstance(label, int):
            continue
        report = (str(item.get("filed")), label)
        reports[end] = min(reports.get(end, report), report)
    annual, quarterly = first_reports["10-K"], first_reports["10-Q"]
    years = list(itertools.pairwise([date.min, *sorted(annual)][-6:]))
    if not years:
        return 0

    def is_behind(label: int, year_end: date) -> bool:
        return label == _fiscal_period_anchor(year_end)[0] - 1

    votes = [is_behind(annual[year_end][1], year_end) for _, year_end in years]
    if min(votes.count(True), votes.count(False)) > 1 or votes.count(True) * 2 == len(votes):
        votes = [
            is_behind(label, year_end)
            for last_year_end, year_end in years
            for end, (_, label) in quarterly.items()
            if last_year_end < end < year_end
        ]
    return -1 if votes.count(True) * 2 > len(votes) else 0


_PERIODIC_FORMS = ANNUAL_FORMS | {"10-Q", "10-Q/A"}

# Total debt from standard tags alone, for dates without a printed balance sheet at hand. It is
# added up from the tags of one filing. Each group lists alternatives.
_LEASE_DEBT_TAG = "LongTermDebtAndCapitalLeaseObligations"
_NONCURRENT_DEBT_TAGS = ("LongTermDebtNoncurrent", _LEASE_DEBT_TAG)
# Long-term debt including the part due within a year
_LONG_TERM_DEBT_TAGS = (
    "LongTermDebt",
    "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities",
)
_LEASE_DEBT_DUE_TAG = "LongTermDebtAndCapitalLeaseObligationsCurrent"
_LONG_TERM_DEBT_DUE_TAGS = ("LongTermDebtCurrent", _LEASE_DEBT_DUE_TAG)
_CURRENT_DEBT_TAG = "DebtCurrent"
# Borrowings that are never a part of long-term debt
_BORROWING_TAGS = ("ShortTermBorrowings", "CommercialPaper", "OtherShortTermBorrowings")
_SHORT_TERM_DEBT_TAGS = (
    *_BORROWING_TAGS,
    "NotesPayableCurrent",
    "LinesOfCreditCurrent",
    "ShortTermBankLoansAndNotesPayable",
    "LoansPayableCurrent",
)
_COMBINED_DEBT_TAGS = ("DebtLongtermAndShorttermCombinedAmount", "DebtAndCapitalLeaseObligations")
_DEBT_TAGS = (
    *_NONCURRENT_DEBT_TAGS,
    *_LONG_TERM_DEBT_TAGS,
    *_LONG_TERM_DEBT_DUE_TAGS,
    _CURRENT_DEBT_TAG,
    *_SHORT_TERM_DEBT_TAGS,
    *_COMBINED_DEBT_TAGS,
)


def _total_debt(filed: dict[str, float]) -> tuple[float, str] | None:
    """Total debt on one balance sheet and the tags it adds up, from its debt tags.

    None without a long-term figure: short-term debt alone would pass for the total.
    """

    def first(tags: tuple[str, ...]) -> str | None:
        return next((tag for tag in tags if tag in filed), None)

    due_tag = max(
        (tag for tag in _LONG_TERM_DEBT_DUE_TAGS if tag in filed),
        key=lambda tag: filed[tag],
        default=None,
    )
    due = filed[due_tag] if due_tag else 0.0

    def same_line(short_tag: str) -> bool:
        """One balance sheet line filed as both short-term debt and long-term debt due."""
        return due_tag is not None and math.isclose(filed[short_tag], due, rel_tol=0.02)

    noncurrent_tag = first(_NONCURRENT_DEBT_TAGS)
    if due_tag == _LEASE_DEBT_DUE_TAG and _LEASE_DEBT_TAG in filed:
        noncurrent_tag = _LEASE_DEBT_TAG  # both halves with leases, or neither
    if noncurrent_tag:
        tags = [noncurrent_tag]
        short_tag = first(_SHORT_TERM_DEBT_TAGS)
        if filed.get(_CURRENT_DEBT_TAG, -math.inf) >= due:
            tags.append(_CURRENT_DEBT_TAG)
        elif due_tag and (_CURRENT_DEBT_TAG in filed or not short_tag or same_line(short_tag)):
            tags.append(due_tag)
        else:
            tags.extend(tag for tag in (due_tag, short_tag) if tag)
        return sum(filed[tag] for tag in tags), "+".join(tags)

    if long_term_tag := first(_LONG_TERM_DEBT_TAGS):
        total = filed[long_term_tag]
        if due_tag and _CURRENT_DEBT_TAG in filed:
            if filed[_CURRENT_DEBT_TAG] <= due:
                return total, long_term_tag
            source = f"{long_term_tag}+{_CURRENT_DEBT_TAG}-{due_tag}"
            return total + filed[_CURRENT_DEBT_TAG] - due, source
        borrowing_tag = first(_BORROWING_TAGS)
        if borrowing_tag is None or same_line(borrowing_tag):
            return total, long_term_tag
        return total + filed[borrowing_tag], f"{long_term_tag}+{borrowing_tag}"

    combined_tag = next((tag for tag in _COMBINED_DEBT_TAGS if filed.get(tag)), None)
    return (filed[combined_tag], combined_tag) if combined_tag else None


def _filed_debt_tags(
    us_gaap: dict[str, Any], forms: frozenset[str] = ANNUAL_FORMS
) -> dict[date, list[dict[str, float]]]:
    """Debt tags per period end, one dict per filing, newest filing first."""
    filings: dict[date, dict[tuple[date, str], dict[str, float]]] = {}
    for tag in _DEBT_TAGS:
        for item in us_gaap.get(tag, {}).get("units", {}).get("USD", []):
            end, filed_on, val = (
                _parse_iso_date(item.get("end")),
                _parse_iso_date(item.get("filed")),
                item.get("val"),
            )
            if item.get("form") not in forms or end is None or filed_on is None:
                continue
            if isinstance(val, int | float):
                filing = filings.setdefault(end, {}).setdefault(
                    (filed_on, str(item.get("accn", ""))), {}
                )
                filing[tag] = float(val)
    return {
        end: [by_filing[key] for key in sorted(by_filing, reverse=True)]
        for end, by_filing in filings.items()
    }


def _total_debt_by_date(
    us_gaap: dict[str, Any], forms: frozenset[str] = ANNUAL_FORMS
) -> dict[date, tuple[float, str]]:
    """Total debt per balance sheet date, every part of it from the newest filing that has one."""
    totals = {
        end: next(filter(None, map(_total_debt, filings)), None)
        for end, filings in _filed_debt_tags(us_gaap, forms).items()
    }
    return {end: total for end, total in totals.items() if total is not None}


class TaggedDebt(NamedTuple):
    """What `companyfacts` says about the debt at one fiscal year end."""

    accession: str | None  # the newest 10-K that reports this date
    filings: list[dict[str, float]]  # the debt tags of each filing, newest first


def _newest_report(
    us_gaap: dict[str, Any], period_end: date, forms: frozenset[str] = ANNUAL_FORMS
) -> str | None:
    """Accession number of the newest filing that reports this balance sheet date."""
    reports = [
        (str(item.get("filed")), str(item["accn"]))
        for item in us_gaap.get(TOTAL_ASSETS_TAG, {}).get("units", {}).get("USD", [])
        if item.get("form") in forms
        and item.get("end") == period_end.isoformat()
        and item.get("accn")
    ]
    return max(reports)[1] if reports else None


def tagged_debt(payload: dict[str, Any], period_end: date) -> TaggedDebt:
    us_gaap = payload.get("facts", {}).get("us-gaap", {})
    return TaggedDebt(
        _newest_report(us_gaap, period_end), _filed_debt_tags(us_gaap).get(period_end, [])
    )


def _is_same_date(sheet: BalanceSheet, statement: FinancialStatement) -> bool:
    # SEC's data sets round the date to the nearest month end
    return abs((sheet.period_end - statement.period_end).days) <= 15


def settles_debt(sheet: BalanceSheet | None, statement: AnnualFinancialStatement) -> bool:
    """Whether this sheet is the statement's and shows the amount of every debt line."""
    return (
        sheet is not None
        and _is_same_date(sheet, statement)
        and debt_lines(sheet.lines) is not None
    )


def with_printed_cash[S: FinancialStatement](statement: S, sheet: BalanceSheet) -> S:
    """The statement with cash and short-term investments read from the printed balance sheet.

    `NVDA` files its marketable securities under a tag of its own and `KO` prints two lines of
    them. Where the sheet shows less than the tags, it folds the rest into another line.
    """
    lines = cash_lines(sheet.lines) if _is_same_date(sheet, statement) else None
    if lines is None:
        return statement
    printed, tagged = sum(line.value or 0.0 for line in lines), statement.cash_and_equivalents
    if tagged is not None and printed <= tagged * 1.001:
        return statement
    source = "+".join(line.tag for line in lines)
    return statement.model_copy(
        update={
            "cash_and_equivalents": printed,
            "source_tags": {**statement.source_tags, "cash_and_equivalents": source},
        }
    )


def with_printed_debt(
    statement: AnnualFinancialStatement, sheet: BalanceSheet, tags: TaggedDebt
) -> AnnualFinancialStatement:
    """The statement with total debt read from the printed balance sheet, where that settles it.

    The sheet also shows debt under a company's own tags and that there is no debt at all. The
    tags know more only where the sheet folds debt into another line. When an amount on the sheet
    is unknown the tagged figure stands, unless the known debt lines already exceed it.
    """
    if not _is_same_date(sheet, statement):
        return statement
    tagged, lines = statement.total_debt, debt_lines(sheet.lines)
    if lines is None:
        known = debt_lines([line._replace(value=line.value or 0.0) for line in sheet.lines])
        if tagged is None or sum(line.value or 0.0 for line in known or []) <= tagged * 1.01:
            return statement
        source_tags = {k: v for k, v in statement.source_tags.items() if k != "total_debt"}
        return statement.model_copy(update={"total_debt": None, "source_tags": source_tags})
    printed = sum(line.value or 0.0 for line in lines)
    unsigned = sum(abs(line.value or 0.0) for line in lines)
    if tagged and unsigned != printed and math.isclose(tagged, unsigned, rel_tol=0.002):
        return statement  # SEC's data sets show some amounts with the wrong sign
    if not lines:
        if tagged is not None or any(
            value > 0 for filed in tags.filings for value in filed.values()
        ):
            return statement
        source = "BalanceSheetWithoutDebt"
    else:
        only_noncurrent = any(
            math.isclose(printed, filed[tag], rel_tol=0.002)
            for filed in tags.filings
            for tag in _NONCURRENT_DEBT_TAGS
            if tag in filed
        )
        # The part due within a year can be inside, say, accrued liabilities
        hidden = (tagged or 0.0) - printed
        if only_noncurrent and 0 < hidden <= (statement.current_liabilities or 0.0):
            return statement
        source = "+".join(line.tag for line in lines)
    return statement.model_copy(
        update={
            "total_debt": printed,
            "source_tags": {**statement.source_tags, "total_debt": source},
        }
    )


def _full_year_values(
    us_gaap: dict[str, Any], tag: str, *, is_flow: bool = True
) -> dict[date, float]:
    """Latest filed full-year or year-end USD value of a tag, per period end."""
    latest: dict[date, tuple[date, float]] = {}
    for item in us_gaap.get(tag, {}).get("units", {}).get("USD", []):
        if not _is_full_year_fact(item, is_flow=is_flow):
            continue
        end, filed, val = (
            _parse_iso_date(item.get("end")),
            _parse_iso_date(item.get("filed")),
            item.get("val"),
        )
        if end is None or filed is None or not isinstance(val, int | float):
            continue
        if end not in latest or filed > latest[end][0]:
            latest[end] = (filed, float(val))
    return {end: val for end, (_, val) in latest.items()}


_DEPRECIATION_AND_AMORTIZATION_TAGS = (
    "DepreciationDepletionAndAmortization",
    "DepreciationAndAmortization",
    "DepreciationAmortizationAndAccretionNet",
    "OtherDepreciationAndAmortization",
)
_DEPRECIATION_TAG = "Depreciation"


def _depreciation_by_date(us_gaap: dict[str, Any]) -> dict[date, tuple[float, str]]:
    """Depreciation and amortization of each full year, and the tags it adds up.

    Several of the combined tags can hold a part, such as the one of property alone (`CRM`) or the
    rest beside `Depreciation` (`ACN`), so the largest counts. Amortization of acquired intangibles
    comes on top where the figure is of depreciation alone (`AVGO`) or is too small to contain it
    (`AMD`).
    """
    tags = (*_DEPRECIATION_AND_AMORTIZATION_TAGS, _DEPRECIATION_TAG)
    by_tag = {tag: _full_year_values(us_gaap, tag) for tag in tags}
    intangibles = _full_year_values(us_gaap, "AmortizationOfIntangibleAssets")
    assets = _full_year_values(us_gaap, TOTAL_ASSETS_TAG, is_flow=False)
    found = {}
    for end in set().union(*by_tag.values()):
        # Where two tags give the same amount, the first one listed names it
        value, source = max(
            ((values[end], tag) for tag, values in by_tag.items() if end in values),
            key=lambda filed: filed[0],
        )
        # Amortization of more than all assets is filed in the wrong scale (`EDSA`)
        is_plausible = intangibles.get(end, 0.0) <= assets.get(end, math.inf)
        is_missing = source == _DEPRECIATION_TAG or intangibles.get(end, 0.0) > value
        if end in intangibles and is_plausible and is_missing:
            value, source = value + intangibles[end], f"{source}+AmortizationOfIntangibleAssets"
        found[end] = value, source
    return found


# Fields some companies file twice for one year: (a tag that may hold only a part, the total)
_PART_AND_TOTAL_TAGS = {
    "revenue": (_CONTRACT_REVENUE_TAG, _TOTAL_REVENUE_TAG),
    "cost_of_revenue": (_GOODS_COST_TAG, _TOTAL_COST_TAG),
}
# Pairs that add up to total revenue on an income statement
_REVENUE_PARTS = (
    ("CostsAndExpenses", "OperatingIncomeLoss"),
    (_TOTAL_COST_TAG, "GrossProfit"),
    (_GOODS_COST_TAG, "GrossProfit"),
    ("OperatingExpenses", "OperatingIncomeLoss"),
)
# Expense lines above operating income, for companies that file no expense total
_EXPENSE_LINES = (
    (_GOODS_COST_TAG, _TOTAL_COST_TAG),
    ("DepreciationDepletionAndAmortization", "DepreciationAndAmortization"),
    ("SellingGeneralAndAdministrativeExpense",),
    ("ResearchAndDevelopmentExpense",),
    ("AssetRetirementObligationAccretionExpense",),
    ("RestructuringCharges",),
)


# Tags for one kind of capital expenditure, which is all of it when a company files no other kind
_SINGLE_CAPEX_TAGS = (
    "PaymentsToAcquireOtherPropertyPlantAndEquipment",
    "PaymentsToAcquireMachineryAndEquipment",
    "PaymentsToAcquireOtherProductiveAssets",
)
# The same, except that at a property company it leaves out the buildings it buys
_IMPROVEMENTS_TAG = "PaymentsForCapitalImprovements"
_ASSET_PURCHASE_TAG = re.compile(
    r"^Payments(ToAcquire|For|ToDevelop|ToExplore).*(Propert|Equipment|ProductiveAssets"
    r"|CapitalImprov|Construction|RealEstate|OilAndGas|Mining|Building|Furniture|Software"
    r"|Vehicle|Timber|Land)"
)


def _capex_tags(us_gaap: dict[str, Any], tag_chain: tuple[str, ...]) -> tuple[str, ...]:
    purchases = [tag for tag in us_gaap if _ASSET_PURCHASE_TAG.search(tag)]
    newest = max(
        (end for tag in purchases for end in _full_year_values(us_gaap, tag)), default=None
    )
    if newest is None:
        return tag_chain
    # Any length of period counts: a merger can split the year into two
    filed = [
        tag
        for tag in purchases
        if any(
            item.get("form") in ANNUAL_FORMS and item.get("end") == newest.isoformat()
            for item in us_gaap[tag].get("units", {}).get("USD", [])
        )
    ]
    if len(filed) != 1:
        return tag_chain
    is_property_company = any(tag.startswith("RealEstate") for tag in us_gaap)
    if filed[0] in _SINGLE_CAPEX_TAGS or (
        filed[0] == _IMPROVEMENTS_TAG and not is_property_company
    ):
        return (filed[0], *tag_chain)
    return tag_chain


def _tags_by_priority(
    us_gaap: dict[str, Any], field_name: str, tag_chain: tuple[str, ...]
) -> tuple[str, ...]:
    """The order to read a field's tags in for this company.

    Revenue from customer contracts leaves out premiums, interest, rent and membership fees, and
    cost of goods can leave out most of the cost of revenue. The tag of the newest fiscal year is
    read first in every year and quarter, so growth and derived Q4 compare like with like. When
    that year has both tags of a pair, the larger figure is the total; a few filers use `Revenues`
    for a component or before eliminations, so a revenue figure that alone adds up with the year's
    costs and profit wins over the larger one.
    """
    if field_name == "capex":
        return _capex_tags(us_gaap, tag_chain)
    if field_name not in _PART_AND_TOTAL_TAGS:
        return tag_chain
    part_tag, total_tag = _PART_AND_TOTAL_TAGS[field_name]
    part = _full_year_values(us_gaap, part_tag)
    total = _full_year_values(us_gaap, total_tag)
    newest = max((*part, *total), default=None)
    if newest is None:
        return tag_chain

    filed_twice = newest in part and newest in total
    use_total = not filed_twice and newest in total
    if filed_twice:
        use_total = total[newest] > part[newest]
        if field_name == "revenue":
            part_fits, total_fits = (
                _adds_up_to_revenue(us_gaap, newest, value)
                for value in (part[newest], total[newest])
            )
            if part_fits != total_fits:
                use_total = total_fits
    first = total_tag if use_total else part_tag
    return (first, *(tag for tag in tag_chain if tag != first))


def _adds_up_to_revenue(us_gaap: dict[str, Any], period_end: date, value: float) -> bool:
    """True when the costs and the profit of the same year sum to this revenue figure."""

    def amount(tag: str) -> float | None:
        return _full_year_values(us_gaap, tag).get(period_end)

    sums = [
        cost + profit
        for cost_tag, profit_tag in _REVENUE_PARTS
        if (cost := amount(cost_tag)) is not None and (profit := amount(profit_tag)) is not None
    ]
    expenses = [next(filter(None, map(amount, tags)), None) for tags in _EXPENSE_LINES]
    operating_income = amount("OperatingIncomeLoss")
    if expenses[0] is not None and operating_income is not None:
        sums.append(operating_income + sum(line for line in expenses if line is not None))
    return any(math.isclose(value, total, rel_tol=0.005) for total in sums)


def _gross_profit(values: dict[str, float | None], source_tags: dict[str, str]) -> float | None:
    """Gross profit of one period: as filed, else revenue minus cost of revenue."""
    filed, revenue, cost = (
        values.get(field) for field in ("gross_profit", "revenue", "cost_of_revenue")
    )
    if filed is not None or revenue is None or cost is None:
        return filed
    source_tags["gross_profit"] = f"{source_tags['revenue']}-{source_tags['cost_of_revenue']}"
    return revenue - abs(cost)


def _cash_with_investments(
    values: dict[str, float | None], source_tags: dict[str, str]
) -> float | None:
    # Combine cash + short-term investments when only carrying cash was found
    cash = values.get("cash_and_equivalents")
    sti = values.get("short_term_investments")
    if (
        cash is not None
        and sti is not None
        and source_tags.get("cash_and_equivalents") != "CashCashEquivalentsAndShortTermInvestments"
        and (
            source_tags.get("short_term_investments") not in _CURRENT_SECURITIES_TAGS
            or values.get("current_assets") is not None
        )
    ):
        cash = cash + sti
        source_tags["cash_and_equivalents"] = (
            f"{source_tags.get('cash_and_equivalents', 'Cash')}+{source_tags.get('short_term_investments', 'STI')}"
        )

    return cash


def _apply_split_restatement(
    values: dict[str, float | None],
    source_tags: dict[str, str],
    field_filed_dates: dict[str, date],
    events: Sequence[SplitEvent],
) -> None:
    """Restate pre-split diluted shares and EPS onto the latest filing's share basis."""
    if not events:
        return
    shares = values.get("diluted_shares")
    shares_filed = field_filed_dates.get("diluted_shares")
    if shares is not None and shares_filed is not None:
        mult = split_multiplier(shares_filed, events)
        if abs(mult - 1.0) > 1e-6:
            adjusted = shares * mult
            values["diluted_shares"] = (
                float(round(adjusted)) if abs(adjusted) >= 1000.0 else round(adjusted, 4)
            )
            tag = source_tags.get("diluted_shares", "diluted_shares")
            source_tags["diluted_shares"] = f"{tag}(split_adj:{format_split_factor(mult)})"
    eps = values.get("eps_diluted")
    eps_filed = field_filed_dates.get("eps_diluted")
    if eps is not None and eps_filed is not None:
        mult = split_multiplier(eps_filed, events)
        if abs(mult - 1.0) > 1e-6:
            values["eps_diluted"] = round(eps / mult, 4)
            tag = source_tags.get("eps_diluted", "eps_diluted")
            source_tags["eps_diluted"] = f"{tag}(split_adj:{format_split_factor(mult)})"


def parse_companyfacts_to_annual_statements(
    *,
    ticker: str,
    cik: str,
    payload: dict[str, Any],
    years: int = 5,
) -> list[AnnualFinancialStatement]:
    """Normalize SEC EDGAR `companyfacts` JSON into sorted annual US-GAAP statements."""
    us_gaap = payload.get("facts", {}).get("us-gaap", {})
    if not isinstance(us_gaap, dict):
        return []

    # Per fiscal year bucket: field -> (filed_date, period_end, value, tag_name)
    by_year: dict[int, dict[str, tuple[date, date, float, str]]] = {}

    for field_name, expected_unit, is_flow, tag_chain in _GAAP_TAG_SPECS:
        for tag in _tags_by_priority(us_gaap, field_name, tag_chain):
            tag_obj = us_gaap.get(tag)
            if not isinstance(tag_obj, dict):
                continue
            units_map = tag_obj.get("units", {})
            if not isinstance(units_map, dict):
                continue
            entries = units_map.get(expected_unit, [])
            if not isinstance(entries, list):
                continue

            for item in entries:
                if not isinstance(item, dict) or not _is_full_year_fact(item, is_flow=is_flow):
                    continue
                fy = _fiscal_year_from_fact(item)
                val = item.get("val")
                filed_dt = _parse_iso_date(item.get("filed"))
                end_dt = _parse_iso_date(item.get("end"))
                if (
                    fy is None
                    or not isinstance(val, int | float)
                    or filed_dt is None
                    or end_dt is None
                ):
                    continue

                year_bucket = by_year.setdefault(fy, {})
                existing = year_bucket.get(field_name)
                # Prefer earlier-priority tag if already populated for this FY,
                # or newer filing date for the same tag (e.g., restatement/10-K/A).
                if existing is None or (existing[3] == tag and filed_dt > existing[0]):
                    year_bucket[field_name] = (filed_dt, end_dt, float(val), tag)

    debt_by_date = _total_debt_by_date(us_gaap)
    depreciation_by_date = _depreciation_by_date(us_gaap)
    split_events = detect_stock_splits(us_gaap)
    label_shift = _fiscal_label_shift(us_gaap)
    statements: list[AnnualFinancialStatement] = []
    for fy in sorted(by_year.keys()):
        bucket = by_year[fy]
        # Skip sparse years without at least revenue or assets
        if "revenue" not in bucket and "total_assets" not in bucket:
            continue

        latest_filed = max(entry[0] for entry in bucket.values())
        period_end = (
            bucket["revenue"][1]
            if "revenue" in bucket
            else max(entry[1] for entry in bucket.values())
        )

        values: dict[str, float | None] = {}
        source_tags: dict[str, str] = {}
        for field_name, _, _, _ in _GAAP_TAG_SPECS:
            if field_name in bucket:
                values[field_name] = bucket[field_name][2]
                source_tags[field_name] = bucket[field_name][3]
            else:
                values[field_name] = None
        _apply_split_restatement(
            values,
            source_tags,
            {name: entry[0] for name, entry in bucket.items()},
            split_events,
        )

        fcf: float | None = None
        ocf = values.get("operating_cash_flow")
        capex = values.get("capex")
        if ocf is not None and capex is not None:
            fcf = ocf - abs(capex)

        gross_profit = _gross_profit(values, source_tags)

        cash = _cash_with_investments(values, source_tags)
        debt, debt_source = debt_by_date.get(period_end, (None, ""))
        if debt is not None:
            source_tags["total_debt"] = debt_source
        depreciation, depreciation_source = depreciation_by_date.get(period_end, (None, ""))
        if depreciation is not None:
            source_tags["depreciation_and_amortization"] = depreciation_source

        statements.append(
            AnnualFinancialStatement(
                ticker=ticker.upper(),
                cik=cik,
                fiscal_year=fy + label_shift,
                period_end=period_end,
                filed_date=latest_filed,
                revenue=values.get("revenue"),
                gross_profit=gross_profit,
                operating_income=values.get("operating_income"),
                net_income=values.get("net_income"),
                operating_cash_flow=ocf,
                capex=capex,
                free_cash_flow=fcf,
                total_assets=values.get("total_assets"),
                total_liabilities=values.get("total_liabilities"),
                shareholders_equity=values.get("shareholders_equity"),
                cash_and_equivalents=cash,
                total_debt=debt,
                diluted_shares=values.get("diluted_shares"),
                eps_diluted=values.get("eps_diluted"),
                depreciation_and_amortization=depreciation,
                cost_of_revenue=values.get("cost_of_revenue"),
                interest_expense=values.get("interest_expense"),
                current_assets=values.get("current_assets"),
                current_liabilities=values.get("current_liabilities"),
                share_based_compensation=values.get("share_based_compensation"),
                rd_expense=values.get("rd_expense"),
                source_tags=source_tags,
            )
        )

    return statements[-years:] if years > 0 else statements


def _infer_fiscal_year_and_quarter(
    period_end: date,
    *,
    fy_end_month: int,
    label_shift: int,
    annual_by_end: dict[date, AnnualFinancialStatement],
) -> tuple[int, Literal["Q1", "Q2", "Q3", "Q4"]]:
    """Map a quarter end date onto the issuer's true (fiscal_year, Q1..Q4) calendar."""
    for ann_end, ann_stmt in annual_by_end.items():
        if abs((period_end - ann_end).days) <= 7:
            return ann_stmt.fiscal_year, "Q4"

    anchor_year, anchor_month = _fiscal_period_anchor(period_end)
    months_after_fy_end = (anchor_month - fy_end_month) % 12
    if months_after_fy_end == 0 or months_after_fy_end == 11:
        quarter: Literal["Q1", "Q2", "Q3", "Q4"] = "Q4"
    elif 1 <= months_after_fy_end <= 4:
        quarter = "Q1"
    elif 5 <= months_after_fy_end <= 7:
        quarter = "Q2"
    else:
        quarter = "Q3"

    fy = anchor_year + 1 if anchor_month > fy_end_month else anchor_year
    return fy + label_shift, quarter


def parse_companyfacts_to_quarterly_statements(
    *,
    ticker: str,
    cik: str,
    payload: dict[str, Any],
    annual_statements: list[AnnualFinancialStatement] | None = None,
    quarters: int = 8,
) -> list[QuarterlyFinancialStatement]:
    """Normalize SEC EDGAR `companyfacts` JSON into single-quarter US-GAAP statements.

    - Isolates standalone single-quarter flow facts (12 to 16 weeks), rejecting 6M/9M YTD traps.
    - De-cumulative-derives Q2/Q3 cash flows from 6M/9M YTD when companies omit standalone 3M cash flow.
    - Derives Q4 flow metrics via `FY - (Q1 + Q2 + Q3)` when a company does not report standalone Q4.
    """
    us_gaap = payload.get("facts", {}).get("us-gaap", {})
    if not isinstance(us_gaap, dict):
        return []

    annuals = (
        annual_statements
        if annual_statements is not None
        else parse_companyfacts_to_annual_statements(
            ticker=ticker, cik=cik, payload=payload, years=10
        )
    )
    annual_by_end = {s.period_end: s for s in annuals}
    annual_by_fy = {s.fiscal_year: s for s in annuals}
    fy_end_month = _fiscal_period_anchor(annuals[-1].period_end)[1] if annuals else 12
    label_shift = _fiscal_label_shift(us_gaap)

    flow_fields = tuple(name for name, unit, flow, _ in _GAAP_TAG_SPECS if flow and unit == "USD")
    balances = [
        name
        for name, _, flow, _ in _GAAP_TAG_SPECS
        if not flow and name != "short_term_investments"
    ]
    balances.append("total_debt")
    debt_by_date = _total_debt_by_date(us_gaap, _PERIODIC_FORMS)
    split_events = detect_stock_splits(us_gaap)

    # Standalone single-quarter buckets keyed by exact period_end date:
    # period_end -> field -> (filed_date, value, tag)
    q_buckets: dict[date, dict[str, tuple[date, float, str]]] = {}
    # YTD cumulative buckets for cash-flow de-accumulation:
    # (period_end, ytd_bucket_months) -> field -> (filed_date, value, tag)
    ytd_buckets: dict[tuple[date, int], dict[str, tuple[date, float, str]]] = {}

    for field_name, expected_unit, is_flow, tag_chain in _GAAP_TAG_SPECS:
        for tag in _tags_by_priority(us_gaap, field_name, tag_chain):
            tag_obj = us_gaap.get(tag)
            if not isinstance(tag_obj, dict):
                continue
            units_map = tag_obj.get("units", {})
            if not isinstance(units_map, dict):
                continue
            entries = units_map.get(expected_unit, [])
            if not isinstance(entries, list):
                continue

            for item in entries:
                if not isinstance(item, dict):
                    continue
                form = str(item.get("form", ""))
                if form not in _PERIODIC_FORMS:
                    continue
                val = item.get("val")
                filed_dt = _parse_iso_date(item.get("filed"))
                end_dt = _parse_iso_date(item.get("end"))
                if not isinstance(val, int | float) or filed_dt is None or end_dt is None:
                    continue

                if not is_flow:
                    bucket = q_buckets.setdefault(end_dt, {})
                    existing = bucket.get(field_name)
                    if existing is None or (existing[2] == tag and filed_dt > existing[0]):
                        bucket[field_name] = (filed_dt, float(val), tag)
                    continue

                start_dt = _parse_iso_date(item.get("start"))
                if start_dt is None:
                    continue
                days = (end_dt - start_dt).days

                if MIN_QUARTER_DAYS <= days <= MAX_QUARTER_DAYS:
                    bucket = q_buckets.setdefault(end_dt, {})
                    existing = bucket.get(field_name)
                    if existing is None or (existing[2] == tag and filed_dt > existing[0]):
                        bucket[field_name] = (filed_dt, float(val), tag)
                elif field_name in flow_fields:
                    ytd_months: int | None = None
                    if 160 <= days <= 200:
                        ytd_months = 6
                    elif 250 <= days <= 290:
                        ytd_months = 9
                    if ytd_months is not None:
                        y_bucket = ytd_buckets.setdefault((end_dt, ytd_months), {})
                        existing = y_bucket.get(field_name)
                        if existing is None or (existing[2] == tag and filed_dt > existing[0]):
                            y_bucket[field_name] = (filed_dt, float(val), tag)

    # Build direct quarterly records (skipping sparse balance-sheet-only dates without revenue)
    built_by_fy_q: dict[
        tuple[int, Literal["Q1", "Q2", "Q3", "Q4"]], QuarterlyFinancialStatement
    ] = {}
    for end_dt in sorted(q_buckets.keys()):
        bucket = q_buckets[end_dt]
        if "revenue" not in bucket:
            continue
        fy, q_label = _infer_fiscal_year_and_quarter(
            end_dt,
            fy_end_month=fy_end_month,
            label_shift=label_shift,
            annual_by_end=annual_by_end,
        )
        latest_filed = max(entry[0] for entry in bucket.values())
        tags = {name: entry[2] for name, entry in bucket.items()}
        values: dict[str, float | None] = {name: entry[1] for name, entry in bucket.items()}
        _apply_split_restatement(
            values,
            tags,
            {name: entry[0] for name, entry in bucket.items()},
            split_events,
        )
        values["gross_profit"] = _gross_profit(values, tags)
        values["cash_and_equivalents"] = _cash_with_investments(values, tags)
        values.pop("short_term_investments", None)
        if end_dt in debt_by_date:
            values["total_debt"], tags["total_debt"] = debt_by_date[end_dt]
        ocf, capex = values.get("operating_cash_flow"), values.get("capex")
        if ocf is not None and capex is not None:
            values["free_cash_flow"] = ocf - abs(capex)
        built_by_fy_q[(fy, q_label)] = QuarterlyFinancialStatement.model_validate(
            {
                "ticker": ticker.upper(),
                "cik": cik,
                "fiscal_year": fy,
                "fiscal_quarter": q_label,
                "period_end": end_dt,
                "filed_date": latest_filed,
                "source_tags": tags,
                **values,
            }
        )

    # De-accumulate Q2 (6M YTD - Q1) and Q3 (9M YTD - 6M YTD) cash flows when 3M standalone omitted
    for (fy, q_label), stmt in list(built_by_fy_q.items()):
        if q_label not in {"Q2", "Q3"}:
            continue
        updated_fields: dict[str, Any] = {}
        updated_tags = dict(stmt.source_tags)

        for cf_field in flow_fields:
            if getattr(stmt, cf_field) is not None:
                continue
            if q_label == "Q2":
                ytd6 = ytd_buckets.get((stmt.period_end, 6), {}).get(cf_field)
                q1_stmt = built_by_fy_q.get((fy, "Q1"))
                q1_val = getattr(q1_stmt, cf_field) if q1_stmt is not None else None
                if (
                    ytd6 is not None
                    and q1_val is not None
                    and q1_stmt is not None
                    and q1_stmt.source_tags.get(cf_field) == ytd6[2]
                ):
                    updated_fields[cf_field] = ytd6[1] - q1_val
                    updated_tags[cf_field] = f"{ytd6[2]}(6M-Q1)"
            elif q_label == "Q3":
                ytd9 = ytd_buckets.get((stmt.period_end, 9), {}).get(cf_field)
                q2_stmt = built_by_fy_q.get((fy, "Q2"))
                ytd6 = (
                    ytd_buckets.get((q2_stmt.period_end, 6), {}).get(cf_field)
                    if q2_stmt is not None
                    else None
                )
                if ytd9 is not None and ytd6 is not None and ytd9[2] == ytd6[2]:
                    updated_fields[cf_field] = ytd9[1] - ytd6[1]
                    updated_tags[cf_field] = f"{ytd9[2]}(9M-6M)"

        if updated_fields:
            new_ocf = updated_fields.get("operating_cash_flow", stmt.operating_cash_flow)
            new_capex = updated_fields.get("capex", stmt.capex)
            if new_ocf is not None and new_capex is not None:
                updated_fields["free_cash_flow"] = new_ocf - abs(new_capex)
            updated_fields["source_tags"] = updated_tags
            built_by_fy_q[(fy, q_label)] = stmt.model_copy(update=updated_fields)

    # Never subtract balances, EPS or weighted average shares. A directly filed Q4
    # can still lack standalone cash flows, so fill only its missing additive fields.
    for fy, ann in annual_by_fy.items():
        q4 = built_by_fy_q.get((fy, "Q4"))
        first_three = [built_by_fy_q.get((fy, label)) for label in ("Q1", "Q2", "Q3")]
        components = [q for q in first_three if q is not None]
        if not q4 and len(components) != 3:
            continue
        row: dict[str, Any] = (
            q4.model_dump()
            if q4
            else {
                "ticker": ticker.upper(),
                "cik": cik,
                "fiscal_year": fy,
                "fiscal_quarter": "Q4",
                "period_end": ann.period_end,
                "filed_date": ann.filed_date,
                "is_derived_q4": True,
                "source_tags": {},
            }
        )
        for field in balances:
            if getattr(ann, field) is not None:
                row[field] = getattr(ann, field)
                if field in ann.source_tags:
                    row["source_tags"][field] = ann.source_tags[field]
        for field in flow_fields:
            if row.get(field) is not None or len(components) != 3:
                continue
            total = getattr(ann, field)
            parts = [getattr(q, field) for q in components]
            if total is not None and all(v is not None for v in parts):
                row[field] = total - sum(parts)
                if field in ann.source_tags:
                    row["source_tags"][field] = f"{ann.source_tags[field]}(derived_Q4)"
        if row.get("revenue") is None:
            continue
        if row.get("operating_cash_flow") is not None and row.get("capex") is not None:
            row["free_cash_flow"] = row["operating_cash_flow"] - abs(row["capex"])
        built_by_fy_q[(fy, "Q4")] = QuarterlyFinancialStatement.model_validate(row)

    ordered = sorted(built_by_fy_q.values(), key=lambda q: q.period_end)
    return ordered[-quarters:] if quarters > 0 else ordered


def parse_ticker_map(raw: dict[str, Any]) -> dict[str, CompanyIdentity]:
    """Parse the SEC directory in its original order, including every share class."""
    mapping: dict[str, CompanyIdentity] = {}
    for item in raw.values():
        if not isinstance(item, dict):
            continue
        ticker = canonical_ticker(str(item.get("ticker", "")))
        cik_raw = item.get("cik_str")
        title = str(item.get("title", "")).strip()
        if not ticker or cik_raw is None or not title:
            continue
        cik = str(int(cik_raw)).zfill(10)
        mapping[ticker] = CompanyIdentity(ticker=ticker, cik=cik, company_name=title)
    return mapping


# The answers to an SEC request that a later attempt can change
_ATTEMPTS = 3
_RETRIED_STATUSES = frozenset({429, 500, 502, 503, 504})
# No answer at all: too slow, unreachable, or hung up on
_RETRIED_ERRORS = (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError)
_MAX_RETRY_AFTER_SECONDS = 30.0


def _retry_after(header: str) -> float | None:
    """The seconds a `Retry-After` header asks for, which it gives as a number or a date."""
    if header.isdecimal():
        return float(header)
    try:
        return (parsedate_to_datetime(header) - datetime.now(UTC)).total_seconds()
    except (TypeError, ValueError):  # no date, or one without a time zone
        return None


def _retry_wait(error: httpx.HTTPError, attempt: int) -> float | None:
    """Seconds to wait after this attempt, None when another one would end the same way.

    SEC's `Retry-After` counts, up to half a minute. Without one the wait is 1 s, then 2 s.
    """
    if isinstance(error, httpx.HTTPStatusError):
        if error.response.status_code not in _RETRIED_STATUSES:
            return None
        asked = _retry_after(error.response.headers.get("Retry-After", ""))
        if asked is not None:
            return min(max(asked, 0.0), _MAX_RETRY_AFTER_SECONDS)
    elif not isinstance(error, _RETRIED_ERRORS):
        return None
    return float(1 << (attempt - 1))


class SecEdgarProvider:
    """Async SEC EDGAR client enforcing fair-access rate limiting and User-Agent headers."""

    def __init__(
        self,
        *,
        user_agent: str,
        rate_limit_rps: float = 8.0,
        timeout_seconds: float = 20.0,
        client: httpx.AsyncClient | None = None,
        retry_sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if not user_agent.strip():
            raise ValueError("SEC EDGAR requires a non-empty User-Agent header.")
        self.user_agent = user_agent.strip()
        self._min_interval = 1.0 / max(rate_limit_rps, 0.5)
        self._next_slot = 0.0
        self._rate_lock = threading.Lock()  # a market import runs in a thread of its own
        self._ticker_lock = asyncio.Lock()
        self._timeout = timeout_seconds
        self._external_client = client
        self._retry_sleep = retry_sleep
        self._ticker_cache: dict[str, CompanyIdentity] | None = None

    async def throttle(self) -> None:
        """Wait for the next free slot: one limit for XBRL, filing text and market imports."""
        with self._rate_lock:
            now = time.monotonic()
            slot = max(now, self._next_slot)
            self._next_slot = slot + self._min_interval
        if slot > now:
            await asyncio.sleep(slot - now)

    async def send_with_retry(
        self, send: Callable[[], Awaitable[httpx.Response]]
    ) -> httpx.Response:
        """One SEC request in up to three attempts, each waiting for a slot of its own."""
        attempt = 1
        while True:
            await self.throttle()
            try:
                return (await send()).raise_for_status()
            except httpx.HTTPError as exc:
                wait = _retry_wait(exc, attempt)
                if wait is None or attempt == _ATTEMPTS:
                    raise
                logger.warning("SEC request failed, next attempt in %.0f s: %r", wait, exc)
                await self._retry_sleep(wait)
            attempt += 1

    async def _get(self, url: str) -> httpx.Response:
        headers = {"User-Agent": self.user_agent, "Accept-Encoding": "gzip, deflate"}

        async def send() -> httpx.Response:
            if self._external_client is not None:
                return await self._external_client.get(url, headers=headers, timeout=self._timeout)
            async with httpx.AsyncClient(timeout=self._timeout, follow_redirects=True) as client:
                return await client.get(url, headers=headers)

        return await self.send_with_retry(send)

    async def _get_json(self, url: str) -> dict[str, Any]:
        data: dict[str, Any] = (await self._get(url)).json()
        return data

    async def invalidate_directory(self) -> None:
        """Let the next lookup pick up new listings after a catalog refresh."""
        async with self._ticker_lock:
            self._ticker_cache = None

    async def _load_ticker_map(self) -> dict[str, CompanyIdentity]:
        if self._ticker_cache is not None:
            return self._ticker_cache

        async with self._ticker_lock:
            if self._ticker_cache is not None:
                return self._ticker_cache
            raw = await self._get_json(SEC_TICKERS_URL)
            mapping = parse_ticker_map(raw)
            self._ticker_cache = mapping
            return mapping

    async def resolve_company(self, ticker: str) -> CompanyIdentity:
        """Resolve a US equity ticker symbol into its canonical 10-digit SEC CIK and title."""
        norm = canonical_ticker(ticker)
        mapping = await self._load_ticker_map()
        if norm in mapping:
            return mapping[norm]
        alt = ticker.strip().upper()
        if alt in mapping:
            return mapping[alt]
        raise KeyError(f"Ticker '{ticker}' was not found in SEC EDGAR company_tickers.json.")

    async def fetch_companyfacts_raw(self, cik: str) -> dict[str, Any]:
        """Download raw SEC XBRL companyfacts JSON for a 10-digit CIK."""
        padded = cik.zfill(10)
        return await self._get_json(SEC_COMPANYFACTS_URL.format(cik=padded))

    async def fetch_filing_file(self, cik: str, accession: str, name: str) -> str:
        folder = accession.replace("-", "")
        url = SEC_ARCHIVE_URL.format(cik=int(cik), accession=folder, name=name)
        return (await self._get(url)).text

    async def fetch_balance_sheet(
        self, cik: str, accession: str, period_end: date
    ) -> BalanceSheet | None:
        """The balance sheet printed in one filing, None when no page of it shows that date."""
        summary = await self.fetch_filing_file(cik, accession, "FilingSummary.xml")
        for name in statement_pages(summary, BALANCE_SHEET_TITLE):
            page = StatementPage(await self.fetch_filing_file(cik, accession, name))
            sheet = page_balance_sheet(page, period_end)
            if sheet is not None:
                return sheet
        return None

    async def _printed_sheet(
        self, statement: FinancialStatement, accession: str | None
    ) -> BalanceSheet | None:
        if accession is None:
            return None
        try:
            return await self.fetch_balance_sheet(statement.cik, accession, statement.period_end)
        except (httpx.HTTPError, ElementTree.ParseError) as exc:
            # The tagged figures stand, and their source tags show where they come from
            logger.warning("No printed balance sheet for %s: %s", statement.ticker, exc)
            return None

    async def settle_balances(
        self, statement: AnnualFinancialStatement, tags: TaggedDebt
    ) -> AnnualFinancialStatement:
        """Read total debt and cash from the balance sheet in the statement's 10-K."""
        sheet = await self._printed_sheet(statement, tags.accession)
        if sheet is None:
            return statement
        return with_printed_cash(with_printed_debt(statement, sheet, tags), sheet)

    async def _settle_quarter(
        self, quarter: QuarterlyFinancialStatement, us_gaap: dict[str, Any]
    ) -> QuarterlyFinancialStatement:
        accession = _newest_report(us_gaap, quarter.period_end, _PERIODIC_FORMS)
        sheet = await self._printed_sheet(quarter, accession)
        return with_printed_cash(quarter, sheet) if sheet else quarter

    async def fetch_all_statements(
        self, ticker: str, *, years: int = 5, quarters: int = 8
    ) -> tuple[
        CompanyIdentity,
        list[AnnualFinancialStatement],
        list[QuarterlyFinancialStatement],
    ]:
        """Fetch SEC XBRL companyfacts once and return both annual and quarterly statements."""
        identity = await self.resolve_company(ticker)
        raw = await self.fetch_companyfacts_raw(identity.cik)
        annual_all = parse_companyfacts_to_annual_statements(
            ticker=identity.ticker,
            cik=identity.cik,
            payload=raw,
            years=max(years, 10),
        )
        newest = annual_all[-1] if annual_all else None
        if newest:
            annual_all[-1] = await self.settle_balances(newest, tagged_debt(raw, newest.period_end))
        q_statements = parse_companyfacts_to_quarterly_statements(
            ticker=identity.ticker,
            cik=identity.cik,
            payload=raw,
            annual_statements=annual_all,
            quarters=quarters,
        )
        if newest and annual_all[-1].cash_and_equivalents != newest.cash_and_equivalents:
            # The tags miss a part of this company's cash, so they do in the quarters since
            since = [q for q in q_statements if q.period_end > newest.period_end]
            settled = await asyncio.gather(
                *(self._settle_quarter(q, raw["facts"]["us-gaap"]) for q in since)
            )
            q_statements = [*q_statements[: len(q_statements) - len(since)], *settled]
        return identity, annual_all[-years:] if years > 0 else annual_all, q_statements
