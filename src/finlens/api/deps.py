"""Runtime service wiring and in-memory run store for FastAPI routes."""

from __future__ import annotations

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


@dataclass
class AppRuntime:
    """Shared runtime container holding orchestrator, telemetry repo, and bounded LRU run store."""

    settings: Settings
    orchestrator: FinLensOrchestrator
    llm_client: LLMClient
    llmops_repo: LLMOpsRepository | None = None
    max_runs: int = 50
    runs: OrderedDict[str, dict[str, Any]] = field(default_factory=OrderedDict)

    def store_run(self, payload: dict[str, Any]) -> None:
        run_id = str(payload["run_id"])
        self.runs[run_id] = payload
        self.runs.move_to_end(run_id)
        while len(self.runs) > self.max_runs:
            self.runs.popitem(last=False)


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

    client = llm_client or OpenAICompatLLMClient(settings=cfg, llmops_repo=llmops_repo)
    if orchestrator is not None:
        return AppRuntime(
            settings=cfg,
            orchestrator=orchestrator,
            llm_client=client,
            llmops_repo=llmops_repo,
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
