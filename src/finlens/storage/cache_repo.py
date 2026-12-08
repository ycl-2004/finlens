"""PostgreSQL TTL cache repository for SEC XBRL, yfinance, and FRED payloads."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

from psycopg.types.json import Jsonb

from finlens.storage.db import DatabaseManager


class CacheRepository:
    """TTL-aware JSONB cache backed by the `provider_cache` table."""

    def __init__(self, db: DatabaseManager) -> None:
        self._db = db

    def get(self, cache_key: str) -> dict[str, Any] | None:
        """Return unexpired cached JSON payload, or None on miss/expiry."""
        sql = """
        SELECT payload
        FROM provider_cache
        WHERE cache_key = %s AND expires_at > NOW()
        """
        with self._db.connection() as conn, conn.cursor() as cur:
            cur.execute(sql, (cache_key,))
            row = cur.fetchone()
            if row is None:
                return None
            payload = row["payload"]
            return payload if isinstance(payload, dict) else None

    def set(
        self,
        *,
        cache_key: str,
        provider: str,
        ticker: str,
        as_of_date: date,
        payload: dict[str, Any],
        ttl_seconds: int = 86400,
    ) -> None:
        """Insert or update a cached provider payload with explicit TTL."""
        expires_at = datetime.now(UTC) + timedelta(seconds=max(ttl_seconds, 1))
        sql = """
        INSERT INTO provider_cache (cache_key, provider, ticker, as_of_date, payload, expires_at, updated_at)
        VALUES (%s, %s, %s, %s, %s, %s, NOW())
        ON CONFLICT (cache_key) DO UPDATE SET
            provider = EXCLUDED.provider,
            ticker = EXCLUDED.ticker,
            as_of_date = EXCLUDED.as_of_date,
            payload = EXCLUDED.payload,
            expires_at = EXCLUDED.expires_at,
            updated_at = NOW()
        """
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    sql,
                    (cache_key, provider, ticker.upper(), as_of_date, Jsonb(payload), expires_at),
                )
            conn.commit()

    def purge_expired(self) -> int:
        """Delete expired cache entries and return the number of rows removed."""
        sql = "DELETE FROM provider_cache WHERE expires_at <= NOW()"
        with self._db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(sql)
                removed = cur.rowcount or 0
            conn.commit()
        return removed
