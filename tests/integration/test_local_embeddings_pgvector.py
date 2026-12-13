"""Integration test verifying local ONNX BGE embeddings + real pgvector semantic search."""

from __future__ import annotations

from datetime import date

import pytest

from finlens.domain.schemas import FilingChunk
from finlens.rag.embeddings import LocalFastEmbedProvider
from finlens.rag.retriever import HybridFilingRetriever
from finlens.storage.db import DatabaseManager
from finlens.storage.filing_repo import FilingRepository


@pytest.mark.integration
def test_local_bge_embeddings_and_pgvector_semantic_retrieval(pg_db: DatabaseManager) -> None:
    embedder = LocalFastEmbedProvider(model_name="BAAI/bge-small-en-v1.5", dimension=384)
    repo = FilingRepository(pg_db)
    retriever = HybridFilingRetriever(embedder=embedder, filing_repo=repo)

    chunks = [
        FilingChunk(
            chunk_id="NVDA:10-K:2026-02-26:Item1A:000",
            ticker="NVDA",
            cik="0001045810",
            filing_type="10-K",
            filing_date=date(2026, 2, 26),
            section="Item1A",
            chunk_index=0,
            content=(
                "Government licensing requirements limit shipments of advanced AI accelerators "
                "to customers in restricted geographies, reducing data center sales."
            ),
            token_count=22,
        ),
        FilingChunk(
            chunk_id="NVDA:10-K:2026-02-26:Item7:000",
            ticker="NVDA",
            cik="0001045810",
            filing_type="10-K",
            filing_date=date(2026, 2, 26),
            section="Item7",
            chunk_index=0,
            content=(
                "During fiscal 2026, we returned cash to stockholders via share repurchases "
                "and quarterly cash dividend distributions."
            ),
            token_count=18,
        ),
    ]

    assert retriever.index_chunks(chunks) == 2

    # Semantic query with zero overlapping keywords ("geopolitical trade bans on chip exports")
    # must rank the licensing/restricted-geographies risk chunk #1 via pgvector cosine similarity
    q_vec = embedder.embed_query("geopolitical trade bans on chip exports")
    assert len(q_vec) == 384
    vec_hits = repo.search_vector(q_vec, ticker="NVDA", top_k=2)
    assert len(vec_hits) == 2
    assert vec_hits[0].chunk_id == "NVDA:10-K:2026-02-26:Item1A:000"

    # Hybrid retrieval should rank the capital-return chunk #1 for a buyback query
    buyback_hits = retriever.retrieve(
        "stock buyback and shareholder dividend", ticker="NVDA", top_k=2
    )
    assert buyback_hits
    assert buyback_hits[0].chunk.chunk_id == "NVDA:10-K:2026-02-26:Item7:000"
