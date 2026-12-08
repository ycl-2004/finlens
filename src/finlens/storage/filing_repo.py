"""PostgreSQL + pgvector repository for section-aware SEC filing chunks."""

from __future__ import annotations

from collections.abc import Sequence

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
