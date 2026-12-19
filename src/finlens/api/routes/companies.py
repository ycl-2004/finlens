"""Company discovery, scheduled market updates and live single-company snapshots."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Annotated

import httpx
import psycopg
from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict

from finlens.agents.catalog import CatalogUpdater, RefreshStatus, daily_window, due_for_refresh
from finlens.agents.market import fetch_price_history
from finlens.api.deps import AppRuntime, Catalog
from finlens.domain.charts import (
    AnalystConsensus,
    AnnualPoint,
    PriceHistory,
    PricePeriod,
    PricePoint,
    QuarterlyPoint,
)
from finlens.domain.schemas import DCFResult, FilingPage, FilingSearch, ForecastSeed, MetricValue
from finlens.domain.screener import (
    CatalogState,
    CompanyCategories,
    CompanyDetail,
    CompanyFilters,
    CompanyPage,
    CompanyQuery,
)
from finlens.domain.tickers import Ticker
from finlens.providers.protocols import ResearchMarketProvider

router = APIRouter(prefix="/api/companies", tags=["companies"])


@router.get("")
def search_companies(query: Annotated[CompanyQuery, Query()], catalog: Catalog) -> CompanyPage:
    """Search tickers and issuer names, then filter and paginate one row per CIK."""
    return catalog.search(query)


@router.get("/categories")
def company_categories(
    filters: Annotated[CompanyFilters, Query()], catalog: Catalog
) -> CompanyCategories:
    """Count issuers and available metrics across all matches before pagination."""
    return catalog.categories(filters)


@router.get("/{ticker}")
def get_company(
    ticker: Ticker,
    catalog: Catalog,
) -> CompanyDetail:
    """Look up one issuer by any share class, including the source and period of each metric."""
    company = catalog.get(ticker)
    if company is None:
        raise HTTPException(404, "Ticker not found in the company snapshot.")
    return company


class MarketStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")
    snapshot: CatalogState
    refresh: RefreshStatus
    scheduled: bool
    next_scheduled_at: datetime | None
    due: bool


def _updater(request: Request) -> CatalogUpdater:
    runtime: AppRuntime = request.app.state.runtime
    if runtime.catalog is None:
        raise HTTPException(503, "Company index is not configured.")
    return runtime.catalog


@router.get("/refresh/status")
async def market_status(request: Request, catalog: Catalog) -> MarketStatus:
    """Snapshot availability, the UTC schedule and the most recent in-process attempt."""
    updater = _updater(request)
    state = await asyncio.to_thread(catalog.state)
    due, upcoming = daily_window(datetime.now(UTC), updater.hour)
    return MarketStatus(
        snapshot=state,
        refresh=updater.status,
        scheduled=updater.scheduled,
        next_scheduled_at=upcoming if updater.scheduled else None,
        due=due_for_refresh(state, due),
    )


@router.post("/refresh", status_code=202)
async def refresh_market(request: Request, response: Response) -> RefreshStatus:
    """Start or join one market refresh. The current snapshot stays readable during the import."""
    response.headers["Location"] = "/api/companies/refresh/status"
    return _updater(request).start()


class LiveSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticker: str
    fetched_at: datetime
    annual_history: dict[str, list[AnnualPoint]]
    quarterly_history: dict[str, list[QuarterlyPoint]]
    price_series: dict[str, list[PricePoint]]
    ground_truth_metrics: dict[str, MetricValue]
    dcf_results: dict[str, DCFResult]
    forecasts: dict[str, ForecastSeed]
    worker_notes: list[str]
    errors: list[str]


@router.post("/{ticker}/snapshot")
async def live_snapshot(ticker: Ticker, request: Request) -> LiveSnapshot:
    """Fetch one company's live metrics without updating a report, the screener or the LLM."""
    runtime: AppRuntime = request.app.state.runtime
    try:
        state = await runtime.live_snapshot(ticker)
    except KeyError as exc:
        raise HTTPException(404, "Unknown SEC ticker.") from exc
    except (httpx.HTTPError, TimeoutError, ValueError) as exc:
        raise HTTPException(503, "Cannot resolve the ticker with SEC.") from exc
    if not state["annual_history"] and not state["quarterly_history"] and not state["price_series"]:
        raise HTTPException(503, "No usable company financials or prices returned.")
    return LiveSnapshot.model_validate({"ticker": ticker, "fetched_at": datetime.now(UTC), **state})


@router.get("/{ticker}/filings")
def browse_filings(
    ticker: Ticker, query: Annotated[FilingSearch, Query()], request: Request
) -> FilingPage:
    """Browse indexed sections or search their text. Never ingest, embed or call a model."""
    runtime: AppRuntime = request.app.state.runtime
    if runtime.filing_repo is None:
        raise HTTPException(503, "Filing index is not configured.")
    try:
        return runtime.filing_repo.browse(ticker, query)
    except psycopg.Error as exc:
        raise HTTPException(503, "Filing index unavailable.") from exc


def _market(request: Request) -> ResearchMarketProvider:
    runtime: AppRuntime = request.app.state.runtime
    if runtime.market is None:
        raise HTTPException(503, "Market provider is not configured.")
    return runtime.market


@router.get("/{ticker}/prices")
async def prices(ticker: Ticker, request: Request, period: PricePeriod = "1y") -> PriceHistory:
    """Adjusted daily closes and returns relative to SPY for a selectable chart window."""
    try:
        return await fetch_price_history(_market(request), ticker, period)
    except (ConnectionError, TimeoutError) as exc:
        raise HTTPException(503, "Price history unavailable.") from exc


@router.get("/{ticker}/consensus")
async def consensus(ticker: Ticker, request: Request) -> AnalystConsensus:
    """Current analyst target prices and EPS estimates, independent of report generation."""
    try:
        return await _market(request).fetch_consensus(ticker)
    except (ConnectionError, TimeoutError) as exc:
        raise HTTPException(503, "Analyst estimates unavailable.") from exc
