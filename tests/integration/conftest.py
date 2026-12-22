"""Shared fixtures for PostgreSQL + pgvector and live-provider integration tests."""

from __future__ import annotations

import os
from collections.abc import Iterator
from typing import NoReturn

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from finlens.config import Settings
from finlens.storage.db import DatabaseManager

TEST_DB_NAME = "finlens_integration_test"


def _base_database_url() -> str:
    env_url = os.getenv("FINLENS_TEST_DATABASE_URL") or os.getenv("DATABASE_URL")
    if env_url:
        return env_url
    return Settings().database_url


def _without_database(reason: str) -> NoReturn:
    """CI sets FINLENS_REQUIRE_TEST_DATABASE: there a skipped database test is a broken job."""
    if os.getenv("FINLENS_REQUIRE_TEST_DATABASE"):
        pytest.fail(reason)
    pytest.skip(reason)


def _replace_dbname(dsn: str, dbname: str) -> str:
    params = conninfo_to_dict(dsn)
    params["dbname"] = dbname
    return make_conninfo("", **params)


@pytest.fixture(scope="session")
def pg_test_database_url() -> Iterator[str]:
    """Create an isolated `finlens_integration_test` database on the local pgvector container."""
    base_dsn = _base_database_url()
    admin_dsn = _replace_dbname(base_dsn, "postgres")
    test_dsn = _replace_dbname(base_dsn, TEST_DB_NAME)

    try:
        with (
            psycopg.connect(admin_dsn, autocommit=True, connect_timeout=3) as conn,
            conn.cursor() as cur,
        ):
            cur.execute(
                "SELECT 1 FROM pg_database WHERE datname = %s",
                (TEST_DB_NAME,),
            )
            if cur.fetchone() is None:
                cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(TEST_DB_NAME)))
    except psycopg.Error as exc:
        _without_database(
            f"PostgreSQL + pgvector is unreachable ({exc}). Start it with `docker compose up -d`."
        )

    db = DatabaseManager(test_dsn, embedding_dim=384)
    try:
        db.init_schema()
    except psycopg.Error as exc:
        _without_database(
            f"PostgreSQL server lacks pgvector extension or schema init failed: {exc}"
        )

    yield test_dsn


@pytest.fixture
def pg_db(pg_test_database_url: str) -> Iterator[DatabaseManager]:
    """Yield a clean DatabaseManager pointing at the isolated test database (tables truncated)."""
    db = DatabaseManager(pg_test_database_url, embedding_dim=384)
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "TRUNCATE TABLE filing_chunks, llm_call_logs, analysis_runs, company_screen, company_refresh RESTART IDENTITY;"
            )
        conn.commit()
    yield db
