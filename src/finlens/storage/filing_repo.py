"""PostgreSQL + pgvector repository for section-aware SEC filing chunks."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Literal, cast

from finlens.domain.schemas import FilingChunk
from finlens.storage.db import DatabaseManager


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
    ) -> int:
        """Upsert filing chunks (with optional embeddings) into `filing_chunks`."""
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
                for idx, chunk in enumerate(chunks):
                    vec_str = _format_pgvector(embeddings[idx]) if embeddings is not None else None
                    cur.execute(
                        sql,
                        (
                            chunk.chunk_id,
                            chunk.ticker.upper(),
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

    def count_chunks(self, ticker: str | None = None) -> int:
        """Count stored filing chunks globally or for a specific ticker."""
        with self._db.connection() as conn, conn.cursor() as cur:
            if ticker:
                cur.execute(
                    "SELECT COUNT(*) AS cnt FROM filing_chunks WHERE ticker = %s",
                    (ticker.upper(),),
                )
            else:
                cur.execute("SELECT COUNT(*) AS cnt FROM filing_chunks")
            row = cur.fetchone()
            return int(row["cnt"]) if row and isinstance(row["cnt"], int) else 0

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

    def search_vector(
        self,
        query_embedding: Sequence[float],
        *,
        ticker: str | None = None,
        filing_types: Sequence[str] | None = None,
        top_k: int = 15,
    ) -> list[FilingChunk]:
        """Run pgvector HNSW cosine-distance search over stored SEC filing chunks."""
        vec_str = _format_pgvector(query_embedding)
        clauses = ["embedding IS NOT NULL"]
        params: list[object] = [vec_str]
        if ticker:
            clauses.append("ticker = %s")
            params.append(ticker.upper())
        if filing_types:
            clauses.append("filing_type = ANY(%s)")
            params.append(list(filing_types))
        where_sql = " AND ".join(clauses)
        params.append(vec_str)
        params.append(top_k)

        sql = f"""
        SELECT chunk_id, ticker, cik, filing_type, filing_date, section,
               chunk_index, content, token_count
        FROM filing_chunks
        WHERE {where_sql}
        ORDER BY embedding <=> %s::vector
        LIMIT %s
        """
        # First param was redundant if not used in SELECT; keep exact placeholder order
        params = params[1:]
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
        """Run PostgreSQL full-text search (`ts_rank_cd` over GIN `content_tsv`)."""
        clauses = ["content_tsv @@ websearch_to_tsquery('english', %s)"]
        params: list[object] = [query_text]
        if ticker:
            clauses.append("ticker = %s")
            params.append(ticker.upper())
        if filing_types:
            clauses.append("filing_type = ANY(%s)")
            params.append(list(filing_types))
        where_sql = " AND ".join(clauses)
        params.extend([query_text, top_k])

        sql = f"""
        SELECT chunk_id, ticker, cik, filing_type, filing_date, section,
               chunk_index, content, token_count
        FROM filing_chunks
        WHERE {where_sql}
        ORDER BY ts_rank_cd(content_tsv, websearch_to_tsquery('english', %s)) DESC
        LIMIT %s
        """
        with self._db.connection() as conn, conn.cursor() as cur:
            cur.execute(sql, tuple(params))
            rows = cur.fetchall()
            return [self._row_to_chunk(dict(r)) for r in rows]
