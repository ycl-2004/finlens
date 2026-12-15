"""Total debt read from the lines of a balance sheet as the company printed it."""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from datetime import date
from typing import NamedTuple

TOTAL_ASSETS_TAG = "Assets"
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
_DEBT_LABEL = re.compile(
    r"\b(debt|indebtedness|borrowings?|commercial paper|notes?|loans?|debentures?|mortgages"
    r"|mortgage (notes?|loans?|debt|payable)|credit facilit\w+|credit agreement"
    r"|lines? of credit|credit lines?|revolv\w+|floor ?plan|federal home loan|fhlb"
    r"|bank overdrafts?|bonds payable|securitization)\b",
    re.IGNORECASE,
)
_NOT_DEBT_LABEL = re.compile(
    r"^(accrued )?interest\b(?!.bearing)|interest payable"
    r"|\b(receivables?|deposits?|derivatives?|warrants?|deferred|allowance|unfunded"
    r"|commitments?|reserves?|repurchase|federal funds|lease liabilit\w+|operating leases?"
    r"|accounts payable|tax(es)?|premiums?|escrow|servicing|contingent|customers?|collateral"
    r"|securities|equity|option|embedded|conversion feature|preferred|common|shares?|trading"
    r"|issuance costs?|brokers|guarantees?|participations?)\b",
    re.IGNORECASE,
)
# "[Note 6]", "(see Notes 2 and 7)", "(1)", "- Note L"
_FOOTNOTE = re.compile(
    r"[\[(]\s*((see )?notes?\b[^\])]*|\d+)[\])]|\b(see )?notes? (\d+|[A-Z])\b", re.IGNORECASE
)
# What a net figure leaves out says nothing about the line itself
_QUALIFIER = re.compile(r"[,(\s]\s*(net of|less|including|excluding)\b.*", re.IGNORECASE)


def plain_label(label: str) -> str:
    """A printed label without its references to notes."""
    return _FOOTNOTE.sub("", label).strip()


def _is_debt(line: StatementLine) -> bool:
    """A line counts by its tag or, whatever it was tagged as, by a label that says debt."""
    label = _QUALIFIER.sub("", plain_label(line.label))
    by_tag = bool(_DEBT_TAG.search(line.tag)) and not _NOT_DEBT_TAG.search(line.tag)
    by_label = bool(_DEBT_LABEL.search(label))
    if by_tag and not line.custom:
        return by_label or "lease" not in label.lower()  # leases alone are not counted as debt
    return (by_tag or by_label) and not _NOT_DEBT_LABEL.search(label)


def debt_lines(sheet: Sequence[StatementLine]) -> list[StatementLine] | None:
    """The lines that add up to total debt, with their signed amounts. Empty without debt.

    None when the sheet cannot settle it: no total-assets line to start from, or a debt line
    whose amount is unknown.
    """
    tags = [line.tag for line in sheet]
    if TOTAL_ASSETS_TAG not in tags:
        return None
    start = tags.index(TOTAL_ASSETS_TAG) + 1
    end = tags.index(SHEET_TOTAL_TAG) if SHEET_TOTAL_TAG in tags else len(tags)

    printed: list[tuple[StatementLine, float, bool]] = []  # line, signed amount, counted as debt
    for line in sheet[start:end]:
        is_debt = _is_debt(line)
        if line.value is None:
            if is_debt:
                return None
            continue
        is_deduction = line.label.lower().startswith("less") and line.value > 0
        amount = -line.value if is_deduction else line.value
        if not amount:
            continue
        if is_debt:
            for count in range(2, len(printed) + 1):
                parts = printed[-count:]
                if not math.isclose(amount, sum(part[1] for part in parts), rel_tol=0.0015):
                    continue
                is_net = any(part[1] < 0 for part in parts)
                if all(part[2] for part in parts):
                    is_debt = False  # a subtotal of debt lines already counted
                elif is_net or line.label.lower().startswith("total"):
                    printed[-count:] = [(part[0], part[1], False) for part in parts]
                else:
                    continue
                break
        printed.append((line, amount, is_debt))
    return [line._replace(value=amount) for line, amount, counted in printed if counted]
