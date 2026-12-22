"""Compiled LangGraph StateGraph with parallel worker fan-out and Verifier self-correction loop."""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import AsyncIterator
from typing import Any, cast

from langgraph.graph import END, StateGraph

from finlens.agents.llm_client import LLMClient
from finlens.agents.nodes.filing_rag import run_filing_rag_node, search_company_filings
from finlens.agents.nodes.fundamentals import run_fundamentals_node
from finlens.agents.nodes.planner import run_planner_node
from finlens.agents.nodes.quant_risk import run_quant_risk_node
from finlens.agents.nodes.synthesizer import run_synthesizer_node
from finlens.agents.nodes.verifier import run_verifier_node
from finlens.agents.state import FinLensState, data_tool_errors
from finlens.domain.schemas import AnalysisPlan, NodeTraceEvent, RetrievedChunk
from finlens.domain.verifier import covered
from finlens.providers.protocols import FinancialDataProvider, MacroProvider, MarketDataProvider
from finlens.providers.sec_filings import SecFilingTextProvider
from finlens.rag.retriever import HybridFilingRetriever


def _route_after_verifier(state: FinLensState) -> str:
    verification = state.get("verification")
    if verification is not None and verification.status == "needs_revision":
        return "revise"
    return "done"


def _no_company_data(state: FinLensState) -> bool:
    """True when no company asked about has a figure of its own, as the verifier counts them."""
    metrics = state.get("ground_truth_metrics") or {}
    return covered(metrics).isdisjoint(t.upper() for t in state["plan"].tickers)


def _no_data_draft(state: FinLensState) -> dict[str, object]:
    """The text of a report that has nothing to analyse, in place of a paid model call."""
    t0 = time.perf_counter()
    tickers = ", ".join(state["plan"].tickers)
    # "fundamentals(NVDA): reason" names its source before the colon; the reasons stay in `errors`
    sources = list(dict.fromkeys(e.split(":", 1)[0] for e in data_tool_errors(state)))
    summary = f"No company data could be loaded for {tickers}, so no analysis was written."
    failed = (
        f"Failing sources: {', '.join(sources)}."
        if sources
        else "No source reported an error, but none returned a figure."
    )
    advice = (
        "The writer model was not called. Check the ticker and the data sources, then generate "
        "the report again."
    )
    return {
        "executive_summary": summary,
        "report_markdown": "\n\n".join(["## No data", summary, failed, advice]),
        "numeric_claims": [],
        "citation_claims": [],
        "trace_events": [
            NodeTraceEvent(
                node="synthesizer",
                status="completed",
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                summary="No company data: the writer model was not called",
                details={"model_called": False, "failed_sources": sources},
            )
        ],
    }


class FinLensOrchestrator:
    """Compiles and executes the parallel Multi-Agent LangGraph research workflow."""

    def __init__(
        self,
        *,
        llm_client: LLMClient,
        sec_provider: FinancialDataProvider,
        market_provider: MarketDataProvider,
        macro_provider: MacroProvider,
        retriever: HybridFilingRetriever,
        filing_provider: SecFilingTextProvider | None = None,
        max_revisions: int = 2,
    ) -> None:
        self._llm = llm_client
        self._sec = sec_provider
        self._market = market_provider
        self._macro = macro_provider
        self._retriever = retriever
        self._filing_provider = filing_provider
        self._max_revisions = max_revisions
        self._graph = self._compile_graph()

    async def snapshot(self, ticker: str) -> FinLensState:
        """Compute chart data, metrics and slider inputs without a planner, LLM or ingestion."""
        identity = await self._sec.resolve_company(ticker)
        state: FinLensState = {"plan": AnalysisPlan(mode="single_stock", tickers=[identity.ticker])}
        fundamentals, risk = await asyncio.gather(
            run_fundamentals_node(
                state,
                sec_provider=self._sec,
                market_provider=self._market,
                macro_provider=self._macro,
            ),
            run_quant_risk_node(state, market_provider=self._market, macro_provider=self._macro),
        )
        return _snapshot_state(fundamentals, risk)

    async def search_filings(self, ticker: str, query: str, *, top_k: int) -> list[RetrievedChunk]:
        """Search one company's latest filings without a planner or LLM, indexing them if stale."""
        identity = await self._sec.resolve_company(ticker)
        return await search_company_filings(
            identity.ticker,
            query,
            retriever=self._retriever,
            filing_provider=self._filing_provider,
            top_k=top_k,
        )

    def _compile_graph(self) -> Any:
        builder: StateGraph[FinLensState] = StateGraph(FinLensState)

        async def planner_node(state: FinLensState) -> dict[str, object]:
            return await run_planner_node(state, llm_client=self._llm)

        async def fundamentals_node(state: FinLensState) -> dict[str, object]:
            return await run_fundamentals_node(
                state,
                sec_provider=self._sec,
                market_provider=self._market,
                macro_provider=self._macro,
            )

        async def filing_rag_node(state: FinLensState) -> dict[str, object]:
            return await run_filing_rag_node(
                state,
                retriever=self._retriever,
                filing_provider=self._filing_provider,
            )

        async def quant_risk_node(state: FinLensState) -> dict[str, object]:
            return await run_quant_risk_node(
                state,
                market_provider=self._market,
                macro_provider=self._macro,
            )

        async def synthesizer_node(state: FinLensState) -> dict[str, object]:
            if _no_company_data(state):
                return _no_data_draft(state)
            return await run_synthesizer_node(state, llm_client=self._llm)

        async def verifier_node(state: FinLensState) -> dict[str, object]:
            if _no_company_data(state):
                # Flagged even when no check was asked for: there is nothing to rely on. Excerpts
                # are left out, or the check would send the fixed text back for citing none.
                state = {**state, "enable_verifier": True, "retrieved_chunks": []}
            return await run_verifier_node(state, max_revisions=self._max_revisions)

        builder.add_node("planner", planner_node)
        builder.add_node("fundamentals", fundamentals_node)
        builder.add_node("filing_rag", filing_rag_node)
        builder.add_node("quant_risk", quant_risk_node)
        builder.add_node("synthesizer", synthesizer_node)
        builder.add_node("verifier", verifier_node)

        builder.set_entry_point("planner")

        # Parallel fan-out from Planner to all 3 specialist workers
        builder.add_edge("planner", "fundamentals")
        builder.add_edge("planner", "filing_rag")
        builder.add_edge("planner", "quant_risk")

        # Fan-in join to Synthesizer once all 3 parallel workers finish
        builder.add_edge(["fundamentals", "filing_rag", "quant_risk"], "synthesizer")
        builder.add_edge("synthesizer", "verifier")

        builder.add_conditional_edges(
            "verifier",
            _route_after_verifier,
            {"revise": "synthesizer", "done": END},
        )

        return builder.compile()

    def _build_initial_state(
        self,
        *,
        query: str,
        tickers: list[str] | None = None,
        mode: str | None = None,
        enable_verifier: bool = True,
        run_id: str | None = None,
    ) -> FinLensState:
        rid = run_id or str(uuid.uuid4())
        return {
            "run_id": rid,
            "query": query,
            "requested_tickers": [t.upper() for t in (tickers or [])],
            "requested_mode": mode,
            "enable_verifier": enable_verifier,
            "ground_truth_metrics": {},
            "dcf_results": {},
            "forecasts": {},
            "annual_history": {},
            "quarterly_history": {},
            "price_series": {},
            "retrieved_chunks": [],
            "worker_notes": [],
            "trace_events": [],
            "errors": [],
            "revision_count": 0,
        }

    async def run(
        self,
        *,
        query: str,
        tickers: list[str] | None = None,
        mode: str | None = None,
        enable_verifier: bool = True,
        run_id: str | None = None,
    ) -> FinLensState:
        """Execute the full parallel multi-agent workflow and return final state."""
        initial_state = self._build_initial_state(
            query=query,
            tickers=tickers,
            mode=mode,
            enable_verifier=enable_verifier,
            run_id=run_id,
        )
        final_state: FinLensState = await self._graph.ainvoke(initial_state)
        return final_state

    async def stream_run(
        self,
        *,
        query: str,
        tickers: list[str] | None = None,
        mode: str | None = None,
        enable_verifier: bool = True,
        run_id: str | None = None,
    ) -> AsyncIterator[tuple[str, dict[str, Any], FinLensState]]:
        """Stream live node-by-node updates as LangGraph executes parallel workers & verifier."""
        state = self._build_initial_state(
            query=query,
            tickers=tickers,
            mode=mode,
            enable_verifier=enable_verifier,
            run_id=run_id,
        )
        async for update in self._graph.astream(state, stream_mode="updates"):
            for node_name, node_out in update.items():
                if not isinstance(node_out, dict):
                    continue
                # Merge reducers into running accumulated state snapshot
                for k, v in node_out.items():
                    if k in {
                        "ground_truth_metrics",
                        "dcf_results",
                        "annual_history",
                        "quarterly_history",
                        "price_series",
                    }:
                        existing = dict(state.get(k, {}))  # type: ignore[call-overload]
                        existing.update(v)
                        state[k] = existing  # type: ignore[literal-required]
                    elif k in {"retrieved_chunks", "worker_notes", "trace_events", "errors"}:
                        state[k] = list(state.get(k, [])) + list(v)  # type: ignore[literal-required, call-overload]
                    else:
                        state[k] = v  # type: ignore[literal-required]
                yield node_name, node_out, state


def _snapshot_state(fundamentals: dict[str, object], risk: dict[str, object]) -> FinLensState:
    """Combine the two worker updates with the same reducers as the graph."""
    f = cast(FinLensState, fundamentals)
    r = cast(FinLensState, risk)
    return {
        "ground_truth_metrics": {
            **f.get("ground_truth_metrics", {}),
            **r.get("ground_truth_metrics", {}),
        },
        "dcf_results": f.get("dcf_results", {}),
        "forecasts": f.get("forecasts", {}),
        "annual_history": f.get("annual_history", {}),
        "quarterly_history": f.get("quarterly_history", {}),
        "price_series": r.get("price_series", {}),
        "worker_notes": f.get("worker_notes", []) + r.get("worker_notes", []),
        "errors": f.get("errors", []) + r.get("errors", []),
    }
