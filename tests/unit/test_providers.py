"""Offline provider tests using recorded SEC XBRL JSON fixtures and httpx MockTransport."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from finlens.providers.fred import FredMacroProvider
from finlens.providers.sec_edgar import SecEdgarProvider, parse_companyfacts_to_annual_statements

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"


@pytest.mark.unit
def test_sec_companyfacts_parser_prefers_latest_amendment_and_ignores_quarterly() -> None:
    payload = json.loads(
        (FIXTURES_DIR / "nvda_companyfacts_sample.json").read_text(encoding="utf-8")
    )
    statements = parse_companyfacts_to_annual_statements(
        ticker="nvda",
        cik="0001045810",
        payload=payload,
        years=5,
    )

    assert [s.fiscal_year for s in statements] == [2023, 2024, 2025]
    fy25 = statements[-1]
    # Must pick the 10-K/A amended revenue (130.497B), NOT the earlier 10-K (130.4B) or Q4 (39.331B)
    assert fy25.revenue == pytest.approx(130_497_000_000.0)
    assert fy25.free_cash_flow == pytest.approx(60_853_000_000.0)
    assert fy25.source_tags["revenue"] == "Revenues"
    assert fy25.source_tags["total_debt"] == "LongTermDebtNoncurrent"


@pytest.mark.unit
async def test_sec_resolve_company_with_mock_transport() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert "FinLens" in request.headers.get("User-Agent", "")
        return httpx.Response(
            200,
            json={
                "0": {"cik_str": 1045810, "ticker": "NVDA", "title": "NVIDIA CORP"},
                "1": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = SecEdgarProvider(user_agent="FinLens test@example.com", client=client)
        identity = await provider.resolve_company("nvda")
        assert identity.cik == "0001045810"
        assert identity.company_name == "NVIDIA CORP"


@pytest.mark.unit
async def test_fred_provider_returns_live_value_and_clean_fallback() -> None:
    # Without API key -> labeled fallback
    fallback_provider = FredMacroProvider(api_key="")
    fb = await fallback_provider.fetch_risk_free_rate()
    assert fb.is_fallback is True
    assert fb.rate == pytest.approx(0.0425)

    # With API key -> skips '.' holiday entries and returns latest valid decimal yield
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "observations": [
                    {"date": "2025-02-17", "value": "."},
                    {"date": "2025-02-14", "value": "4.47"},
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        live_provider = FredMacroProvider(api_key="dummy_key", client=client)
        quote = await live_provider.fetch_risk_free_rate()
        assert quote.is_fallback is False
        assert quote.rate == pytest.approx(0.0447)
        assert quote.as_of_date.isoformat() == "2025-02-14"
