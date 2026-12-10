"""Analysis run archive: each finished report and its LangGraph trace, for history and replay."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from psycopg.types.json import Jsonb

from finlens.storage.db import DatabaseManager


def _run_mode(payload: dict[str, Any]) -> str:
    report = payload.get("report") or {}
    plan = payload.get("plan") or {}
    return str(report.get("mode") or plan.get("mode") or "single_stock")


def _run_tickers(payload: dict[str, Any]) -> list[str]:
    report = payload.get("report") or {}
    plan = payload.get("plan") or {}
    return [str(t) for t in (report.get("tickers") or plan.get("tickers") or [])]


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
    }


class AnalysisRunRepository:
    """Persists full run payloads in `analysis_runs`; the trace is stored in its own column."""

    def __init__(self, db: DatabaseManager) -> None:
        self._db = db

    def save(self, payload: dict[str, Any]) -> None:
        """Insert a run, or replace it when the same run_id is saved again."""
        body = {k: v for k, v in payload.items() if k != "trace_events"}
        sql = """
        INSERT INTO analysis_runs (
            run_id, query, mode, tickers, verification_status,
            report_payload, trace_payload, created_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, COALESCE(%s::timestamptz, NOW()))
        ON CONFLICT (run_id) DO UPDATE SET
            query = EXCLUDED.query,
            mode = EXCLUDED.mode,
            tickers = EXCLUDED.tickers,
            verification_status = EXCLUDED.verification_status,
            report_payload = EXCLUDED.report_payload,
            trace_payload = EXCLUDED.trace_payload
        """
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    sql,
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

    def list_recent(self, *, limit: int = 50) -> list[dict[str, Any]]:
        """History rows, newest first."""
        sql = """
        SELECT
            run_id,
            created_at,
            query,
            mode,
            tickers,
            verification_status,
            COALESCE((report_payload -> 'report' ->> 'revision_count')::int, 0) AS revision_count
        FROM analysis_runs
        ORDER BY created_at DESC
        LIMIT %s
        """
        with self._db.connection() as conn, conn.cursor() as cur:
            cur.execute(sql, (max(limit, 1),))
            rows = cur.fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            created = row["created_at"]
            out.append(
                {
                    **row,
                    "created_at": created.isoformat() if isinstance(created, datetime) else None,
                }
            )
        return out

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
