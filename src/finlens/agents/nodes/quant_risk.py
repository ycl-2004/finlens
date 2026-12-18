"""Quantitative Risk parallel worker node (volatility, 95% VaR, Max Drawdown, Beta vs SPY, Sharpe)."""

from __future__ import annotations

import asyncio
import time

from finlens.agents.market import benchmark_bars
from finlens.agents.state import FinLensState
from finlens.domain.charts import price_history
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
    price_series: dict[str, list[dict[str, object]]] = {}
    notes: list[str] = []
    errors: list[str] = []

    try:
        spy_bars, rf = await asyncio.gather(
            benchmark_bars(market_provider, "1y"),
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
            canonical_tk = tk.upper()
            if res:
                chart = price_history(canonical_tk, "1y", res, spy_bars)
                price_series[canonical_tk] = [p.model_dump(mode="json") for p in chart.points]
                notes.extend(f"{canonical_tk}: {warning}" for warning in chart.warnings)
            risk = compute_risk_metrics(
                ticker=canonical_tk,
                bars=res,
                benchmark_bars=spy_bars,
                risk_free_rate=rf.rate,
            )
            for k, mv in risk.metrics.items():
                all_metrics[f"{canonical_tk}:{k}"] = mv
            if risk.warnings:
                notes.append(f"{canonical_tk} risk: {' '.join(risk.warnings)}")

        except Exception as exc:
            errors.append(f"quant_risk({tk}): {exc}")

    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        "ground_truth_metrics": all_metrics,
        "price_series": price_series,
        "worker_notes": notes,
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
