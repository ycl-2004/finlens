"""Compare the benchmark's frozen inputs with the filings as printed, Nasdaq and the Treasury.

The benchmark derives its expected values from the snapshot the system reads, so a wrong source
figure scores as correct. Here the lines are found by their printed label, while `sec_edgar`
picks them by XBRL tag, prices come from Nasdaq instead of Yahoo, and the risk-free rate from the
Treasury instead of FRED.
"""

from __future__ import annotations

import csv
import re
from collections.abc import Iterable, Sequence
from datetime import date, datetime
from pathlib import Path
from typing import Any, NamedTuple

import httpx

from finlens.domain.balance_sheet import SHEET_TOTAL_TAG, debt_lines, plain_label
from finlens.domain.ratios import MAX_QUARTER_DAYS, MIN_QUARTER_DAYS
from finlens.domain.schemas import (
    AnnualFinancialStatement,
    MarketSnapshot,
    PriceBar,
    QuarterlyFinancialStatement,
    RiskFreeRateQuote,
)
from finlens.providers.sec_edgar import SecEdgarProvider
from finlens.providers.sec_statements import StatementPage, page_balance_sheet, statement_pages

NASDAQ_HISTORY_URL = (
    "https://api.nasdaq.com/api/quote/{ticker}/historical"
    "?assetclass={kind}&fromdate={start}&todate={end}&limit=999"
)
TREASURY_YIELDS_URL = (
    "https://home.treasury.gov/resource-center/data-chart-center/interest-rates"
    "/daily-treasury-rates.csv/{year}/all?type=daily_treasury_yield_curve"
    "&field_tdr_date_value={year}&page&_format=csv"
)
SOURCE_CHECK_PATH = Path("evals/results/source_check.md")
TOLERANCE = 0.001  # statements print millions
SHARES_TOLERANCE = 0.02  # the cover counts shares some weeks before the snapshot
CLOSE_ITEM = "close"
SHARES_ITEM = "shares behind market cap"
RATE_ITEM = "10-year Treasury yield, %"
_TEN_QS = 4  # with the 10-K and prior-year columns these print the last eight quarters

_STATEMENT_TITLE = re.compile(
    r"^(?!.*(comprehensive|equity)).*(income|operations|earnings|cash flow|balance sheet"
    r"|financial (condition|position))",
    re.IGNORECASE,
)
# First pattern found in a filing wins
_LABELS: dict[str, tuple[str, ...]] = {
    "revenue": (r"total (net )?(revenues?|sales)", r"(net )?(revenues?|sales)( to customers)?"),
    "gross_profit": (r"gross (profit|margin)",),
    "cost_of_revenue": (
        r"total costs? of (sales|revenues?)",
        r"costs? of (sales|revenues?|(goods|products) sold)|merchandise costs",
    ),
    "operating_income": (
        r"operating income( \(loss\))?(, total)?|income( \(loss\))? from operations",
    ),
    "net_income": (
        r"(consolidated )?net (income|earnings) attributable to (?!non).*",
        r"net (income|earnings)( \(loss\))?",
    ),
    "operating_cash_flow": (
        r".*operating activit.*including discontinued operation.*",
        r"(?!.*discontinued)(net )?cash (flows )?(provided|generated|from).*operati(ng activities|ons)",
    ),
    "capex": (
        r"(purchases?|additions?|payments?)( (for|of|to|related to|acquisition))+ property\b"
        r"(?!.*(accrued|payable)).*",
        r"capital expenditures",
    ),
    "shareholders_equity": (r"(?!total liabilities).*holders.? equity", r"total equity"),
}
_FLOWS = tuple(name for name in _LABELS if name not in ("cost_of_revenue", "shareholders_equity"))

Printed = dict[tuple[str, int, date], float]  # field, months, period end


class Comparison(NamedTuple):
    ticker: str
    item: str
    period: str
    ours: float | None
    source: float | None
    tolerance: float = TOLERANCE

    @property
    def agrees(self) -> bool | None:
        """None when only one side has a figure."""
        if self.ours is None or self.source is None:
            return None
        return abs(self.ours - self.source) <= self.tolerance * abs(self.source)


def printed_figures(pages: Sequence[StatementPage]) -> Printed:
    """What one filing prints for each field, by length of period and end date."""
    found: Printed = {}
    for field, patterns in _LABELS.items():
        for pattern in patterns:
            matches = [
                (page, row)
                for page in pages
                for row in page.rows
                if row.axis is None and re.fullmatch(pattern, plain_label(row.label), re.IGNORECASE)
            ]
            for page, row in matches:
                for length, end, value in zip(page.months, page.columns, row.values, strict=False):
                    if value is not None:
                        amount = abs(value) if field == "capex" else value
                        found.setdefault((field, length, end), amount)
            if matches:
                break
    for (field, length, end), revenue in list(found.items()):
        cost = found.get(("cost_of_revenue", length, end))
        if field == "revenue" and cost is not None:
            found.setdefault(("gross_profit", length, end), revenue - abs(cost))
    return found


def compare_statements(
    printed: Printed,
    annuals: Sequence[AnnualFinancialStatement],
    quarters: Sequence[QuarterlyFinancialStatement],
) -> list[Comparison]:
    """The last two fiscal years and every quarter the filings cover."""
    results = []
    for year in annuals[-2:]:
        period = f"FY{year.fiscal_year}"
        for field in (*_FLOWS, "shareholders_equity", "total_debt"):
            months = 12 if field in _FLOWS else 0
            source = printed.get((field, months, year.period_end))
            ours = getattr(year, field)
            results.append(Comparison(year.ticker, field, period, ours, source))

    def year_to_date(field: str, end: date) -> float | None:
        lengths = [m for name, m, day in printed if name == field and day == end and m]
        is_year_end = any(end == year.period_end for year in annuals)
        lengths = [m for m in lengths if (m == 12) == is_year_end]
        return printed[field, max(lengths), end] if lengths else None

    for quarter in quarters:
        # By date, as the oldest quarter has none before it in the snapshot
        previous = next(
            (
                day
                for _, months, day in printed
                if months
                and MIN_QUARTER_DAYS <= (quarter.period_end - day).days <= MAX_QUARTER_DAYS
            ),
            None,
        )
        for field in _FLOWS:
            source = printed.get((field, 3, quarter.period_end))
            if source is None:
                source = year_to_date(field, quarter.period_end)
                if quarter.fiscal_quarter != "Q1" and source is not None:
                    before = year_to_date(field, previous) if previous else None
                    source = None if before is None else source - before
            period = f"{quarter.fiscal_quarter} {quarter.fiscal_year}"
            results.append(
                Comparison(quarter.ticker, field, period, getattr(quarter, field), source)
            )
    return results


def compare_prices(
    ticker: str, bars: Iterable[PriceBar], closes: dict[date, float]
) -> list[Comparison]:
    return [
        Comparison(
            ticker, CLOSE_ITEM, bar.trade_date.isoformat(), bar.close, closes.get(bar.trade_date)
        )
        for bar in bars
    ]


def compare_rate(quote: RiskFreeRateQuote, treasury_csv: str) -> Comparison:
    """The Treasury publishes the yields that the FRED series DGS10 repeats."""
    yields = {
        datetime.strptime(row["Date"], "%m/%d/%Y").date(): float(row["10 Yr"])
        for row in csv.DictReader(treasury_csv.splitlines())
        if row["10 Yr"]
    }
    day = quote.as_of_date
    return Comparison("US Treasury", RATE_ITEM, day.isoformat(), quote.rate * 100, yields.get(day))


def shares_on_cover(page: StatementPage) -> float | None:
    """All share classes together, as the cover page of a 10-Q or 10-K counts them."""
    counts = [
        sum(filter(None, row.values))
        for row in page.rows
        if row.tag == "EntityCommonStockSharesOutstanding"
    ]
    return sum(counts) / page.scale * page.share_scale if counts else None


async def _nasdaq_closes(
    client: httpx.AsyncClient, ticker: str, bars: Sequence[PriceBar]
) -> dict[date, float]:
    url = NASDAQ_HISTORY_URL.format(
        ticker=ticker,
        kind="etf" if ticker == "SPY" else "stocks",
        start=bars[0].trade_date,
        end=bars[-1].trade_date,
    )
    response = await client.get(url, headers={"User-Agent": "FinLens/0.1"})
    response.raise_for_status()
    return {
        datetime.strptime(row["date"], "%m/%d/%Y").date(): float(re.sub(r"[$,]", "", row["close"]))
        for row in response.json()["data"]["tradesTable"]["rows"]
    }


def _newest_filings(payload: dict[str, Any], until: date) -> list[str]:
    """Accession numbers of the filings the snapshot was built from, newest first."""
    facts = payload["facts"]["us-gaap"][SHEET_TOTAL_TAG]["units"]["USD"]
    filings = sorted({(item["filed"], item["accn"], item["form"]) for item in facts}, reverse=True)
    known = [(accn, form) for filed, accn, form in filings if filed <= until.isoformat()]
    annual = [accn for accn, form in known if form == "10-K"][:1]
    recent = [accn for accn, form in known if form == "10-Q"][:_TEN_QS]
    return [accn for accn, _ in known if accn in (*annual, *recent)]


async def _check_company(
    sec: SecEdgarProvider, client: httpx.AsyncClient, snapshot: dict[str, Any], ticker: str
) -> list[Comparison]:
    annuals = [AnnualFinancialStatement.model_validate(s) for s in snapshot["annuals"][ticker]]
    quarters = [QuarterlyFinancialStatement.model_validate(s) for s in snapshot["quarters"][ticker]]
    market = MarketSnapshot.model_validate(snapshot["market_snapshots"][ticker])
    cik = snapshot["identities"][ticker]["cik"]
    payload = await sec.fetch_companyfacts_raw(cik)
    filings = _newest_filings(payload, date.fromisoformat(snapshot["snapshot_date"]))
    printed: Printed = {}
    for accession in filings:
        summary = await sec.fetch_filing_file(cik, accession, "FilingSummary.xml")
        pages = [
            StatementPage(await sec.fetch_filing_file(cik, accession, name))
            for name in statement_pages(summary, _STATEMENT_TITLE)
        ]
        for key, value in printed_figures(pages).items():
            printed.setdefault(key, value)
        for year in annuals[-2:]:
            for page in pages:
                sheet = page_balance_sheet(page, year.period_end)
                debt = debt_lines(sheet.lines) if sheet else None
                if debt is not None:
                    total = sum(line.value or 0.0 for line in debt)
                    printed.setdefault(("total_debt", 0, year.period_end), total)
    cover = StatementPage(await sec.fetch_filing_file(cik, filings[0], "R1.htm"))
    cap, price = market.market_cap, market.current_price
    shares = cap / price if cap and price else None
    return [
        *compare_statements(printed, annuals, quarters),
        *compare_prices(ticker, market.bars, await _nasdaq_closes(client, ticker, market.bars)),
        Comparison(
            ticker,
            SHARES_ITEM,
            market.as_of_date.isoformat(),
            shares,
            shares_on_cover(cover),
            SHARES_TOLERANCE,
        ),
    ]


async def check_snapshot(snapshot: dict[str, Any], sec: SecEdgarProvider) -> list[Comparison]:
    benchmark = [PriceBar.model_validate(bar) for bar in snapshot["spy_bars"]]
    quote = RiskFreeRateQuote.model_validate(snapshot["risk_free_rate"])
    async with httpx.AsyncClient(timeout=30) as client:
        url = TREASURY_YIELDS_URL.format(year=quote.as_of_date.year)
        rates = await client.get(url, headers={"User-Agent": "FinLens/0.1"})
        rates.raise_for_status()
        results = [compare_rate(quote, rates.text)]
        results += compare_prices("SPY", benchmark, await _nasdaq_closes(client, "SPY", benchmark))
        for ticker in snapshot["identities"]:
            results += await _check_company(sec, client, snapshot, ticker)
    return results


def render_source_check(snapshot_date: str, results: Sequence[Comparison]) -> str:
    """Counts per company, then every figure that differs or has no counterpart."""

    def figure(value: float | None) -> str:
        return "none" if value is None else f"{value:,.2f}" if value < 1e6 else f"{value:,.0f}"

    lines = [
        "# Source Check of the Benchmark Snapshot",
        "",
        f"Snapshot of `{snapshot_date}`. Statement figures are compared with the lines printed in "
        "the 10-K and 10-Qs, closing prices with Nasdaq, the share count behind the market cap "
        "with the cover page of the newest filing, and the risk-free rate with the Treasury.",
        "",
        "| Company | Statement figures equal | Closing prices equal | Share count or rate equal |",
        "| :--- | ---: | ---: | ---: |",
    ]
    columns = {CLOSE_ITEM: 1, SHARES_ITEM: 2, RATE_ITEM: 2}  # every other item is in column 0
    for ticker in dict.fromkeys(result.ticker for result in results):
        compared: tuple[list[bool], ...] = ([], [], [])
        for result in results:
            if result.ticker == ticker and result.agrees is not None:
                compared[columns.get(result.item, 0)].append(result.agrees)
        counts = [f"{sum(group)} of {len(group)}" if group else "" for group in compared]
        lines.append(f"| {ticker} | {' | '.join(counts)} |")

    lines += ["", "## Differences", "", "| Company | Figure | Period | Snapshot | Source |"]
    lines += ["| :--- | :--- | :--- | ---: | ---: |"]
    lines += [
        f"| {r.ticker} | {r.item} | {r.period} | {figure(r.ours)} | {figure(r.source)} |"
        for r in results
        if r.agrees is False or (r.ours is None and r.source is not None)
    ]
    unchecked: dict[tuple[str, str], list[str]] = {}
    for r in results:
        if r.source is None and r.ours is not None:
            unchecked.setdefault((r.ticker, r.period), []).append(r.item)
    lines += ["", "## Not Found in the Source", ""]
    lines += [
        f"- {ticker} {period}: {', '.join(i)}" for (ticker, period), i in unchecked.items()
    ] or ["Every figure was found."]
    return "\n".join(lines) + "\n"
