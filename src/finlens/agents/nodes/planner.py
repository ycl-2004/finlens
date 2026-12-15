"""Planner node: classifies intent, resolves tickers, and creates targeted RAG queries."""

from __future__ import annotations

import re
import time
from typing import Literal, cast

from finlens.agents.llm_client import LLMClient
from finlens.agents.state import FinLensState
from finlens.domain.schemas import AnalysisPlan, NodeTraceEvent
from finlens.domain.tickers import canonical_ticker

_TICKER_RE = re.compile(r"\b([A-Z]{1,5}(?:\.[A-Z])?)\b")
_STOPWORDS = {
    "US",
    "USA",
    "SEC",
    "DCF",
    "FCF",
    "ROE",
    "ROA",
    "PE",
    "PS",
    "EV",
    "EBITDA",
    "YOY",
    "QOQ",
    "TTM",
    "CAGR",
    "VAR",
    "WACC",
    "VS",
    "AND",
    "OR",
    "THE",
    "FOR",
    "WITH",
    "COMPARE",
    "ANALYZE",
    "DIFF",
    "RISK",
    "AI",
    "LLM",
    "FY",
    "Q1",
    "Q2",
    "Q3",
    "Q4",
}

PLANNER_SYSTEM_PROMPT = """You are the Planner for FinLens, a verifiable US equity research multi-agent system.
Classify the user's request into one of three modes:
- "single_stock": deep-dive analysis of one US public company.
- "peer_compare": side-by-side comparison of 2 to 4 US public companies.
- "filing_diff": year-over-year risk factor, margin, or filing narrative change analysis.

Extract uppercase US equity ticker symbols (e.g. NVDA, AAPL, AMD, MSFT), 2-4 focused analytical questions,
and 2-3 targeted SEC 10-K/10-Q/8-K retrieval queries (e.g. "data center revenue growth drivers", "Item 1A supply chain export control risk factors")."""


def _fallback_plan(
    query: str,
    requested_tickers: list[str] | None,
    requested_mode: str | None,
) -> AnalysisPlan:
    tickers = [t.strip().upper() for t in (requested_tickers or []) if t.strip()]
    if not tickers:
        candidates = [
            m.group(1) for m in _TICKER_RE.finditer(query) if m.group(1) not in _STOPWORDS
        ]
        tickers = list(dict.fromkeys(candidates))[:4]
    if not tickers:
        # Analysing some default company would answer a question nobody asked
        raise ValueError("No ticker was given and none could be read from the question.")

    mode: Literal["single_stock", "peer_compare", "filing_diff"]
    if requested_mode in {"single_stock", "peer_compare", "filing_diff"}:
        mode = cast(Literal["single_stock", "peer_compare", "filing_diff"], requested_mode)
    elif len(tickers) >= 2 or " vs " in query.lower() or "compare" in query.lower():
        mode = "peer_compare"
    elif any(k in query.lower() for k in ("diff", "change", "risk shift", "yoy risk")):
        mode = "filing_diff"
    else:
        mode = "single_stock"

    return AnalysisPlan(
        mode=mode,
        tickers=tickers,
        focus_questions=[
            query.strip() or f"Comprehensive financial analysis of {', '.join(tickers)}"
        ],
        rag_queries=[
            "revenue growth drivers gross margin MD&A",
            "Item 1A key risk factors supply chain competition regulatory",
        ],
    )


async def run_planner_node(
    state: FinLensState,
    *,
    llm_client: LLMClient,
) -> dict[str, object]:
    """Produce a structured AnalysisPlan using the fast-tier LLM with deterministic fallback."""
    t0 = time.perf_counter()
    query = state.get("query", "")
    req_tickers = state.get("requested_tickers") or []
    req_mode = state.get("requested_mode")

    try:
        user_prompt = (
            f"User query: {query}\n"
            f"Explicit tickers (if provided): {req_tickers}\n"
            f"Explicit mode (if provided): {req_mode or 'auto'}"
        )
        plan = await llm_client.complete_json(
            run_id=state["run_id"],
            node_name="planner",
            tier="fast",
            system_prompt=PLANNER_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            response_model=AnalysisPlan,
        )
        # Preserve explicitly requested tickers/mode if user passed them via CLI/API
        if req_tickers:
            plan = plan.model_copy(update={"tickers": [t.upper() for t in req_tickers]})
        if req_mode in {"single_stock", "peer_compare", "filing_diff"}:
            plan = plan.model_copy(
                update={
                    "mode": cast(Literal["single_stock", "peer_compare", "filing_diff"], req_mode)
                }
            )
    except Exception:
        plan = _fallback_plan(query, req_tickers, req_mode)

    # One ticker form for SEC, yfinance, and the RAG index key (BRK.B -> BRK-B)
    plan = plan.model_copy(
        update={"tickers": list(dict.fromkeys(canonical_ticker(t) for t in plan.tickers))}
    )

    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        "plan": plan,
        "revision_count": 0,
        "trace_events": [
            NodeTraceEvent(
                node="planner",
                status="completed",
                latency_ms=latency_ms,
                summary=f"Mode={plan.mode}, tickers={','.join(plan.tickers)}, rag_queries={len(plan.rag_queries)}",
                details=plan.model_dump(),
            )
        ],
    }
