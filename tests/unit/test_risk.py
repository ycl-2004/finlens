"""Offline unit tests for deterministic quantitative risk calculations."""

from __future__ import annotations

import math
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
    bench_returns = [0.01, -0.02, 0.015, -0.01, 0.02, -0.005, 0.01, -0.015, 0.02, 0.005] * 25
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
    assert risk.metrics["dist_from_52w_high_pct"].value == pytest.approx(-10.0)
    assert risk.metrics["range_52w_position_pct"].value == pytest.approx(80.0)
    assert risk.metrics["cvar_95_pct"].value <= risk.metrics["var_95_historical_pct"].value


@pytest.mark.unit
def test_risk_metrics_validation_unsorted_and_zero_volatility() -> None:
    with pytest.raises(ValueError, match="At least 3"):
        compute_risk_metrics(ticker="SHORT", bars=_bars_from_closes([100.0, 101.0]))

    # Non-positive / NaN prices rejected by schema and filtered defensively if constructed raw
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        PriceBar(
            trade_date=date(2025, 1, 5),
            open=1.0,
            high=1.0,
            low=1.0,
            close=1.0,
            adj_close=float("nan"),
            volume=100,
        )

    bad_bars = [
        *_bars_from_closes([100.0, 102.0]),
        PriceBar.model_construct(
            trade_date=date(2025, 1, 5),
            open=1.0,
            high=1.0,
            low=1.0,
            close=1.0,
            adj_close=0.0,
            volume=100,
        ),
    ]
    with pytest.raises(ValueError, match="Insufficient valid positive"):
        compute_risk_metrics(ticker="BAD", bars=bad_bars)

    # Flat constant price -> zero volatility, Sharpe & Calmar omitted with warning
    flat = compute_risk_metrics(ticker="FLAT", bars=_bars_from_closes([100.0] * 250))
    assert flat.annualized_volatility == 0.0
    assert flat.max_drawdown == 0.0
    assert flat.sharpe_ratio is None
    assert "sharpe_ratio" not in flat.metrics
    assert "calmar_ratio" not in flat.metrics
    assert any("Zero daily return variance" in w for w in flat.warnings)

    # Unsorted bars must produce identical results to chronologically sorted bars
    closes = [100.0, 110.0, 105.0, 95.0, 108.0, 112.0] * 42
    bars = _bars_from_closes(closes)
    r_sorted = compute_risk_metrics(ticker="ORD", bars=bars)
    r_reversed = compute_risk_metrics(ticker="ORD", bars=list(reversed(bars)))
    assert r_reversed.max_drawdown == pytest.approx(r_sorted.max_drawdown)
    assert r_reversed.annualized_return == pytest.approx(r_sorted.annualized_return)


@pytest.mark.unit
def test_risk_benchmark_edge_cases_and_200d_moving_averages() -> None:
    # Non-overlapping benchmark dates -> Beta omitted with warning
    stock_bars = _bars_from_closes([100.0, 105.0, 102.0, 108.0, 104.0], start=date(2025, 1, 2))
    disjoint_bench = _bars_from_closes([100.0, 101.0, 99.0, 102.0, 100.0], start=date(2025, 6, 1))
    r_disjoint = compute_risk_metrics(ticker="DISJ", bars=stock_bars, benchmark_bars=disjoint_bench)
    assert r_disjoint.beta is None
    assert any("Insufficient overlapping dates" in w for w in r_disjoint.warnings)

    # Zero-variance benchmark -> Beta omitted with warning
    flat_bench = _bars_from_closes([100.0] * 5, start=date(2025, 1, 2))
    r_flat_bench = compute_risk_metrics(ticker="FLATB", bars=stock_bars, benchmark_bars=flat_bench)
    assert r_flat_bench.beta is None
    assert any("Zero benchmark variance" in w for w in r_flat_bench.warnings)

    # Negative-beta hedge asset (-1.5x benchmark returns) + 210 trading days for SMA50 & SMA200
    bench_returns = [0.01 if i % 2 == 0 else -0.008 for i in range(250)]
    bench_closes = [100.0]
    stock_closes = [100.0]
    for r in bench_returns:
        bench_closes.append(bench_closes[-1] * (1.0 + r))
        stock_closes.append(stock_closes[-1] * (1.0 - 1.5 * r))

    risk = compute_risk_metrics(
        ticker="HEDGE",
        bars=_bars_from_closes(stock_closes),
        benchmark_bars=_bars_from_closes(bench_closes),
    )
    assert risk.beta == pytest.approx(-1.5, abs=1e-3)
    assert "sma_50_usd" in risk.metrics
    assert "sma_200_usd" in risk.metrics
    assert "price_vs_sma200_pct" in risk.metrics
    assert "sortino_ratio" in risk.metrics
    assert "calmar_ratio" in risk.metrics


@pytest.mark.unit
def test_sortino_uses_downside_deviation_over_all_observations() -> None:
    returns = [0.01, -0.02, 0.03, -0.01] * 63
    closes = [100.0]
    for r in returns:
        closes.append(closes[-1] * (1.0 + r))

    risk = compute_risk_metrics(ticker="SORT", bars=_bars_from_closes(closes), risk_free_rate=0.0)

    # Shortfalls below a 0% target: -0.02 and -0.01 in every 4 observations
    downside_vol = math.sqrt((0.02**2 + 0.01**2) / 4) * math.sqrt(252)
    expected = (sum(returns) / len(returns) * 252) / downside_vol
    assert expected == pytest.approx(3.5496, abs=1e-4)
    assert risk.metrics["sortino_ratio"].value == pytest.approx(expected, abs=1e-3)

    # No day below the target: omitted with a warning, never a division by zero
    rising = compute_risk_metrics(
        ticker="UP", bars=_bars_from_closes([100.0 + i for i in range(253)]), risk_free_rate=0.0
    )
    assert "sortino_ratio" not in rising.metrics
    assert any("Sortino ratio omitted" in w for w in rising.warnings)


@pytest.mark.unit
def test_beta_pairs_returns_over_the_same_days_when_a_bar_is_missing() -> None:
    closes = [100.0, 103.0, 99.0, 104.0, 101.0, 107.0, 105.0, 110.0]
    full = _bars_from_closes(closes)
    with_gap = [b for i, b in enumerate(full) if i != 3]

    # An asset identical to its benchmark has beta 1 whichever side lacks a day
    missing_stock_bar = compute_risk_metrics(ticker="GAP", bars=with_gap, benchmark_bars=full)
    missing_bench_bar = compute_risk_metrics(ticker="GAP", bars=full, benchmark_bars=with_gap)
    assert missing_stock_bar.beta == pytest.approx(1.0, abs=1e-9)
    assert missing_bench_bar.beta == pytest.approx(1.0, abs=1e-9)


@pytest.mark.unit
def test_less_than_a_year_of_prices_is_not_annualized() -> None:
    # A 60% rise in 20 days would read as a yearly return of over 36,000%
    closes = [100.0 + 3.0 * i - (5.0 if i % 4 == 2 else 0.0) for i in range(21)]
    risk = compute_risk_metrics(ticker="NEW", bars=_bars_from_closes(closes))

    assert risk.annualized_return is None
    for ratio in ("annualized_return_pct", "sharpe_ratio", "sortino_ratio", "calmar_ratio"):
        assert ratio not in risk.metrics
    assert "Only 20 trading days of prices" in " ".join(risk.warnings)
    # What describes the days themselves stays
    assert risk.metrics["max_drawdown_pct"].value < 0.0
    assert risk.metrics["annualized_volatility_pct"].period == "20D"
