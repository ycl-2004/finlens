"""LLMOps telemetry repository tracking token usage, latency, and cost per run."""

from __future__ import annotations

from typing import Any

from finlens.domain.schemas import LLMCallRecord
from finlens.storage.db import DatabaseManager


class LLMOpsRepository:
    """Persists and summarizes model invocations in `llm_call_logs`."""

    def __init__(self, db: DatabaseManager) -> None:
        self._db = db

    def log_call(self, record: LLMCallRecord) -> None:
        """Insert a single LLM call telemetry record."""
        sql = """
        INSERT INTO llm_call_logs (
            run_id, node_name, provider, model, tier,
            prompt_tokens, completion_tokens, latency_ms,
            estimated_cost_usd, status, error_message, created_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    sql,
                    (
                        record.run_id,
                        record.node_name,
                        record.provider,
                        record.model,
                        record.tier,
                        record.prompt_tokens,
                        record.completion_tokens,
                        record.latency_ms,
                        record.estimated_cost_usd,
                        record.status,
                        record.error_message,
                        record.created_at,
                    ),
                )
            conn.commit()

    def get_summary(self, *, days: int = 7) -> dict[str, Any]:
        """Return aggregate call count, tokens, P95 latency, and total estimated cost."""
        sql = """
        SELECT
            COUNT(*)::int AS total_calls,
            COALESCE(SUM(prompt_tokens), 0)::bigint AS total_prompt_tokens,
            COALESCE(SUM(completion_tokens), 0)::bigint AS total_completion_tokens,
            COALESCE(SUM(estimated_cost_usd), 0.0)::double precision AS total_cost_usd,
            COALESCE(PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY latency_ms), 0.0)::double precision AS p95_latency_ms
        FROM llm_call_logs
        WHERE created_at >= NOW() - (%s * INTERVAL '1 day')
        """
        with self._db.connection() as conn, conn.cursor() as cur:
            cur.execute(sql, (max(days, 1),))
            row = cur.fetchone()
            return dict(row) if row is not None else {}

    def list_recent_calls(self, *, days: int = 7, limit: int = 30) -> list[LLMCallRecord]:
        """The latest calls inside the same window as `get_summary`, oldest first."""
        sql = """
        SELECT * FROM (
            SELECT
                run_id, node_name, provider, model, tier,
                prompt_tokens, completion_tokens, latency_ms,
                estimated_cost_usd, status, error_message, created_at
            FROM llm_call_logs
            WHERE created_at >= NOW() - (%s * INTERVAL '1 day')
            ORDER BY created_at DESC
            LIMIT %s
        ) latest
        ORDER BY created_at ASC
        """
        with self._db.connection() as conn, conn.cursor() as cur:
            cur.execute(sql, (max(days, 1), max(limit, 1)))
            rows = cur.fetchall()
        return [LLMCallRecord.model_validate(row) for row in rows]
