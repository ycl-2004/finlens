"""SEC Filing RAG parallel worker node (ingests on demand and runs hybrid RRF retrieval)."""

from __future__ import annotations

import asyncio
import time
from datetime import date
from typing import Any

from finlens.agents.state import FinLensState
from finlens.domain.schemas import CompanyIdentity, FilingChunk, NodeTraceEvent, RetrievedChunk
from finlens.providers.sec_filings import FilingForm, SecFilingTextProvider
from finlens.rag.chunker import chunk_filing_document
from finlens.rag.retriever import HybridFilingRetriever

_FORMS: tuple[FilingForm, ...] = ("10-K", "10-Q", "8-K")
_LIMIT_PER_FORM: dict[FilingForm, int] = {"10-K": 1, "10-Q": 1, "8-K": 1}

# Excerpts the synthesizer sees; the verifier accepts citations only from this same set
MAX_PROMPT_EXCERPTS = 10


async def _index_filings(
    identity: CompanyIdentity,
    metadata_list: list[dict[str, Any]],
    *,
    retriever: HybridFilingRetriever,
    filing_provider: SecFilingTextProvider,
    require_persistence: bool = False,
) -> tuple[int, int]:
    """Download, chunk and index the listed filings; returns (documents, chunks indexed)."""
    docs = await filing_provider.fetch_filing_documents(identity, metadata_list)
    chunks: list[FilingChunk] = []
    for doc in docs:
        chunks.extend(chunk_filing_document(doc))
    if not chunks:
        return len(docs), 0
    # Superseded filings of the same form are replaced, not left competing in retrieval
    count = await asyncio.to_thread(
        retriever.index_chunks,
        chunks,
        replace_existing=True,
        require_persistence=require_persistence,
    )
    return len(docs), count


async def ingest_latest_filings(
    ticker: str,
    *,
    retriever: HybridFilingRetriever,
    filing_provider: SecFilingTextProvider,
) -> tuple[CompanyIdentity, int, int]:
    """Re-index the latest 10-K, 10-Q and 8-K now: what `finlens ingest` runs.

    Same chunking and replacement as the on-demand ingest in analysis runs, so the index looks the
    same whichever path filled it. Unlike an analysis run, it raises when a configured repository
    rejects the write. Returns (identity, documents, chunks indexed).
    """
    identity, metadata_list = await filing_provider.fetch_recent_filing_metadata(
        ticker, forms=_FORMS, limit_per_form=_LIMIT_PER_FORM
    )
    docs, count = await _index_filings(
        identity,
        metadata_list,
        retriever=retriever,
        filing_provider=filing_provider,
        require_persistence=True,
    )
    return identity, docs, count


async def _ingest_if_stale(
    ticker: str,
    *,
    retriever: HybridFilingRetriever,
    filing_provider: SecFilingTextProvider,
) -> None:
    """Only download missing or newer forms, even if another form was filed more recently."""
    latest_indexed = await asyncio.to_thread(retriever.latest_filing_dates, ticker)
    identity, metadata_list = await filing_provider.fetch_recent_filing_metadata(
        ticker, forms=_FORMS, limit_per_form=_LIMIT_PER_FORM
    )
    pending = [
        m for m in metadata_list if m["filing_date"] > latest_indexed.get(m["form"], date.min)
    ]
    if pending:
        await _index_filings(
            identity, pending, retriever=retriever, filing_provider=filing_provider
        )


async def search_company_filings(
    ticker: str,
    query: str,
    *,
    retriever: HybridFilingRetriever,
    filing_provider: SecFilingTextProvider | None,
    top_k: int,
) -> list[RetrievedChunk]:
    """Search one company's latest 10-K, 10-Q and 8-K, indexing first what is missing or newer.

    The report worker notes a failure and carries on. Here it raises: a search that could not
    run is no empty answer.
    """
    if filing_provider is not None:
        await _ingest_if_stale(ticker, retriever=retriever, filing_provider=filing_provider)
    return await asyncio.to_thread(retriever.retrieve, query, ticker=ticker, top_k=top_k)


def _round_robin(per_ticker: list[list[RetrievedChunk]], limit: int) -> list[RetrievedChunk]:
    """Interleave tickers by rank so every ticker gets excerpts inside the prompt budget."""
    out: list[RetrievedChunk] = []
    for rank in range(max((len(hits) for hits in per_ticker), default=0)):
        for hits in per_ticker:
            if rank < len(hits):
                out.append(hits[rank])
                if len(out) == limit:
                    return out
    return out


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

    per_ticker: list[list[RetrievedChunk]] = []
    seen_ids: set[str] = set()
    errors: list[str] = []

    for ticker in plan.tickers:
        if filing_provider is not None:
            try:
                await _ingest_if_stale(ticker, retriever=retriever, filing_provider=filing_provider)
            except Exception as exc:
                errors.append(f"filing_ingest({ticker}): {exc}")

        ticker_hits: list[RetrievedChunk] = []
        for q in queries:
            try:
                hits = await asyncio.to_thread(
                    retriever.retrieve, q, ticker=ticker, top_k=top_k_per_query
                )
                for hit in hits:
                    if hit.chunk.chunk_id not in seen_ids:
                        seen_ids.add(hit.chunk.chunk_id)
                        ticker_hits.append(hit)
            except Exception as exc:
                errors.append(f"filing_rag({ticker}): {exc}")
        per_ticker.append(ticker_hits)

    collected = _round_robin(per_ticker, MAX_PROMPT_EXCERPTS)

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
