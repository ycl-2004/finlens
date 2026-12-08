"""Protocol contracts for external financial, market, and macro data adapters."""

from __future__ import annotations

from typing import Protocol

from finlens.domain.schemas import (
    AnnualFinancialStatement,
    CompanyIdentity,
    MarketSnapshot,
    PriceBar,
    QuarterlyFinancialStatement,
    RiskFreeRateQuote,
)


class FinancialDataProvider(Protocol):
    """Contract for resolving US public issuer identity and SEC annual/quarterly statements."""

    async def resolve_company(self, ticker: str) -> CompanyIdentity: ...

    async def fetch_annual_statements(
        self, ticker: str, *, years: int = 5
    ) -> tuple[CompanyIdentity, list[AnnualFinancialStatement]]: ...

    async def fetch_quarterly_statements(
        self, ticker: str, *, quarters: int = 8
    ) -> tuple[CompanyIdentity, list[QuarterlyFinancialStatement]]: ...

    async def fetch_all_statements(
        self, ticker: str, *, years: int = 5, quarters: int = 8
    ) -> tuple[
        CompanyIdentity,
        list[AnnualFinancialStatement],
        list[QuarterlyFinancialStatement],
    ]: ...


class MarketDataProvider(Protocol):
    """Contract for fetching historical OHLCV bars and market valuation snapshot."""

    async def fetch_market_snapshot(self, ticker: str, *, period: str = "1y") -> MarketSnapshot: ...

    async def fetch_price_bars(self, ticker: str, *, period: str = "1y") -> list[PriceBar]: ...


class MacroProvider(Protocol):
    """Contract for fetching macroeconomic rates such as the 10-Year US Treasury yield."""

    async def fetch_risk_free_rate(self) -> RiskFreeRateQuote: ...
