"""Total debt and cash read from the lines of a balance sheet as the company printed it."""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from datetime import date
from typing import NamedTuple

CURRENT_ASSETS_TAG = "AssetsCurrent"
TOTAL_ASSETS_TAG = "Assets"
TOTAL_LIABILITIES_TAG = "Liabilities"
SHEET_TOTAL_TAG = "LiabilitiesAndStockholdersEquity"


class StatementLine(NamedTuple):
    """One printed line. `value` is None when the source lists the line without its amount."""

    tag: str
    custom: bool  # the company's own tag instead of a US GAAP one
    label: str
    value: float | None


class BalanceSheet(NamedTuple):
    period_end: date
    lines: list[StatementLine]


_DEBT_TAG = re.compile(
    r"Debt|Borrowing|CommercialPaper|NotesPayable|LoansPayable|Lines?OfCredit|SeniorNotes"
    r"|SeniorLongTermNotes|ConvertibleNotes|NotesAndLoans|LoanPayable|BankLoan|TermLoan"
    r"|MediumTermNotes|Subordinated|SurplusNotes|BridgeLoan|FederalHomeLoanBank|Debenture"
    r"|SecuredFinancing",
    re.IGNORECASE,
)
_NOT_DEBT_TAG = re.compile(
    r"DebtSecurit|Receivable|Interest(?!Bearing)|Collateral|Deposit|Derivative|Warrant"
    r"|AccruedLiab|Lease(?!Obligation)|TradeNotes|AssetsSold|OtherThan|Capitalization"
    r"|IssuanceCost|Unamortized(Discount|Premium)",
    re.IGNORECASE,
)
# Standard tags of assets rule a line out, whatever its label says
_ASSET_TAG = re.compile(r"Receivable|AvailableForSale", re.IGNORECASE)
_DEBT_LABEL = re.compile(
    r"\b(debt|indebtedness|borrowings?|commercial paper|notes?|loans?|debentures?|mortgages"
    r"|mortgage (notes?|loans?|debt|payable)|credit agreement"
    r"|(credit|advance|warehouse|participation|financing|factoring|production|repurchase)"
    r" facilit(y|ies)"
    r"|lines? of credit|credit lines?|revolv\w+|floor ?plan|federal home loan|fhlb"
    r"|bank overdrafts?|bonds?|securitization|(secured|securitized) financings?"
    r"|financing agreements|(receivables?|premium) financing|(full|non-?) ?recourse)\b",
    re.IGNORECASE,
)
_NOT_DEBT_LABEL = re.compile(
    r"^(accrued )?interest\b(?!.bearing)|interest payable"
    # Next to a credit or warehouse line, repurchase agreements are one more way to borrow
    r"|^(?!.*\b(credit|warehouse)\b).*\brepurchase\b"
    r"|\b(receivables?(?! financing)|deposits?|derivatives?|warrants?|deferred|allowance"
    r"|unfunded|commitments?|(?<!federal )reserves?|federal funds(?!.*borrowings)|lease liabilit\w+"
    r"|operating leases?|accounts payable\w*|tax(es)?|premiums?(?! financing)|escrow"
    r"|contingent|customers?|collateral|securities|equity|option|embedded|(?<!and )conversion feature"
    r"|preferred|common|shares?|trading|issuance costs?|brokers|guarantees?|participations"
    r"|performance bonds?|fees|other than|payables to|loans? to)\b",
    re.IGNORECASE,
)
# Printed below gross debt to arrive at the net figure, with or without a minus sign
_DEBT_COST_TAG = re.compile(
    r"^(Deferred(Debt|Finance|Financing)Cost|Debt(Issuance|InstrumentUnamortizedDiscount)"
    r"|Unamortized(Debt|Discount))",
    re.IGNORECASE,
)
# "[Note 6]", "(see Notes 2 and 7)", "(1)", "- Note L"
_FOOTNOTE = re.compile(
    r"[\[(]\s*((see )?notes?\b[^\])]*|\d+)[\])]|\b(see )?notes? (\d+|[A-Z])\b", re.IGNORECASE
)
# What a net figure leaves out says nothing about the line itself
_QUALIFIER = re.compile(r"[,(\s]\s*(net of|less|including|includes|excluding)\b.*", re.IGNORECASE)


_CASH_LABEL = re.compile(r"\bcash\b", re.IGNORECASE)
_INVESTMENT_LABEL = re.compile(
    r"\b(marketable|securities|investments?|short.term (deposits?|bank deposits?)"
    r"|treasury (bills?|notes?)|certificates? of deposit|(time|term) deposits?|commercial paper)\b",
    re.IGNORECASE,
)
# Money that belongs to customers or is tied up, and investments that cannot be sold at once
_NOT_CASH = re.compile(
    r"restricted|surrender|trust|escrow|customers?|clients?|players?|users?|segregated|fiduciary"
    r"|margin|consolidated funds?|compensation|\bserp\b|acquisitions?"
    r"|collateral|pledged|receivables?|insurance|due from|funds held|held for (sale|investment)"
    r"|discontinued|borrowed|repurchase|resale|financing|loans?|leases?|affiliates?|related part"
    r"|equity method|joint venture|unconsolidated|real estate|long.term|non.?current|derivative"
    r"|digital|crypto|prepaid|accrued",
    re.IGNORECASE,
)


def plain_label(label: str) -> str:
    """A printed label without its references to notes."""
    return _FOOTNOTE.sub("", label).strip()


def _is_debt(line: StatementLine) -> bool:
    """A line counts by its tag or, whatever it was tagged as, by a label that says debt."""
    label = _QUALIFIER.sub("", plain_label(line.label))
    if not line.custom and _ASSET_TAG.search(line.tag):
        return False
    by_tag = bool(_DEBT_TAG.search(line.tag)) and not _NOT_DEBT_TAG.search(line.tag)
    by_label = bool(_DEBT_LABEL.search(label))
    if by_tag and not line.custom:
        return by_label or "lease" not in label.lower()  # leases alone are not counted as debt
    return (by_tag or by_label) and not _NOT_DEBT_LABEL.search(label)


def _subtotal_parts(
    total: StatementLine, printed: Sequence[tuple[StatementLine, bool]], unit: float
) -> Sequence[tuple[StatementLine, bool]]:
    """The lines just above, each with its debt flag, that this debt line adds up. Often none."""
    amount = total.value or 0.0
    is_total = total.label.lower().startswith("total")
    # Unrelated lines can stand between the parts, and a total can include lines not seen as debt
    debt_only = [(line, debt) for line, debt in printed if debt or (line.value or 0.0) < 0]
    for lines in (debt_only, printed):
        for count in range(1 if is_total else 2, len(lines) + 1):
            parts = lines[-count:]
            is_net = any((line.value or 0.0) < 0 for line, _ in parts)
            if not (is_total or is_net or all(debt for _, debt in parts)):
                continue
            # Every amount is rounded to the unit of the sheet. Without the word "total" or a
            # deduction, only an exact sum is more than a coincidence.
            rounding = unit * (count + 1) / 2 if is_total or is_net else 0.0
            if abs(amount - sum(line.value or 0.0 for line, _ in parts)) <= rounding:
                return parts
    return []


def debt_lines(sheet: Sequence[StatementLine]) -> list[StatementLine] | None:
    """The lines that add up to total debt, with their signed amounts. Empty without debt.

    None when the sheet cannot settle it: no total-assets line to start from, a debt line whose
    amount is unknown, or more debt than liabilities.
    """
    tags = [line.tag for line in sheet]
    if TOTAL_ASSETS_TAG not in tags:
        return None
    start = tags.index(TOTAL_ASSETS_TAG) + 1
    end = tags.index(SHEET_TOTAL_TAG) if SHEET_TOTAL_TAG in tags else len(tags)

    amounts = [line.value for line in sheet if line.value and "PerShare" not in line.tag]
    unit = next((u for u in (1e6, 1e5, 1e3) if all(value % u == 0 for value in amounts)), 1.0)

    printed: list[tuple[StatementLine, bool]] = []  # with signed amounts, and whether it is debt
    for line in sheet[start:end]:
        is_debt = _is_debt(line)
        if line.value is None:
            if is_debt:
                return None
            continue
        if not line.value:
            continue
        is_deduction = line.label.lower().startswith("less") or _DEBT_COST_TAG.search(line.tag)
        if is_deduction and any(debt and (x.value or 0.0) > line.value > 0 for x, debt in printed):
            line = line._replace(value=-line.value)
        if is_debt and any(debt and x[::3] == line[::3] for x, debt in printed):
            is_debt = False  # the same tag and amount: printed twice
        if is_debt:
            parts = _subtotal_parts(line, printed, unit)
            if parts and all(debt for _, debt in parts):
                is_debt = False  # its parts are counted already
            else:
                printed = [(x, debt and (x, debt) not in parts) for x, debt in printed]
        printed.append((line, is_debt))

    debt = [line for line, is_debt in printed if is_debt]
    liabilities = next((line.value for line in sheet if line.tag == TOTAL_LIABILITIES_TAG), None)
    if debt and liabilities and sum(line.value or 0.0 for line in debt) > liabilities * 1.01:
        return None
    return debt


def cash_lines(sheet: Sequence[StatementLine]) -> list[StatementLine] | None:
    """Cash and the short-term investments printed below it, up to the current assets total.

    None when the sheet cannot settle it: it gives no such total, no plain cash line, or an
    amount is unknown.
    """
    tags = [line.tag for line in sheet]
    if CURRENT_ASSETS_TAG not in tags:
        return None
    found: list[StatementLine] = []
    for line in sheet[: tags.index(CURRENT_ASSETS_TAG)]:
        # What a security is worth or cost is no part of its name
        label = _QUALIFIER.sub("", plain_label(line.label))
        if _NOT_CASH.search(label):
            continue
        # A utility prints its long-term investments first: nothing counts before the cash line
        if not (_CASH_LABEL.search(label) or (found and _INVESTMENT_LABEL.search(label))):
            continue
        if line.value is None:
            return None
        above = sum(x.value or 0.0 for x in found)
        repeats = len(found) > 1 and math.isclose(line.value, above, rel_tol=1e-6)
        if found and (repeats or label.lower().startswith("total")):
            continue
        found.append(line)
    return found or None
