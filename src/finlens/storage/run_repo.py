"""Analysis run archive: each finished report and its LangGraph trace, for history and replay."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from psycopg import sql
from psycopg.types.json import Jsonb

from finlens.domain.history import RunPage, RunQuery
from finlens.domain.tickers import canonical_ticker
from finlens.storage.db import DatabaseManager


def _run_mode(payload: dict[str, Any]) -> str:
    report = payload.get("report") or {}
    plan = payload.get("plan") or {}
    return str(report.get("mode") or plan.get("mode") or "single_stock")


def _run_tickers(payload: dict[str, Any]) -> list[str]:
    report = payload.get("report") or {}
    plan = payload.get("plan") or {}
    return [canonical_ticker(str(t)) for t in (report.get("tickers") or plan.get("tickers") or [])]


def _verification_status(payload: dict[str, Any]) -> str:
    report = payload.get("report") or {}
    return str((report.get("verification") or {}).get("status", "unknown"))


def summarize_run(payload: dict[str, Any]) -> dict[str, Any]:
    """One row of the run history list, built from a full run payload."""
    report = payload.get("report") or {}
    return {
        "run_id": payload["run_id"],
        "created_at": payload.get("created_at"),
        "query": payload.get("query", ""),
        "mode": _run_mode(payload),
        "tickers": _run_tickers(payload),
        "verification_status": _verification_status(payload),
        "revision_count": report.get("revision_count", 0),
        "refresh_count": payload.get("refresh_count", 0),
    }


class AnalysisRunRepository:
    """Persists full run payloads in `analysis_runs`; the trace is stored in its own column."""

    def __init__(self, db: DatabaseManager) -> None:
        self._db = db

    def save(self, payload: dict[str, Any], *, only_if_missing: bool = False) -> None:
        """Restore memory-only runs without overwriting a concurrent publication."""
        body = {k: v for k, v in payload.items() if k != "trace_events"}
        statement = sql.SQL("""
        INSERT INTO analysis_runs (
            run_id, query, mode, tickers, verification_status,
            report_payload, trace_payload, created_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, COALESCE(%s::timestamptz, NOW()))
        ON CONFLICT (run_id) DO
        """)
        conflict_action = (
            sql.SQL("NOTHING")
            if only_if_missing
            else sql.SQL("""
        UPDATE SET
            query = EXCLUDED.query,
            mode = EXCLUDED.mode,
            tickers = EXCLUDED.tickers,
            verification_status = EXCLUDED.verification_status,
            report_payload = EXCLUDED.report_payload,
            trace_payload = EXCLUDED.trace_payload
        """)
        )
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    statement + conflict_action,
                    (
                        str(payload["run_id"]),
                        str(payload.get("query", "")),
                        _run_mode(payload),
                        _run_tickers(payload),
                        _verification_status(payload),
                        Jsonb(body),
                        Jsonb(list(payload.get("trace_events") or [])),
                        payload.get("created_at"),
                    ),
                )
            conn.commit()

    def replace_report(self, payload: dict[str, Any], expected_created_at: str | None) -> bool:
        """Atomically replace the report and trace unless a newer result already won."""
        body = {k: v for k, v in payload.items() if k != "trace_events"}
        with self._db.connection() as conn, conn.cursor() as cur:
            cur.execute(
                """
                UPDATE analysis_runs
                SET report_payload = %s, trace_payload = %s, verification_status = %s,
                    created_at = %s::timestamptz
                WHERE run_id = %s AND report_payload ->> 'created_at' IS NOT DISTINCT FROM %s::text
            """,
                (
                    Jsonb(body),
                    Jsonb(payload["trace_events"]),
                    _verification_status(payload),
                    payload["created_at"],
                    payload["run_id"],
                    expected_created_at,
                ),
            )
            return cur.rowcount == 1

    def list_recent(self, *, limit: int = 50) -> list[dict[str, Any]]:
        """History rows, newest first."""
        return self.page(RunQuery(limit=max(limit, 1))).items

    def page(self, query: RunQuery) -> RunPage:
        """Filter on the indexed summary columns before loading any report fields."""
        where = sql.SQL("""
            FROM analysis_runs
            WHERE (%(ticker)s::text IS NULL OR tickers @> ARRAY[%(ticker)s]::text[])
              AND (%(mode)s::text IS NULL OR mode = %(mode)s)
              AND (%(verification_status)s::text IS NULL OR verification_status = %(verification_status)s)
        """)
        params = query.model_dump()
        with self._db.connection() as conn, conn.cursor() as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            cur.execute(sql.SQL("SELECT count(*) AS total ") + where, params)
            total = cur.fetchone()
            assert total is not None and isinstance(total["total"], int)
            cur.execute(
                sql.SQL("""
                    SELECT run_id, created_at, query, mode, tickers, verification_status,
                        COALESCE((report_payload -> 'report' ->> 'revision_count')::int, 0) AS revision_count,
                        COALESCE((report_payload ->> 'refresh_count')::int, 0) AS refresh_count
                    {}
                    ORDER BY created_at DESC, run_id DESC LIMIT %(limit)s OFFSET %(offset)s
                """).format(where),
                params,
            )
            rows = cur.fetchall()
        for row in rows:
            created = row["created_at"]
            row["created_at"] = created.isoformat() if isinstance(created, datetime) else None
        return RunPage(rows, total["total"], "postgres")

    def get(self, run_id: str) -> dict[str, Any] | None:
        """The full run payload as the API returned it, or None when unknown."""
        sql = "SELECT report_payload, trace_payload FROM analysis_runs WHERE run_id = %s"
        with self._db.connection() as conn, conn.cursor() as cur:
            cur.execute(sql, (run_id,))
            row = cur.fetchone()
        if row is None or not isinstance(row["report_payload"], dict):
            return None
        payload: dict[str, Any] = dict(row["report_payload"])
        trace = row["trace_payload"]
        payload["trace_events"] = list(trace) if isinstance(trace, list) else []
        return payload
