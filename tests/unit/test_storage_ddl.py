"""Offline unit tests for PostgreSQL + pgvector DDL schema builder."""

from __future__ import annotations

import pytest

from finlens.storage.db import DatabaseManager, build_schema_sql


@pytest.mark.unit
def test_build_schema_sql_contains_pgvector_hnsw_and_gin_indexes() -> None:
    ddl = build_schema_sql(embedding_dim=384)
    assert "CREATE EXTENSION IF NOT EXISTS vector;" in ddl
    assert "embedding vector(384)" in ddl
    assert "USING GIN (content_tsv)" in ddl
    assert "USING hnsw (embedding vector_cosine_ops)" in ddl
    assert "CREATE TABLE IF NOT EXISTS llm_call_logs" in ddl
    assert "provider_cache" not in ddl


@pytest.mark.unit
def test_build_schema_sql_rejects_invalid_dim() -> None:
    with pytest.raises(ValueError, match="Unsupported embedding dimension"):
        build_schema_sql(embedding_dim=16)
    # pgvector refuses an HNSW index above 2,000 dimensions, so db-init would fail half way
    assert "embedding vector(2000)" in build_schema_sql(embedding_dim=2000)
    with pytest.raises(ValueError, match="Unsupported embedding dimension"):
        build_schema_sql(embedding_dim=2001)


@pytest.mark.unit
@pytest.mark.parametrize(
    "dsn",
    [
        "postgresql://finlens:s3cret-pw@db.internal:5433/finlens",
        "host=db.internal port=5433 dbname=finlens user=finlens password=s3cret-pw",
    ],
)
def test_redacted_url_never_contains_the_password(dsn: str) -> None:
    shown = DatabaseManager(dsn).redacted_url
    assert "s3cret-pw" not in shown
    for part in ("host=db.internal", "port=5433", "dbname=finlens", "user=finlens"):
        assert part in shown
