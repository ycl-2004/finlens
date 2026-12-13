"""Fundamentals & Valuation parallel worker node (100% deterministic math, zero LLM arithmetic)."""

from __future__ import annotations

import asyncio
import time
from datetime import date

from finlens.agents.state import FinLensState
from finlens.domain.ratios import compute_financial_ratios, compute_ttm_and_quarterly_metrics
from finlens.domain.risk import compute_risk_metrics
from finlens.domain.safe_expr import evaluate_safe_expression
from finlens.domain.schemas import (
    DCFInputs,
    DCFResult,
    MarketSnapshot,
    MetricValue,
    NodeTraceEvent,
    Provenance,
)
from finlens.domain.valuation import compute_dcf_valuation, compute_valuation_multiples
from finlens.providers.protocols import FinancialDataProvider, MacroProvider, MarketDataProvider


async def _analyze_one_ticker_fundamentals(
    ticker: str,
    *,
    sec_provider: FinancialDataProvider,
    market_provider: MarketDataProvider,
    macro_provider: MacroProvider,
    spy_bars: list[object],
) -> tuple[dict[str, MetricValue], DCFResult | None, list[dict[str, object]], str]:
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
    history_rows: list[dict[str, object]] = []
    if snapshot is None:
        notes.append("Live quote unavailable. Market multiples and DCF omitted.")

    metrics[f"{canonical_tk}:risk_free_rate_pct"] = MetricValue(
        name="risk_free_rate_pct",
        value=round(rf.rate * 100.0, 2),
        unit="pct",
        period="10Y",
        provenance=rf.provenance,
    )

    ttm_summary = compute_ttm_and_quarterly_metrics(quarters) if quarters else None
    if ttm_summary is not None:
        for k, mv in ttm_summary.metrics.items():
            metrics[f"{canonical_tk}:{k}"] = mv
        if ttm_summary.quarters_included:
            notes.append(f"TTM quarters: {', '.join(ttm_summary.quarters_included)}")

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

        for stmt in annuals:
            rev = stmt.revenue
            gm = (
                round((stmt.gross_profit / rev) * 100.0, 2)
                if rev and rev > 0 and stmt.gross_profit is not None
                else None
            )
            om = (
                round((stmt.operating_income / rev) * 100.0, 2)
                if rev and rev > 0 and stmt.operating_income is not None
                else None
            )
            fcf_v = stmt.free_cash_flow
            fm = round((fcf_v / rev) * 100.0, 2) if rev and rev > 0 and fcf_v is not None else None
            history_rows.append(
                {
                    "fiscal_year": stmt.fiscal_year,
                    "period_end": stmt.period_end.isoformat(),
                    "revenue_b": round(rev / 1e9, 2) if rev is not None else None,
                    "net_income_b": round(stmt.net_income / 1e9, 2)
                    if stmt.net_income is not None
                    else None,
                    "fcf_b": round(fcf_v / 1e9, 2) if fcf_v is not None else None,
                    "gross_margin_pct": gm,
                    "operating_margin_pct": om,
                    "fcf_margin_pct": fm,
                }
            )

    dcf_res: DCFResult | None = None
    if annuals and snapshot is not None:
        latest = annuals[-1]
        # Prefer TTM FCF when positive; fallback to latest annual FCF
        ttm_fcf = (
            ttm_summary.metrics["ttm_free_cash_flow_usd"].value
            if ttm_summary and "ttm_free_cash_flow_usd" in ttm_summary.metrics
            else None
        )
        base_fcf = ttm_fcf if (ttm_fcf is not None and ttm_fcf > 0.0) else latest.free_cash_flow

        # Prefer split-adjusted live shares_outstanding (or market_cap/price) over stale annual 10-K shares
        shares = snapshot.shares_outstanding
        if (
            shares is None
            and snapshot.market_cap is not None
            and snapshot.current_price is not None
            and snapshot.current_price > 0.0
        ):
            shares = snapshot.market_cap / snapshot.current_price
        if shares is None:
            shares = latest.diluted_shares

        is_financial = (snapshot.sector or "").lower() in {"financial services", "financials"}
        if is_financial:
            notes.append("FCFF DCF skipped for Financial Services issuer (use P/E, P/B, ROE).")
        elif latest.total_debt is None or latest.cash_and_equivalents is None:
            # Unknown debt/cash is never coerced to 0: it would silently overstate the implied price
            notes.append(
                "FCFF DCF skipped because total debt or cash is missing from the latest 10-K XBRL."
            )
        elif base_fcf is not None and base_fcf > 0.0 and shares is not None and shares > 0.0:
            # CAPM WACC using Blume-adjusted beta from live SPY alignment when bars available
            blume_beta: float | None = None
            if len(snapshot.bars) >= 20 and spy_bars:
                try:
                    r_tmp = compute_risk_metrics(
                        ticker=canonical_tk,
                        bars=snapshot.bars,
                        benchmark_bars=spy_bars,  # type: ignore[arg-type]
                        risk_free_rate=rf.rate,
                    )
                    if r_tmp.beta is not None:
                        blume_beta = (2.0 / 3.0) * r_tmp.beta + (1.0 / 3.0)
                except Exception:
                    blume_beta = None
            if blume_beta is None:
                # The fallback moves WACC by several points for high-beta names: say so in the ledger
                wacc_formula = (
                    "rf + 1.1 * 0.05 (default beta: no beta vs SPY could be computed; "
                    "clamped 7%-14.5%)"
                )
                notes.append(
                    "DCF WACC uses a default beta of 1.1 because no beta vs SPY could be computed."
                )
                blume_beta = 1.1
            else:
                wacc_formula = "rf + blume_beta * 0.05 (clamped 7%-14.5%)"
            cost_of_equity = rf.rate + blume_beta * 0.05
            wacc = round(min(max(cost_of_equity, 0.07), 0.145), 4)

            # Damped historical revenue CAGR for FCF growth assumption (clamped 4%-18%)
            fcf_growth = 0.10
            if ratios is not None:
                cagr_keys = [k for k in ratios.metrics if k.endswith("_cagr_pct")]
                if cagr_keys:
                    raw_cagr = ratios.metrics[cagr_keys[0]].value / 100.0
                    fcf_growth = round(min(max(raw_cagr * 0.5, 0.04), 0.18), 4)

            dcf_res = compute_dcf_valuation(
                DCFInputs(
                    ticker=canonical_tk,
                    as_of_date=snapshot.as_of_date,
                    base_fcf=base_fcf,
                    fcf_growth_rate=fcf_growth,
                    wacc=wacc,
                    terminal_growth_rate=0.025,
                    cash_and_equivalents=latest.cash_and_equivalents,
                    total_debt=latest.total_debt,
                    diluted_shares=shares,
                    current_price=snapshot.current_price,
                )
            )
            for k, mv in dcf_res.metrics.items():
                metrics[f"{canonical_tk}:{k}"] = mv
            metrics[f"{canonical_tk}:dcf_wacc_pct"] = MetricValue(
                name="dcf_wacc_pct",
                value=round(wacc * 100.0, 2),
                unit="pct",
                period="DCF_5Y",
                provenance=Provenance(
                    source="computed",
                    identifier=f"computed:{canonical_tk}:dcf_wacc:{snapshot.as_of_date.isoformat()}",
                    as_of_date=snapshot.as_of_date,
                    formula=wacc_formula,
                ),
            )
            metrics[f"{canonical_tk}:dcf_growth_assumption_pct"] = MetricValue(
                name="dcf_growth_assumption_pct",
                value=round(fcf_growth * 100.0, 2),
                unit="pct",
                period="DCF_5Y",
                provenance=Provenance(
                    source="computed",
                    identifier=f"computed:{canonical_tk}:dcf_growth:{snapshot.as_of_date.isoformat()}",
                    as_of_date=snapshot.as_of_date,
                    formula="clamp(0.5 * historical_revenue_cagr, 4%, 18%)",
                ),
            )
            notes.append(
                f"5Y DCF implied=${dcf_res.implied_share_price:.2f} "
                f"(CAPM WACC={wacc * 100:.2f}%, growth={fcf_growth * 100:.1f}%, Rf={rf.rate * 100:.2f}%)"
            )
        else:
            notes.append(
                "FCFF DCF skipped because base FCF or diluted shares is non-positive/missing."
            )

    return metrics, dcf_res, history_rows, " | ".join(notes)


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
            period=m1.period,
            provenance=Provenance(
                source="computed",
                identifier=f"computed:{t1}_vs_{t2}:{out_name}:{today.isoformat()}",
                as_of_date=m1.provenance.as_of_date,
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
    history_map: dict[str, list[dict[str, object]]] = {}
    notes: list[str] = []
    errors: list[str] = []

    try:
        spy_bars: list[object] = list(await market_provider.fetch_price_bars("SPY", period="1y"))
    except Exception:
        spy_bars = []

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
        m_dict, dcf_res, hist_rows, note = res
        all_metrics.update(m_dict)
        if dcf_res is not None:
            dcf_map[tk.upper()] = dcf_res
        if hist_rows:
            history_map[tk.upper()] = hist_rows
        notes.append(note)

    if len(plan.tickers) >= 2:
        all_metrics.update(_compute_peer_spreads_via_safe_expr(plan.tickers, all_metrics))

    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        "ground_truth_metrics": all_metrics,
        "dcf_results": dcf_map,
        "annual_history": history_map,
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
