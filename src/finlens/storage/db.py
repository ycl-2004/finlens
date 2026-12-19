"""PostgreSQL + pgvector connection manager and idempotent schema bootstrap."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row

from finlens.config import MAX_EMBEDDING_DIM, MIN_EMBEDDING_DIM


def build_schema_sql(embedding_dim: int = 384) -> str:
    """Return idempotent DDL bootstrapping pgvector, filing RAG, and LLMOps tables."""
    if not MIN_EMBEDDING_DIM <= embedding_dim <= MAX_EMBEDDING_DIM:
        raise ValueError(f"Unsupported embedding dimension: {embedding_dim}")

    return f"""
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS filing_chunks (
    chunk_id TEXT PRIMARY KEY,
    ticker TEXT NOT NULL,
    cik CHAR(10) NOT NULL,
    filing_type TEXT NOT NULL,
    filing_date DATE NOT NULL,
    section TEXT NOT NULL,
    chunk_index INTEGER NOT NULL,
    content TEXT NOT NULL,
    token_count INTEGER NOT NULL,
    embedding vector({embedding_dim}),
    content_tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', content)) STORED,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_filing_chunks_ticker_date
    ON filing_chunks (ticker, filing_date DESC);

CREATE INDEX IF NOT EXISTS idx_filing_chunks_ticker_type_date
    ON filing_chunks (ticker, filing_type, filing_date DESC);

CREATE INDEX IF NOT EXISTS idx_filing_chunks_tsv
    ON filing_chunks USING GIN (content_tsv);

CREATE INDEX IF NOT EXISTS idx_filing_chunks_embedding_hnsw
    ON filing_chunks USING hnsw (embedding vector_cosine_ops);

CREATE TABLE IF NOT EXISTS llm_call_logs (
    id BIGSERIAL PRIMARY KEY,
    run_id TEXT NOT NULL,
    node_name TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    tier TEXT NOT NULL,
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    latency_ms DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    estimated_cost_usd DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    status TEXT NOT NULL,
    error_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_llm_call_logs_run_id
    ON llm_call_logs (run_id);

CREATE INDEX IF NOT EXISTS idx_llm_call_logs_created_at
    ON llm_call_logs (created_at DESC);

CREATE TABLE IF NOT EXISTS company_screen (
    cik TEXT PRIMARY KEY,
    ticker TEXT UNIQUE NOT NULL,
    tickers TEXT[] NOT NULL,
    company_name TEXT NOT NULL,
    sector TEXT,
    industry TEXT,
    coverage TEXT NOT NULL,
    reasons TEXT[] NOT NULL,
    latest_fy_end DATE,
    ttm_available BOOLEAN,
    as_of_date DATE NOT NULL,
    metrics JSONB NOT NULL,
    metric_details JSONB NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_company_screen_tickers
    ON company_screen USING GIN (tickers);

CREATE TABLE IF NOT EXISTS company_refresh (
    singleton BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (singleton),
    checked_at TIMESTAMPTZ NOT NULL,
    directory_hash TEXT,
    facts_modified TEXT
);

CREATE TABLE IF NOT EXISTS analysis_runs (
    run_id TEXT PRIMARY KEY,
    query TEXT NOT NULL,
    mode TEXT NOT NULL,
    tickers TEXT[] NOT NULL,
    verification_status TEXT NOT NULL,
    report_payload JSONB NOT NULL,
    trace_payload JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_analysis_runs_date
    ON analysis_runs (created_at DESC, run_id DESC);
CREATE INDEX IF NOT EXISTS idx_analysis_runs_tickers
    ON analysis_runs USING GIN (tickers);
""".strip()


class DatabaseManager:
    """Thin psycopg3 connection manager for FinLens PostgreSQL + pgvector."""

    def __init__(self, database_url: str, *, embedding_dim: int = 384) -> None:
        self._database_url = database_url
        self._embedding_dim = embedding_dim

    @property
    def redacted_url(self) -> str:
        """Connection target for console and logs: every DSN parameter except the password."""
        params = conninfo_to_dict(self._database_url)
        params.pop("password", None)
        return make_conninfo("", **params)

    @contextmanager
    def connection(self) -> Iterator[psycopg.Connection[dict[str, object]]]:
        """Yield a transactional psycopg3 connection returning dict rows."""
        with psycopg.connect(
            self._database_url,
            row_factory=dict_row,
            connect_timeout=3,
        ) as conn:
            yield conn

    def init_schema(self) -> None:
        """Apply idempotent DDL statements to initialize all FinLens tables and indexes."""
        ddl = build_schema_sql(self._embedding_dim)
        with self.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(ddl)
            conn.commit()
