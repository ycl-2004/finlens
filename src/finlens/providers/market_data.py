"""yfinance market data adapter returning typed OHLCV bars and valuation snapshots."""

from __future__ import annotations

import asyncio
import logging
import math
import time
from collections.abc import Callable
from datetime import date
from typing import Any

import pandas as pd
import yfinance as yf
from yfinance.exceptions import YFRateLimitError

from finlens.domain.schemas import MarketSnapshot, PriceBar

logger = logging.getLogger(__name__)
_MAX_CACHE_ENTRIES = 128
_MARKET_BACKOFF_SECONDS = 60


def _dataframe_to_price_bars(df: pd.DataFrame) -> list[PriceBar]:
    if df.empty:
        return []

    bars: list[PriceBar] = []
    for idx, row in df.iterrows():
        trade_dt: date = idx.date() if hasattr(idx, "date") else date.fromisoformat(str(idx)[:10])
        if any(pd.isna(row[c]) for c in ("Open", "High", "Low", "Close")):
            continue
        open_v = float(row["Open"])
        high_v = float(row["High"])
        low_v = float(row["Low"])
        close_v = float(row["Close"])
        adj_v = (
            float(row["Adj Close"])
            if "Adj Close" in row and pd.notna(row["Adj Close"])
            else close_v
        )
        if not all(math.isfinite(v) and v > 0.0 for v in (open_v, high_v, low_v, close_v, adj_v)):
            continue
        vol_raw = row["Volume"]
        vol_v = int(vol_raw) if pd.notna(vol_raw) and float(vol_raw) >= 0 else 0
        bars.append(
            PriceBar(
                trade_date=trade_dt,
                open=round(open_v, 4),
                high=round(high_v, 4),
                low=round(low_v, 4),
                close=round(close_v, 4),
                adj_close=round(adj_v, 4),
                volume=vol_v,
            )
        )
    return bars


def _optional_float(info: dict[str, Any], key: str) -> float | None:
    val = info.get(key)
    if isinstance(val, int | float) and not isinstance(val, bool) and val > 0:
        return float(val)
    return None


class YFinanceMarketProvider:
    """Async concurrency-safe wrapper around yfinance with short-lived in-memory caching."""

    def __init__(
        self,
        *,
        cache_ttl_seconds: int = 300,
        max_attempts: int = 3,
        retry_delay_seconds: float = 1.0,
    ) -> None:
        self._lock = asyncio.Lock()
        self._cache_ttl = cache_ttl_seconds
        self._retry_at = 0.0
        # Yahoo intermittently returns an empty history or info for a valid ticker; a short retry
        # usually succeeds, and a silent degraded result would change downstream beta and WACC
        self._max_attempts = max(max_attempts, 1)
        self._retry_delay = retry_delay_seconds
        self._bars_cache: dict[tuple[str, str], tuple[float, list[PriceBar]]] = {}
        self._snapshot_cache: dict[tuple[str, str], tuple[float, MarketSnapshot]] = {}

    def _remember[T](
        self,
        cache: dict[tuple[str, str], tuple[float, T]],
        key: tuple[str, str],
        value: T,
    ) -> None:
        """Keep entries in insertion order so expired and excess quotes leave first."""
        now = time.monotonic()
        cache.pop(key, None)
        while cache:
            oldest = next(iter(cache))
            if len(cache) < _MAX_CACHE_ENTRIES and now - cache[oldest][0] <= self._cache_ttl:
                break
            del cache[oldest]
        cache[key] = (now, value)

    async def invalidate(self, tickers: list[str]) -> None:
        """Expire requested symbols and the benchmark without discarding unrelated quotes."""
        symbols = {t.upper() for t in tickers} | {"SPY"}
        async with self._lock:
            for cache in (self._bars_cache, self._snapshot_cache):
                for key in list(cache):
                    if key[0] in symbols:
                        del cache[key]

    async def _fetch[T](self, fetch: Callable[[str, str], T], ticker: str, period: str) -> T:
        """Bound provider work even when several report workers are waiting for quotes."""
        if time.monotonic() < self._retry_at:
            raise ConnectionError("Yahoo Finance temporarily unavailable. Retry later.")
        try:
            return await asyncio.wait_for(asyncio.to_thread(fetch, ticker, period), timeout=20.0)
        except (TimeoutError, YFRateLimitError) as exc:
            # Cancelling a to_thread await cannot stop its synchronous HTTP request.
            self._retry_at = time.monotonic() + _MARKET_BACKOFF_SECONDS
            reason = "timed out" if isinstance(exc, TimeoutError) else "rate limited"
            raise ConnectionError(f"Yahoo Finance {reason}. Retry later.") from exc

    def _fetch_bars_sync(self, ticker: str, period: str) -> list[PriceBar]:
        tk = yf.Ticker(ticker.upper())
        hist = tk.history(period=period, auto_adjust=False)
        return _dataframe_to_price_bars(hist)

    def _fetch_snapshot_sync(self, ticker: str, period: str) -> tuple[MarketSnapshot, bool]:
        """Return the snapshot and whether it is complete (price history and info both fetched)."""
        norm = ticker.upper()
        tk = yf.Ticker(norm)
        hist = tk.history(period=period, auto_adjust=False)
        bars = _dataframe_to_price_bars(hist)

        info: dict[str, Any] = {}
        try:
            raw_info = tk.info
            if isinstance(raw_info, dict):
                info = raw_info
        except YFRateLimitError:
            raise
        except Exception:
            info = {}

        as_of = bars[-1].trade_date if bars else date.today()
        current_price = (
            _optional_float(info, "currentPrice")
            or _optional_float(info, "regularMarketPrice")
            or (bars[-1].close if bars else None)
        )

        snapshot = MarketSnapshot(
            ticker=norm,
            as_of_date=as_of,
            current_price=current_price,
            market_cap=_optional_float(info, "marketCap"),
            enterprise_value=_optional_float(info, "enterpriseValue"),
            shares_outstanding=_optional_float(info, "sharesOutstanding"),
            sector=info.get("sector") if isinstance(info.get("sector"), str) else None,
            industry=info.get("industry") if isinstance(info.get("industry"), str) else None,
            bars=bars,
        )
        return snapshot, bool(bars) and bool(info)

    async def fetch_price_bars(self, ticker: str, *, period: str = "1y") -> list[PriceBar]:
        """Fetch historical daily OHLCV bars asynchronously with concurrency lock & cache."""
        key = (ticker.upper(), period)
        now = time.monotonic()
        cached = self._bars_cache.get(key)
        if cached is not None and (now - cached[0]) <= self._cache_ttl:
            return cached[1]

        async with self._lock:
            cached = self._bars_cache.get(key)
            if cached is not None and (time.monotonic() - cached[0]) <= self._cache_ttl:
                return cached[1]
            bars: list[PriceBar] = []
            for attempt in range(1, self._max_attempts + 1):
                bars = await self._fetch(self._fetch_bars_sync, ticker, period)
                if bars:
                    self._remember(self._bars_cache, key, bars)
                    return bars
                if attempt < self._max_attempts:
                    await asyncio.sleep(self._retry_delay * attempt)
            # Still empty: serve it once, never cache it
            logger.warning(
                "yfinance returned no %s price history for %s after %d attempts",
                period,
                ticker.upper(),
                self._max_attempts,
            )
            return bars

    async def fetch_market_snapshot(self, ticker: str, *, period: str = "1y") -> MarketSnapshot:
        """Fetch current market metadata and historical OHLCV bars safely with caching."""
        key = (ticker.upper(), period)
        now = time.monotonic()
        cached = self._snapshot_cache.get(key)
        if cached is not None and (now - cached[0]) <= self._cache_ttl:
            return cached[1]

        async with self._lock:
            cached = self._snapshot_cache.get(key)
            if cached is not None and (time.monotonic() - cached[0]) <= self._cache_ttl:
                return cached[1]
            for attempt in range(1, self._max_attempts + 1):
                snap, complete = await self._fetch(self._fetch_snapshot_sync, ticker, period)
                if complete:
                    self._remember(self._snapshot_cache, key, snap)
                    self._remember(self._bars_cache, key, snap.bars)
                    return snap
                if attempt < self._max_attempts:
                    await asyncio.sleep(self._retry_delay * attempt)
            # A degraded snapshot (no history or failed info) is served once, never cached
            logger.warning(
                "yfinance snapshot for %s still incomplete after %d attempts "
                "(%d price bars; quote info may be missing)",
                ticker.upper(),
                self._max_attempts,
                len(snap.bars),
            )
            return snap
