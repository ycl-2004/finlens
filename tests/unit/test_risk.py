"""Offline unit tests for deterministic quantitative risk calculations."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from finlens.domain.risk import compute_risk_metrics
from finlens.domain.schemas import PriceBar


def _bars_from_closes(closes: list[float], start: date = date(2025, 1, 2)) -> list[PriceBar]:
    bars: list[PriceBar] = []
    for i, c in enumerate(closes):
        bars.append(
            PriceBar(
                trade_date=start + timedelta(days=i),
                open=c,
                high=c,
                low=c,
                close=c,
                adj_close=c,
                volume=1_000_000,
            )
        )
    return bars


@pytest.mark.unit
def test_risk_metrics_drawdown_beta_var_and_sharpe() -> None:
    # Stock returns are exactly 2x benchmark returns -> Beta should be ~2.0
    bench_returns = [0.01, -0.02, 0.015, -0.01, 0.02, -0.005, 0.01, -0.015, 0.02, 0.005]
    bench_closes = [100.0]
    stock_closes = [100.0]
    for r in bench_returns:
        bench_closes.append(bench_closes[-1] * (1.0 + r))
        stock_closes.append(stock_closes[-1] * (1.0 + 2.0 * r))

    risk = compute_risk_metrics(
        ticker="NVDA",
        bars=_bars_from_closes(stock_closes),
        benchmark_bars=_bars_from_closes(bench_closes),
        risk_free_rate=0.04,
    )

    assert risk.observations == len(bench_returns)
    assert risk.beta == pytest.approx(2.0, abs=1e-3)
    assert risk.max_drawdown < 0.0
    assert risk.var_95_historical < 0.0
    assert risk.var_95_parametric < 0.0
    assert risk.annualized_volatility > 0.0
    assert risk.sharpe_ratio is not None
    assert "beta" in risk.metrics
    assert "max_drawdown_pct" in risk.metrics


@pytest.mark.unit
def test_exact_max_drawdown_calculation() -> None:
    # Peak at 200, trough at 150 -> exact -25% drawdown
    closes = [100.0, 150.0, 200.0, 170.0, 150.0, 180.0]
    risk = compute_risk_metrics(ticker="TEST", bars=_bars_from_closes(closes))
    assert risk.max_drawdown == pytest.approx(-0.25, abs=1e-6)
    assert risk.beta is None
    assert risk.warnings
