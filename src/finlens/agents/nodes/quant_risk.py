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
    price_series: dict[str, list[dict[str, object]]] = {}
    notes: list[str] = []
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
            canonical_tk = tk.upper()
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

            # Compact daily close + running drawdown series for frontend price and drawdown charts
            ordered = sorted(res, key=lambda b: b.trade_date)
            peak = 0.0
            series_rows: list[dict[str, object]] = []
            closes_so_far: list[float] = []
            for bar in ordered:
                c_val = bar.adj_close
                closes_so_far.append(c_val)
                if c_val > peak:
                    peak = c_val
                dd_pct = ((c_val - peak) / peak) * 100.0 if peak > 0 else 0.0
                sma50 = (
                    round(sum(closes_so_far[-50:]) / 50.0, 2) if len(closes_so_far) >= 50 else None
                )
                series_rows.append(
                    {
                        "date": bar.trade_date.isoformat(),
                        "close": round(c_val, 2),
                        "sma50": sma50,
                        "drawdown_pct": round(dd_pct, 2),
                    }
                )
            price_series[canonical_tk] = series_rows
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
