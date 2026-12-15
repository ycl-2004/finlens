"""Offline unit tests for SEC filing HTML cleaning, section chunking, and hybrid RRF RAG."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from typing import Any, cast

import pytest

from finlens.agents.nodes.filing_rag import _round_robin, run_filing_rag_node
from finlens.domain.schemas import (
    AnalysisPlan,
    CompanyIdentity,
    FilingChunk,
    FilingDocument,
    RetrievedChunk,
)
from finlens.providers.sec_filings import (
    SecFilingTextProvider,
    clean_sec_filing_html,
    extract_recent_filing_metadata,
)
from finlens.rag.chunker import chunk_filing_document
from finlens.rag.embeddings import DeterministicHashEmbedder
from finlens.rag.retriever import HybridFilingRetriever, reciprocal_rank_fusion
from finlens.storage.db import DatabaseManager
from finlens.storage.filing_repo import FilingRepository


@pytest.mark.unit
def test_clean_sec_filing_html_and_extract_metadata() -> None:
    raw_html = """
    <html><head><style>.x{color:red}</style><script>alert(1)</script></head>
    <body><ix:hidden>secret xbrl</ix:hidden>
    <h1>ITEM 1A. RISK FACTORS</h1>
    <p>Export controls on advanced GPUs could materially impact Data Center revenue.</p>
    </body></html>
    """
    cleaned = clean_sec_filing_html(raw_html)
    assert "alert(1)" not in cleaned
    assert "secret xbrl" not in cleaned
    assert "ITEM 1A. RISK FACTORS" in cleaned
    assert "Export controls" in cleaned

    submissions_payload = {
        "filings": {
            "recent": {
                "form": ["8-K", "10-Q", "10-K", "4", "10-K"],
                "accessionNumber": [
                    "0001-26-01",
                    "0001-26-02",
                    "0001-26-03",
                    "0001-26-04",
                    "0001-25-05",
                ],
                "filingDate": [
                    "2026-03-01",
                    "2026-05-28",
                    "2026-02-26",
                    "2026-02-20",
                    "2025-02-26",
                ],
                "reportDate": ["2026-03-01", "2026-04-26", "2026-01-25", "", "2025-01-26"],
                "primaryDocument": ["k8.htm", "q1.htm", "k10.htm", "f4.xml", "k10_prev.htm"],
            }
        }
    }
    selected = extract_recent_filing_metadata(
        payload=submissions_payload,
        forms=("10-K", "10-Q", "8-K"),
        limit_per_form={"10-K": 1, "10-Q": 1, "8-K": 1},
    )
    assert [m["form"] for m in selected] == ["8-K", "10-Q", "10-K"]


@pytest.mark.unit
def test_section_chunker_and_hybrid_rrf_retriever() -> None:
    doc = FilingDocument(
        ticker="NVDA",
        cik="0001045810",
        accession_number="0001045810-26-000010",
        filing_type="10-K",
        filing_date=date(2026, 2, 26),
        primary_document="nvda-20260125.htm",
        source_url="https://www.sec.gov/Archives/edgar/data/1045810/000104581026000010/nvda-20260125.htm",
        text=(
            "ITEM 1A. RISK FACTORS\n"
            + (
                "Export control restrictions, foundry concentration at TSMC, and supply chain "
                "constraints for Blackwell GPUs and HBM memory could adversely affect our revenue. "
            )
            * 12
            + "\n\nITEM 7. MANAGEMENT'S DISCUSSION AND ANALYSIS\n"
            + (
                "Data Center revenue grew sharply driven by strong demand for Blackwell architecture "
                "AI training and inference platforms across hyperscale cloud providers. "
            )
            * 12
        ),
    )

    chunks = chunk_filing_document(doc, chunk_words=80, overlap_words=16)
    assert len(chunks) >= 2
    sections = {c.section for c in chunks}
    assert "Item1A" in sections
    assert "Item7" in sections
    assert any(c.chunk_id.startswith("NVDA:10-K:2026-02-26:Item1A:") for c in chunks)

    embedder = DeterministicHashEmbedder(dimension=128)
    retriever = HybridFilingRetriever(embedder=embedder, filing_repo=None)
    indexed = retriever.index_chunks(chunks)
    assert indexed == len(chunks)

    hits = retriever.retrieve(
        "TSMC foundry supply chain export control risk", ticker="NVDA", top_k=3
    )
    assert hits
    assert hits[0].chunk.section == "Item1A"
    assert hits[0].rrf_score > 0.0

    # Verify TTL cache returns identical hits on normalized query repeat
    hits_cached = retriever.retrieve(
        "  TSMC   foundry supply chain export control risk  ", ticker="NVDA", top_k=3
    )
    assert [h.chunk.chunk_id for h in hits_cached] == [h.chunk.chunk_id for h in hits]


@pytest.mark.unit
def test_reciprocal_rank_fusion_boosts_dual_hits() -> None:
    def mk(cid: str) -> FilingChunk:
        return FilingChunk(
            chunk_id=cid,
            ticker="NVDA",
            cik="0001045810",
            filing_type="10-K",
            filing_date=date(2026, 2, 26),
            section="Item1A",
            chunk_index=0,
            content=f"content {cid}",
            token_count=10,
        )

    c1, c2, c3 = mk("c1"), mk("c2"), mk("c3")
    # c2 appears in BOTH vector (#2) and BM25 (#1), so RRF should rank c2 above single-list c1/c3
    fused = reciprocal_rank_fusion([c1, c2], [c2, c3], k=60, top_k=3)
    assert fused[0].chunk.chunk_id == "c2"
    assert fused[0].vector_rank == 2
    assert fused[0].bm25_rank == 1


def _chunk(cid: str, ticker: str, filed: date) -> FilingChunk:
    return FilingChunk(
        chunk_id=cid,
        ticker=ticker,
        cik="0001045810",
        filing_type="10-K",
        filing_date=filed,
        section="Item1A",
        chunk_index=0,
        content=f"supply chain export control risk {cid}",
        token_count=10,
    )


class _FakeFilingProvider(SecFilingTextProvider):
    def __init__(self, filed: date) -> None:
        super().__init__(user_agent="finlens-test test@example.com")
        self._filed = filed
        self.document_downloads = 0

    async def fetch_recent_filing_metadata(
        self,
        ticker: str,
        *,
        forms: Any = ("10-K", "10-Q", "8-K"),
        limit_per_form: Any = None,
    ) -> tuple[CompanyIdentity, list[dict[str, Any]]]:
        identity = CompanyIdentity(ticker="NVDA", cik="0001045810", company_name="NVIDIA")
        meta = {
            "form": "10-K",
            "accession_number": "0001045810-26-000010",
            "filing_date": self._filed,
            "report_date": None,
            "primary_document": "nvda.htm",
        }
        return identity, [meta]

    async def fetch_filing_documents(
        self,
        identity: CompanyIdentity,
        metadata_list: list[dict[str, Any]],
        *,
        max_chars_per_doc: int = 350_000,
    ) -> list[FilingDocument]:
        self.document_downloads += 1
        return [
            FilingDocument(
                ticker="NVDA",
                cik="0001045810",
                accession_number="0001045810-26-000010",
                filing_type="10-K",
                filing_date=self._filed,
                primary_document="nvda.htm",
                source_url="https://www.sec.gov/nvda.htm",
                text="ITEM 1A. RISK FACTORS\n" + "New export control and supply chain risk. " * 20,
            )
        ]


@pytest.mark.unit
async def test_filing_rag_reingests_newer_filing_and_replaces_superseded_chunks() -> None:
    retriever = HybridFilingRetriever(embedder=DeterministicHashEmbedder(dimension=64))
    retriever.index_chunks([_chunk("NVDA:10-K:2025-02-26:Item1A:000", "NVDA", date(2025, 2, 26))])
    plan = AnalysisPlan(mode="single_stock", tickers=["NVDA"], rag_queries=["export control"])

    newer = _FakeFilingProvider(filed=date(2026, 2, 25))
    out = await run_filing_rag_node(
        {"run_id": "r1", "plan": plan}, retriever=retriever, filing_provider=newer
    )
    hits = cast(list[RetrievedChunk], out["retrieved_chunks"])
    assert newer.document_downloads == 1
    assert hits
    assert all(h.chunk.filing_date == date(2026, 2, 25) for h in hits)
    assert retriever.latest_filing_date("NVDA") == date(2026, 2, 25)

    # Same filing on SEC as already indexed -> no document re-download
    unchanged = _FakeFilingProvider(filed=date(2026, 2, 25))
    await run_filing_rag_node(
        {"run_id": "r2", "plan": plan}, retriever=retriever, filing_provider=unchanged
    )
    assert unchanged.document_downloads == 0


@pytest.mark.unit
def test_round_robin_gives_every_ticker_prompt_excerpts() -> None:
    def hits(prefix: str, n: int) -> list[RetrievedChunk]:
        return [
            RetrievedChunk(chunk=_chunk(f"{prefix}{i}", prefix, date(2026, 1, 1)), rrf_score=0.1)
            for i in range(n)
        ]

    picked = _round_robin([hits("A", 12), hits("B", 3)], 10)
    assert [h.chunk.chunk_id for h in picked] == [
        "A0",
        "B0",
        "A1",
        "B1",
        "A2",
        "B2",
        "A3",
        "A4",
        "A5",
        "A6",
    ]


class _RecordingCursor:
    def __init__(self, sql_log: list[str]) -> None:
        self._sql_log = sql_log

    def __enter__(self) -> _RecordingCursor:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def execute(self, sql: str, params: object = None) -> None:
        self._sql_log.append(sql)

    def fetchall(self) -> list[dict[str, object]]:
        return []


class _RecordingConn:
    def __init__(self, sql_log: list[str]) -> None:
        self._sql_log = sql_log

    def cursor(self) -> _RecordingCursor:
        return _RecordingCursor(self._sql_log)


class _RecordingDb:
    def __init__(self) -> None:
        self.sql_log: list[str] = []

    @contextmanager
    def connection(self) -> Iterator[_RecordingConn]:
        yield _RecordingConn(self.sql_log)


@pytest.mark.unit
def test_ticker_filtered_vector_search_ranks_within_ticker_not_global_hnsw() -> None:
    db = _RecordingDb()
    repo = FilingRepository(cast(DatabaseManager, db))
    repo.search_vector([0.1, 0.2], ticker="NVDA", top_k=5)
    # The filter must run before ordering; a plain ORDER BY over the global HNSW index post-filters
    assert "AS MATERIALIZED" in db.sql_log[-1]


class _LongFilingProvider(_FakeFilingProvider):
    """A 10-K whose risk-factor section runs to about a dozen 320-word windows."""

    async def fetch_filing_documents(
        self,
        identity: CompanyIdentity,
        metadata_list: list[dict[str, Any]],
        *,
        max_chars_per_doc: int = 350_000,
    ) -> list[FilingDocument]:
        docs = await super().fetch_filing_documents(identity, metadata_list)
        long_text = "ITEM 1A. RISK FACTORS\n" + "Export control and supply chain risk word. " * 500
        return [docs[0].model_copy(update={"text": long_text})]


@pytest.mark.unit
async def test_cli_ingest_uses_the_same_caps_and_replacement_as_on_demand_ingest() -> None:
    from finlens.agents.nodes.filing_rag import ingest_latest_filings

    retriever = HybridFilingRetriever(embedder=DeterministicHashEmbedder(dimension=64))
    retriever.index_chunks([_chunk("NVDA:10-K:2025-02-26:Item1A:000", "NVDA", date(2025, 2, 26))])

    identity, docs, count = await ingest_latest_filings(
        "NVDA", retriever=retriever, filing_provider=_LongFilingProvider(filed=date(2026, 2, 25))
    )
    assert identity.ticker == "NVDA"
    assert docs == 1
    assert count == 5  # max 5 chunks per section
    hits = retriever.retrieve("export control", ticker="NVDA", top_k=20)
    # The superseded 10-K is gone, not left competing in retrieval
    assert {h.chunk.filing_date for h in hits} == {date(2026, 2, 25)}


@pytest.mark.unit
def test_chunker_skips_toc_stubs_dedupes_sections_and_falls_back_to_general() -> None:
    doc = FilingDocument(
        ticker="AAPL",
        cik="0000320193",
        accession_number="0000320193-26-000001",
        filing_type="10-K",
        filing_date=date(2026, 11, 1),
        primary_document="aapl.htm",
        source_url="https://www.sec.gov/aapl.htm",
        text=(
            "ITEM 1A. RISK FACTORS\nSee page 12.\n"  # TOC stub (< 120 chars), must be skipped
            "ITEM 7. MD&A\nSee page 25.\n"  # TOC stub
            "ITEM 1A. RISK FACTORS\n"
            + (
                "Global supply chain disruption and tariff uncertainty affect hardware margins. "
                * 6
            )
            + "\nITEM 1A. RISK FACTORS\n"
            + ("Short duplicate mention of risk factors that is longer than 120 chars " * 2)
        ),
    )
    chunks = chunk_filing_document(doc, chunk_words=60, overlap_words=10)
    assert chunks
    assert {c.section for c in chunks} == {"Item1A"}
    # Longest substantive Item1A body wins over both TOC stub and shorter duplicate
    assert any("tariff uncertainty" in c.content for c in chunks)

    # Document with no Item headings falls back cleanly to "General"
    no_headings = doc.model_copy(
        update={
            "filing_type": "8-K",
            "text": "The Board of Directors approved a quarterly dividend of $0.26 per share.",
        }
    )
    gen_chunks = chunk_filing_document(no_headings)
    assert len(gen_chunks) == 1
    assert gen_chunks[0].section == "General"
    assert gen_chunks[0].chunk_id == "AAPL:8-K:2026-11-01:General:000"


@pytest.mark.unit
def test_embedder_factory_and_deterministic_hash_embedder_properties() -> None:
    from finlens.config import Settings
    from finlens.rag.embeddings import (
        LocalFastEmbedProvider,
        OpenAIEmbeddingProvider,
        create_embedding_provider,
    )

    emb = DeterministicHashEmbedder(dimension=64)
    assert emb.dimension == 64
    assert emb.embed_query("!!!") == [0.0] * 64
    v1 = emb.embed_query("export control supply chain")
    v2 = emb.embed_query("export control supply chain")
    v3 = emb.embed_query("dividend buyback treasury")
    assert v1 == v2
    dot_same = sum(a * b for a, b in zip(v1, v2, strict=True))
    dot_diff = sum(a * b for a, b in zip(v1, v3, strict=True))
    assert dot_same == pytest.approx(1.0, abs=1e-4)
    assert dot_same > dot_diff

    local = create_embedding_provider(Settings(EMBEDDING_PROVIDER="local", EMBEDDING_DIM=384))
    assert isinstance(local, LocalFastEmbedProvider)
    assert local.dimension == 384

    with pytest.raises(ValueError, match="EMBEDDING_API_KEY"):
        create_embedding_provider(
            Settings(EMBEDDING_PROVIDER="openai", EMBEDDING_API_KEY="", EMBEDDING_DIM=384)
        )

    cloud = create_embedding_provider(
        Settings(EMBEDDING_PROVIDER="openai", EMBEDDING_API_KEY="sk-test", EMBEDDING_DIM=384)
    )
    assert isinstance(cloud, OpenAIEmbeddingProvider)


@pytest.mark.unit
def test_retriever_isolates_tickers_filters_forms_and_falls_back_when_repo_errors(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class _BrokenRepo:
        def latest_filing_dates(self, ticker: str) -> dict[str, date]:
            raise ConnectionError("db offline")

        def upsert_chunks(self, *args: object, **kwargs: object) -> int:
            raise ConnectionError("db offline")

        def search_vector(self, *args: object, **kwargs: object) -> list[FilingChunk]:
            raise ConnectionError("db offline")

        def search_bm25(self, *args: object, **kwargs: object) -> list[FilingChunk]:
            raise ConnectionError("db offline")

    retriever = HybridFilingRetriever(
        embedder=DeterministicHashEmbedder(dimension=64),
        filing_repo=cast(FilingRepository, _BrokenRepo()),
    )
    nvda_10k = _chunk("NVDA:10-K:2025-02-26:Item1A:000", "NVDA", date(2025, 2, 26))
    nvda_10q = nvda_10k.model_copy(
        update={
            "chunk_id": "NVDA:10-Q:2025-05-28:Item2:000",
            "filing_type": "10-Q",
            "filing_date": date(2025, 5, 28),
            "content": "Quarterly gaming and data center demand update.",
        }
    )
    amd_10k = nvda_10k.model_copy(
        update={
            "chunk_id": "AMD:10-K:2025-02-05:Item1A:000",
            "ticker": "AMD",
            "content": "MI350X accelerator export control risk.",
        }
    )
    # A caller that needs the stored index gets the repository error, not a silent memory copy
    with pytest.raises(ConnectionError, match="db offline"):
        retriever.index_chunks([nvda_10k], require_persistence=True)
    with caplog.at_level(logging.WARNING, logger="finlens.rag.retriever"):
        assert retriever.index_chunks([nvda_10k, nvda_10q, amd_10k]) == 3
    assert "Filing index write to PostgreSQL failed" in caplog.text
    assert retriever.latest_filing_date("NVDA") == date(2025, 5, 28)
    assert retriever.latest_filing_date("MSFT") is None

    # Form filter must return only 10-Q for NVDA
    q_hits = retriever.retrieve("data center demand", ticker="NVDA", filing_types=("10-Q",))
    assert [h.chunk.chunk_id for h in q_hits] == ["NVDA:10-Q:2025-05-28:Item2:000"]
    assert "Filing search in PostgreSQL failed" in caplog.text

    # Replace only NVDA 10-K; NVDA 10-Q and AMD 10-K must remain untouched
    nvda_new_10k = nvda_10k.model_copy(
        update={
            "chunk_id": "NVDA:10-K:2026-02-26:Item1A:000",
            "filing_date": date(2026, 2, 26),
        }
    )
    retriever.index_chunks([nvda_new_10k], replace_existing=True)
    nvda_all = retriever.retrieve("export control demand", ticker="NVDA", top_k=10)
    assert {h.chunk.chunk_id for h in nvda_all} == {
        "NVDA:10-K:2026-02-26:Item1A:000",
        "NVDA:10-Q:2025-05-28:Item2:000",
    }
    amd_hits = retriever.retrieve("export control", ticker="AMD", top_k=10)
    assert [h.chunk.chunk_id for h in amd_hits] == ["AMD:10-K:2025-02-05:Item1A:000"]


@pytest.mark.unit
async def test_newer_8k_cannot_hide_a_missing_annual_report() -> None:
    retriever = HybridFilingRetriever(embedder=DeterministicHashEmbedder(dimension=64))
    current = _chunk("new-8k", "NVDA", date(2026, 5, 1)).model_copy(update={"filing_type": "8-K"})
    retriever.index_chunks([current])
    annual = _FakeFilingProvider(date(2026, 2, 25))
    plan = AnalysisPlan(mode="single_stock", tickers=["NVDA"], rag_queries=["export controls"])
    await run_filing_rag_node(
        {"run_id": "r1", "plan": plan}, retriever=retriever, filing_provider=annual
    )
    assert annual.document_downloads == 1
    assert retriever.latest_filing_dates("NVDA") == {
        "10-K": date(2026, 2, 25),
        "8-K": date(2026, 5, 1),
    }
