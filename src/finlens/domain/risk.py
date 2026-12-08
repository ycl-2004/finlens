"""Pure deterministic quantitative risk analytics over daily price bars."""

from __future__ import annotations

import itertools
import math

import numpy as np

from finlens.domain.schemas import MetricValue, PriceBar, Provenance, RiskMetrics

TRADING_DAYS_PER_YEAR = 252
Z_SCORE_95 = 1.6448536269514722


def _daily_returns_by_date(bars: list[PriceBar]) -> tuple[list[tuple[object, float]], list[float]]:
    ordered = sorted(bars, key=lambda b: b.trade_date)
    dated_returns: list[tuple[object, float]] = []
    returns: list[float] = []
    for prev, curr in itertools.pairwise(ordered):
        if prev.adj_close <= 0.0 or curr.adj_close <= 0.0:
            continue
        r = (curr.adj_close - prev.adj_close) / prev.adj_close
        dated_returns.append((curr.trade_date, r))
        returns.append(r)
    return dated_returns, returns


def compute_risk_metrics(
    *,
    ticker: str,
    bars: list[PriceBar],
    benchmark_bars: list[PriceBar] | None = None,
    risk_free_rate: float = 0.0425,
    benchmark_name: str = "SPY",
) -> RiskMetrics:
    """Compute annualized volatility, 95% Historical/Parametric VaR, Max Drawdown, Beta, and Sharpe."""
    if len(bars) < 3:
        raise ValueError(
            f"At least 3 price bars are required to compute risk metrics for {ticker}."
        )

    ordered = sorted(bars, key=lambda b: b.trade_date)
    as_of_date = ordered[-1].trade_date
    dated_returns, raw_returns = _daily_returns_by_date(ordered)
    if len(raw_returns) < 2:
        raise ValueError(f"Insufficient valid positive price bars for {ticker}.")

    arr = np.asarray(raw_returns, dtype=np.float64)
    mean_daily = float(np.mean(arr))
    std_daily = float(np.std(arr, ddof=1))

    # Compounded annualized return across actual observation window
    total_growth = ordered[-1].adj_close / ordered[0].adj_close
    ann_return = float((total_growth ** (TRADING_DAYS_PER_YEAR / len(raw_returns))) - 1.0)
    ann_vol = float(std_daily * math.sqrt(TRADING_DAYS_PER_YEAR))

    # 1-day 95% Value at Risk (expressed as negative return, e.g., -0.032 = -3.2%)
    var_95_hist = float(np.percentile(arr, 5.0))
    var_95_param = float(mean_daily - Z_SCORE_95 * std_daily)

    # Maximum drawdown over adjusted close curve
    closes = np.asarray([b.adj_close for b in ordered], dtype=np.float64)
    running_peaks = np.maximum.accumulate(closes)
    drawdowns = (closes - running_peaks) / running_peaks
    max_drawdown = float(np.min(drawdowns))

    warnings: list[str] = []

    # Sharpe ratio using FRED annual risk-free rate
    sharpe: float | None = None
    if ann_vol > 0.0:
        sharpe = float((ann_return - risk_free_rate) / ann_vol)
    else:
        warnings.append("Zero daily return variance; Sharpe ratio omitted.")

    # Beta vs benchmark (aligned by exact trade_date)
    beta: float | None = None
    if benchmark_bars:
        bench_dated, _ = _daily_returns_by_date(benchmark_bars)
        bench_map = dict(bench_dated)
        aligned_stock: list[float] = []
        aligned_bench: list[float] = []
        for dt, stock_r in dated_returns:
            if dt in bench_map:
                aligned_stock.append(stock_r)
                aligned_bench.append(bench_map[dt])

        if len(aligned_stock) >= 2:
            s_arr = np.asarray(aligned_stock, dtype=np.float64)
            b_arr = np.asarray(aligned_bench, dtype=np.float64)
            bench_var = float(np.var(b_arr, ddof=1))
            if bench_var > 0.0:
                cov = float(np.cov(s_arr, b_arr, ddof=1)[0, 1])
                beta = cov / bench_var
            else:
                warnings.append(f"Zero benchmark variance for {benchmark_name}; Beta omitted.")
        else:
            warnings.append(f"Insufficient overlapping dates with {benchmark_name}; Beta omitted.")
    else:
        warnings.append("No benchmark bars supplied; Beta omitted.")

    period = f"{len(raw_returns)}D"
    metrics: dict[str, MetricValue] = {
        "annualized_return_pct": MetricValue(
            name="annualized_return_pct",
            value=round(ann_return * 100.0, 2),
            unit="pct",
            period=period,
            provenance=Provenance(
                source="computed",
                identifier=f"computed:{ticker}:ann_return:{as_of_date.isoformat()}",
                as_of_date=as_of_date,
                formula="((P_end / P_start) ** (252 / N) - 1) * 100",
            ),
        ),
        "annualized_volatility_pct": MetricValue(
            name="annualized_volatility_pct",
            value=round(ann_vol * 100.0, 2),
            unit="pct",
            period=period,
            provenance=Provenance(
                source="computed",
                identifier=f"computed:{ticker}:ann_vol:{as_of_date.isoformat()}",
                as_of_date=as_of_date,
                formula="std(daily_returns, ddof=1) * sqrt(252) * 100",
            ),
        ),
        "var_95_historical_pct": MetricValue(
            name="var_95_historical_pct",
            value=round(var_95_hist * 100.0, 2),
            unit="pct",
            period="1D",
            provenance=Provenance(
                source="computed",
                identifier=f"computed:{ticker}:var95_hist:{as_of_date.isoformat()}",
                as_of_date=as_of_date,
                formula="percentile(daily_returns, 5) * 100",
            ),
        ),
        "var_95_parametric_pct": MetricValue(
            name="var_95_parametric_pct",
            value=round(var_95_param * 100.0, 2),
            unit="pct",
            period="1D",
            provenance=Provenance(
                source="computed",
                identifier=f"computed:{ticker}:var95_param:{as_of_date.isoformat()}",
                as_of_date=as_of_date,
                formula="(mean - 1.6449 * std) * 100",
            ),
        ),
        "max_drawdown_pct": MetricValue(
            name="max_drawdown_pct",
            value=round(max_drawdown * 100.0, 2),
            unit="pct",
            period=period,
            provenance=Provenance(
                source="computed",
                identifier=f"computed:{ticker}:max_drawdown:{as_of_date.isoformat()}",
                as_of_date=as_of_date,
                formula="min((price - cummax(price)) / cummax(price)) * 100",
            ),
        ),
    }

    if beta is not None:
        metrics["beta"] = MetricValue(
            name="beta",
            value=round(beta, 3),
            unit="ratio",
            period=period,
            provenance=Provenance(
                source="computed",
                identifier=f"computed:{ticker}:beta_vs_{benchmark_name}:{as_of_date.isoformat()}",
                as_of_date=as_of_date,
                formula=f"cov(r_{ticker}, r_{benchmark_name}) / var(r_{benchmark_name})",
            ),
        )
    if sharpe is not None:
        metrics["sharpe_ratio"] = MetricValue(
            name="sharpe_ratio",
            value=round(sharpe, 3),
            unit="ratio",
            period=period,
            provenance=Provenance(
                source="computed",
                identifier=f"computed:{ticker}:sharpe:{as_of_date.isoformat()}",
                as_of_date=as_of_date,
                formula="(annualized_return - risk_free_rate) / annualized_volatility",
            ),
        )

    return RiskMetrics(
        ticker=ticker,
        benchmark=benchmark_name,
        as_of_date=as_of_date,
        observations=len(raw_returns),
        annualized_return=round(ann_return, 6),
        annualized_volatility=round(ann_vol, 6),
        var_95_historical=round(var_95_hist, 6),
        var_95_parametric=round(var_95_param, 6),
        max_drawdown=round(max_drawdown, 6),
        beta=None if beta is None else round(beta, 4),
        sharpe_ratio=None if sharpe is None else round(sharpe, 4),
        metrics=metrics,
        warnings=warnings,
    )
