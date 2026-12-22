"""Real PostgreSQL 16 + pgvector integration tests for storage repositories and hybrid RAG."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from finlens.domain.schemas import FilingChunk, FilingSearch, LLMCallRecord
from finlens.rag.embeddings import DeterministicHashEmbedder
from finlens.rag.retriever import HybridFilingRetriever
from finlens.storage.db import DatabaseManager
from finlens.storage.filing_repo import FilingRepository
from finlens.storage.llmops_repo import LLMOpsRepository
from finlens.storage.run_repo import AnalysisRunRepository


def _make_chunk(
    chunk_id: str,
    *,
    ticker: str = "NVDA",
    cik: str = "0001045810",
    filing_type: str = "10-K",
    filing_date: date = date(2026, 2, 26),
    section: str = "Item1A",
    chunk_index: int = 0,
    content: str = "Export control restrictions and TSMC foundry supply chain risks.",
) -> FilingChunk:
    return FilingChunk(
        chunk_id=chunk_id,
        ticker=ticker,
        cik=cik,
        filing_type=filing_type,  # type: ignore[arg-type]
        filing_date=filing_date,
        section=section,
        chunk_index=chunk_index,
        content=content,
        token_count=max(1, len(content.split())),
    )


@pytest.mark.integration
def test_schema_init_is_idempotent_and_creates_pgvector_gin_and_hnsw_indexes(
    pg_db: DatabaseManager,
) -> None:
    # Calling init_schema repeatedly must succeed cleanly
    pg_db.init_schema()
    pg_db.init_schema()

    with pg_db.connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT extname FROM pg_extension WHERE extname = 'vector'")
        assert cur.fetchone() is not None

        cur.execute(
            """
            SELECT indexname, indexdef
            FROM pg_indexes
            WHERE schemaname = 'public'
              AND tablename IN ('filing_chunks', 'llm_call_logs', 'analysis_runs')
            """
        )
        rows = {str(r["indexname"]): str(r["indexdef"]) for r in cur.fetchall()}

    assert "idx_filing_chunks_tsv" in rows
    assert "using gin" in rows["idx_filing_chunks_tsv"].lower()
    assert "idx_filing_chunks_embedding_hnsw" in rows
    assert "using hnsw" in rows["idx_filing_chunks_embedding_hnsw"].lower()
    assert "idx_filing_chunks_ticker_date" in rows
    assert "idx_llm_call_logs_run_id" in rows
    assert "idx_llm_call_logs_created_at" in rows


@pytest.mark.integration
def test_filing_repo_upsert_replace_existing_and_coalesce_embedding(
    pg_db: DatabaseManager,
) -> None:
    repo = FilingRepository(pg_db)
    embedder = DeterministicHashEmbedder(dimension=384)

    assert repo.latest_filing_date("NVDA") is None
    assert repo.upsert_chunks([]) == 0

    old_10k = _make_chunk(
        "NVDA:10-K:2025-02-26:Item1A:000",
        filing_date=date(2025, 2, 26),
        content="Legacy Hopper supply chain export risk.",
    )
    keep_10q = _make_chunk(
        "NVDA:10-Q:2025-05-28:Item2:000",
        filing_type="10-Q",
        filing_date=date(2025, 5, 28),
        section="Item2",
        content="Quarterly Blackwell revenue acceleration.",
    )
    amd_10k = _make_chunk(
        "AMD:10-K:2025-02-05:Item1A:000",
        ticker="AMD",
        cik="0000002488",
        filing_date=date(2025, 2, 5),
        content="MI350X accelerator competition risk.",
    )
    batch = [old_10k, keep_10q, amd_10k]
    written = repo.upsert_chunks(batch, embedder.embed_texts([c.content for c in batch]))
    assert written == 3
    assert repo.latest_filing_date("NVDA") == date(2025, 5, 28)

    # Conflict upsert without embeddings must preserve existing vector via COALESCE
    updated_10q = keep_10q.model_copy(update={"content": "Updated quarterly Blackwell guidance."})
    assert repo.upsert_chunks([updated_10q], embeddings=None) == 1
    vec_hits = repo.search_vector(
        embedder.embed_query("Blackwell revenue acceleration"),
        ticker="NVDA",
        filing_types=("10-Q",),
    )
    assert len(vec_hits) == 1
    assert vec_hits[0].content == "Updated quarterly Blackwell guidance."

    # replace_existing replaces ONLY (NVDA, 10-K); NVDA 10-Q and AMD 10-K stay intact
    new_10k = _make_chunk(
        "NVDA:10-K:2026-02-26:Item1A:000",
        filing_date=date(2026, 2, 26),
        content="New Rubin and Blackwell export controls.",
    )
    assert (
        repo.upsert_chunks(
            [new_10k], embedder.embed_texts([new_10k.content]), replace_existing=True
        )
        == 1
    )
    assert repo.latest_filing_date("NVDA") == date(2026, 2, 26)

    nvda_all = repo.search_vector(embedder.embed_query("Blackwell"), ticker="NVDA", top_k=10)
    assert {c.chunk_id for c in nvda_all} == {
        "NVDA:10-K:2026-02-26:Item1A:000",
        "NVDA:10-Q:2025-05-28:Item2:000",
    }
    # Excerpts are read back by id, whichever company they belong to. An unknown id is left out.
    by_id = repo.by_ids(["NVDA:10-Q:2025-05-28:Item2:000", amd_10k.chunk_id, "NVDA:10-K:none"])
    assert {c.chunk_id: c.content for c in by_id} == {
        "NVDA:10-Q:2025-05-28:Item2:000": "Updated quarterly Blackwell guidance.",
        amd_10k.chunk_id: amd_10k.content,
    }
    assert repo.by_ids([]) == []

    amd_all = repo.search_vector(embedder.embed_query("MI350X"), ticker="AMD", top_k=10)
    assert [c.chunk_id for c in amd_all] == ["AMD:10-K:2025-02-05:Item1A:000"]


@pytest.mark.integration
def test_filing_repo_vector_and_bm25_search_with_multi_ticker_isolation(
    pg_db: DatabaseManager,
) -> None:
    repo = FilingRepository(pg_db)
    embedder = DeterministicHashEmbedder(dimension=384)

    # Seed 60 chunks for AAPL plus 2 chunks for NVDA to prove ticker-filtered materialized scan
    # never starves the minority ticker behind global HNSW ef_search neighbours
    chunks: list[FilingChunk] = []
    for i in range(60):
        chunks.append(
            _make_chunk(
                f"AAPL:10-K:2026-11-01:Item1A:{i:03d}",
                ticker="AAPL",
                cik="0000320193",
                filing_date=date(2026, 11, 1),
                chunk_index=i,
                content=f"Apple iPhone services ecosystem supply chain export tariffs topic {i}.",
            )
        )
    chunks.append(
        _make_chunk(
            "NVDA:10-K:2026-02-26:Item1A:000",
            ticker="NVDA",
            content="Export control restrictions on Blackwell GPUs and TSMC wafer supply.",
        )
    )
    chunks.append(
        _make_chunk(
            "NVDA:10-K:2026-02-26:Item7:000",
            ticker="NVDA",
            section="Item7",
            content="Quarterly cash dividend and share repurchase authorization.",
        )
    )
    repo.upsert_chunks(chunks, embedder.embed_texts([c.content for c in chunks]))

    # Vector search scoped to NVDA ranks export-control chunk #1
    q_vec = embedder.embed_query("Blackwell GPU export control TSMC wafer")
    v_hits = repo.search_vector(q_vec, ticker="NVDA", top_k=5)
    assert len(v_hits) == 2
    assert v_hits[0].chunk_id == "NVDA:10-K:2026-02-26:Item1A:000"

    # Full-text BM25/tsvector search with English stemming ("restricting" -> "restrict")
    fts_hits = repo.search_bm25("restricting Blackwell wafer", ticker="NVDA", top_k=5)
    assert fts_hits
    assert fts_hits[0].chunk_id == "NVDA:10-K:2026-02-26:Item1A:000"

    # Empty / punctuation-only FTS query returns [] safely without SQL syntax error
    assert repo.search_bm25("   !!! ???   ", ticker="NVDA") == []

    # End-to-end HybridFilingRetriever backed by real PostgreSQL + pgvector
    retriever = HybridFilingRetriever(embedder=embedder, filing_repo=repo)
    fused = retriever.retrieve("Blackwell GPU export control TSMC", ticker="NVDA", top_k=2)
    assert fused
    assert fused[0].chunk.chunk_id == "NVDA:10-K:2026-02-26:Item1A:000"
    assert fused[0].vector_rank is not None
    assert fused[0].bm25_rank is not None


@pytest.mark.integration
def test_llmops_repo_aggregates_window_p95_and_orders_recent_calls(
    pg_db: DatabaseManager,
) -> None:
    repo = LLMOpsRepository(pg_db)
    now = datetime.now(UTC)

    # 3 calls inside 7-day window + 1 stale call 30 days ago (must be excluded when days=7)
    records = [
        LLMCallRecord(
            run_id="r-old",
            node_name="planner",
            provider="deepseek",
            model="deepseek-flash",
            tier="fast",
            prompt_tokens=999,
            completion_tokens=999,
            latency_ms=9999.0,
            estimated_cost_usd=1.0,
            status="ok",
            created_at=now - timedelta(days=30),
        ),
        LLMCallRecord(
            run_id="r1",
            node_name="planner",
            provider="deepseek",
            model="deepseek-flash",
            tier="fast",
            prompt_tokens=100,
            completion_tokens=50,
            latency_ms=100.0,
            estimated_cost_usd=0.001,
            status="ok",
            created_at=now - timedelta(minutes=3),
        ),
        LLMCallRecord(
            run_id="r1",
            node_name="synthesizer",
            provider="deepseek",
            model="deepseek-flash",
            tier="strong",
            prompt_tokens=400,
            completion_tokens=200,
            latency_ms=500.0,
            estimated_cost_usd=0.004,
            status="ok",
            created_at=now - timedelta(minutes=2),
        ),
        LLMCallRecord(
            run_id="r2",
            node_name="synthesizer",
            provider="deepseek",
            model="deepseek-flash",
            tier="strong",
            prompt_tokens=0,
            completion_tokens=0,
            latency_ms=200.0,
            estimated_cost_usd=0.0,
            status="error",
            error_message="timeout",
            created_at=now - timedelta(minutes=1),
        ),
    ]
    for rec in records:
        repo.log_call(rec)

    summary_7d = repo.get_summary(days=7)
    assert summary_7d["total_calls"] == 3
    assert summary_7d["total_prompt_tokens"] == 500
    assert summary_7d["total_completion_tokens"] == 250
    assert summary_7d["total_cost_usd"] == pytest.approx(0.005)
    assert summary_7d["p95_latency_ms"] >= 450.0

    # Windowed recent calls returned oldest-first within limit
    recent = repo.list_recent_calls(days=7, limit=2)
    assert len(recent) == 2
    assert [r.run_id for r in recent] == ["r1", "r2"]
    assert recent[-1].status == "error"
    assert recent[-1].error_message == "timeout"

    # Wider window includes the 30-day-old record
    summary_60d = repo.get_summary(days=60)
    assert summary_60d["total_calls"] == 4


@pytest.mark.integration
def test_analysis_run_repo_save_upsert_list_and_reconstruct_trace(
    pg_db: DatabaseManager,
) -> None:
    repo = AnalysisRunRepository(pg_db)
    assert repo.get("missing") is None
    assert repo.list_recent() == []

    p1 = {
        "run_id": "run-001",
        "created_at": "2026-12-10T10:00:00+00:00",
        "query": "Analyze NVDA",
        "plan": {"mode": "single_stock", "tickers": ["NVDA"]},
        "report": {
            "mode": "single_stock",
            "tickers": ["NVDA"],
            "revision_count": 1,
            "verification": {"status": "verified"},
        },
        "trace_events": [{"node": "planner"}, {"node": "verifier"}],
    }
    p2 = {
        "run_id": "run-002",
        "created_at": "2026-12-11T10:00:00+00:00",
        "query": "Compare NVDA vs AMD",
        "plan": {"mode": "peer_compare", "tickers": ["NVDA", "AMD"]},
        "report": {
            "mode": "peer_compare",
            "tickers": ["NVDA", "AMD"],
            "revision_count": 2,
            "verification": {"status": "flagged"},
        },
        "trace_events": [{"node": "planner"}],
    }
    repo.save(p1)
    repo.save(p2)

    # Upsert on existing run_id updates payload & trace
    p1_updated = {
        **p1,
        "query": "Analyze NVDA updated",
        "trace_events": [{"node": "planner"}, {"node": "synthesizer"}, {"node": "verifier"}],
    }
    repo.save(p1_updated)
    repo.save(p1, only_if_missing=True)  # Recovery must preserve newer archived data.

    rows = repo.list_recent(limit=10)
    assert [r["run_id"] for r in rows] == ["run-002", "run-001"]
    assert rows[0]["mode"] == "peer_compare"
    assert rows[0]["tickers"] == ["NVDA", "AMD"]
    assert rows[0]["verification_status"] == "flagged"
    assert rows[0]["revision_count"] == 2
    assert rows[1]["query"] == "Analyze NVDA updated"

    reloaded = repo.get("run-001")
    assert reloaded is not None
    assert reloaded["query"] == "Analyze NVDA updated"
    assert len(reloaded["trace_events"]) == 3
    assert reloaded["report"]["verification"]["status"] == "verified"


@pytest.mark.integration
def test_filing_browse_reports_indexed_total_forms_dates_and_ordered_sections(
    pg_db: DatabaseManager,
) -> None:
    repo = FilingRepository(pg_db)
    empty = repo.browse("NVDA", FilingSearch())
    assert empty.indexed_total == 0
    assert empty.total == 0
    assert empty.available_filing_types == []
    assert empty.available_sections == []
    assert empty.filing_dates == {}

    chunks = [
        _make_chunk(
            "NVDA:10-K:2026-02-25:Item10:000", section="Item10", filing_date=date(2026, 2, 25)
        ),
        _make_chunk(
            "NVDA:10-K:2026-02-25:Item1A:000", section="Item1A", filing_date=date(2026, 2, 25)
        ),
        _make_chunk(
            "NVDA:10-K:2026-02-25:Item1:000", section="Item1", filing_date=date(2026, 2, 25)
        ),
        _make_chunk(
            "NVDA:10-Q:2026-11-20:Item2:000",
            filing_type="10-Q",
            section="Item2",
            filing_date=date(2026, 11, 20),
            content="Data Center revenue grew rapidly on Blackwell shipments.",
        ),
    ]
    repo.upsert_chunks(chunks)

    all_page = repo.browse("NVDA", FilingSearch())
    assert all_page.indexed_total == 4
    assert all_page.total == 4
    assert all_page.available_filing_types == ["10-K", "10-Q"]
    assert all_page.filing_dates == {"10-K": date(2026, 2, 25), "10-Q": date(2026, 11, 20)}
    assert all_page.available_sections == ["Item1", "Item1A", "Item2", "Item10"]

    # Scoped sections by filing_type while preserving all available_filing_types and indexed_total
    ten_k = repo.browse("NVDA", FilingSearch(filing_type="10-K", q="nonexistent_term_xyz"))
    assert ten_k.indexed_total == 4
    assert ten_k.total == 0
    assert ten_k.items == []
    assert ten_k.available_filing_types == ["10-K", "10-Q"]
    assert ten_k.available_sections == ["Item1", "Item1A", "Item10"]
