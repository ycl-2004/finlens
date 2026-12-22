"""Fundamentals & Valuation parallel worker node (100% deterministic math, zero LLM arithmetic)."""

from __future__ import annotations

import asyncio
import time
from datetime import date
from typing import NamedTuple

from finlens.agents.market import benchmark_bars
from finlens.agents.state import FinLensState
from finlens.domain.charts import statement_rows
from finlens.domain.ratios import compute_financial_ratios, compute_ttm_and_quarterly_metrics
from finlens.domain.risk import compute_risk_metrics
from finlens.domain.safe_expr import evaluate_safe_expression
from finlens.domain.schemas import (
    DCFResult,
    ForecastSeed,
    MarketSnapshot,
    MetricValue,
    NodeTraceEvent,
    PriceBar,
    Provenance,
)
from finlens.domain.valuation import (
    compute_dcf_valuation,
    compute_valuation_multiples,
    derive_dcf_inputs,
    forecast_seed,
    quote_metrics,
)
from finlens.providers.protocols import FinancialDataProvider, MacroProvider, MarketDataProvider


class _History(NamedTuple):
    annual: list[dict[str, object]]
    quarterly: list[dict[str, object]]


async def _analyze_one_ticker_fundamentals(
    ticker: str,
    *,
    sec_provider: FinancialDataProvider,
    market_provider: MarketDataProvider,
    macro_provider: MacroProvider,
    spy_bars: list[PriceBar],
) -> tuple[dict[str, MetricValue], DCFResult | None, ForecastSeed, _History, str]:
    async def fetch_quote() -> MarketSnapshot | None:
        # A quote outage must not discard a successful SEC download.
        try:
            market = await market_provider.fetch_market_snapshot(ticker, period="1y")
        except (ConnectionError, TimeoutError):
            return None
        return market if market.current_price is not None or market.market_cap is not None else None

    (identity, annuals, quarters), snapshot, rf = await asyncio.gather(
        sec_provider.fetch_all_statements(ticker, years=5, quarters=8),
        fetch_quote(),
        macro_provider.fetch_risk_free_rate(),
    )

    canonical_tk = ticker.upper()
    metrics: dict[str, MetricValue] = {}
    notes: list[str] = [f"{identity.company_name} ({canonical_tk}, CIK {identity.cik})"]
    if snapshot is None:
        notes.append("Live quote unavailable. Market multiples and DCF omitted.")

    metrics[f"{canonical_tk}:risk_free_rate_pct"] = MetricValue(
        name="risk_free_rate_pct",
        value=round(rf.rate * 100.0, 2),
        unit="pct",
        period="10Y",
        provenance=rf.provenance,
    )

    ttm_summary = (
        compute_ttm_and_quarterly_metrics(
            quarters, latest_annual_end=annuals[-1].period_end if annuals else None
        )
        if quarters
        else None
    )
    if ttm_summary is not None:
        for k, mv in ttm_summary.metrics.items():
            metrics[f"{canonical_tk}:{k}"] = mv
        if ttm_summary.quarters_included:
            notes.append(f"TTM quarters: {', '.join(ttm_summary.quarters_included)}")
        notes.extend(ttm_summary.warnings)

    if snapshot is not None:
        for k, mv in quote_metrics(snapshot).items():
            metrics[f"{canonical_tk}:{k}"] = mv

    ratios = None
    if annuals:
        ratios = compute_financial_ratios(annuals)
        latest = annuals[-1]
        multiples = (
            compute_valuation_multiples(latest, snapshot, ttm=ttm_summary, risk_free_rate=rf.rate)
            if snapshot is not None
            else {}
        )
        for k, mv in {**ratios.metrics, **multiples}.items():
            metrics[f"{canonical_tk}:{k}"] = mv
        notes.append(f"Latest annual FY{latest.fiscal_year} ended {latest.period_end}")
        notes.extend(ratios.warnings)

    dcf_res: DCFResult | None = None
    forecast = ForecastSeed(skip="no_quote" if annuals else "no_annual_statement")
    if annuals and snapshot is not None:
        latest = annuals[-1]
        # Beta vs SPY from live bars feeds the CAPM discount rate; without it the plan states a default
        beta: float | None = None
        if len(snapshot.bars) >= 20 and spy_bars:
            try:
                beta = compute_risk_metrics(
                    ticker=canonical_tk,
                    bars=snapshot.bars,
                    benchmark_bars=spy_bars,
                    risk_free_rate=rf.rate,
                ).beta
            except Exception:
                beta = None

        plan = derive_dcf_inputs(
            ticker=canonical_tk,
            latest=latest,
            market=snapshot,
            risk_free_rate=rf.rate,
            beta=beta,
            ratios=ratios,
            ttm=ttm_summary,
        )
        notes.extend(plan.notes)
        forecast = forecast_seed(plan)
        if plan.inputs is not None:
            assert (
                plan.inputs.fcf_growth_rate is not None
                and plan.inputs.terminal_growth_rate is not None
            )
            dcf_res = compute_dcf_valuation(plan.inputs)
            for k, mv in dcf_res.metrics.items():
                metrics[f"{canonical_tk}:{k}"] = mv
            for name, value, kind, formula in (
                ("dcf_wacc_pct", plan.inputs.wacc, "dcf_wacc", plan.wacc_formula),
                (
                    "dcf_growth_assumption_pct",
                    plan.inputs.fcf_growth_rate,
                    "dcf_growth",
                    plan.growth_formula,
                ),
            ):
                metrics[f"{canonical_tk}:{name}"] = MetricValue(
                    name=name,
                    value=round(value * 100.0, 2),
                    unit="pct",
                    period="DCF_5Y",
                    provenance=Provenance(
                        source="computed",
                        identifier=f"computed:{canonical_tk}:{kind}:{snapshot.as_of_date.isoformat()}",
                        as_of_date=snapshot.as_of_date,
                        formula=formula,
                    ),
                )
            notes.append(
                f"5Y DCF implied=${dcf_res.implied_share_price:.2f} "
                f"(CAPM WACC={plan.inputs.wacc * 100:.2f}%, "
                f"growth={plan.inputs.fcf_growth_rate * 100:.1f}%, Rf={rf.rate * 100:.2f}%)"
            )

    # Quarters that stop before the latest fiscal year are no "last eight quarters"
    if annuals and quarters and quarters[-1].period_end < annuals[-1].period_end:
        quarters = []
    return (
        metrics,
        dcf_res,
        forecast,
        _History(statement_rows(annuals), statement_rows(quarters)),
        " | ".join(notes),
    )


def _compute_peer_spreads_via_safe_expr(
    tickers: list[str],
    metrics: dict[str, MetricValue],
) -> dict[str, MetricValue]:
    """Use AST-whitelisted evaluate_safe_expression to compute verified peer spreads."""
    if len(tickers) < 2:
        return {}
    t1, t2 = tickers[0].upper(), tickers[1].upper()
    spreads: dict[str, MetricValue] = {}
    today = date.today()

    for base_key, out_name in (
        ("gross_margin_pct", "peer_spread_gross_margin_pp"),
        ("fcf_margin_pct", "peer_spread_fcf_margin_pp"),
        ("roe_pct", "peer_spread_roe_pp"),
    ):
        m1 = metrics.get(f"{t1}:{base_key}")
        m2 = metrics.get(f"{t2}:{base_key}")
        if m1 is None or m2 is None:
            continue
        val = evaluate_safe_expression("a - b", {"a": m1.value, "b": m2.value})
        spreads[f"{t1}_vs_{t2}:{out_name}"] = MetricValue(
            name=out_name,
            value=round(val, 2),
            unit="pct",
            # The two sides can be different fiscal years: name both, dated by the older one
            period=m1.period if m1.period == m2.period else f"{m1.period} vs {m2.period}",
            provenance=Provenance(
                source="computed",
                identifier=f"computed:{t1}_vs_{t2}:{out_name}:{today.isoformat()}",
                as_of_date=min(m1.provenance.as_of_date, m2.provenance.as_of_date),
                formula=f"{t1}.{base_key} - {t2}.{base_key}",
            ),
        )
    return spreads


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
    forecast_map: dict[str, ForecastSeed] = {}
    history_map: dict[str, list[dict[str, object]]] = {}
    quarter_map: dict[str, list[dict[str, object]]] = {}
    notes: list[str] = []
    errors: list[str] = []

    spy_bars = await benchmark_bars(market_provider, "1y")

    results = await asyncio.gather(
        *[
            _analyze_one_ticker_fundamentals(
                tk,
                sec_provider=sec_provider,
                market_provider=market_provider,
                macro_provider=macro_provider,
                spy_bars=spy_bars,
            )
            for tk in plan.tickers
        ],
        return_exceptions=True,
    )

    for tk, res in zip(plan.tickers, results, strict=True):
        if isinstance(res, BaseException):
            errors.append(f"fundamentals({tk}): {res}")
            continue
        m_dict, dcf_res, forecast, history, note = res
        all_metrics.update(m_dict)
        forecast_map[tk.upper()] = forecast
        if dcf_res is not None:
            dcf_map[tk.upper()] = dcf_res
        if history.annual:
            history_map[tk.upper()] = history.annual
        if history.quarterly:
            quarter_map[tk.upper()] = history.quarterly
        notes.append(note)

    if len(plan.tickers) >= 2:
        all_metrics.update(_compute_peer_spreads_via_safe_expr(plan.tickers, all_metrics))

    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        "ground_truth_metrics": all_metrics,
        "dcf_results": dcf_map,
        "forecasts": forecast_map,
        "annual_history": history_map,
        "quarterly_history": quarter_map,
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
