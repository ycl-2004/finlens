"""Chart data shared by report archives, snapshots and price-only requests."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from finlens.domain.schemas import (
    AnnualFinancialStatement,
    FinancialStatement,
    MetricValue,
    PriceBar,
    Provenance,
    QuarterlyFinancialStatement,
)

PricePeriod = Literal["1mo", "3mo", "6mo", "ytd", "1y", "2y", "5y", "10y", "max"]


class _StatementDisplay(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    revenue_b: float | None
    net_income_b: float | None
    fcf_b: float | None
    gross_margin_pct: float | None
    operating_margin_pct: float | None
    net_margin_pct: float | None
    fcf_margin_pct: float | None


class AnnualPoint(AnnualFinancialStatement, _StatementDisplay):
    """USD financials, rounded billions (_b) and margins in percentage points."""


class QuarterlyPoint(QuarterlyFinancialStatement, _StatementDisplay):
    """Standalone quarter flows and quarter-end balances with per-field SEC tags."""


class PricePoint(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    date: date
    close: float
    sma50: float | None
    drawdown_pct: float
    stock_index: float | None
    spy_index: float | None
    excess_return_pp: float | None


class PriceHistory(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticker: str
    period: PricePeriod
    source: Literal["yfinance"] = "yfinance"
    benchmark: Literal["SPY"] = "SPY"
    base_date: date | None
    points: list[PricePoint]
    warnings: list[str]


def statement_rows(statements: Sequence[FinancialStatement]) -> list[dict[str, object]]:
    """Keep exact SEC amounts and tags alongside the original billion-dollar display fields."""
    rows = []
    for stmt in sorted(statements, key=lambda s: s.period_end):
        row = stmt.model_dump(mode="json")
        for key, amount in (
            ("revenue", stmt.revenue),
            ("net_income", stmt.net_income),
            ("fcf", stmt.free_cash_flow),
        ):
            row[f"{key}_b"] = round(amount / 1e9, 2) if amount is not None else None
        for key, amount in (
            ("gross", stmt.gross_profit),
            ("operating", stmt.operating_income),
            ("net", stmt.net_income),
            ("fcf", stmt.free_cash_flow),
        ):
            row[f"{key}_margin_pct"] = (
                round(amount / stmt.revenue * 100, 2)
                if amount is not None and stmt.revenue is not None and stmt.revenue > 0
                else None
            )
        rows.append(row)
    return rows


def statement_period(row: Mapping[str, object]) -> str:
    """A row of `statement_rows` named as the ledger names periods: FY2026, FY2027Q3."""
    return f"FY{row['fiscal_year']}{row.get('fiscal_quarter') or ''}"


# The dollar amounts of a statement row. A share count is no figure a text states in dollars.
_AMOUNT_FIELDS = frozenset(
    name
    for name, info in AnnualFinancialStatement.model_fields.items()
    if info.annotation == (float | None) and name != "diluted_shares"
)


def statement_ledger(rows: Sequence[Mapping[str, object]]) -> dict[str, MetricValue]:
    """The amounts and margins of `statement_rows` as ledger entries, one per field and period.

    The report ledger holds the latest year and the trailing twelve months. A text may also state
    an earlier period ("FY2024 revenue of $130.50B"): with these entries a check can find it.
    """
    ledger: dict[str, MetricValue] = {}
    for row in rows:
        ticker = str(row["ticker"])
        period = statement_period(row)
        tags = row.get("source_tags")
        for field, value in row.items():
            if isinstance(value, bool) or not isinstance(value, int | float):
                continue
            key = f"{ticker}:{field}:{period}"
            if field in _AMOUNT_FIELDS:
                tag = tags.get(field) if isinstance(tags, Mapping) else None
                provenance = Provenance(
                    source="sec_xbrl",
                    identifier=str(tag or key),
                    as_of_date=date.fromisoformat(str(row["period_end"])),
                )
            elif field.endswith("_margin_pct"):
                provenance = Provenance(
                    source="computed",
                    identifier=f"computed:{key}",
                    as_of_date=date.fromisoformat(str(row["period_end"])),
                )
            else:
                continue
            ledger[key] = MetricValue(
                name=field,
                value=float(value),
                unit="USD" if field in _AMOUNT_FIELDS else "pct",
                period=period,
                provenance=provenance,
            )
    return ledger


def price_history(
    ticker: str, period: PricePeriod, bars: Sequence[PriceBar], spy_bars: Sequence[PriceBar]
) -> PriceHistory:
    """Adjusted prices, rebased to 100 on the first shared trading day. Never fill gaps."""
    spy = {b.trade_date: b.adj_close for b in spy_bars}
    deduped = {b.trade_date: b for b in bars}
    ordered = [deduped[d] for d in sorted(deduped)]
    base = next((b for b in ordered if b.trade_date in spy), None)
    points = []
    closes: list[float] = []
    peak = 0.0
    for bar in ordered:
        close = bar.adj_close
        closes.append(close)
        peak = max(peak, close)
        stock_index = spy_index = excess = None
        if base and bar.trade_date >= base.trade_date:
            stock_index = close / base.adj_close * 100
            if bar.trade_date in spy:
                spy_index = spy[bar.trade_date] / spy[base.trade_date] * 100
                excess = round(stock_index - spy_index, 6)
                spy_index = round(spy_index, 6)
            stock_index = round(stock_index, 6)
        points.append(
            PricePoint(
                date=bar.trade_date,
                close=round(close, 2),
                sma50=round(sum(closes[-50:]) / 50, 2) if len(closes) >= 50 else None,
                drawdown_pct=round((close - peak) / peak * 100, 2),
                stock_index=stock_index,
                spy_index=spy_index,
                excess_return_pp=excess,
            )
        )
    warnings = []
    if not base:
        warnings.append("No common SPY trading day. Relative returns unavailable.")
    elif any(p.spy_index is None for p in points):
        warnings.append("Missing SPY observations. Relative returns are null on unmatched dates.")
    return PriceHistory(
        ticker=ticker,
        period=period,
        base_date=base.trade_date if base else None,
        points=points,
        warnings=warnings,
    )


class PriceTargets(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    current: float | None = None
    low: float | None = None
    mean: float | None = None
    median: float | None = None
    high: float | None = None


class EarningsEstimate(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    period: Literal["0q", "+1q", "0y", "+1y"]
    mean: float | None
    low: float | None
    high: float | None
    analysts: int | None
    currency: str | None
    methodology: str | None


class AnalystConsensus(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticker: str
    source: Literal["yfinance"] = "yfinance"
    fetched_at: datetime
    price_targets: PriceTargets | None
    eps_estimates: list[EarningsEstimate]
    warnings: list[str]
