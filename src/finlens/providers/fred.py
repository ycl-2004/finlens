"""Federal Reserve FRED API adapter for the 10-Year US Treasury risk-free rate (DGS10)."""

from __future__ import annotations

import asyncio
import time
from datetime import date
from typing import Any

import httpx

from finlens.domain.schemas import Provenance, RiskFreeRateQuote

FRED_OBSERVATIONS_URL = "https://api.stlouisfed.org/fred/series/observations"
DEFAULT_FALLBACK_DGS10 = 0.0425


class FredMacroProvider:
    """Async FRED client with an explicit, labeled fallback when FRED_API_KEY is unset."""

    def __init__(
        self,
        *,
        api_key: str = "",
        fallback_rate: float = DEFAULT_FALLBACK_DGS10,
        timeout_seconds: float = 15.0,
        cache_ttl_seconds: int = 3600,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._api_key = api_key.strip()
        self._fallback_rate = fallback_rate
        self._timeout = timeout_seconds
        self._cache_ttl = cache_ttl_seconds
        self._external_client = client
        self._lock = asyncio.Lock()
        self._cached: tuple[float, RiskFreeRateQuote] | None = None

    async def invalidate(self) -> None:
        """Make the next manual refresh request a fresh observation."""
        async with self._lock:
            self._cached = None

    def _build_fallback(self, reason: str) -> RiskFreeRateQuote:
        today = date.today()
        return RiskFreeRateQuote(
            series_id="DGS10",
            rate=self._fallback_rate,
            as_of_date=today,
            is_fallback=True,
            provenance=Provenance(
                source="fred",
                identifier=f"fallback:DGS10:{reason}",
                as_of_date=today,
            ),
        )

    async def fetch_risk_free_rate(self) -> RiskFreeRateQuote:
        """Fetch the latest non-missing DGS10 yield from FRED (cached in-memory for TTL)."""
        if not self._api_key:
            return self._build_fallback("missing_api_key")

        now = time.monotonic()
        if self._cached is not None and (now - self._cached[0]) <= self._cache_ttl:
            return self._cached[1]

        async with self._lock:
            if self._cached is not None and (time.monotonic() - self._cached[0]) <= self._cache_ttl:
                return self._cached[1]
            quote = await self._fetch_live()
            if not quote.is_fallback:
                self._cached = (time.monotonic(), quote)
            return quote

    async def _fetch_live(self) -> RiskFreeRateQuote:

        params = {
            "series_id": "DGS10",
            "api_key": self._api_key,
            "file_type": "json",
            "sort_order": "desc",
            "limit": "10",
        }

        try:
            if self._external_client is not None:
                resp = await self._external_client.get(
                    FRED_OBSERVATIONS_URL, params=params, timeout=self._timeout
                )
                resp.raise_for_status()
                payload: Any = resp.json()
            else:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    resp = await client.get(FRED_OBSERVATIONS_URL, params=params)
                    resp.raise_for_status()
                    payload = resp.json()
        except httpx.HTTPError:
            return self._build_fallback("http_error")
        except ValueError:  # a 200 whose body is not JSON, such as a proxy or maintenance page
            return self._build_fallback("malformed_payload")

        observations = payload.get("observations", []) if isinstance(payload, dict) else None
        if not isinstance(observations, list):
            return self._build_fallback("malformed_payload")

        for obs in observations:
            if not isinstance(obs, dict):
                continue
            raw_val = obs.get("value")
            raw_dt = obs.get("date")
            if not isinstance(raw_val, str) or raw_val == "." or not isinstance(raw_dt, str):
                continue
            try:
                pct_val = float(raw_val)
                obs_dt = date.fromisoformat(raw_dt[:10])
            except ValueError:
                continue
            decimal_rate = round(pct_val / 100.0, 6)
            if 0.0 < decimal_rate < 0.25:
                return RiskFreeRateQuote(
                    series_id="DGS10",
                    rate=decimal_rate,
                    as_of_date=obs_dt,
                    is_fallback=False,
                    provenance=Provenance(
                        source="fred",
                        identifier=f"fred:DGS10:{obs_dt.isoformat()}",
                        as_of_date=obs_dt,
                    ),
                )

        return self._build_fallback("no_valid_observation")
