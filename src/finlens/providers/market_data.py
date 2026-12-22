"""yfinance market data adapter returning typed OHLCV bars and valuation snapshots."""

from __future__ import annotations

import asyncio
import logging
import math
import time
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pandas as pd
import yfinance as yf
from yfinance.exceptions import YFRateLimitError

from finlens.domain.charts import AnalystConsensus, EarningsEstimate, PriceTargets
from finlens.domain.schemas import MarketSnapshot, PriceBar

logger = logging.getLogger(__name__)
_MAX_CACHE_ENTRIES = 128
_MARKET_BACKOFF_SECONDS = 60


def _history(ticker: yf.Ticker, period: str) -> list[PriceBar]:
    try:
        hist = ticker.history(period=period, auto_adjust=False)
    except (TimeoutError, YFRateLimitError):
        raise  # The provider applies a shared cooldown for these failures.
    except Exception as exc:
        # yfinance also raises third-party transport and JSON decoding exceptions.
        raise ConnectionError("Yahoo Finance price history unavailable.") from exc
    return _dataframe_to_price_bars(hist)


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
    if (
        isinstance(val, int | float)
        and not isinstance(val, bool)
        and math.isfinite(val)
        and val > 0
    ):
        return float(val)
    return None


def _quote_date(info: dict[str, Any]) -> date | None:
    """The trading day of the quoted price, which can be newer than the last daily bar."""
    quoted_at, zone = _optional_float(info, "regularMarketTime"), info.get("exchangeTimezoneName")
    if quoted_at is None or not isinstance(zone, str):
        return None
    try:
        return datetime.fromtimestamp(quoted_at, ZoneInfo(zone)).date()
    except (ZoneInfoNotFoundError, ValueError, OverflowError, OSError):
        return None


def _number(raw: object) -> float | None:
    if isinstance(raw, dict):
        raw = raw.get("raw")
    if isinstance(raw, bool) or not isinstance(raw, int | float) or not math.isfinite(raw):
        return None
    return float(raw)


def _text(raw: object) -> str | None:
    return raw.strip() if isinstance(raw, str) and raw.strip() else None


def _estimates(frame: pd.DataFrame) -> list[EarningsEstimate]:
    rows = []
    for period, row in frame.to_dict(orient="index").items():
        if period not in ("0q", "+1q", "0y", "+1y"):
            continue
        values = [_number(row.get(k)) for k in ("avg", "low", "high")]
        if all(value is None for value in values):
            continue
        count = _number(row.get("numberOfAnalysts"))
        rows.append(
            EarningsEstimate(
                period=period,
                mean=values[0],
                low=values[1],
                high=values[2],
                analysts=int(count)
                if count is not None and count >= 0 and count.is_integer()
                else None,
                currency=_text(row.get("currency")),
                methodology=_text(row.get("methodology")),
            )
        )
    return rows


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
        self._consensus_cache: dict[tuple[str, str], tuple[float, AnalystConsensus]] = {}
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
            for cache in (self._bars_cache, self._snapshot_cache, self._consensus_cache):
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
        return _history(yf.Ticker(ticker.upper()), period)

    def _fetch_snapshot_sync(self, ticker: str, period: str) -> tuple[MarketSnapshot, bool]:
        """Return the snapshot and whether it is complete (price history and info both fetched)."""
        norm = ticker.upper()
        tk = yf.Ticker(norm)
        bars = _history(tk, period)

        info: dict[str, Any] = {}
        try:
            raw_info = tk.info
            if isinstance(raw_info, dict):
                info = raw_info
        except YFRateLimitError:
            raise
        except Exception:
            info = {}

        quoted = _optional_float(info, "currentPrice") or _optional_float(
            info, "regularMarketPrice"
        )
        as_of = bars[-1].trade_date if bars else date.today()
        if quoted is not None:
            as_of = _quote_date(info) or as_of
        current_price = quoted or (bars[-1].close if bars else None)

        snapshot = MarketSnapshot(
            ticker=norm,
            as_of_date=as_of,
            current_price=current_price,
            market_cap=_optional_float(info, "marketCap"),
            enterprise_value=_optional_float(info, "enterpriseValue"),
            # `sharesOutstanding` counts one class only: less than half of GOOGL's shares
            shares_outstanding=_optional_float(info, "impliedSharesOutstanding"),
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

        bars: list[PriceBar] = []
        for attempt in range(1, self._max_attempts + 1):
            async with self._lock:
                cached = self._bars_cache.get(key)
                if cached is not None and (time.monotonic() - cached[0]) <= self._cache_ttl:
                    return cached[1]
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

        snap: MarketSnapshot | None = None
        for attempt in range(1, self._max_attempts + 1):
            async with self._lock:
                cached = self._snapshot_cache.get(key)
                if cached is not None and (time.monotonic() - cached[0]) <= self._cache_ttl:
                    return cached[1]
                fetched, complete = await self._fetch(self._fetch_snapshot_sync, ticker, period)
                snap = fetched
                if complete:
                    self._remember(self._snapshot_cache, key, fetched)
                    self._remember(self._bars_cache, key, fetched.bars)
                    return fetched
            if attempt < self._max_attempts:
                await asyncio.sleep(self._retry_delay * attempt)
        assert snap is not None
        # A degraded snapshot (no history or failed info) is served once, never cached
        logger.warning(
            "yfinance snapshot for %s still incomplete after %d attempts "
            "(%d price bars; quote info may be missing)",
            ticker.upper(),
            self._max_attempts,
            len(snap.bars),
        )
        return snap

    def _fetch_consensus_sync(self, ticker: str, period: str) -> AnalystConsensus:
        tk = yf.Ticker(ticker)
        warnings: list[str] = []
        targets = None
        estimates: list[EarningsEstimate] = []
        try:
            raw = tk.analyst_price_targets
            if isinstance(raw, dict):
                prices = {name: _number(raw.get(name)) for name in PriceTargets.model_fields}
                if any(v is not None and v > 0 for k, v in prices.items() if k != "current"):
                    targets = PriceTargets(
                        **{k: v for k, v in prices.items() if v is not None and v > 0}
                    )
        except YFRateLimitError:
            raise
        except Exception as exc:
            logger.warning("Target prices unavailable for %s (%s)", ticker, type(exc).__name__)
        if targets is None:
            warnings.append("Analyst price targets unavailable.")
        try:
            estimates = _estimates(tk.earnings_estimate)
        except YFRateLimitError:
            raise
        except Exception as exc:
            logger.warning("EPS estimates unavailable for %s (%s)", ticker, type(exc).__name__)
        if not estimates:
            warnings.append("Analyst EPS estimates unavailable.")
        return AnalystConsensus(
            ticker=ticker,
            fetched_at=datetime.now(UTC),
            price_targets=targets,
            eps_estimates=estimates,
            warnings=warnings,
        )

    async def fetch_consensus(self, ticker: str) -> AnalystConsensus:
        """On demand only. Estimates never enter a verified ledger or a frozen evaluation."""
        key = (ticker.upper(), "consensus")
        async with self._lock:
            cached = self._consensus_cache.get(key)
            if cached and time.monotonic() - cached[0] <= self._cache_ttl:
                return cached[1]
            result = await self._fetch(self._fetch_consensus_sync, *key)
            self._remember(self._consensus_cache, key, result)
            return result
