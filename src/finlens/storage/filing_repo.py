"""PostgreSQL + pgvector repository for section-aware SEC filing chunks."""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date
from typing import Literal, cast

from finlens.domain.schemas import (
    FilingChunk,
    FilingPage,
    FilingSearch,
    FilingType,
    section_sort_key,
)
from finlens.domain.tickers import canonical_ticker
from finlens.storage.db import DatabaseManager

_FTS_TERM_RE = re.compile(r"[a-zA-Z0-9]+")
_FORM_ORDER: tuple[FilingType, ...] = ("10-K", "10-Q", "8-K")


def _format_pgvector(vec: Sequence[float]) -> str:
    return "[" + ",".join(f"{v:.8f}" for v in vec) + "]"


class FilingRepository:
    """Stores and retrieves SEC 10-K/10-Q/8-K chunks with vector + FTS indexes."""

    def __init__(self, db: DatabaseManager) -> None:
        self._db = db

    def upsert_chunks(
        self,
        chunks: Sequence[FilingChunk],
        embeddings: Sequence[Sequence[float]] | None = None,
        *,
        replace_existing: bool = False,
    ) -> int:
        """Upsert filing chunks (with optional embeddings) into `filing_chunks`.

        With `replace_existing`, rows of every (ticker, filing_type) in the batch are deleted in
        the same transaction first, so a superseded filing stops competing in retrieval.
        """
        if not chunks:
            return 0
        if embeddings is not None and len(embeddings) != len(chunks):
            raise ValueError("embeddings length must match chunks length.")

        sql = """
        INSERT INTO filing_chunks (
            chunk_id, ticker, cik, filing_type, filing_date, section,
            chunk_index, content, token_count, embedding
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::vector)
        ON CONFLICT (chunk_id) DO UPDATE SET
            content = EXCLUDED.content,
            token_count = EXCLUDED.token_count,
            embedding = COALESCE(EXCLUDED.embedding, filing_chunks.embedding)
        """
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                if replace_existing:
                    for tk, form in sorted(
                        {(canonical_ticker(c.ticker), c.filing_type) for c in chunks}
                    ):
                        cur.execute(
                            "DELETE FROM filing_chunks WHERE ticker = %s AND filing_type = %s",
                            (tk, form),
                        )
                for idx, chunk in enumerate(chunks):
                    vec_str = _format_pgvector(embeddings[idx]) if embeddings is not None else None
                    cur.execute(
                        sql,
                        (
                            chunk.chunk_id,
                            canonical_ticker(chunk.ticker),
                            chunk.cik,
                            chunk.filing_type,
                            chunk.filing_date,
                            chunk.section,
                            chunk.chunk_index,
                            chunk.content,
                            chunk.token_count,
                            vec_str,
                        ),
                    )
            conn.commit()
        return len(chunks)

    def latest_filing_dates(self, ticker: str) -> dict[str, date]:
        """Read the most recent filing date independently for each SEC form."""
        with self._db.connection() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT filing_type, MAX(filing_date) AS latest FROM filing_chunks "
                "WHERE ticker = %s GROUP BY filing_type",
                (canonical_ticker(ticker),),
            )
            return {
                str(row["filing_type"]): row["latest"]
                for row in cur
                if isinstance(row["latest"], date)
            }

    def latest_filing_date(self, ticker: str) -> date | None:
        return max(self.latest_filing_dates(ticker).values(), default=None)

    @staticmethod
    def _row_to_chunk(row: dict[str, object]) -> FilingChunk:
        raw_filing_type = str(row["filing_type"])
        filing_type = cast(Literal["10-K", "10-Q", "8-K"], raw_filing_type)
        raw_date = row["filing_date"]
        filing_dt = (
            raw_date if isinstance(raw_date, date) else date.fromisoformat(str(raw_date)[:10])
        )
        return FilingChunk(
            chunk_id=str(row["chunk_id"]),
            ticker=str(row["ticker"]),
            cik=str(row["cik"]).strip(),
            filing_type=filing_type,
            filing_date=filing_dt,
            section=str(row["section"]),
            chunk_index=int(str(row["chunk_index"])),
            content=str(row["content"]),
            token_count=int(str(row["token_count"])),
        )

    def by_ids(self, chunk_ids: Sequence[str]) -> list[FilingChunk]:
        """The stored excerpts with these ids. An id that is not stored is left out."""
        if not chunk_ids:
            return []
        with self._db.connection() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT chunk_id, ticker, cik, filing_type, filing_date, section, chunk_index, "
                "content, token_count FROM filing_chunks WHERE chunk_id = ANY(%s)",
                (list(chunk_ids),),
            )
            return [self._row_to_chunk(dict(row)) for row in cur.fetchall()]

    def browse(self, ticker: str, query: FilingSearch) -> FilingPage:
        """Read only stored text. Keep page, counts and facets on one repeatable-read snapshot."""
        symbol = canonical_ticker(ticker)
        clauses = ["ticker = %s"]
        params: list[object] = [symbol]
        for column in ("filing_type", "section", "chunk_id"):
            value = getattr(query, column)
            if value is not None:
                clauses.append(f"{column} = %s")
                params.append(value)
        if query.q:
            clauses.append("content_tsv @@ websearch_to_tsquery('english', %s)")
            params.append(query.q)
        sql = f"""
            WITH matches AS (
                SELECT ticker, cik, filing_type, filing_date, section, chunk_index, chunk_id,
                       content, token_count
                FROM filing_chunks WHERE {" AND ".join(clauses)}
            )
            SELECT totals.n, page.*
            FROM (SELECT count(*) AS n FROM matches) totals
            LEFT JOIN (
                SELECT * FROM matches
                ORDER BY filing_date DESC, filing_type, section, chunk_index, chunk_id
                LIMIT %s OFFSET %s
            ) page ON TRUE
            ORDER BY filing_date DESC, filing_type, section, chunk_index, chunk_id
        """
        with self._db.connection() as conn, conn.cursor() as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            cur.execute(
                "SELECT filing_type, count(*) AS chunks, MAX(filing_date) AS latest "
                "FROM filing_chunks WHERE ticker = %s GROUP BY filing_type",
                (symbol,),
            )
            form_rows = cur.fetchall()
            indexed_total = sum(int(str(row["chunks"])) for row in form_rows)
            dates_by_form: dict[FilingType, date] = {}
            for row in form_rows:
                raw_form = str(row["filing_type"])
                raw_dt = row["latest"]
                if isinstance(raw_dt, date):
                    for form in _FORM_ORDER:
                        if raw_form == form:
                            dates_by_form[form] = raw_dt
                            break
            available_filing_types = [form for form in _FORM_ORDER if form in dates_by_form]

            if indexed_total == 0:
                return FilingPage(
                    ticker=symbol,
                    items=[],
                    total=0,
                    indexed_total=0,
                    available_filing_types=[],
                    available_sections=[],
                    filing_dates={},
                    limit=query.limit,
                    offset=query.offset,
                )

            if query.filing_type is not None:
                cur.execute(
                    "SELECT DISTINCT section FROM filing_chunks "
                    "WHERE ticker = %s AND filing_type = %s",
                    (symbol, query.filing_type),
                )
            else:
                cur.execute(
                    "SELECT DISTINCT section FROM filing_chunks WHERE ticker = %s",
                    (symbol,),
                )
            available_sections = sorted(
                (str(row["section"]) for row in cur.fetchall()),
                key=section_sort_key,
            )

            cur.execute(sql, (*params, query.limit, query.offset))
            rows = cur.fetchall()
        return FilingPage(
            ticker=symbol,
            items=[self._row_to_chunk(row) for row in rows if row["chunk_id"]],
            total=int(str(rows[0]["n"])),
            indexed_total=indexed_total,
            available_filing_types=available_filing_types,
            available_sections=available_sections,
            filing_dates=dates_by_form,
            limit=query.limit,
            offset=query.offset,
        )

    def search_vector(
        self,
        query_embedding: Sequence[float],
        *,
        ticker: str | None = None,
        filing_types: Sequence[str] | None = None,
        top_k: int = 15,
    ) -> list[FilingChunk]:
        """Run pgvector cosine-distance search over stored SEC filing chunks.

        Filtered searches rank an exact scan of the matching rows. Without HNSW iterative scans
        (pgvector < 0.8, or hnsw.iterative_scan=off) the global index only post-filters its
        ~ef_search nearest neighbours, which starves one ticker once many share the index.
        """
        vec_str = _format_pgvector(query_embedding)
        clauses = ["embedding IS NOT NULL"]
        params: list[object] = []
        if ticker:
            clauses.append("ticker = %s")
            params.append(canonical_ticker(ticker))
        if filing_types:
            clauses.append("filing_type = ANY(%s)")
            params.append(list(filing_types))
        where_sql = " AND ".join(clauses)
        params.extend([vec_str, top_k])

        columns = "chunk_id, ticker, cik, filing_type, filing_date, section, chunk_index, content, token_count"
        if ticker or filing_types:
            sql = f"""
            WITH candidates AS MATERIALIZED (
                SELECT {columns}, embedding FROM filing_chunks WHERE {where_sql}
            )
            SELECT {columns}
            FROM candidates
            ORDER BY embedding <=> %s::vector
            LIMIT %s
            """
        else:
            sql = f"""
            SELECT {columns}
            FROM filing_chunks
            WHERE {where_sql}
            ORDER BY embedding <=> %s::vector
            LIMIT %s
            """
        with self._db.connection() as conn, conn.cursor() as cur:
            cur.execute(sql, tuple(params))
            rows = cur.fetchall()
            return [self._row_to_chunk(dict(r)) for r in rows]

    def search_bm25(
        self,
        query_text: str,
        *,
        ticker: str | None = None,
        filing_types: Sequence[str] | None = None,
        top_k: int = 15,
    ) -> list[FilingChunk]:
        """Run PostgreSQL OR-disjunction full-text search (`ts_rank_cd` over GIN `content_tsv`)."""
        terms = list(
            dict.fromkeys(t.lower() for t in _FTS_TERM_RE.findall(query_text) if len(t) > 1)
        )
        if not terms:
            return []
        or_query = " | ".join(terms[:12])
        clauses = ["content_tsv @@ to_tsquery('english', %s)"]
        params: list[object] = [or_query]
        if ticker:
            clauses.append("ticker = %s")
            params.append(canonical_ticker(ticker))
        if filing_types:
            clauses.append("filing_type = ANY(%s)")
            params.append(list(filing_types))
        where_sql = " AND ".join(clauses)
        params.extend([or_query, top_k])

        sql = f"""
        SELECT chunk_id, ticker, cik, filing_type, filing_date, section,
               chunk_index, content, token_count
        FROM filing_chunks
        WHERE {where_sql}
        ORDER BY ts_rank_cd(content_tsv, to_tsquery('english', %s)) DESC
        LIMIT %s
        """
        with self._db.connection() as conn, conn.cursor() as cur:
            cur.execute(sql, tuple(params))
            rows = cur.fetchall()
            return [self._row_to_chunk(dict(r)) for r in rows]
