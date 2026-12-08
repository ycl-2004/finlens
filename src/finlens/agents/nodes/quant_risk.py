"""Quantitative Risk parallel worker node (volatility, 95% VaR, Max Drawdown, Beta vs SPY, Sharpe)."""

from __future__ import annotations

import asyncio
import time

from finlens.agents.state import FinLensState
from finlens.domain.risk import compute_risk_metrics
from finlens.domain.schemas import MetricValue, NodeTraceEvent
from finlens.providers.protocols import MacroProvider, MarketDataProvider


async def run_quant_risk_node(
    state: FinLensState,
    *,
    market_provider: MarketDataProvider,
    macro_provider: MacroProvider,
) -> dict[str, object]:
    """Fetch 1Y OHLCV + SPY benchmark + FRED DGS10 and compute deterministic risk metrics."""
    t0 = time.perf_counter()
    plan = state["plan"]
    all_metrics: dict[str, MetricValue] = {}
    errors: list[str] = []

    try:
        spy_bars, rf = await asyncio.gather(
            market_provider.fetch_price_bars("SPY", period="1y"),
            macro_provider.fetch_risk_free_rate(),
        )
    except Exception as exc:
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return {
            "errors": [f"quant_risk(benchmark): {exc}"],
            "trace_events": [
                NodeTraceEvent(
                    node="quant_risk",
                    status="error",
                    latency_ms=latency_ms,
                    summary=f"Failed loading benchmark/FRED data: {exc}",
                )
            ],
        }

    bar_results = await asyncio.gather(
        *[market_provider.fetch_price_bars(tk, period="1y") for tk in plan.tickers],
        return_exceptions=True,
    )

    for tk, res in zip(plan.tickers, bar_results, strict=True):
        if isinstance(res, BaseException):
            errors.append(f"quant_risk({tk}): {res}")
            continue
        try:
            risk = compute_risk_metrics(
                ticker=tk,
                bars=res,
                benchmark_bars=spy_bars,
                risk_free_rate=rf.rate,
            )
            for k, mv in risk.metrics.items():
                all_metrics[f"{tk}:{k}"] = mv
        except Exception as exc:
            errors.append(f"quant_risk({tk}): {exc}")

    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        "ground_truth_metrics": all_metrics,
        "errors": errors,
        "trace_events": [
            NodeTraceEvent(
                node="quant_risk",
                status="error" if errors and not all_metrics else "completed",
                latency_ms=latency_ms,
                summary=f"Computed {len(all_metrics)} deterministic risk metrics vs SPY",
                details={"metric_count": len(all_metrics), "errors": errors},
            )
        ],
    }
