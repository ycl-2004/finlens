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
    MAX_FILING_CHARS,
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
        max_chars_per_doc: int = MAX_FILING_CHARS,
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


class _BrokenDb:
    @contextmanager
    def connection(self) -> Iterator[_RecordingConn]:
        raise ConnectionError("the database is down")
        yield


@pytest.mark.unit
def test_a_failed_filing_search_is_not_an_empty_answer() -> None:
    retriever = HybridFilingRetriever(
        embedder=DeterministicHashEmbedder(dimension=64),
        filing_repo=FilingRepository(cast(DatabaseManager, _BrokenDb())),
    )
    with pytest.raises(ConnectionError, match="database is down"):
        retriever.retrieve("export control", ticker="NVDA")
    # Excerpts kept in memory still answer
    retriever.index_chunks([_chunk("NVDA:10-K:2025-02-26:Item1A:000", "NVDA", date(2025, 2, 26))])
    assert len(retriever.retrieve("export control", ticker="NVDA")) == 1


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
        max_chars_per_doc: int = MAX_FILING_CHARS,
    ) -> list[FilingDocument]:
        docs = await super().fetch_filing_documents(identity, metadata_list)
        long_text = "ITEM 1A. RISK FACTORS\n" + "Export control and supply chain risk word. " * 500
        return [docs[0].model_copy(update={"text": long_text})]


@pytest.mark.unit
async def test_cli_ingest_indexes_the_whole_filing_and_replaces_like_on_demand_ingest() -> None:
    from finlens.agents.nodes.filing_rag import ingest_latest_filings

    retriever = HybridFilingRetriever(embedder=DeterministicHashEmbedder(dimension=64))
    retriever.index_chunks([_chunk("NVDA:10-K:2025-02-26:Item1A:000", "NVDA", date(2025, 2, 26))])

    identity, docs, count = await ingest_latest_filings(
        "NVDA", retriever=retriever, filing_provider=_LongFilingProvider(filed=date(2026, 2, 25))
    )
    assert identity.ticker == "NVDA"
    assert docs == 1
    assert count == 13  # 3,504 words in 320-word windows that step by 272
    hits = retriever.retrieve("export control", ticker="NVDA", top_k=20)
    # The superseded 10-K is gone, not left competing in retrieval
    assert {h.chunk.filing_date for h in hits} == {date(2026, 2, 25)}
    assert {h.chunk.chunk_index for h in hits} == set(range(13))


def _filing(text: str, form: str = "10-K") -> FilingDocument:
    return FilingDocument(
        ticker="AAPL",
        cik="0000320193",
        accession_number="0000320193-26-000001",
        filing_type=form,  # type: ignore[arg-type]
        filing_date=date(2026, 11, 1),
        primary_document="aapl.htm",
        source_url="https://www.sec.gov/aapl.htm",
        text=text,
    )


def _prose(topic: str, sentences: int = 30) -> str:
    """About 1,600 characters: more than a line of a table of contents ever carries."""
    return " ".join(f"The {topic} discussion continues in sentence {n}." for n in range(sentences))


_CONTENTS = (
    "Item 1.\nBusiness\n5\nItem 1A.\nRisk Factors\n12\nItem 1B.\nUnresolved Staff Comments\n24\n"
    "Item 7.\nManagement's Discussion and Analysis\n30\nItem 8.\nFinancial Statements\n47\n"
)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("last_contents_line", "front_matter"),
    [
        # The table's last line runs on into the forward-looking statements
        (f"Item 16.\nForm 10-K Summary\n85\n{_prose('forward-looking')}\n", True),
        # The first heading follows the table directly
        ("Item 16.\nForm 10-K Summary\n85\n", False),
    ],
)
def test_chunker_keeps_the_whole_body_and_tells_headings_from_look_alikes(
    last_contents_line: str, front_matter: bool
) -> None:
    text = (
        "UNITED STATES SECURITIES AND EXCHANGE COMMISSION\nFORM 10-K\n"
        + _CONTENTS
        + last_contents_line
        + "ITEM 1.\nBUSINESS\n"
        + _prose("business")
        + '\nFor the risks we face, see "\nItem 1A. Risk Factors\n" below and the notes in\n'
        + "Item 8\nof this report.\n"
        + _prose("segment")
        + "\nITEM 1A.\nRISK FACTORS\n"
        + _prose("risk")
        + "\n17\nITEM 1A.\nRISK FACTORS\n"  # running page header
        + _prose("regulation")
        + "\nITEM 1B.\nUNRESOLVED STAFF COMMENTS\nNone.\n"
        + "ITEM 7. MANAGEMENT'S DISCUSSION AND ANALYSIS OF FINANCIAL CONDITION AND RESULTS OF "
        + "OPERATIONS\n"
        + _prose("margin")
        + "\nITEM 8.\nFINANCIAL STATEMENTS\n"
        + _prose("balance sheet")
        + "\nITEM 16.\nFORM 10-K SUMMARY\n"
        + _prose("signature")
    )
    chunks = chunk_filing_document(_filing(text), chunk_words=40, overlap_words=5)

    by_section: dict[str, str] = {}
    for c in chunks:
        by_section[c.section] = f"{by_section.get(c.section, '')} {c.content}"
    body = ["Item1", "Item1A", "Item7", "Item8", "Item16"]
    assert list(by_section) == (["General", *body] if front_matter else body)
    if front_matter:
        assert "forward-looking discussion" in by_section["General"]

    # A cross-reference does not end the section it sits in
    assert "segment discussion continues in sentence 29" in by_section["Item1"]
    assert "segment discussion" not in by_section["Item1A"] + by_section["Item8"]
    # A repeated page header does not split its section
    assert "regulation discussion continues in sentence 29" in by_section["Item1A"]
    # No section is cut short, and the table of contents is not indexed
    for section, topic in zip(body[2:], ["margin", "balance sheet", "signature"], strict=True):
        assert f"{topic} discussion continues in sentence 29" in by_section[section]
    assert "Unresolved Staff Comments" not in " ".join(by_section.values())
    assert len({c.chunk_id for c in chunks}) == len(chunks)


@pytest.mark.unit
def test_chunker_numbers_a_repeated_item_onward_and_samples_on_request() -> None:
    # Part I and Part II of a 10-Q both have an Item 1 and an Item 2
    text = (
        "PART I\nItem 1. Financial Statements\n"
        + _prose("statement")
        + "\nItem 2. Management's Discussion and Analysis\n"
        + _prose("quarter")
        + "\nPART II\nItem 1. Legal Proceedings\n"
        + _prose("lawsuit")
        + "\nItem 1A. Risk Factors\n"
        + _prose("risk")
    )
    doc = _filing(text, "10-Q")
    chunks = chunk_filing_document(doc, chunk_words=40, overlap_words=5)
    assert [c.section for c in chunks if c.chunk_index == 0] == ["Item1", "Item2", "Item1A"]
    item1 = [c for c in chunks if c.section == "Item1"]
    assert [c.chunk_index for c in item1] == list(range(len(item1)))
    assert "statement discussion" in item1[0].content
    assert "lawsuit discussion continues in sentence 29" in item1[-1].content
    assert len({c.chunk_id for c in chunks}) == len(chunks)

    sample = chunk_filing_document(doc, chunk_words=40, overlap_words=5, max_chunks_per_section=2)
    assert [c.chunk_id.rsplit(":", 2)[1:] for c in sample] == [
        ["Item1", "000"],
        ["Item1", "001"],
        ["Item2", "000"],
        ["Item2", "001"],
        ["Item1", "002"],
        ["Item1", "003"],
        ["Item1A", "000"],
        ["Item1A", "001"],
    ]


@pytest.mark.unit
@pytest.mark.parametrize(
    "heading",
    [
        # The title shares the line and is long
        "Item 5. Market for Registrant's Common Equity, Related Stockholder Matters and Issuer "
        "Purchases of Equity Securities",
        "Item\u20095.07.\nSubmission of Matters to a Vote of Security Holders",  # thin space
        "PART II\nITEM 5.\nMARKET FOR REGISTRANT'S COMMON EQUITY",
    ],
)
def test_chunker_reads_item_headings_as_filers_write_them(heading: str) -> None:
    text = f"ITEM 4. MINE SAFETY DISCLOSURES\n{_prose('mine')}\n{heading}\n{_prose('dividend')}"
    chunks = chunk_filing_document(_filing(text), chunk_words=400)
    assert [c.section.split(".")[0] for c in chunks] == ["Item4", "Item5"]
    assert "dividend discussion" not in chunks[0].content


@pytest.mark.unit
def test_chunker_cuts_between_sentences_and_repeats_the_closing_one() -> None:
    sentences = [f"Point {n} is made in exactly nine words here." for n in range(12)]
    text = "ITEM 7. MANAGEMENT'S DISCUSSION AND ANALYSIS\n" + " ".join(sentences)
    # The 6-word heading and five sentences make 51 words; a sixth sentence would make 60
    chunks = chunk_filing_document(_filing(text), chunk_words=56, overlap_words=10)
    body = [c.content for c in chunks]
    assert all(c.endswith("here.") for c in body)
    assert all(len(c.split()) <= 56 for c in body)
    assert body[0].endswith(sentences[4])
    # The closing sentence fits the 10-word overlap and opens the next chunk
    assert body[1].startswith(sentences[4]) and body[1].endswith(sentences[9])
    assert body[2].startswith(sentences[9]) and body[2].endswith(sentences[11])
    assert len(body) == 3

    # No overlap is taken when the closing sentence is longer than the overlap allows
    apart = chunk_filing_document(_filing(text), chunk_words=56, overlap_words=5)
    assert apart[1].content.startswith(sentences[5])


@pytest.mark.unit
def test_chunker_cuts_a_table_by_words_and_keeps_the_sentences_around_it_whole() -> None:
    table = " ".join(f"{n},{n:03d}" for n in range(100, 220))  # 120 numbers, no sentence end
    text = (
        "ITEM 8. FINANCIAL STATEMENTS\n"
        "The balance sheet follows in millions of dollars. "
        f"Total assets {table}. "
        "The accompanying notes are an integral part of these statements."
    )
    chunks = chunk_filing_document(_filing(text), chunk_words=50, overlap_words=10)
    body = [c.content for c in chunks]
    assert (
        body[0] == "ITEM 8. FINANCIAL STATEMENTS The balance sheet follows in millions of dollars."
    )
    assert body[-1] == "The accompanying notes are an integral part of these statements."
    rows = body[1:-1]
    assert len(rows) == 3 and all(len(c.split()) <= 50 for c in rows)
    assert rows[0].startswith("Total assets 100,100") and rows[-1].endswith("219,219.")
    # Word windows overlap, so no number is lost at a cut
    assert all(f"{n},{n:03d}" in " ".join(rows) for n in range(100, 220))
    assert rows[1].split()[:10] == rows[0].split()[-10:]


@pytest.mark.unit
def test_chunker_files_a_document_without_item_headings_under_general() -> None:
    doc = _filing("The Board of Directors approved a quarterly dividend of $0.26 per share.", "8-K")
    chunks = chunk_filing_document(doc)
    assert len(chunks) == 1
    assert chunks[0].section == "General"
    assert chunks[0].chunk_id == "AAPL:8-K:2026-11-01:General:000"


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
