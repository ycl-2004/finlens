"""Hybrid SEC filing retriever combining vector similarity, BM25/FTS, RRF fusion, and TTL cache."""

from __future__ import annotations

import logging
import math
import re
import threading
import time
from collections import Counter
from collections.abc import Sequence
from datetime import date

import numpy as np
import psycopg

from finlens.domain.schemas import FilingChunk, RetrievedChunk
from finlens.rag.embeddings import EmbeddingProvider
from finlens.storage.filing_repo import FilingRepository

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def reciprocal_rank_fusion(
    vector_hits: Sequence[FilingChunk],
    bm25_hits: Sequence[FilingChunk],
    *,
    k: int = 60,
    top_k: int = 6,
) -> list[RetrievedChunk]:
    """Fuse dense vector hits and sparse BM25 hits via Reciprocal Rank Fusion (RRF)."""
    scores: dict[str, float] = {}
    chunks_by_id: dict[str, FilingChunk] = {}
    v_ranks: dict[str, int] = {}
    b_ranks: dict[str, int] = {}

    for rank, chunk in enumerate(vector_hits, start=1):
        cid = chunk.chunk_id
        chunks_by_id[cid] = chunk
        v_ranks[cid] = rank
        scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + rank)

    for rank, chunk in enumerate(bm25_hits, start=1):
        cid = chunk.chunk_id
        chunks_by_id[cid] = chunk
        b_ranks[cid] = rank
        scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + rank)

    ranked_ids = sorted(scores.keys(), key=lambda cid: (-scores[cid], cid))[:top_k]
    return [
        RetrievedChunk(
            chunk=chunks_by_id[cid],
            rrf_score=round(scores[cid], 6),
            vector_rank=v_ranks.get(cid),
            bm25_rank=b_ranks.get(cid),
        )
        for cid in ranked_ids
    ]


def _in_memory_bm25_search(
    query: str,
    chunks: Sequence[FilingChunk],
    *,
    top_k: int = 15,
    k1: float = 1.5,
    b: float = 0.75,
) -> list[FilingChunk]:
    q_tokens = _TOKEN_RE.findall(query.lower())
    if not q_tokens or not chunks:
        return []

    doc_tokens = [_TOKEN_RE.findall(c.content.lower()) for c in chunks]
    doc_lens = [len(t) for t in doc_tokens]
    avg_dl = sum(doc_lens) / max(len(doc_lens), 1)
    n_docs = len(chunks)

    df: Counter[str] = Counter()
    for toks in doc_tokens:
        for term in set(toks):
            df[term] += 1

    scored: list[tuple[float, int, FilingChunk]] = []
    for idx, (chunk, toks) in enumerate(zip(chunks, doc_tokens, strict=True)):
        tf = Counter(toks)
        dl = doc_lens[idx]
        score = 0.0
        for term in q_tokens:
            freq = tf.get(term, 0)
            if freq == 0:
                continue
            idf = math.log((n_docs - df[term] + 0.5) / (df[term] + 0.5) + 1.0)
            denom = freq + k1 * (1.0 - b + b * dl / max(avg_dl, 1.0))
            score += idf * (freq * (k1 + 1.0)) / max(denom, 1e-9)
        if score > 0.0:
            scored.append((score, idx, chunk))

    scored.sort(key=lambda item: (-item[0], item[1]))
    return [c for _, _, c in scored[:top_k]]


logger = logging.getLogger(__name__)


class HybridFilingRetriever:
    """Hybrid retriever supporting PostgreSQL + pgvector with seamless in-memory fallback + TTL cache."""

    def __init__(
        self,
        *,
        embedder: EmbeddingProvider,
        filing_repo: FilingRepository | None = None,
        cache_ttl_seconds: int = 300,
    ) -> None:
        self._embedder = embedder
        self._repo = filing_repo
        self._cache_ttl = cache_ttl_seconds
        self._lock = threading.Lock()
        self._query_cache: dict[
            tuple[str, str, tuple[str, ...], int], tuple[float, list[RetrievedChunk]]
        ] = {}
        # In-memory index fallback for offline tests or Docker-free local runs
        self._mem_chunks: list[FilingChunk] = []
        self._mem_vectors: list[np.ndarray] = []

    def latest_filing_dates(self, ticker: str) -> dict[str, date]:
        """An 8-K must never mask a missing or superseded 10-K or 10-Q."""
        norm = ticker.upper()
        if self._repo is not None:
            try:
                dates = self._repo.latest_filing_dates(norm)
                if dates:
                    return dates
            except (ConnectionError, psycopg.Error):
                logger.warning("Filing dates unavailable in PostgreSQL for %s", norm)
        latest: dict[str, date] = {}
        with self._lock:
            for chunk in self._mem_chunks:
                if chunk.ticker.upper() == norm:
                    form = chunk.filing_type
                    latest[form] = max(latest.get(form, date.min), chunk.filing_date)
        return latest

    def latest_filing_date(self, ticker: str) -> date | None:
        return max(self.latest_filing_dates(ticker).values(), default=None)

    def index_chunks(
        self,
        chunks: Sequence[FilingChunk],
        *,
        replace_existing: bool = False,
        require_persistence: bool = False,
    ) -> int:
        """Embed and index chunks into PostgreSQL + pgvector (or in-memory store), invalidating cache.

        With `replace_existing`, chunks of every (ticker, filing_type) in the batch replace the
        previously indexed ones instead of accumulating next to them. A failed repository write
        falls back to the in-memory store for this process and is logged; with
        `require_persistence` it raises instead, for callers whose only purpose is the stored index.
        """
        if not chunks:
            return 0
        vectors = self._embedder.embed_texts([c.content for c in chunks])
        if self._repo is not None:
            try:
                written = self._repo.upsert_chunks(
                    chunks, vectors, replace_existing=replace_existing
                )
            except Exception:
                if require_persistence:
                    raise
                logger.warning(
                    "Filing index write to PostgreSQL failed; %d chunk(s) kept in memory for this "
                    "process only",
                    len(chunks),
                    exc_info=True,
                )
            else:
                with self._lock:
                    self._query_cache.clear()
                return written

        with self._lock:
            if replace_existing:
                replaced = {(c.ticker.upper(), c.filing_type) for c in chunks}
                kept = [
                    (c, v)
                    for c, v in zip(self._mem_chunks, self._mem_vectors, strict=True)
                    if (c.ticker.upper(), c.filing_type) not in replaced
                ]
                self._mem_chunks = [c for c, _ in kept]
                self._mem_vectors = [v for _, v in kept]
            existing_ids = {c.chunk_id for c in self._mem_chunks}
            added = 0
            for chunk, vec in zip(chunks, vectors, strict=True):
                if chunk.chunk_id in existing_ids:
                    continue
                self._mem_chunks.append(chunk)
                self._mem_vectors.append(np.asarray(vec, dtype=np.float64))
                existing_ids.add(chunk.chunk_id)
                added += 1
            self._query_cache.clear()
            return added

    def retrieve(
        self,
        query: str,
        *,
        ticker: str | None = None,
        filing_types: Sequence[str] | None = None,
        top_k: int = 6,
        rrf_k: int = 60,
    ) -> list[RetrievedChunk]:
        """Execute hybrid vector + BM25 search with RRF fusion and normalized TTL query caching."""
        norm_query = " ".join(query.lower().split())
        norm_ticker = ticker.upper() if ticker else ""
        norm_forms = tuple(sorted(filing_types)) if filing_types else ()
        cache_key = (norm_query, norm_ticker, norm_forms, top_k)

        now = time.monotonic()
        with self._lock:
            cached = self._query_cache.get(cache_key)
        if cached is not None and (now - cached[0]) <= self._cache_ttl:
            return cached[1]

        query_vec = self._embedder.embed_query(query)
        vector_hits: list[FilingChunk] = []
        bm25_hits: list[FilingChunk] = []

        used_db = False
        failure: Exception | None = None
        if self._repo is not None:
            try:
                vector_hits = self._repo.search_vector(
                    query_vec,
                    ticker=ticker,
                    filing_types=filing_types,
                    top_k=max(top_k * 3, 15),
                )
                bm25_hits = self._repo.search_bm25(
                    query,
                    ticker=ticker,
                    filing_types=filing_types,
                    top_k=max(top_k * 3, 15),
                )
                used_db = bool(vector_hits or bm25_hits)
            except Exception as exc:
                logger.warning(
                    "Filing search in PostgreSQL failed; using the in-memory index", exc_info=True
                )
                used_db, failure = False, exc

        if not used_db:
            with self._lock:
                snapshot_pairs = list(zip(self._mem_chunks, self._mem_vectors, strict=True))
            filtered_pairs = [
                (c, v)
                for c, v in snapshot_pairs
                if (not norm_ticker or c.ticker.upper() == norm_ticker)
                and (not norm_forms or c.filing_type in norm_forms)
            ]
            if failure is not None and not filtered_pairs:
                # Nothing found and nothing searched are different answers
                raise failure
            if filtered_pairs:
                q_arr = np.asarray(query_vec, dtype=np.float64)
                q_norm = float(np.linalg.norm(q_arr))
                scored_vec: list[tuple[float, int, FilingChunk]] = []
                for idx, (chunk, vec) in enumerate(filtered_pairs):
                    v_norm = float(np.linalg.norm(vec))
                    sim = (
                        float(np.dot(q_arr, vec) / (q_norm * v_norm))
                        if q_norm > 0.0 and v_norm > 0.0
                        else 0.0
                    )
                    scored_vec.append((sim, idx, chunk))
                scored_vec.sort(key=lambda item: (-item[0], item[1]))
                vector_hits = [c for _, _, c in scored_vec[: max(top_k * 3, 15)]]
                bm25_hits = _in_memory_bm25_search(
                    query,
                    [c for c, _ in filtered_pairs],
                    top_k=max(top_k * 3, 15),
                )

        fused = reciprocal_rank_fusion(vector_hits, bm25_hits, k=rrf_k, top_k=top_k)
        with self._lock:
            if len(self._query_cache) > 512:
                self._query_cache.clear()
            self._query_cache[cache_key] = (now, fused)
        return fused
