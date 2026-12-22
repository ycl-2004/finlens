"""Pure deterministic quantitative risk analytics over daily price bars."""

from __future__ import annotations

import itertools
import math

import numpy as np

from finlens.domain.schemas import MetricValue, PriceBar, Provenance, RiskMetrics

TRADING_DAYS_PER_YEAR = 252
Z_SCORE_95 = 1.6448536269514722
# A shorter history is not scaled up to a year (the GIPS performance standards forbid it): 20 days
# after a listing give returns in the tens of thousands of percent. One year of bars holds 249-251.
MIN_DAYS_TO_ANNUALIZE = 240


def _simple_returns(closes: list[float]) -> list[float]:
    """Period-over-period returns of a chronological series of positive closes."""
    return [(curr - prev) / prev for prev, curr in itertools.pairwise(closes)]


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

    deduped = {b.trade_date: b for b in bars if math.isfinite(b.adj_close) and b.adj_close > 0.0}
    ordered = [deduped[d] for d in sorted(deduped)]
    if len(ordered) < 3:
        raise ValueError(f"Insufficient valid positive price bars for {ticker}.")
    as_of_date = ordered[-1].trade_date
    raw_returns = _simple_returns([b.adj_close for b in ordered])
    if len(raw_returns) < 2:
        raise ValueError(f"Insufficient valid positive price bars for {ticker}.")

    arr = np.asarray(raw_returns, dtype=np.float64)
    mean_daily = float(np.mean(arr))
    std_daily = float(np.std(arr, ddof=1))

    # Compounded annualized return + arithmetic annualized return (for standard Sharpe)
    total_growth = ordered[-1].adj_close / ordered[0].adj_close
    full_year = len(raw_returns) >= MIN_DAYS_TO_ANNUALIZE
    ann_return = (
        float((total_growth ** (TRADING_DAYS_PER_YEAR / len(raw_returns))) - 1.0)
        if full_year
        else None
    )
    arith_ann_return = float(mean_daily * TRADING_DAYS_PER_YEAR)
    ann_vol = float(std_daily * math.sqrt(TRADING_DAYS_PER_YEAR))

    # 1-day 95% Value at Risk & Conditional VaR (Expected Shortfall)
    var_95_hist = float(np.percentile(arr, 5.0))
    var_95_param = float(mean_daily - Z_SCORE_95 * std_daily)
    tail_losses = arr[arr <= var_95_hist]
    cvar_95 = float(np.mean(tail_losses)) if len(tail_losses) > 0 else var_95_hist

    # Maximum drawdown over adjusted close curve
    closes = np.asarray([b.adj_close for b in ordered], dtype=np.float64)
    running_peaks = np.maximum.accumulate(closes)
    drawdowns = (closes - running_peaks) / running_peaks
    max_drawdown = float(np.min(drawdowns))

    warnings: list[str] = []

    # Sharpe ratio (standard arithmetic excess return over volatility) & Sortino / Calmar
    sharpe: float | None = None
    sortino: float | None = None
    if not full_year:
        warnings.append(
            f"Only {len(raw_returns)} trading days of prices; annualized return and the Sharpe, "
            "Sortino and Calmar ratios need about a year."
        )
    elif ann_vol > 0.0:
        sharpe = float((arith_ann_return - risk_free_rate) / ann_vol)
        # Downside deviation is the root-mean-square shortfall below the daily risk-free rate over
        # all observations; the spread of the losing days alone is near zero for steady small losses
        shortfalls = np.minimum(arr - risk_free_rate / TRADING_DAYS_PER_YEAR, 0.0)
        downside_vol = float(np.sqrt(np.mean(shortfalls**2)) * math.sqrt(TRADING_DAYS_PER_YEAR))
        if downside_vol > 0.0:
            sortino = float((arith_ann_return - risk_free_rate) / downside_vol)
        else:
            warnings.append("No daily return below the risk-free rate; Sortino ratio omitted.")
    else:
        warnings.append("Zero daily return variance; Sharpe and Sortino ratios omitted.")

    calmar: float | None = None
    if ann_return is not None and max_drawdown < 0.0:
        calmar = float(ann_return / abs(max_drawdown))

    # Technical positioning (52W high/low distance, 50D & 200D SMA)
    high_52w = float(np.max(closes))
    low_52w = float(np.min(closes))
    latest_close = float(closes[-1])
    dist_52w_high_pct = ((latest_close - high_52w) / high_52w) * 100.0 if high_52w > 0 else None
    sma_50 = float(np.mean(closes[-50:])) if len(closes) >= 50 else None
    sma_200 = float(np.mean(closes[-200:])) if len(closes) >= 200 else None
    vs_sma_200_pct = (
        ((latest_close - sma_200) / sma_200) * 100.0
        if sma_200 is not None and sma_200 > 0
        else None
    )

    # Beta vs benchmark: returns between consecutive trading days present in both series, so a bar
    # missing on one side never pairs a two-day move with a one-day move
    beta: float | None = None
    if benchmark_bars:
        bench_close = {
            b.trade_date: b.adj_close
            for b in benchmark_bars
            if math.isfinite(b.adj_close) and b.adj_close > 0.0
        }
        common = [b for b in ordered if b.trade_date in bench_close]
        aligned_stock = _simple_returns([b.adj_close for b in common])
        aligned_bench = _simple_returns([bench_close[b.trade_date] for b in common])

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

    if ann_return is not None:
        metrics["annualized_return_pct"] = MetricValue(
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
        )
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
                formula="(arithmetic_annualized_return - risk_free_rate) / annualized_volatility",
            ),
        )
    metrics["cvar_95_pct"] = MetricValue(
        name="cvar_95_pct",
        value=round(cvar_95 * 100.0, 2),
        unit="pct",
        period="1D",
        provenance=Provenance(
            source="computed",
            identifier=f"computed:{ticker}:cvar95:{as_of_date.isoformat()}",
            as_of_date=as_of_date,
            formula="mean(daily_returns[daily_returns <= var_95_hist]) * 100",
        ),
    )
    if sortino is not None:
        metrics["sortino_ratio"] = MetricValue(
            name="sortino_ratio",
            value=round(sortino, 3),
            unit="ratio",
            period=period,
            provenance=Provenance(
                source="computed",
                identifier=f"computed:{ticker}:sortino:{as_of_date.isoformat()}",
                as_of_date=as_of_date,
                formula=(
                    "(arithmetic_annualized_return - risk_free_rate) / "
                    "(sqrt(mean(min(daily_return - risk_free_rate / 252, 0) ** 2)) * sqrt(252))"
                ),
            ),
        )
    if calmar is not None:
        metrics["calmar_ratio"] = MetricValue(
            name="calmar_ratio",
            value=round(calmar, 3),
            unit="ratio",
            period=period,
            provenance=Provenance(
                source="computed",
                identifier=f"computed:{ticker}:calmar:{as_of_date.isoformat()}",
                as_of_date=as_of_date,
                formula="annualized_return / abs(max_drawdown)",
            ),
        )
    if dist_52w_high_pct is not None:
        metrics["dist_from_52w_high_pct"] = MetricValue(
            name="dist_from_52w_high_pct",
            value=round(dist_52w_high_pct, 2),
            unit="pct",
            period=period,
            provenance=Provenance(
                source="computed",
                identifier=f"computed:{ticker}:dist_52w_high:{as_of_date.isoformat()}",
                as_of_date=as_of_date,
                formula="((latest_close - max_52w_close) / max_52w_close) * 100",
            ),
        )
    if low_52w > 0 and high_52w > low_52w:
        metrics["range_52w_position_pct"] = MetricValue(
            name="range_52w_position_pct",
            value=round(((latest_close - low_52w) / (high_52w - low_52w)) * 100.0, 2),
            unit="pct",
            period=period,
            provenance=Provenance(
                source="computed",
                identifier=f"computed:{ticker}:range_52w_pos:{as_of_date.isoformat()}",
                as_of_date=as_of_date,
                formula="((latest_close - low_52w) / (high_52w - low_52w)) * 100",
            ),
        )
    if sma_50 is not None:
        metrics["sma_50_usd"] = MetricValue(
            name="sma_50_usd",
            value=round(sma_50, 2),
            unit="USD",
            period="50D",
            provenance=Provenance(
                source="computed",
                identifier=f"computed:{ticker}:sma50:{as_of_date.isoformat()}",
                as_of_date=as_of_date,
                formula="mean(last_50_adj_closes)",
            ),
        )
    if sma_200 is not None and vs_sma_200_pct is not None:
        metrics["sma_200_usd"] = MetricValue(
            name="sma_200_usd",
            value=round(sma_200, 2),
            unit="USD",
            period="200D",
            provenance=Provenance(
                source="computed",
                identifier=f"computed:{ticker}:sma200:{as_of_date.isoformat()}",
                as_of_date=as_of_date,
                formula="mean(last_200_adj_closes)",
            ),
        )
        metrics["price_vs_sma200_pct"] = MetricValue(
            name="price_vs_sma200_pct",
            value=round(vs_sma_200_pct, 2),
            unit="pct",
            period="200D",
            provenance=Provenance(
                source="computed",
                identifier=f"computed:{ticker}:price_vs_sma200:{as_of_date.isoformat()}",
                as_of_date=as_of_date,
                formula="((latest_close - sma_200) / sma_200) * 100",
            ),
        )

    return RiskMetrics(
        ticker=ticker,
        benchmark=benchmark_name,
        as_of_date=as_of_date,
        observations=len(raw_returns),
        annualized_return=None if ann_return is None else round(ann_return, 6),
        annualized_volatility=round(ann_vol, 6),
        var_95_historical=round(var_95_hist, 6),
        var_95_parametric=round(var_95_param, 6),
        max_drawdown=round(max_drawdown, 6),
        beta=None if beta is None else round(beta, 4),
        sharpe_ratio=None if sharpe is None else round(sharpe, 4),
        metrics=metrics,
        warnings=warnings,
    )
