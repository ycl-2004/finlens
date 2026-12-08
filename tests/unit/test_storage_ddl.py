"""Offline unit tests for PostgreSQL + pgvector DDL schema builder."""

from __future__ import annotations

import pytest

from finlens.storage.db import build_schema_sql


@pytest.mark.unit
def test_build_schema_sql_contains_pgvector_hnsw_and_gin_indexes() -> None:
    ddl = build_schema_sql(embedding_dim=384)
    assert "CREATE EXTENSION IF NOT EXISTS vector;" in ddl
    assert "embedding vector(384)" in ddl
    assert "USING GIN (content_tsv)" in ddl
    assert "USING hnsw (embedding vector_cosine_ops)" in ddl
    assert "CREATE TABLE IF NOT EXISTS llm_call_logs" in ddl
    assert "CREATE TABLE IF NOT EXISTS provider_cache" in ddl


@pytest.mark.unit
def test_build_schema_sql_rejects_invalid_dim() -> None:
    with pytest.raises(ValueError, match="Unsupported embedding dimension"):
        build_schema_sql(embedding_dim=16)
