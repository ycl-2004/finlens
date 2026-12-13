"""Optional live-network integration smoke tests for SEC EDGAR, Yahoo Finance, and FRED.

Skipped by default so local `pytest tests/integration` stays fast and immune to external rate
limits. Enable explicitly with `FINLENS_RUN_LIVE_TESTS=1 uv run pytest tests/integration -v`.
"""

from __future__ import annotations

import os

import pytest

from finlens.config import get_settings
from finlens.domain.ratios import compute_financial_ratios, compute_ttm_and_quarterly_metrics
from finlens.domain.risk import compute_risk_metrics
from finlens.domain.valuation import compute_valuation_multiples
from finlens.providers.fred import FredMacroProvider
from finlens.providers.market_data import YFinanceMarketProvider
from finlens.providers.sec_edgar import SecEdgarProvider
from finlens.providers.sec_filings import SecFilingTextProvider

_LIVE_ENABLED = os.getenv("FINLENS_RUN_LIVE_TESTS", "").strip().lower() in {"1", "true", "yes"}

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not _LIVE_ENABLED,
        reason="Live external provider tests are opt-in; set FINLENS_RUN_LIVE_TESTS=1 to run.",
    ),
]


async def test_live_sec_edgar_nvda_and_share_class_brk_b() -> None:
    settings = get_settings()
    sec = SecEdgarProvider(
        user_agent=settings.sec_user_agent,
        rate_limit_rps=settings.sec_rate_limit_rps,
    )

    identity, annuals, quarters = await sec.fetch_all_statements("NVDA", years=3, quarters=8)
    assert identity.cik == "0001045810"
    assert len(annuals) >= 2
    assert len(quarters) >= 4

    ratios = compute_financial_ratios(annuals)
    assert ratios.metrics["revenue_usd"].value > 0
    assert "gross_margin_pct" in ratios.metrics

    ttm = compute_ttm_and_quarterly_metrics(quarters)
    assert len(ttm.quarters_included) == 4
    assert ttm.metrics["ttm_revenue_usd"].value > 0

    brk = await sec.resolve_company("BRK.B")
    assert brk.ticker == "BRK-B"
    assert brk.cik == "0001067983"


async def test_live_sec_filing_metadata_for_nvda() -> None:
    settings = get_settings()
    filings = SecFilingTextProvider(
        user_agent=settings.sec_user_agent,
        rate_limit_rps=settings.sec_rate_limit_rps,
    )
    identity, meta = await filings.fetch_recent_filing_metadata(
        "NVDA", forms=("10-K", "10-Q"), limit_per_form={"10-K": 1, "10-Q": 1}
    )
    assert identity.ticker == "NVDA"
    assert {m["form"] for m in meta} == {"10-K", "10-Q"}


async def test_live_fred_risk_free_rate_and_yfinance_risk_pipeline() -> None:
    settings = get_settings()
    fred = FredMacroProvider(api_key=settings.fred_api_key)
    rf = await fred.fetch_risk_free_rate()
    assert 0.0 < rf.rate < 0.20
    if settings.fred_api_key.strip():
        assert rf.is_fallback is False

    market = YFinanceMarketProvider()
    snap = await market.fetch_market_snapshot("NVDA", period="1y")
    spy = await market.fetch_price_bars("SPY", period="1y")
    assert snap.current_price is not None and snap.current_price > 0
    assert len(snap.bars) >= 150
    assert len(spy) >= 150

    risk = compute_risk_metrics(
        ticker="NVDA",
        bars=snap.bars,
        benchmark_bars=spy,
        risk_free_rate=rf.rate,
    )
    assert risk.beta is not None
    assert risk.max_drawdown <= 0.0
    assert risk.annualized_volatility > 0.0

    # Combine with real SEC latest statement to verify live valuation multiples
    sec = SecEdgarProvider(
        user_agent=settings.sec_user_agent,
        rate_limit_rps=settings.sec_rate_limit_rps,
    )
    _, annuals, _ = await sec.fetch_all_statements("NVDA", years=1, quarters=0)
    multiples = compute_valuation_multiples(annuals[-1], snap, risk_free_rate=rf.rate)
    assert multiples["pe_ratio"].value > 0
    assert multiples["enterprise_value_usd"].value > 0
