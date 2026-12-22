"""Runtime service wiring and the run archive for FastAPI routes and the CLI."""

from __future__ import annotations

import asyncio
import logging
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Annotated, Any

import psycopg
from fastapi import Depends, HTTPException, Request

from finlens.agents.catalog import CatalogUpdater
from finlens.agents.drafts import check_company_draft
from finlens.agents.graph import FinLensOrchestrator
from finlens.agents.llm_client import LLMClient, OpenAICompatLLMClient
from finlens.agents.reports import ReportJob, ReportJobs
from finlens.agents.state import FinLensState
from finlens.config import Settings, get_settings
from finlens.domain.history import (
    RefreshRejectedError,
    ReportRequest,
    RunPage,
    RunQuery,
    has_quote,
    validate_replacement,
)
from finlens.domain.schemas import DraftCheck
from finlens.providers.fred import FredMacroProvider
from finlens.providers.market_data import YFinanceMarketProvider
from finlens.providers.protocols import ResearchMarketProvider
from finlens.providers.sec_edgar import SecEdgarProvider
from finlens.providers.sec_filings import SecFilingTextProvider
from finlens.rag.embeddings import create_embedding_provider
from finlens.rag.retriever import HybridFilingRetriever
from finlens.storage.company_repo import CatalogUnavailableError, CompanyRepository
from finlens.storage.db import DatabaseManager
from finlens.storage.filing_repo import FilingRepository
from finlens.storage.llmops_repo import LLMOpsRepository
from finlens.storage.run_repo import AnalysisRunRepository, summarize_run

logger = logging.getLogger(__name__)

# A draft is checked against the figures its writer was given. A quote moves during the trading
# day: a figure read from a snapshot an hour ago still has to match.
DRAFT_FIGURES_MAX_AGE_SECONDS = 3600.0
_MAX_KEPT_SNAPSHOTS = 32


@dataclass(frozen=True)
class KeptSnapshot:
    """A company's figures as they were handed out, and when they were fetched."""

    state: FinLensState
    fetched_at: datetime


def _sec_provider(settings: Settings) -> SecEdgarProvider:
    return SecEdgarProvider(
        user_agent=settings.sec_user_agent, rate_limit_rps=settings.sec_rate_limit_rps
    )


@dataclass
class AppRuntime:
    """Shared runtime container: orchestrator, telemetry repo, and the run archive.

    Runs are archived in PostgreSQL (`analysis_runs`) so history and replay survive restarts and
    include CLI runs. A bounded in-process LRU keeps the latest runs readable when the database
    is down, and serves as the whole archive when no run repository is configured.
    """

    settings: Settings
    orchestrator: FinLensOrchestrator
    llm_client: LLMClient
    llmops_repo: LLMOpsRepository | None = None
    run_repo: AnalysisRunRepository | None = None
    company_repo: CompanyRepository | None = None
    filing_repo: FilingRepository | None = None
    market: ResearchMarketProvider | None = None
    catalog: CatalogUpdater | None = None
    prepare_refresh: Callable[[list[str]], Awaitable[None]] | None = None
    sec: SecEdgarProvider | None = None  # shared, so that imports and analyses keep one rate limit
    jobs: ReportJobs = field(default_factory=ReportJobs)
    max_runs: int = 50
    runs: OrderedDict[str, dict[str, Any]] = field(default_factory=OrderedDict)

    _unarchived: set[str] = field(default_factory=set, init=False)
    _snapshots: dict[str, asyncio.Task[KeptSnapshot]] = field(default_factory=dict, init=False)
    _kept: OrderedDict[str, KeptSnapshot] = field(default_factory=OrderedDict, init=False)

    async def _fresh_snapshot(self, ticker: str) -> KeptSnapshot:
        async def fetch() -> KeptSnapshot:
            if self.prepare_refresh:
                await self.prepare_refresh([ticker])
            snapshot = KeptSnapshot(await self.orchestrator.snapshot(ticker), datetime.now(UTC))
            self._kept.pop(ticker, None)
            # A snapshot that a source failed for is not kept: the next request tries again
            figures = snapshot.state.get("ground_truth_metrics", {})
            if not snapshot.state.get("errors") and has_quote(figures, ticker):
                self._kept[ticker] = snapshot
                while len(self._kept) > _MAX_KEPT_SNAPSHOTS:
                    self._kept.popitem(last=False)
            return snapshot

        def release(task: asyncio.Task[KeptSnapshot]) -> None:
            if self._snapshots.get(ticker) is task:
                del self._snapshots[ticker]
            if not task.cancelled():
                task.exception()  # The last subscriber may have disconnected.

        task = self._snapshots.get(ticker)
        if task is None or task.done():
            task = asyncio.create_task(fetch())
            self._snapshots[ticker] = task
            task.add_done_callback(release)
        return await asyncio.shield(task)

    async def live_snapshot(self, ticker: str) -> FinLensState:
        """Share concurrent requests only. A later manual request always refreshes."""
        return (await self._fresh_snapshot(ticker)).state

    async def recent_snapshot(self, ticker: str, max_age_s: float) -> KeptSnapshot:
        """The last snapshot handed out for the company if it is that young, else a fresh one."""
        kept = self._kept.get(ticker)
        if kept and (datetime.now(UTC) - kept.fetched_at).total_seconds() <= max_age_s:
            return kept
        return await self._fresh_snapshot(ticker)

    async def check_draft(self, draft: str, tickers: Sequence[str]) -> DraftCheck:
        """Check a text written outside FinLens. See `check_company_draft` for what it raises."""

        async def figures(ticker: str) -> FinLensState:
            return (await self.recent_snapshot(ticker, DRAFT_FIGURES_MAX_AGE_SECONDS)).state

        return await check_company_draft(
            draft,
            tickers,
            snapshot=figures,
            load_chunks=self.filing_repo.by_ids if self.filing_repo else None,
        )

    def __post_init__(self) -> None:
        if self.company_repo is not None and self.catalog is None:
            sec = self.sec or _sec_provider(self.settings)
            self.catalog = CatalogUpdater(
                self.company_repo, sec, self.settings.market_refresh_hour_utc
            )

    def _remember(self, payload: dict[str, Any]) -> None:
        run_id = str(payload["run_id"])
        self._unarchived.discard(run_id)
        self.runs[run_id] = payload
        self.runs.move_to_end(run_id)
        while len(self.runs) > self.max_runs:
            removed, _ = self.runs.popitem(last=False)
            self._unarchived.discard(removed)

    async def save_run(self, payload: dict[str, Any]) -> bool:
        """Archive a finished run; returns False when only the in-process copy was kept."""
        self._remember(payload)
        if self.run_repo is None:
            return False
        try:
            await asyncio.to_thread(self.run_repo.save, payload)
        except Exception as exc:
            if self.runs.get(payload["run_id"]) is payload:
                self._unarchived.add(payload["run_id"])
            logger.warning("Run %s was not archived in analysis_runs: %s", payload["run_id"], exc)
            return False
        return True

    async def check_paid_request(self, tickers: list[str]) -> None:
        """Refuse, before any model call, a report that could not be kept or names no listed company.

        The lookup of the tickers is also the check that the database answers.
        """
        if self.company_repo is None:
            return
        try:
            # A listed symbol has an entry, with or without an annual period
            _, listed = await asyncio.to_thread(self.company_repo.annual_periods, tickers)
        except CatalogUnavailableError:
            return  # no index to check against yet: SEC decides when the report runs
        except psycopg.Error as exc:
            logger.warning("Report not started, the database check failed: %s", exc)
            raise HTTPException(
                503,
                "Database unavailable or not initialised (finlens db-init), so the report could "
                "not be saved. Nothing was started.",
            ) from exc
        unknown = [ticker for ticker in tickers if ticker not in listed]
        if unknown:
            raise HTTPException(
                422, f"Not in the company index: {', '.join(unknown)}. Nothing was started."
            )

    async def refresh_base(self, run_id: str) -> dict[str, Any] | None:
        """Check the durable copy before starting a potentially billable refresh."""
        repo = self.run_repo
        cached = self.runs.get(run_id)
        if repo is None:
            return cached
        try:
            if cached is not None and run_id in self._unarchived:
                await asyncio.to_thread(repo.save, cached, only_if_missing=True)
                self._unarchived.discard(run_id)
            current = await asyncio.to_thread(repo.get, run_id)
        except Exception as exc:
            logger.warning("Cannot check report %s before refresh: %s", run_id, exc)
            raise HTTPException(503, "Report archive unavailable. Refresh not started.") from exc
        if current is not None and self.runs.get(run_id) is cached:
            self._remember(current)
        return current

    def launch_report(
        self,
        spec: ReportRequest,
        *,
        prior: dict[str, Any] | None = None,
        key: str | None = None,
        stream: bool = True,
    ) -> ReportJob:
        async def execute(job: ReportJob) -> None:
            if prior is not None and self.prepare_refresh is not None:
                await self.prepare_refresh(spec.tickers)
            args = {**spec.model_dump(), "run_id": job.status.run_id}
            state: FinLensState | None = None
            if stream:
                async for _, update, current in self.orchestrator.stream_run(**args):
                    state = current
                    for event in update.get("trace_events", []):
                        job.record(event.model_dump(mode="json"))
            else:
                state = await self.orchestrator.run(**args)
                for event in state.get("trace_events", []):
                    job.record(event.model_dump(mode="json"))
            if not state or not state.get("final_report"):
                raise RefreshRejectedError("The analysis returned no report.")
            payload = serialize_run_state(state)
            payload["enable_verifier"] = spec.enable_verifier
            payload["started_at"] = (
                job.status.started_at.isoformat() if job.status.started_at else None
            )
            job.start_saving()
            if prior is None:
                job.status.archived = await self.save_run(payload)
            else:
                job.status.archived = await self._replace_report(prior, payload)

        return self.jobs.start(
            spec,
            execute,
            refresh_id=prior["run_id"] if prior else None,
            key=key,
            time_limit_s=self.settings.report_time_limit_seconds,
        )

    async def _replace_report(self, prior: dict[str, Any], payload: dict[str, Any]) -> bool:
        validate_replacement(prior, payload)
        payload["refresh_count"] = prior.get("refresh_count", 0) + 1
        payload["first_created_at"] = prior.get("first_created_at") or prior.get("created_at")
        if self.run_repo is not None:
            replaced = await asyncio.to_thread(
                self.run_repo.replace_report, payload, prior.get("created_at")
            )
            if not replaced:
                current = await asyncio.to_thread(self.run_repo.get, payload["run_id"])
                if current is not None:
                    self._remember(current)
                raise RefreshRejectedError("Archive changed. Reopen the report before refreshing.")
        self._remember(payload)
        return self.run_repo is not None

    async def list_runs(self, *, limit: int = 50) -> list[dict[str, Any]]:
        """Run history, newest first."""
        return (await self.run_page(RunQuery(limit=limit))).items

    async def run_page(self, query: RunQuery) -> RunPage:
        if self.run_repo is not None:
            try:
                return await asyncio.to_thread(self.run_repo.page, query)
            except Exception as exc:
                logger.warning("Run history read from analysis_runs failed: %s", exc)
        return query.in_memory(summarize_run(p) for p in self.runs.values())

    async def get_run(self, run_id: str, *, strict: bool = False) -> dict[str, Any] | None:
        """A full run payload from this process or the archive."""
        payload = self.runs.get(run_id)
        if payload is not None or self.run_repo is None:
            return payload
        try:
            return await asyncio.to_thread(self.run_repo.get, run_id)
        except Exception as exc:
            logger.warning("Run %s read from analysis_runs failed: %s", run_id, exc)
            if strict:
                raise HTTPException(503, "Report archive unavailable.") from exc
            return None


def _catalog(request: Request) -> Iterator[CompanyRepository]:
    runtime: AppRuntime = request.app.state.runtime
    if runtime.company_repo is None:
        raise HTTPException(503, "Company index is not configured.")
    try:
        yield runtime.company_repo
    except CatalogUnavailableError as exc:
        raise HTTPException(503, str(exc)) from exc
    except psycopg.errors.UndefinedTable as exc:
        raise HTTPException(503, "Run finlens db-init and finlens refresh-companies.") from exc
    except psycopg.OperationalError as exc:
        raise HTTPException(503, "Company database unavailable.") from exc


Catalog = Annotated[CompanyRepository, Depends(_catalog)]


def build_runtime(
    *,
    settings: Settings | None = None,
    llm_client: LLMClient | None = None,
    orchestrator: FinLensOrchestrator | None = None,
) -> AppRuntime:
    """Build production runtime (or accept injected mocks for offline API testing)."""
    cfg = settings or get_settings()
    db = DatabaseManager(cfg.database_url, embedding_dim=cfg.embedding_dim)
    filing_repo = FilingRepository(db)
    llmops_repo = LLMOpsRepository(db)
    run_repo = AnalysisRunRepository(db)

    client = llm_client or OpenAICompatLLMClient(settings=cfg, llmops_repo=llmops_repo)
    market = YFinanceMarketProvider()
    if orchestrator is not None:
        return AppRuntime(
            settings=cfg,
            orchestrator=orchestrator,
            llm_client=client,
            llmops_repo=llmops_repo,
            run_repo=run_repo,
            company_repo=CompanyRepository(db),
            filing_repo=filing_repo,
            market=market,
        )

    sec = _sec_provider(cfg)
    filings = SecFilingTextProvider(
        user_agent=cfg.sec_user_agent,
        rate_limit_rps=cfg.sec_rate_limit_rps,
        sec_provider=sec,
    )
    macro = FredMacroProvider(api_key=cfg.fred_api_key)
    embedder = create_embedding_provider(cfg)
    retriever = HybridFilingRetriever(embedder=embedder, filing_repo=filing_repo)

    async def prepare_refresh(tickers: list[str]) -> None:
        await asyncio.gather(market.invalidate(tickers), macro.invalidate())

    orch = FinLensOrchestrator(
        llm_client=client,
        sec_provider=sec,
        market_provider=market,
        macro_provider=macro,
        retriever=retriever,
        filing_provider=filings,
    )
    runtime = AppRuntime(
        settings=cfg,
        orchestrator=orch,
        prepare_refresh=prepare_refresh,
        sec=sec,
        filing_repo=filing_repo,
        market=market,
        llm_client=client,
        llmops_repo=llmops_repo,
        run_repo=run_repo,
        company_repo=CompanyRepository(db),
    )
    if runtime.catalog:
        runtime.catalog.on_publish = sec.invalidate_directory
    return runtime


def serialize_run_state(state: FinLensState) -> dict[str, Any]:
    """Convert final LangGraph FinLensState into a complete JSON-serializable API payload."""
    final_report = state.get("final_report")
    plan = state.get("plan")
    dcf_map = state.get("dcf_results") or {}
    chunks = state.get("retrieved_chunks") or []
    traces = state.get("trace_events") or []
    metrics = state.get("ground_truth_metrics") or {}

    return {
        "run_id": state["run_id"],
        "created_at": datetime.now(UTC).isoformat(),
        "started_at": None,
        "first_created_at": None,
        "query": state.get("query", ""),
        "enable_verifier": state.get("enable_verifier", True),
        "refresh_count": 0,
        "plan": plan.model_dump(mode="json") if plan is not None else None,
        "report": final_report.model_dump(mode="json") if final_report is not None else None,
        "dcf_results": {k: v.model_dump(mode="json") for k, v in dcf_map.items()},
        "annual_history": dict(state.get("annual_history") or {}),
        "quarterly_history": dict(state.get("quarterly_history") or {}),
        "price_series": dict(state.get("price_series") or {}),
        "ground_truth_metrics": {k: v.model_dump(mode="json") for k, v in metrics.items()},
        "retrieved_chunks": [c.model_dump(mode="json") for c in chunks],
        "trace_events": [t.model_dump(mode="json") for t in traces],
        "worker_notes": list(state.get("worker_notes") or []),
        "errors": list(state.get("errors") or []),
    }
