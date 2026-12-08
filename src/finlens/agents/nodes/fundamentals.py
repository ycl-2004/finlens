"""Fundamentals & Valuation parallel worker node (100% deterministic math, zero LLM arithmetic)."""

from __future__ import annotations

import asyncio
import time

from finlens.agents.state import FinLensState
from finlens.domain.ratios import compute_financial_ratios, compute_ttm_and_quarterly_metrics
from finlens.domain.schemas import DCFInputs, DCFResult, MetricValue, NodeTraceEvent
from finlens.domain.valuation import compute_dcf_valuation, compute_valuation_multiples
from finlens.providers.protocols import FinancialDataProvider, MacroProvider, MarketDataProvider


async def _analyze_one_ticker_fundamentals(
    ticker: str,
    *,
    sec_provider: FinancialDataProvider,
    market_provider: MarketDataProvider,
    macro_provider: MacroProvider,
) -> tuple[dict[str, MetricValue], DCFResult | None, str]:
    (identity, annuals), (_, quarters), snapshot, rf = await asyncio.gather(
        sec_provider.fetch_annual_statements(ticker, years=5),
        sec_provider.fetch_quarterly_statements(ticker, quarters=8),
        market_provider.fetch_market_snapshot(ticker, period="1y"),
        macro_provider.fetch_risk_free_rate(),
    )

    metrics: dict[str, MetricValue] = {}
    notes: list[str] = [f"{identity.company_name} ({identity.ticker}, CIK {identity.cik})"]

    if annuals:
        ratios = compute_financial_ratios(annuals)
        latest = annuals[-1]
        multiples = compute_valuation_multiples(latest, snapshot)
        for k, mv in {**ratios.metrics, **multiples}.items():
            metrics[f"{identity.ticker}:{k}"] = mv
        notes.append(f"Latest annual FY{latest.fiscal_year} ended {latest.period_end}")

    if quarters:
        ttm = compute_ttm_and_quarterly_metrics(quarters)
        for k, mv in ttm.metrics.items():
            metrics[f"{identity.ticker}:{k}"] = mv
        if ttm.quarters_included:
            notes.append(f"TTM quarters: {', '.join(ttm.quarters_included)}")

    dcf_res: DCFResult | None = None
    if annuals:
        latest = annuals[-1]
        base_fcf = latest.free_cash_flow
        shares = latest.diluted_shares or snapshot.shares_outstanding
        if base_fcf is not None and base_fcf > 0.0 and shares is not None and shares > 0.0:
            # Conservative illustrative WACC anchored to live FRED 10Y Treasury + 5.5% ERP
            wacc = round(min(max(rf.rate + 0.055, 0.075), 0.14), 4)
            dcf_res = compute_dcf_valuation(
                DCFInputs(
                    ticker=identity.ticker,
                    as_of_date=snapshot.as_of_date,
                    base_fcf=base_fcf,
                    fcf_growth_rate=0.10,
                    wacc=wacc,
                    terminal_growth_rate=0.025,
                    cash_and_equivalents=latest.cash_and_equivalents or 0.0,
                    total_debt=latest.total_debt or 0.0,
                    diluted_shares=shares,
                    current_price=snapshot.current_price,
                )
            )
            for k, mv in dcf_res.metrics.items():
                metrics[f"{identity.ticker}:{k}"] = mv
            notes.append(
                f"5Y DCF implied=${dcf_res.implied_share_price:.2f} (WACC={wacc * 100:.2f}%, Rf={rf.rate * 100:.2f}%)"
            )

    return metrics, dcf_res, " | ".join(notes)


async def run_fundamentals_node(
    state: FinLensState,
    *,
    sec_provider: FinancialDataProvider,
    market_provider: MarketDataProvider,
    macro_provider: MacroProvider,
) -> dict[str, object]:
    """Fetch SEC XBRL annual/quarterly + FRED + market data and compute verified metrics."""
    t0 = time.perf_counter()
    plan = state["plan"]
    all_metrics: dict[str, MetricValue] = {}
    dcf_map: dict[str, DCFResult] = {}
    notes: list[str] = []
    errors: list[str] = []

    results = await asyncio.gather(
        *[
            _analyze_one_ticker_fundamentals(
                tk,
                sec_provider=sec_provider,
                market_provider=market_provider,
                macro_provider=macro_provider,
            )
            for tk in plan.tickers
        ],
        return_exceptions=True,
    )

    for tk, res in zip(plan.tickers, results, strict=True):
        if isinstance(res, BaseException):
            errors.append(f"fundamentals({tk}): {res}")
            continue
        m_dict, dcf_res, note = res
        all_metrics.update(m_dict)
        if dcf_res is not None:
            dcf_map[tk] = dcf_res
        notes.append(note)

    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        "ground_truth_metrics": all_metrics,
        "dcf_results": dcf_map,
        "worker_notes": notes,
        "errors": errors,
        "trace_events": [
            NodeTraceEvent(
                node="fundamentals",
                status="error" if errors and not all_metrics else "completed",
                latency_ms=latency_ms,
                summary=f"Computed {len(all_metrics)} verified fundamental/DCF metrics for {len(plan.tickers)} ticker(s)",
                details={"metric_count": len(all_metrics), "errors": errors},
            )
        ],
    }
