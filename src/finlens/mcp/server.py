"""FinLens as MCP tools. No tool calls a language model, so none of them costs money."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from importlib.metadata import version
from typing import Annotated, Literal

import httpx
import psycopg
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field, ValidationError

from finlens.agents.drafts import MAX_DRAFT_CHARS, MAX_DRAFT_TICKERS
from finlens.agents.market import fetch_price_history
from finlens.agents.state import FinLensState
from finlens.api.archive import ReportRun, RunSummary
from finlens.api.deps import AppRuntime, KeptSnapshot
from finlens.domain.charts import PricePeriod
from finlens.domain.history import RunQuery
from finlens.domain.schemas import DraftCheck, ReverseDCFInputs, ScenarioOverrides
from finlens.domain.screener import SCREEN_METRICS, CompanyQuery
from finlens.domain.tickers import Ticker
from finlens.domain.valuation import compute_dcf_valuation, compute_scenarios, reverse_dcf
from finlens.mcp import views
from finlens.storage.company_repo import CatalogUnavailableError

# One fetch serves the calls an agent makes about a company in a row
SNAPSHOT_REUSE_SECONDS = 300.0
MAX_EXCERPTS = 10

_INSTRUCTIONS = """\
FinLens computes the figures of a US-listed company in code, from SEC XBRL filings and market \
prices, and returns each one with its unit, period and source. Amounts are US dollars and `pct` \
values are percentage points: 71.07 means 71.07%. Rates passed to value_dcf are decimals: 0.10 \
means 10%. No tool calls a language model.

Quote a figure as a tool returned it, and cite a filing excerpt as [chunk_id]. Before you present \
a write-up that states figures, pass it to verify_draft: it lists each figure that equals no \
FinLens figure of that company and each number it could not read. `backed` says the figures it \
read match. It does not confirm the metric, the period or the reasoning.
"""

_LIVE = ToolAnnotations(read_only_hint=True, open_world_hint=True)
_STORED = ToolAnnotations(read_only_hint=True, open_world_hint=False)
# Filings that are missing or newer are downloaded into FinLens's own index first
_INDEXING = ToolAnnotations(
    read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=True
)

_DATABASE_DOWN = (
    "The FinLens database does not answer or is not initialised. In the FinLens folder run "
    "`docker compose up -d --wait`, then `uv run finlens db-init`."
)

TickerArg = Annotated[Ticker, Field(description="US ticker as SEC lists it: NVDA, BRK-B")]


@contextmanager
def _reported() -> Iterator[None]:
    """Hand the caller a failure it can act on. Any other failure stays an internal error."""
    try:
        yield
    except ToolError:
        raise
    except (CatalogUnavailableError, ValueError) as exc:  # ValueError: an argument out of range
        raise ToolError(str(exc)) from exc
    except psycopg.Error as exc:
        raise ToolError(_DATABASE_DOWN) from exc
    except (httpx.HTTPError, ConnectionError, TimeoutError) as exc:
        raise ToolError(f"A data source did not answer: {exc or type(exc).__name__}") from exc


def _configured[Repo](repo: Repo | None, name: str) -> Repo:
    if repo is None:
        raise ToolError(f"The {name} is not configured.")
    return repo


def build_server(runtime: AppRuntime) -> MCPServer:
    server = MCPServer("finlens", instructions=_INSTRUCTIONS, version=version("finlens"))

    async def recent(ticker: str) -> KeptSnapshot:
        try:
            return await runtime.recent_snapshot(ticker, SNAPSHOT_REUSE_SECONDS)
        except KeyError as exc:
            raise ToolError(f"Unknown SEC ticker: {ticker}.") from exc

    def rows_or_errors[Row](state: FinLensState, rows: list[Row], what: str) -> list[Row]:
        if not rows:
            errors = "; ".join(state.get("errors", [])) or "none of its sources returned any"
            raise ToolError(f"No {what}: {errors}.")
        return rows

    @server.tool(title="Company snapshot", annotations=_LIVE)
    async def company_snapshot(ticker: TickerArg) -> views.CompanySnapshot:
        """Current figures of one company: the latest fiscal year and the trailing twelve months
        from SEC XBRL, valuation multiples and a 5-year DCF at today's price, and one year of
        risk measures against SPY. Each figure has its unit, period and source."""
        with _reported():
            kept = await recent(ticker)
            figures = list(kept.state.get("ground_truth_metrics", {}).values())
            rows_or_errors(kept.state, figures, f"figures for {ticker}")
            return views.company_snapshot(ticker, kept.state, kept.fetched_at)

    @server.tool(title="Financial statements by period", annotations=_LIVE)
    async def financial_history(
        ticker: TickerArg,
        frequency: views.Frequency = "annual",
        periods: Annotated[int, Field(ge=1, le=8, description="Latest periods to return")] = 5,
        fields: Annotated[
            list[str] | None,
            Field(
                description=f"Columns to return, all when omitted: {', '.join(views.STATEMENT_FIELDS)}"
            ),
        ] = None,
    ) -> views.FinancialHistory:
        """Income, cash flow and balance sheet amounts of up to 5 fiscal years or 8 quarters,
        oldest first, with the XBRL tag each amount was read from. Amounts are USD, margins are
        percentage points, eps_diluted is USD per share. A missing value is null."""
        with _reported():
            unknown = sorted(set(fields or ()) - set(views.STATEMENT_FIELDS))
            if unknown:
                raise ToolError(f"Unknown fields: {', '.join(unknown)}.")
            kept = await recent(ticker)
            history = (
                kept.state.get("annual_history", {})
                if frequency == "annual"
                else kept.state.get("quarterly_history", {})
            )
            rows = history.get(ticker, [])
            return views.financial_history(
                ticker,
                frequency,
                rows_or_errors(kept.state, rows, f"{frequency} statements for {ticker}"),
                fields or views.STATEMENT_FIELDS,
                periods,
            )

    @server.tool(title="Price history against SPY", annotations=_LIVE)
    async def price_history(
        ticker: TickerArg,
        period: PricePeriod = "1y",
        max_points: Annotated[int, Field(ge=2, le=120, description="Days to sample")] = 30,
    ) -> views.Prices:
        """Adjusted daily closes sampled evenly over the window, each with its 50-day average,
        its drawdown from the running high, and the return of the stock and of SPY rebased to
        100 on base_date. `trough` is the day of the deepest drawdown."""
        with _reported():
            market = _configured(runtime.market, "market data provider")
            return views.prices(await fetch_price_history(market, ticker, period), max_points)

    @server.tool(title="DCF valuation", annotations=_LIVE)
    async def value_dcf(
        ticker: TickerArg,
        wacc: Annotated[float | None, Field(description="Discount rate, 0.10 for 10%")] = None,
        fcf_growth_rate: Annotated[
            float | None, Field(description="Yearly free cash flow growth over the 5 years")
        ] = None,
        terminal_growth_rate: Annotated[
            float | None, Field(description="Growth after year 5, below the discount rate")
        ] = None,
    ) -> views.DcfValuation:
        """A 5-year discounted cash flow value per share from the company's own cash flow,
        debt, cash and share count. Without assumptions it returns FinLens's base, bear and bull
        cases. With any of the three rates it returns that one case, the others kept from the
        base case. Also the growth today's price assumes, and how the value moves with the
        discount rate and the terminal growth."""
        with _reported():
            kept = await recent(ticker)
            seed = kept.state.get("forecasts", {}).get(ticker)
            if seed is None or seed.scenarios is None:
                reason = seed.skip if seed else "; ".join(kept.state.get("errors", []))
                raise ToolError(f"No DCF for {ticker}: {reason or 'no financials'}.")
            changes = ScenarioOverrides(
                wacc=wacc,
                fcf_growth_rate=fcf_growth_rate,
                terminal_growth_rate=terminal_growth_rate,
            )
            if changes.model_dump(exclude_none=True):
                results = {"custom": compute_dcf_valuation(changes.apply(seed.scenarios.base))}
            else:
                cases = compute_scenarios(seed.scenarios)
                results = {"base": cases.base, "bear": cases.bear, "bull": cases.bull}
            inputs = next(iter(results.values())).inputs
            implied = (
                reverse_dcf(
                    ReverseDCFInputs.model_validate(inputs.model_dump(exclude={"growth_stages"}))
                )
                if inputs.current_price is not None
                else None
            )
            return views.dcf_valuation(ticker, results, implied, seed.notes)

    @server.tool(title="Screen US-listed companies", annotations=_STORED)
    async def screen_companies(
        filters: Annotated[
            list[str] | None,
            Field(
                description="Conditions as metric:operator:number, such as pe_ratio:lt:20. "
                f"Operators: lt, lte, eq, gte, gt. Metrics: {', '.join(SCREEN_METRICS)}"
            ),
        ] = None,
        q: Annotated[str, Field(description="Part of a ticker or company name")] = "",
        sector: Annotated[
            list[str] | None, Field(description="Sector names as `sectors` returns them")
        ] = None,
        industry: Annotated[
            list[str] | None, Field(description="Industry names as rows show")
        ] = None,
        sort_by: Annotated[
            str, Field(description="relevance, ticker, company_name or a metric")
        ] = "relevance",
        order: Literal["asc", "desc"] = "asc",
        limit: Annotated[int, Field(ge=1, le=50)] = 20,
        offset: Annotated[int, Field(ge=0)] = 0,
        metrics: Annotated[
            list[str] | None,
            Field(
                description="Metric columns to return. Default: market cap and those you filter or sort on"
            ),
        ] = None,
    ) -> views.Screen:
        """Filter and sort the stored index of US-listed companies by valuation, size, margins
        and growth. The index is rebuilt from SEC and Nasdaq files about once a day: `as_of`
        says when. `sectors` counts the matches by sector."""
        with _reported():
            catalog = _configured(runtime.company_repo, "company index")
            query = CompanyQuery(
                q=q,
                sector=sector or [],
                industry=industry or [],
                filter=filters or [],
                sort_by=sort_by,
                order=order,
                limit=limit,
                offset=offset,
            )
            columns = metrics or list(
                dict.fromkeys(
                    name
                    for name in ("market_cap_usd", *(c.metric for c in query.conditions), sort_by)
                    if name in SCREEN_METRICS
                )
            )
            unknown = sorted(set(columns) - set(SCREEN_METRICS))
            if unknown:
                raise ToolError(f"Unknown metrics: {', '.join(unknown)}.")
            page, categories = await asyncio.gather(
                asyncio.to_thread(catalog.search, query),
                asyncio.to_thread(catalog.categories, query),
            )
            return views.screen(page, categories.sectors, columns)

    @server.tool(title="Search a company's SEC filings", annotations=_INDEXING)
    async def search_filings(
        ticker: TickerArg,
        query: Annotated[str, Field(min_length=3, max_length=256, description="What to look for")],
        top_k: Annotated[int, Field(ge=1, le=MAX_EXCERPTS)] = 5,
    ) -> list[views.Excerpt]:
        """Passages of the company's latest 10-K, 10-Q and 8-K that match the query in meaning
        or wording, best first. Cite one as [chunk_id]. The first search of a company downloads
        and indexes those filings, which can take a minute."""
        with _reported():
            # The index lives in PostgreSQL: without it every session would download the filings again
            filings = _configured(runtime.filing_repo, "filing index")
            await asyncio.to_thread(filings.latest_filing_dates, ticker)
            try:
                hits = await runtime.orchestrator.search_filings(ticker, query, top_k=top_k)
            except KeyError as exc:
                raise ToolError(f"Unknown SEC ticker: {ticker}.") from exc
            return [views.excerpt(hit.chunk) for hit in hits]

    @server.tool(title="Read filing excerpts by id", annotations=_STORED)
    async def read_filing_excerpts(
        chunk_ids: Annotated[list[str], Field(min_length=1, max_length=MAX_EXCERPTS)],
    ) -> views.Excerpts:
        """The stored text of filing excerpts, by the chunk_id a search or a report gave."""
        with _reported():
            filings = _configured(runtime.filing_repo, "filing index")
            found = {c.chunk_id: c for c in await asyncio.to_thread(filings.by_ids, chunk_ids)}
            return views.Excerpts(
                excerpts=[views.excerpt(found[i]) for i in chunk_ids if i in found],
                missing=[i for i in chunk_ids if i not in found],
            )

    @server.tool(title="Check a draft's figures", annotations=_LIVE)
    async def verify_draft(
        draft: Annotated[
            str, Field(min_length=1, max_length=MAX_DRAFT_CHARS, description="The text")
        ],
        tickers: Annotated[
            list[Ticker],
            Field(
                min_length=1, max_length=MAX_DRAFT_TICKERS, description="The companies it is about"
            ),
        ],
    ) -> DraftCheck:
        """Check every dollar amount, percentage and multiple a text states against FinLens's
        own figures of the named companies, statement history included, and against the filing
        excerpts it cites as [chunk_id]. The figures are fetched here, never taken from you.
        `unbacked_figures` equal nothing FinLens holds for that company. `unread_numbers` look
        like figures but carry no $, % or x, so nothing checked them: rewrite or check them
        yourself. `backed` does not confirm that a figure is the right metric or period."""
        with _reported():
            try:
                return await runtime.check_draft(draft, tickers)
            except KeyError as exc:
                raise ToolError(f"Unknown SEC ticker among {', '.join(tickers)}.") from exc

    @server.tool(title="List saved reports", annotations=_STORED)
    async def list_reports(
        ticker: Annotated[
            Ticker | None, Field(description="Only reports about this company")
        ] = None,
        limit: Annotated[int, Field(ge=1, le=50)] = 10,
    ) -> list[RunSummary]:
        """Reports that FinLens wrote and checked earlier, newest first."""
        with _reported():
            archive = _configured(runtime.run_repo, "report archive")
            page = await asyncio.to_thread(archive.page, RunQuery(ticker=ticker, limit=limit))
            return [RunSummary.model_validate(row) for row in page.items]

    @server.tool(title="Read a saved report", annotations=_STORED)
    async def read_report(
        run_id: Annotated[str, Field(min_length=1, max_length=64, description="From list_reports")],
    ) -> views.SavedReport:
        """A saved report's text and what its check found. `verification.status` is verified,
        flagged (figures left unbacked after two rewrites) or skipped (written without the check)."""
        with _reported():
            archive = _configured(runtime.run_repo, "report archive")
            payload = await asyncio.to_thread(archive.get, run_id)
            try:
                run = ReportRun.model_validate(payload) if payload else None
            except ValidationError as exc:
                raise ToolError(
                    "This report was saved in a form that this version cannot read."
                ) from exc
            if run is None or run.report is None:
                raise ToolError(f"No saved report {run_id}.")
            return views.saved_report(run, run.report)

    return server
