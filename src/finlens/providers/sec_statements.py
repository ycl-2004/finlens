"""Financial statements as the company printed them: one filing's pages, or SEC's bulk data sets.

`companyfacts` holds only standard tags and says nothing about which of them a statement prints.
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Iterable, Iterator
from datetime import date, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import NamedTuple
from xml.etree import ElementTree
from zipfile import ZipFile

from finlens.domain.balance_sheet import TOTAL_ASSETS_TAG, BalanceSheet, StatementLine

SEC_ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{accession}/{name}"
SEC_DATA_SET_URL = (
    "https://www.sec.gov/files/dera/data/financial-statement-data-sets/{year}q{quarter}.zip"
)
DATA_SET_PATTERN = "[0-9][0-9][0-9][0-9]q[1-4].zip"
ANNUAL_FORMS = frozenset({"10-K", "10-K/A"})

_SCALES = {"Thousands": 1e3, "Millions": 1e6, "Billions": 1e9}
_ENTITY_AXIS = "dei_LegalEntityAxis"
_HEADER_DATE = re.compile(
    r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.? (\d{1,2}), (\d{4})"
)
BALANCE_SHEET_TITLE = re.compile(
    r"balance sheet|financial (condition|position)|statements? of condition|assets and liabilities",
    re.IGNORECASE,
)


class PageRow(NamedTuple):
    tag: str
    custom: bool
    label: str
    values: list[float | None]  # one per column, None for an empty cell
    axis: str | None  # the breakdown this row belongs to, None on the statement itself
    member: str | None = None  # its part of that breakdown


class StatementPage(HTMLParser):
    """The report table of an SEC "R" page, which shows one statement of a filing."""

    def __init__(self, html: str) -> None:
        super().__init__()
        self.columns: list[date] = []
        self.months: list[int] = []  # length of each column's period, 0 for a date
        self.rows: list[PageRow] = []
        self.scale = 1.0  # of amounts of money
        self.share_scale = 1.0
        self._span = 1
        self._periods: list[int] = []  # the header row above the dates, by table column
        self._position = 0
        self._axis: str | None = None
        self._member: str | None = None
        self._cell: str | None = None
        self._text: list[str] = []
        self._is_member_row = False
        self._element = ""
        self._label = ""
        self._values: list[float | None] = []
        self._done = False
        self.feed(html)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._done:
            return
        attributes = {name: value or "" for name, value in attrs}
        if tag == "tr":
            self._is_member_row = attributes.get("class") == "rh"
            self._element, self._label, self._values = "", "", []
        elif tag in ("td", "th"):
            self._cell, self._text = attributes.get("class", ""), []
            self._span = int(attributes.get("colspan") or 1)
        elif tag == "a" and self._cell is not None and self._cell.startswith("pl"):
            match = re.search(r"defref_([^']+)'", attributes.get("onclick", ""))
            self._element = match.group(1) if match else ""

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if self._done:
            return
        if tag == "table":
            self._done = True  # what follows defines each element
        elif tag in ("td", "th") and self._cell is not None:
            self._end_cell(self._cell, " ".join("".join(self._text).split()))
            self._cell = None
        elif tag == "tr" and self._element:
            self._end_row()

    def _end_cell(self, kind: str, text: str) -> None:
        if kind == "tl":
            if scale := re.search(r"\$ in (\w+)", text):
                self.scale = _SCALES.get(scale.group(1), 1.0)
            if scale := re.search(r"shares in (\w+)", text):
                self.share_scale = _SCALES.get(scale.group(1), 1.0)
        elif kind == "th":
            if day := _HEADER_DATE.search(text):
                self.columns.append(datetime.strptime(" ".join(day.groups()), "%b %d %Y").date())
                above = self._periods[self._position : self._position + 1]
                self.months.append(above[0] if above else 0)
                self._position += self._span  # a column of footnotes widens the one before it
            else:
                period = re.search(r"(\d+) Months Ended", text)
                self._periods += [int(period.group(1)) if period else 0] * self._span
        elif kind.startswith("pl"):
            self._label = text
        elif kind in ("nump", "num", "text"):
            digits = re.sub(r"[^\d.]", "", text)
            if kind == "text" or not re.search(r"\d", digits):
                self._values.append(None)
            else:
                try:
                    amount = float(digits)
                except ValueError:
                    self._values.append(None)
                else:
                    neg = "(" in text or text.lstrip().startswith(("-", "\u2212"))
                    self._values.append(amount * self.scale * (-1 if neg else 1))

    def _end_row(self) -> None:
        if self._is_member_row:
            self._axis, _, self._member = self._element.partition("=")
            return
        prefix, _, name = self._element.partition("_")
        if not name.endswith("Abstract"):
            self.rows.append(
                PageRow(
                    name,
                    prefix != "us-gaap",
                    self._label,
                    self._values,
                    self._axis,
                    self._member,
                )
            )


def page_balance_sheet(page: StatementPage, period_end: date) -> BalanceSheet | None:
    """The column of `period_end`. None when the page is not a balance sheet for that date."""
    if period_end not in page.columns:
        return None
    column = page.columns.index(period_end)
    rows = [row for row in page.rows if len(row.values) > column]
    lines = [
        StatementLine(row.tag, row.custom, row.label, row.values[column] or 0.0)  # empty: a dash
        for row in rows
        if row.axis is None
    ]
    tags = [line.tag for line in lines]
    if TOTAL_ASSETS_TAG not in tags:
        return None
    # A line printed only in parts, such as by type of lender, is the sum of one breakdown.
    # By legal entity it belongs to a subsidiary that files with its parent.
    parts: dict[str, dict[tuple[str, str | None], PageRow]] = {}
    for row in rows:
        if row.axis not in (None, _ENTITY_AXIS) and row.tag not in tags:
            # A page can print one part twice, under two labels
            parts.setdefault(row.tag, {}).setdefault((row.axis, row.member), row)
    split = [
        StatementLine(
            tag,
            next(iter(members.values())).custom,
            next(iter(members.values())).label,
            sum(row.values[column] or 0.0 for row in members.values())
            if len({axis for axis, _ in members}) == 1
            else None,
        )
        for tag, members in parts.items()
    ]
    start = tags.index(TOTAL_ASSETS_TAG) + 1
    return BalanceSheet(period_end, [*lines[:start], *split, *lines[start:]])


def statement_pages(filing_summary: str, title: re.Pattern[str]) -> list[str]:
    """File names of the statements in `FilingSummary.xml` whose title matches."""
    names = []
    for report in ElementTree.fromstring(filing_summary).iter("Report"):
        name, file_name = report.findtext("ShortName", ""), report.findtext("HtmlFileName")
        if (
            file_name
            and report.findtext("MenuCategory") == "Statements"
            and title.search(name)
            and "parenthetical" not in name.lower()
        ):
            names.append(file_name)
    return names


def data_set_quarters(today: date, count: int) -> Iterator[tuple[int, int]]:
    """The most recent completed calendar quarters, newest first."""
    year, quarter = today.year, (today.month - 1) // 3 + 1
    for _ in range(count):
        year, quarter = (year - 1, 4) if quarter == 1 else (year, quarter - 1)
        yield year, quarter


def _table(archive: ZipFile, name: str) -> Iterator[dict[str, str]]:
    with archive.open(name) as raw:
        text = io.TextIOWrapper(raw, encoding="utf-8", errors="replace")
        yield from csv.DictReader(text, delimiter="\t", quoting=csv.QUOTE_NONE)


def read_balance_sheets(archives: Iterable[Path]) -> dict[str, BalanceSheet]:
    """The balance sheet of each company's newest 10-K in SEC's Financial Statement Data Sets."""
    newest: dict[str, tuple[str, str, BalanceSheet]] = {}  # cik -> period, filed, sheet
    for path in archives:
        with ZipFile(path) as archive:
            filings = {
                row["adsh"]: row
                for row in _table(archive, "sub.txt")
                if row["form"] in ANNUAL_FORMS and row["period"]
            }
            printed: dict[str, list[dict[str, str]]] = {}
            for row in _table(archive, "pre.txt"):
                if row["stmt"] == "BS" and row["inpth"] == "0" and row["adsh"] in filings:
                    printed.setdefault(row["adsh"], []).append(row)
            wanted = {
                (filing, row["tag"], row["version"])
                for filing, rows in printed.items()
                for row in rows
            }
            amounts: dict[tuple[str, str, str], float] = {}
            for row in _table(archive, "num.txt"):
                key = (row["adsh"], row["tag"], row["version"])
                if (
                    key in wanted
                    and row["ddate"] == filings[row["adsh"]]["period"]
                    and row["qtrs"] == "0"
                    and row["uom"] == "USD"
                    and not row["segments"]
                    and not row["coreg"]
                ):
                    amounts[key] = float(row["value"] or 0)  # an empty value is a printed dash
        for filing, rows in printed.items():
            submission = filings[filing]
            cik = submission["cik"].zfill(10)
            order = (submission["period"], submission["filed"])
            if cik in newest and newest[cik][:2] >= order:
                continue
            rows.sort(key=lambda row: (int(row["report"]), int(row["line"])))
            lines = []
            for row in rows:
                amount = amounts.get((filing, row["tag"], row["version"]))
                if amount is not None and row["negating"] == "1":
                    amount = -amount
                lines.append(
                    StatementLine(row["tag"], row["version"] == filing, row["plabel"], amount)
                )
            period_end = datetime.strptime(submission["period"], "%Y%m%d").date()
            newest[cik] = (*order, BalanceSheet(period_end, lines))
    return {cik: sheet for cik, (_, _, sheet) in newest.items()}
