"""Market requests for standalone price charts and the one-year report."""

from __future__ import annotations

import asyncio

from finlens.domain.charts import PriceHistory, PricePeriod, price_history
from finlens.domain.schemas import PriceBar
from finlens.providers.protocols import MarketDataProvider


async def benchmark_bars(provider: MarketDataProvider, period: PricePeriod) -> list[PriceBar]:
    """Keep company data during a benchmark outage. The chart and beta flag missing data."""
    try:
        return await provider.fetch_price_bars("SPY", period=period)
    except (ConnectionError, TimeoutError):
        return []


async def fetch_price_history(
    provider: MarketDataProvider, ticker: str, period: PricePeriod
) -> PriceHistory:
    bars, spy = await asyncio.gather(
        provider.fetch_price_bars(ticker, period=period), benchmark_bars(provider, period)
    )
    if not bars:
        raise ConnectionError("No price bars available.")
    return price_history(ticker, period, bars, spy)
