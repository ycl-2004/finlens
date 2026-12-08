"""SEC Filing RAG parallel worker node (ingests on demand and runs hybrid RRF retrieval)."""

from __future__ import annotations

import asyncio
import time

from finlens.agents.state import FinLensState
from finlens.domain.schemas import NodeTraceEvent, RetrievedChunk
from finlens.providers.sec_filings import SecFilingTextProvider
from finlens.rag.chunker import chunk_filing_document
from finlens.rag.retriever import HybridFilingRetriever


async def run_filing_rag_node(
    state: FinLensState,
    *,
    retriever: HybridFilingRetriever,
    filing_provider: SecFilingTextProvider | None = None,
    top_k_per_query: int = 4,
) -> dict[str, object]:
    """Retrieve grounded SEC 10-K/10-Q/8-K excerpts with deterministic chunk_id anchors."""
    t0 = time.perf_counter()
    plan = state["plan"]
    queries = plan.rag_queries or [
        "revenue growth drivers margin trends MD&A",
        "Item 1A key risk factors competition supply chain",
    ]

    collected: list[RetrievedChunk] = []
    seen_ids: set[str] = set()
    errors: list[str] = []

    for ticker in plan.tickers:
        # Check whether chunks already exist; if empty and provider is available, ingest on demand
        probe = await asyncio.to_thread(retriever.retrieve, queries[0], ticker=ticker, top_k=2)
        if not probe and filing_provider is not None:
            try:
                _, docs = await filing_provider.fetch_recent_filings(
                    ticker,
                    forms=("10-K", "10-Q", "8-K"),
                    limit_per_form={"10-K": 1, "10-Q": 1, "8-K": 1},
                )
                chunks = []
                for doc in docs:
                    chunks.extend(chunk_filing_document(doc, max_chunks_per_section=6))
                if chunks:
                    await asyncio.to_thread(retriever.index_chunks, chunks[:60])
            except Exception as exc:
                errors.append(f"filing_ingest({ticker}): {exc}")

        for q in queries:
            try:
                hits = await asyncio.to_thread(
                    retriever.retrieve, q, ticker=ticker, top_k=top_k_per_query
                )
                for hit in hits:
                    if hit.chunk.chunk_id not in seen_ids:
                        seen_ids.add(hit.chunk.chunk_id)
                        collected.append(hit)
            except Exception as exc:
                errors.append(f"filing_rag({ticker}): {exc}")

    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        "retrieved_chunks": collected,
        "errors": errors,
        "trace_events": [
            NodeTraceEvent(
                node="filing_rag",
                status="error" if errors and not collected else "completed",
                latency_ms=latency_ms,
                summary=f"Retrieved {len(collected)} grounded SEC filing chunk(s) across {len(plan.tickers)} ticker(s)",
                details={"chunk_ids": [c.chunk.chunk_id for c in collected[:10]], "errors": errors},
            )
        ],
    }
