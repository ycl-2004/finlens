"""Runtime service wiring and the run archive for FastAPI routes and the CLI."""

from __future__ import annotations

import asyncio
import logging
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from finlens.agents.graph import FinLensOrchestrator
from finlens.agents.llm_client import LLMClient, OpenAICompatLLMClient
from finlens.agents.state import FinLensState
from finlens.config import Settings, get_settings
from finlens.providers.fred import FredMacroProvider
from finlens.providers.market_data import YFinanceMarketProvider
from finlens.providers.sec_edgar import SecEdgarProvider
from finlens.providers.sec_filings import SecFilingTextProvider
from finlens.rag.embeddings import create_embedding_provider
from finlens.rag.retriever import HybridFilingRetriever
from finlens.storage.db import DatabaseManager
from finlens.storage.filing_repo import FilingRepository
from finlens.storage.llmops_repo import LLMOpsRepository
from finlens.storage.run_repo import AnalysisRunRepository, summarize_run

logger = logging.getLogger(__name__)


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
    max_runs: int = 50
    runs: OrderedDict[str, dict[str, Any]] = field(default_factory=OrderedDict)

    def _remember(self, payload: dict[str, Any]) -> None:
        run_id = str(payload["run_id"])
        self.runs[run_id] = payload
        self.runs.move_to_end(run_id)
        while len(self.runs) > self.max_runs:
            self.runs.popitem(last=False)

    async def save_run(self, payload: dict[str, Any]) -> bool:
        """Archive a finished run; returns False when only the in-process copy was kept."""
        self._remember(payload)
        if self.run_repo is None:
            return False
        try:
            await asyncio.to_thread(self.run_repo.save, payload)
        except Exception as exc:
            logger.warning("Run %s was not archived in analysis_runs: %s", payload["run_id"], exc)
            return False
        return True

    async def list_runs(self, *, limit: int = 50) -> list[dict[str, Any]]:
        """Run history, newest first."""
        if self.run_repo is not None:
            try:
                return await asyncio.to_thread(self.run_repo.list_recent, limit=limit)
            except Exception as exc:
                logger.warning("Run history read from analysis_runs failed: %s", exc)
        return [summarize_run(p) for p in reversed(self.runs.values())][:limit]

    async def get_run(self, run_id: str) -> dict[str, Any] | None:
        """A full run payload from this process or the archive."""
        payload = self.runs.get(run_id)
        if payload is not None or self.run_repo is None:
            return payload
        try:
            return await asyncio.to_thread(self.run_repo.get, run_id)
        except Exception as exc:
            logger.warning("Run %s read from analysis_runs failed: %s", run_id, exc)
            return None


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
    if orchestrator is not None:
        return AppRuntime(
            settings=cfg,
            orchestrator=orchestrator,
            llm_client=client,
            llmops_repo=llmops_repo,
            run_repo=run_repo,
        )

    sec = SecEdgarProvider(
        user_agent=cfg.sec_user_agent,
        rate_limit_rps=cfg.sec_rate_limit_rps,
    )
    filings = SecFilingTextProvider(
        user_agent=cfg.sec_user_agent,
        rate_limit_rps=cfg.sec_rate_limit_rps,
        sec_provider=sec,
    )
    market = YFinanceMarketProvider()
    macro = FredMacroProvider(api_key=cfg.fred_api_key)
    embedder = create_embedding_provider(cfg)
    retriever = HybridFilingRetriever(embedder=embedder, filing_repo=filing_repo)

    orch = FinLensOrchestrator(
        llm_client=client,
        sec_provider=sec,
        market_provider=market,
        macro_provider=macro,
        retriever=retriever,
        filing_provider=filings,
    )
    return AppRuntime(
        settings=cfg,
        orchestrator=orch,
        llm_client=client,
        llmops_repo=llmops_repo,
        run_repo=run_repo,
    )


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
        "query": state.get("query", ""),
        "plan": plan.model_dump(mode="json") if plan is not None else None,
        "report": final_report.model_dump(mode="json") if final_report is not None else None,
        "dcf_results": {k: v.model_dump(mode="json") for k, v in dcf_map.items()},
        "annual_history": dict(state.get("annual_history") or {}),
        "price_series": dict(state.get("price_series") or {}),
        "ground_truth_metrics": {k: v.model_dump(mode="json") for k, v in metrics.items()},
        "retrieved_chunks": [c.model_dump(mode="json") for c in chunks],
        "trace_events": [t.model_dump(mode="json") for t in traces],
        "worker_notes": list(state.get("worker_notes") or []),
        "errors": list(state.get("errors") or []),
    }
