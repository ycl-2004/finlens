"""Offline provider tests using recorded SEC XBRL JSON fixtures and httpx MockTransport."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import httpx
import pytest

from finlens.domain.schemas import AnnualFinancialStatement
from finlens.providers.fred import FredMacroProvider
from finlens.providers.sec_edgar import (
    SecEdgarProvider,
    _fiscal_period_anchor,
    _infer_fiscal_year_and_quarter,
    parse_companyfacts_to_annual_statements,
    parse_companyfacts_to_quarterly_statements,
)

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
def test_sec_quarterly_parser_rejects_ytd_deaccumulates_cf_and_derives_q4() -> None:
    payload = json.loads(
        (FIXTURES_DIR / "nvda_companyfacts_sample.json").read_text(encoding="utf-8")
    )
    quarters = parse_companyfacts_to_quarterly_statements(
        ticker="nvda",
        cik="0001045810",
        payload=payload,
        quarters=8,
    )

    assert [(q.fiscal_year, q.fiscal_quarter) for q in quarters] == [
        (2025, "Q1"),
        (2025, "Q2"),
        (2025, "Q3"),
        (2025, "Q4"),
    ]
    q1, q2, q3, q4 = quarters
    # Q2 must use standalone 30.04B, NOT the 6M YTD trap (56.084B)
    assert q2.revenue == pytest.approx(30_040_000_000.0)
    # Q2 OCF must be de-accumulated from 6M YTD (29.834B) - Q1 (15.345B) = 14.489B
    assert q2.operating_cash_flow == pytest.approx(14_489_000_000.0)
    # Q3 OCF must be de-accumulated from 9M YTD (47.461B) - 6M YTD (29.834B) = 17.627B
    assert q3.operating_cash_flow == pytest.approx(17_627_000_000.0)
    # Q4 must be derived as FY2025 (130.497B) - (26.044B + 30.040B + 35.082B) = 39.331B
    assert q4.is_derived_q4 is True
    assert q4.revenue == pytest.approx(39_331_000_000.0)
    assert q4.free_cash_flow is not None
    # Sum of all 4 quarters' FCF must exactly equal FY2025 FCF (60.853B)
    total_q_fcf = sum(q.free_cash_flow or 0.0 for q in (q1, q2, q3, q4))
    assert total_q_fcf == pytest.approx(60_853_000_000.0)


@pytest.mark.unit
def test_quarters_of_52_53_week_year_ending_early_january_keep_annual_fiscal_year() -> None:
    # FY2025 of a Saturday-nearest-Dec-31 filer ends 2026-01-03 and is labelled FY2025
    annual = AnnualFinancialStatement(
        ticker="SNA",
        cik="0000091440",
        fiscal_year=2025,
        period_end=date(2026, 1, 3),
        filed_date=date(2026, 2, 12),
    )
    fy_end_month = _fiscal_period_anchor(annual.period_end)[1]
    annual_by_end = {annual.period_end: annual}

    def infer(d: date) -> tuple[int, str]:
        return _infer_fiscal_year_and_quarter(
            d, fy_end_month=fy_end_month, annual_by_end=annual_by_end
        )

    assert infer(date(2025, 3, 29)) == (2025, "Q1")
    assert infer(date(2025, 6, 28)) == (2025, "Q2")
    assert infer(date(2025, 9, 27)) == (2025, "Q3")
    assert infer(date(2026, 1, 3)) == (2025, "Q4")
    assert infer(date(2026, 4, 4)) == (2026, "Q1")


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


@pytest.mark.unit
async def test_market_provider_never_caches_degraded_yfinance_results() -> None:
    from finlens.domain.schemas import MarketSnapshot, PriceBar
    from finlens.providers.market_data import YFinanceMarketProvider

    bar = PriceBar(
        trade_date=date(2026, 1, 2),
        open=1.0,
        high=1.0,
        low=1.0,
        close=1.0,
        adj_close=1.0,
        volume=1,
    )

    class _Flaky(YFinanceMarketProvider):
        def __init__(self) -> None:
            # One attempt per fetch, so each degraded result reaches the caller
            super().__init__(max_attempts=1)
            self.bar_calls = 0
            self.snap_calls = 0

        def _fetch_bars_sync(self, ticker: str, period: str) -> list[PriceBar]:
            self.bar_calls += 1
            return [] if self.bar_calls == 1 else [bar]

        def _fetch_snapshot_sync(self, ticker: str, period: str) -> tuple[MarketSnapshot, bool]:
            self.snap_calls += 1
            snap = MarketSnapshot(ticker="SPY", as_of_date=date(2026, 1, 2), bars=[bar])
            return snap, self.snap_calls > 1

    provider = _Flaky()
    assert await provider.fetch_price_bars("SPY") == []
    assert await provider.fetch_price_bars("SPY") == [bar]
    assert await provider.fetch_price_bars("SPY") == [bar]
    assert provider.bar_calls == 2

    await provider.fetch_market_snapshot("SPY")
    await provider.fetch_market_snapshot("SPY")
    await provider.fetch_market_snapshot("SPY")
    assert provider.snap_calls == 2
    await provider.fetch_market_snapshot("NVDA")
    await provider.fetch_market_snapshot("AMD")
    await provider.invalidate(["nvda"])
    for symbol in ("NVDA", "SPY", "AMD"):
        await provider.fetch_market_snapshot(symbol)
    assert provider.snap_calls == 6  # Both the requested ticker and SPY were fetched afresh.

    from finlens.providers.market_data import _MAX_CACHE_ENTRIES

    for index in range(_MAX_CACHE_ENTRIES):
        await provider.fetch_market_snapshot(f"TEST{index}")
    assert len(provider._snapshot_cache) == len(provider._bars_cache) == _MAX_CACHE_ENTRIES
    assert ("NVDA", "1y") not in provider._snapshot_cache


@pytest.mark.unit
async def test_market_provider_retries_transient_empty_yfinance_results(
    caplog: pytest.LogCaptureFixture,
) -> None:
    from finlens.domain.schemas import MarketSnapshot, PriceBar
    from finlens.providers.market_data import YFinanceMarketProvider

    bar = PriceBar(
        trade_date=date(2026, 1, 2),
        open=1.0,
        high=1.0,
        low=1.0,
        close=1.0,
        adj_close=1.0,
        volume=1,
    )

    class _Flaky(YFinanceMarketProvider):
        def __init__(self, empty_bar_calls: int) -> None:
            super().__init__(max_attempts=3, retry_delay_seconds=0.0)
            self.empty_bar_calls = empty_bar_calls
            self.bar_calls = 0
            self.snap_calls = 0

        def _fetch_bars_sync(self, ticker: str, period: str) -> list[PriceBar]:
            self.bar_calls += 1
            return [] if self.bar_calls <= self.empty_bar_calls else [bar]

        def _fetch_snapshot_sync(self, ticker: str, period: str) -> tuple[MarketSnapshot, bool]:
            self.snap_calls += 1
            snap = MarketSnapshot(ticker="NVDA", as_of_date=date(2026, 1, 2), bars=[bar])
            return snap, self.snap_calls > 1

    recovers = _Flaky(empty_bar_calls=2)
    assert await recovers.fetch_price_bars("SPY") == [bar]
    assert recovers.bar_calls == 3
    await recovers.fetch_market_snapshot("NVDA")
    assert recovers.snap_calls == 2

    gives_up = _Flaky(empty_bar_calls=99)
    with caplog.at_level("WARNING", logger="finlens.providers.market_data"):
        assert await gives_up.fetch_price_bars("SPY") == []
    assert gives_up.bar_calls == 3
    assert "no 1y price history for SPY after 3 attempts" in caplog.text


@pytest.mark.unit
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("nvda", "NVDA"),
        ("  brk.b ", "BRK-B"),
        ("BF.B", "BF-B"),
        ("BRK-B", "BRK-B"),
    ],
)
def test_canonical_ticker_normalizes_case_whitespace_and_share_class(
    raw: str, expected: str
) -> None:
    from finlens.domain.tickers import canonical_ticker

    assert canonical_ticker(raw) == expected


@pytest.mark.unit
async def test_sec_provider_handles_share_class_unknown_ticker_and_blank_ua() -> None:
    with pytest.raises(ValueError, match="User-Agent"):
        SecEdgarProvider(user_agent="   ")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "0": {"cik_str": 1067983, "ticker": "BRK-B", "title": "BERKSHIRE HATHAWAY INC"},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = SecEdgarProvider(user_agent="FinLens test@example.com", client=client)
        identity = await provider.resolve_company("brk.b")
        assert identity.ticker == "BRK-B"
        assert identity.cik == "0001067983"

        with pytest.raises(KeyError, match="not found in SEC EDGAR"):
            await provider.resolve_company("ZZZZZ")


@pytest.mark.unit
async def test_fred_provider_handles_http_error_malformed_payload_and_caching() -> None:
    # HTTP 500 -> clean labeled fallback
    def err_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="upstream error")

    async with httpx.AsyncClient(transport=httpx.MockTransport(err_handler)) as client:
        p = FredMacroProvider(api_key="k", client=client)
        q = await p.fetch_risk_free_rate()
        assert q.is_fallback is True
        assert "http_error" in q.provenance.identifier

    # Only holiday '.' observations -> clean labeled fallback
    def dot_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"observations": [{"date": "2026-01-01", "value": "."}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(dot_handler)) as client:
        p = FredMacroProvider(api_key="k", client=client)
        q = await p.fetch_risk_free_rate()
        assert q.is_fallback is True
        assert "no_valid_observation" in q.provenance.identifier

    # Valid live observation is cached across repeated calls
    calls = {"n": 0}

    def ok_handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(200, json={"observations": [{"date": "2026-02-14", "value": "4.35"}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(ok_handler)) as client:
        p = FredMacroProvider(api_key="k", cache_ttl_seconds=3600, client=client)
        q1 = await p.fetch_risk_free_rate()
        q2 = await p.fetch_risk_free_rate()
        assert q1.rate == pytest.approx(0.0435)
        assert q2.rate == pytest.approx(0.0435)
        assert calls["n"] == 1


@pytest.mark.unit
async def test_sec_filing_text_provider_fetches_cleans_and_truncates_documents() -> None:
    from finlens.providers.sec_filings import SecFilingTextProvider

    with pytest.raises(ValueError, match="User-Agent"):
        SecFilingTextProvider(user_agent="")

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "company_tickers.json" in url:
            return httpx.Response(
                200, json={"0": {"cik_str": 1045810, "ticker": "NVDA", "title": "NVIDIA CORP"}}
            )
        if "submissions/CIK0001045810.json" in url:
            return httpx.Response(
                200,
                json={
                    "filings": {
                        "recent": {
                            "form": ["10-K", "4"],
                            "accessionNumber": ["0001045810-26-000010", "0001045810-26-000011"],
                            "filingDate": ["2026-02-26", "2026-02-27"],
                            "reportDate": ["2026-01-25", ""],
                            "primaryDocument": ["nvda-10k.htm", "f4.xml"],
                        }
                    }
                },
            )
        if "nvda-10k.htm" in url:
            body = (
                "<html><body><script>bad()</script><p>"
                + ("Data center growth. " * 40)
                + "</p></body></html>"
            )
            return httpx.Response(200, text=body)
        raise AssertionError(f"Unexpected URL: {url}")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = SecFilingTextProvider(user_agent="FinLens test@example.com", client=client)
        identity, docs = await provider.fetch_recent_filings(
            "nvda", forms=("10-K",), limit_per_form={"10-K": 1}, max_chars_per_doc=120
        )
        assert identity.cik == "0001045810"
        assert len(docs) == 1
        assert docs[0].filing_type == "10-K"
        assert "bad()" not in docs[0].text
        assert len(docs[0].text) == 120
