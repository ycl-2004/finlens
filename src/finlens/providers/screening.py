"""Stream the SEC bulk archive one issuer at a time and join Nasdaq's stock screener."""

from __future__ import annotations

import ast
import asyncio
import hashlib
import json
import logging
from collections import defaultdict
from collections.abc import Iterator
from datetime import UTC, date, datetime
from functools import cache
from pathlib import Path
from typing import Any, Literal, NamedTuple
from zipfile import ZipFile

import httpx
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat

from finlens.domain.balance_sheet import BalanceSheet
from finlens.domain.schemas import (
    AnnualFinancialStatement,
    CompanyIdentity,
    MarketSnapshot,
    QuarterlyFinancialStatement,
)
from finlens.domain.screener import CatalogState, CompanyDetail, is_current, screen_company
from finlens.domain.tickers import canonical_ticker
from finlens.providers.sec_edgar import (
    SEC_TICKERS_URL,
    SecEdgarProvider,
    TaggedDebt,
    parse_companyfacts_to_annual_statements,
    parse_companyfacts_to_quarterly_statements,
    parse_ticker_map,
    settles_debt,
    tagged_debt,
    with_printed_cash,
    with_printed_debt,
)
from finlens.providers.sec_statements import (
    DATA_SET_PATTERN,
    SEC_DATA_SET_URL,
    data_set_quarters,
    read_balance_sheets,
)

logger = logging.getLogger(__name__)

SEC_BULK_URL = "https://www.sec.gov/Archives/edgar/daily-index/xbrl/companyfacts.zip"
NASDAQ_URL = (
    "https://api.nasdaq.com/api/screener/stocks?tableonly=true&limit=10000&offset=0&download=true"
)
DATA_SETS = 4  # quarters that together hold everyone's newest 10-K
# An odd filing breaks a company or two, a changed SEC format or a bug of ours far more. Past one
# company in a hundred (79 of 7,935) an import keeps the published snapshot instead.
MAX_FAILED_SHARE = 0.01
_UNREADABLE = "unreadable_facts"


@cache
def rules_hash() -> str:
    """Changes with the code that turns SEC files into metrics, so that stored ones are redone.

    All of `domain` counts: an unneeded rebuild costs a download, a missed one keeps old figures.
    Comments and layout do not, as they cannot change a figure.
    """
    package = Path(__file__).parents[1]
    providers = ("screening.py", "sec_edgar.py", "sec_statements.py")
    digest = hashlib.sha256()
    for path in (
        *sorted((package / "domain").glob("*.py")),
        *(package / "providers" / name for name in providers),
    ):
        digest.update(ast.dump(ast.parse(path.read_bytes())).encode())
    return digest.hexdigest()


def _save(client: httpx.Client, url: str, path: Path, user_agent: str) -> None:
    with client.stream("GET", url, headers={"User-Agent": user_agent}) as response:
        response.raise_for_status()
        _write(response, path)


def _write(response: httpx.Response, path: Path) -> None:
    with path.open("wb") as output:
        for block in response.iter_bytes(chunk_size=512 * 1024):
            output.write(block)


def _download_data_sets(client: httpx.Client, directory: Path, user_agent: str) -> None:
    """SEC publishes a quarter some weeks after it ends, so the newest one can be missing."""
    saved = 0
    for position, (year, quarter) in enumerate(
        data_set_quarters(datetime.now(UTC).date(), DATA_SETS + 1)
    ):
        if saved == DATA_SETS:
            return
        try:
            url = SEC_DATA_SET_URL.format(year=year, quarter=quarter)
            _save(client, url, directory / url.rsplit("/", 1)[1], user_agent)
        except httpx.HTTPStatusError as exc:
            if position or exc.response.status_code != httpx.codes.NOT_FOUND:
                raise
        else:
            saved += 1


def download_sources(
    directory: Path, user_agent: str, previous: CatalogState | None = None
) -> tuple[str, str | None] | None:
    """Avoid the bulk files if the directories, SEC's archive and the rules are unchanged."""
    with httpx.Client(timeout=60, follow_redirects=True) as client:
        digest = hashlib.sha256()
        for name, url in (("company_tickers.json", SEC_TICKERS_URL), ("nasdaq.json", NASDAQ_URL)):
            # The SEC contact email is only intended for SEC requests.
            agent = "FinLens/0.1" if url == NASDAQ_URL else user_agent
            response = client.get(url, headers={"User-Agent": agent})
            response.raise_for_status()
            (directory / name).write_bytes(response.content)
            digest.update(hashlib.sha256(response.content).digest())

        fingerprint = f"{rules_hash()}-{digest.hexdigest()}"
        headers = {"User-Agent": user_agent}
        if (
            previous
            and previous.companies
            and previous.directory_hash == fingerprint
            and previous.facts_modified
        ):
            headers["If-Modified-Since"] = previous.facts_modified
        with client.stream("GET", SEC_BULK_URL, headers=headers) as response:
            if response.status_code == 304 and "If-Modified-Since" in headers:
                return None
            response.raise_for_status()
            # A server may return the full representation despite the conditional request.
            if "If-Modified-Since" in headers and (
                response.headers.get("Last-Modified") == headers["If-Modified-Since"]
            ):
                return None
            _write(response, directory / "companyfacts.zip")
            modified = response.headers.get("Last-Modified")
        _download_data_sets(client, directory, user_agent)
        return fingerprint, modified


class _NasdaqRow(BaseModel):
    # The screener also supplies prices, volumes and other columns unrelated to this index.
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    symbol: str
    sector: str | None
    industry: str | None
    market_cap: FiniteFloat | Literal[""] | None = Field(alias="marketCap")


def _market_rows(path: Path, as_of: date) -> dict[str, MarketSnapshot]:
    data = json.loads(path.read_bytes())["data"]
    rows = data["rows"]
    if not rows or int(data.get("totalrecords", len(rows))) > len(rows):
        raise ValueError("Missing or truncated Nasdaq screener data.")
    market = {}
    for row in rows:
        quote = _NasdaqRow.model_validate(row)
        ticker = canonical_ticker(quote.symbol.replace("/", "-"))
        cap = quote.market_cap
        market[ticker] = MarketSnapshot(
            ticker=ticker,
            as_of_date=as_of,
            sector=quote.sector or None,
            industry=quote.industry or None,
            market_cap=cap if isinstance(cap, float) and cap > 0 else None,
        )
    return market


def _no_annual_reason(payload: dict[str, Any]) -> str:
    if not payload:
        return "no_companyfacts"
    facts = payload["facts"]
    if "us-gaap" not in facts:
        return "ifrs_only" if "ifrs-full" in facts else "no_us_gaap_facts"
    if any(
        item.get("form") in {"20-F", "40-F", "20-F/A", "40-F/A"}
        for concept in facts["us-gaap"].values()
        for entries in concept["units"].values()
        for item in entries
    ):
        return "us_gaap_20f_40f"
    return "us_gaap_no_10k_annual"


class _Issuer(NamedTuple):
    listings: list[CompanyIdentity]
    annuals: list[AnnualFinancialStatement]
    quarters: list[QuarterlyFinancialStatement]
    market: MarketSnapshot
    no_annual_reason: str

    def screened(self) -> CompanyDetail:
        return screen_company(
            identity=self.listings[0],
            tickers=[listing.ticker for listing in self.listings],
            annuals=self.annuals[-5:],
            quarters=self.quarters,
            market=self.market,
            no_annual_reason=self.no_annual_reason,
        )


class _Failures:
    """The companies an unexpected error hit. One is always borne, too many end the import."""

    def __init__(self, companies: int) -> None:
        self._companies = companies
        self._allowed = max(1, int(companies * MAX_FAILED_SHARE))
        self.errors: dict[str, str] = {}  # the type of the error by symbol

    def __str__(self) -> str:
        return ", ".join(f"{ticker} ({error})" for ticker, error in self.errors.items())

    def add(self, ticker: str, error: Exception) -> None:
        """Call from an `except` block, so that the log holds the traceback."""
        logger.exception("Unexpected error while processing %s", ticker)
        self.errors[ticker] = type(error).__name__
        if len(self.errors) > self._allowed:
            raise ValueError(
                f"Unexpected errors in {len(self.errors)} of {self._companies} companies: {self}. "
                "Refusing to publish the snapshot."
            ) from error


def _read_issuer(
    listings: list[CompanyIdentity],
    market: MarketSnapshot,
    payload: dict[str, Any],
    sheet: BalanceSheet | None,
) -> tuple[_Issuer, TaggedDebt | None]:
    """One company from its SEC facts, and the debt tags if its 10-K has still to settle them."""
    ticker, cik = listings[0].ticker, listings[0].cik
    annuals: list[AnnualFinancialStatement] = []
    quarters: list[QuarterlyFinancialStatement] = []
    reason = ""
    try:
        annuals = parse_companyfacts_to_annual_statements(
            ticker=ticker, cik=cik, payload=payload, years=10
        )
        if annuals:
            quarters = parse_companyfacts_to_quarterly_statements(
                ticker=ticker, cik=cik, payload=payload, annual_statements=annuals
            )
        else:
            reason = _no_annual_reason(payload)
    except ValueError:
        # Impossible figures in one company's filings are expected, so they count as no failure
        logger.exception("The SEC facts of %s cannot be read", ticker)
        annuals, quarters, reason = [], [], _UNREADABLE
    issuer = _Issuer(listings, annuals, quarters, market, reason)
    if not annuals:
        return issuer, None
    newest = annuals[-1]
    tags = tagged_debt(payload, newest.period_end)
    if sheet is not None:
        annuals[-1] = with_printed_cash(with_printed_debt(newest, sheet, tags), sheet)
    is_open = is_current(newest.period_end, market.as_of_date) and not settles_debt(sheet, newest)
    return issuer, tags if is_open else None


def _screened(issuer: _Issuer, failures: _Failures) -> CompanyDetail:
    try:
        return issuer.screened()
    except Exception as exc:
        failures.add(issuer.listings[0].ticker, exc)
        unreadable = issuer._replace(annuals=[], quarters=[], no_annual_reason=_UNREADABLE)
        return unreadable.screened()


async def _read_filings(
    sec: SecEdgarProvider, unsettled: list[tuple[_Issuer, TaggedDebt]], failures: _Failures
) -> None:
    # A few at a time, so that an analysis running meanwhile does not queue behind them all
    few = asyncio.Semaphore(8)

    async def settle(issuer: _Issuer, tags: TaggedDebt) -> None:
        async with few:
            try:
                issuer.annuals[-1] = await sec.settle_balances(issuer.annuals[-1], tags)
            except Exception as exc:
                # The tagged figures stand, as they do when SEC does not answer
                failures.add(issuer.listings[0].ticker, exc)

    await asyncio.gather(*(settle(issuer, tags) for issuer, tags in unsettled))


def iter_companies(
    directory: Path, as_of: date, sec: SecEdgarProvider | None = None
) -> Iterator[CompanyDetail]:
    """Use the first SEC symbol per CIK for the quote, never sum share classes.

    The data sets cannot settle the debt of every company: they lack the newest filings and the
    total of a line split by type of debt. With `sec` these companies come last, their balance
    sheets read from the filings themselves.

    An unexpected error in one company leaves the others in the index. Raises `ValueError` once
    more than `MAX_FAILED_SHARE` of the companies have had one.
    """
    raw = json.loads((directory / "company_tickers.json").read_bytes())
    identities = parse_ticker_map(raw)
    if not identities or len(identities) != len(raw):
        raise ValueError("Invalid or duplicate entries in the SEC directory.")
    issuers: dict[str, list[CompanyIdentity]] = defaultdict(list)
    for identity in identities.values():
        issuers[identity.cik].append(identity)
    markets = _market_rows(directory / "nasdaq.json", as_of)
    data_sets = sorted(directory.glob(DATA_SET_PATTERN))
    if not data_sets:
        logger.warning("No SEC statement data sets: total debt comes from standard tags alone.")
    sheets = read_balance_sheets(data_sets)
    failures = _Failures(len(issuers))
    unsettled: list[tuple[_Issuer, TaggedDebt]] = []
    with ZipFile(directory / "companyfacts.zip") as archive:
        files = set(archive.namelist())
        for cik, listings in issuers.items():
            ticker = listings[0].ticker
            market = markets.get(ticker) or MarketSnapshot(ticker=ticker, as_of_date=as_of)
            # What stands for a company whose files break the code that reads them
            issuer = _Issuer(listings, [], [], market, _UNREADABLE)
            tags: TaggedDebt | None = None
            try:
                filename = f"CIK{cik}.json"
                payload = json.loads(archive.read(filename)) if filename in files else {}
                issuer, tags = _read_issuer(listings, market, payload, sheets.get(cik))
            except Exception as exc:
                failures.add(ticker, exc)
            if sec is not None and tags is not None:
                unsettled.append((issuer, tags))
            else:
                yield _screened(issuer, failures)
    if sec is not None and unsettled:
        logger.info("Reading the 10-K balance sheets of %d companies.", len(unsettled))
        asyncio.run(_read_filings(sec, unsettled, failures))
        for issuer, _ in unsettled:
            yield _screened(issuer, failures)
    if failures.errors:
        logger.warning(
            "Unexpected errors in %d of %d companies: %s",
            len(failures.errors),
            len(issuers),
            failures,
        )
