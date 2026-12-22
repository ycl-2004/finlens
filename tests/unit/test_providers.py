"""Offline provider tests using recorded SEC XBRL JSON fixtures and httpx MockTransport."""

from __future__ import annotations

import asyncio
import json
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from finlens.domain.ratios import compute_ttm_and_quarterly_metrics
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
            d, fy_end_month=fy_end_month, label_shift=0, annual_by_end=annual_by_end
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
async def test_sec_requests_of_every_thread_share_one_rate_limit() -> None:
    provider = SecEdgarProvider(user_agent="FinLens test@example.com", rate_limit_rps=50)
    passed: list[float] = []

    async def requests() -> None:
        for _ in range(4):
            await provider.throttle()
            passed.append(time.monotonic())

    # A market import runs in its own thread and event loop beside the API
    await asyncio.gather(requests(), requests(), asyncio.to_thread(asyncio.run, requests()))
    assert len(passed) == 12
    assert max(passed) - min(passed) >= 11 / 50 - 0.005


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

    # A 200 that is not the FRED JSON document (proxy page, bare list) -> clean labeled fallback
    for body in ("<html>Service maintenance</html>", "[]"):

        def page_handler(request: httpx.Request, body: str = body) -> httpx.Response:
            return httpx.Response(200, text=body)

        async with httpx.AsyncClient(transport=httpx.MockTransport(page_handler)) as client:
            q = await FredMacroProvider(api_key="k", client=client).fetch_risk_free_rate()
            assert q.is_fallback is True
            assert "malformed_payload" in q.provenance.identifier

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


@pytest.mark.unit
def test_sixteen_week_first_quarter_is_a_standalone_quarter_and_ttm_is_available() -> None:
    # Saturday-nearest-January filer: Q1 runs 16 weeks, Q2 to Q4 run 12 weeks each
    year_start = date(2024, 2, 4)
    quarter_ends = [date(2024, 5, 25), date(2024, 8, 17), date(2024, 11, 9), date(2025, 2, 1)]
    revenue = [40_000e6, 29_000e6, 30_000e6, 36_500e6]

    def fact(start: date, end: date, val: float, form: str, fp: str) -> dict[str, object]:
        return {
            "start": start.isoformat(),
            "end": end.isoformat(),
            "val": val,
            "fy": 2024,
            "fp": fp,
            "form": form,
            "filed": (end + timedelta(days=35)).isoformat(),
        }

    facts = [fact(year_start, quarter_ends[3], sum(revenue), "10-K", "FY")]
    start = year_start
    for i, end in enumerate(quarter_ends[:3]):
        facts.append(fact(start, end, revenue[i], "10-Q", f"Q{i + 1}"))
        if i > 0:  # the year-to-date column printed next to the quarter
            facts.append(fact(year_start, end, sum(revenue[: i + 1]), "10-Q", f"Q{i + 1}"))
        start = end + timedelta(days=1)
    payload = {"facts": {"us-gaap": {"Revenues": {"units": {"USD": facts}}}}}

    assert (quarter_ends[0] - year_start).days == 111
    quarters = parse_companyfacts_to_quarterly_statements(
        ticker="KR", cik="0000056873", payload=payload, quarters=8
    )
    assert [(q.fiscal_quarter, q.revenue) for q in quarters] == [
        ("Q1", 40_000e6),
        ("Q2", 29_000e6),
        ("Q3", 30_000e6),
        ("Q4", 36_500e6),  # FY - (Q1 + Q2 + Q3)
    ]
    ttm = compute_ttm_and_quarterly_metrics(quarters)
    assert ttm.metrics["ttm_revenue_usd"].value == pytest.approx(135_500e6)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("debt_tags", "total", "source"),
    [
        # Both noncurrent-only tags get the current portion added
        (
            {"LongTermDebtNoncurrent": 8_000e6, "LongTermDebtCurrent": 1_000e6},
            9_000e6,
            "LongTermDebtNoncurrent+LongTermDebtCurrent",
        ),
        (
            {"LongTermDebtAndCapitalLeaseObligations": 61_984e6, "LongTermDebtCurrent": 3_152e6},
            65_136e6,
            "LongTermDebtAndCapitalLeaseObligations+LongTermDebtCurrent",
        ),
        (
            {
                "LongTermDebtAndCapitalLeaseObligations": 12_985e6,
                "LongTermDebtAndCapitalLeaseObligationsCurrent": 596e6,
            },
            13_581e6,
            "LongTermDebtAndCapitalLeaseObligations+LongTermDebtAndCapitalLeaseObligationsCurrent",
        ),
        # Both halves with leases, not one with and one without
        (
            {
                "LongTermDebtNoncurrent": 17_170e6,
                "LongTermDebtAndCapitalLeaseObligations": 20_562e6,
                "LongTermDebtAndCapitalLeaseObligationsCurrent": 4_426e6,
            },
            24_988e6,
            "LongTermDebtAndCapitalLeaseObligations+LongTermDebtAndCapitalLeaseObligationsCurrent",
        ),
        # Commercial paper is its own line next to the debt due within a year
        (
            {
                "LongTermDebt": 78_000e6,
                "LongTermDebtNoncurrent": 68_000e6,
                "LongTermDebtCurrent": 10_000e6,
                "CommercialPaper": 2_000e6,
            },
            80_000e6,
            "LongTermDebtNoncurrent+LongTermDebtCurrent+CommercialPaper",
        ),
        # `DebtCurrent` is all debt due within a year
        (
            {
                "LongTermDebtNoncurrent": 42_000e6,
                "LongTermDebtCurrent": 4_000e6,
                "CommercialPaper": 3_000e6,
                "DebtCurrent": 7_000e6,
            },
            49_000e6,
            "LongTermDebtNoncurrent+DebtCurrent",
        ),
        # One balance sheet line filed under two tags counts once
        (
            {
                "LongTermDebtNoncurrent": 2_348e6,
                "LongTermDebtCurrent": 874e6,
                "ShortTermBorrowings": 874e6,
            },
            3_222e6,
            "LongTermDebtNoncurrent+LongTermDebtCurrent",
        ),
        # `LongTermDebt` already includes current maturities: adding them again would double count
        ({"LongTermDebt": 9_000e6, "LongTermDebtCurrent": 1_000e6}, 9_000e6, "LongTermDebt"),
        (
            {"LongTermDebt": 9_000e6, "LongTermDebtCurrent": 1_000e6, "DebtCurrent": 1_500e6},
            9_500e6,
            "LongTermDebt+DebtCurrent-LongTermDebtCurrent",
        ),
        (
            {"LongTermDebt": 9_000e6, "CommercialPaper": 400e6},
            9_400e6,
            "LongTermDebt+CommercialPaper",
        ),
        # Notes due within a year and an unsplit `DebtCurrent` may be inside `LongTermDebt`
        (
            {"LongTermDebt": 9_000e6, "NotesPayableCurrent": 700e6, "DebtCurrent": 700e6},
            9_000e6,
            "LongTermDebt",
        ),
        # A filed total is used as it is when no main long-term tag is
        (
            {
                "LongTermNotesPayable": 122_000e6,
                "LongTermNotesAndLoans": 122_000e6,
                "NotesPayableCurrent": 7_000e6,
                "DebtLongtermAndShorttermCombinedAmount": 129_000e6,
            },
            129_000e6,
            "DebtLongtermAndShorttermCombinedAmount",
        ),
        # A part of the debt never passes for the total
        ({"DebtCurrent": 13_796e6}, None, None),
        ({"ConvertibleDebtNoncurrent": 900e6}, None, None),
    ],
)
def test_total_debt_adds_up_the_balance_sheet_lines(
    debt_tags: dict[str, float], total: float | None, source: str | None
) -> None:
    def fact(val: float, **period: str) -> dict[str, object]:
        return {"val": val, "fy": 2025, "fp": "FY", "form": "10-K", "filed": "2026-02-20", **period}

    gaap = {
        "Revenues": {"units": {"USD": [fact(500e6, start="2025-01-01", end="2025-12-31")]}},
        **{
            tag: {"units": {"USD": [fact(val, end="2025-12-31")]}} for tag, val in debt_tags.items()
        },
    }
    latest = parse_companyfacts_to_annual_statements(
        ticker="ZZZ", cik="0000000001", payload={"facts": {"us-gaap": gaap}}, years=5
    )[-1]
    assert latest.total_debt == total
    assert latest.source_tags.get("total_debt") == source


@pytest.mark.unit
def test_total_debt_takes_every_part_from_one_filing() -> None:
    def balance(val: float, form: str, filed: str, accn: str) -> dict[str, object]:
        return {"val": val, "end": "2025-12-31", "form": form, "filed": filed, "accn": accn}

    annual = ("10-K", "2026-02-20", "a")
    # The next quarter's filing repeats the year-end balance under other tags
    quarterly = ("10-Q", "2026-05-05", "b")
    gaap = {
        "Revenues": _revenue_facts({2025: 100e9}),
        "LongTermDebtNoncurrent": {"units": {"USD": [balance(8e9, *annual)]}},
        "LongTermDebtCurrent": {"units": {"USD": [balance(1e9, *annual)]}},
        "LongTermDebtAndCapitalLeaseObligations": {"units": {"USD": [balance(8e9, *quarterly)]}},
        "DebtCurrent": {"units": {"USD": [balance(1.5e9, *quarterly)]}},
    }
    payload = {"facts": {"us-gaap": gaap}}
    (latest,) = parse_companyfacts_to_annual_statements(
        ticker="ZZZ", cik="0000000001", payload=payload, years=5
    )
    assert latest.total_debt == 9e9
    assert latest.source_tags["total_debt"] == "LongTermDebtNoncurrent+LongTermDebtCurrent"


def _revenue_facts(values: dict[int, float], *, quarterly: bool = False) -> dict[str, object]:
    """One 10-K revenue fact per year and, on request, its first three quarters at 20% each."""
    facts: list[dict[str, object]] = []
    for year, val in values.items():
        facts.append(
            {
                "start": f"{year}-01-01",
                "end": f"{year}-12-31",
                "val": val,
                "fp": "FY",
                "form": "10-K",
                "filed": f"{year + 1}-02-20",
            }
        )
        if quarterly:
            for start, end in (("01-01", "03-31"), ("04-01", "06-30"), ("07-01", "09-30")):
                facts.append(
                    {
                        "start": f"{year}-{start}",
                        "end": f"{year}-{end}",
                        "val": val * 0.2,
                        "fp": "Q",
                        "form": "10-Q",
                        "filed": f"{year}-11-01",
                    }
                )
    return {"units": {"USD": facts}}


_CONTRACT_REVENUE = "RevenueFromContractWithCustomerExcludingAssessedTax"


@pytest.mark.unit
@pytest.mark.parametrize(
    ("contract", "total", "expected"),
    [
        # An insurer: customer contracts are a sliver of the total on the income statement
        ({2024: 2e9, 2025: 2.4e9}, {2024: 70e9, 2025: 77e9}, [70e9, 77e9]),
        # `Revenues` below the contract figure is a component, not the total
        ({2024: 9e8, 2025: 1e9}, {2024: 7e7, 2025: 8e7}, [9e8, 1e9]),
        # A company that stopped filing `Revenues` stays on one basis, or growth would be false
        ({2024: 90e9, 2025: 95e9}, {2024: 100e9}, [90e9, 95e9]),
    ],
)
def test_annual_revenue_is_the_total_when_contract_revenue_is_only_part_of_it(
    contract: dict[int, float], total: dict[int, float], expected: list[float]
) -> None:
    gaap = {_CONTRACT_REVENUE: _revenue_facts(contract), "Revenues": _revenue_facts(total)}
    statements = parse_companyfacts_to_annual_statements(
        ticker="ZZZ", cik="0000000001", payload={"facts": {"us-gaap": gaap}}, years=5
    )
    assert [s.revenue for s in statements] == expected


@pytest.mark.unit
def test_quarterly_revenue_uses_the_same_tag_as_the_annual_total() -> None:
    gaap = {
        _CONTRACT_REVENUE: _revenue_facts({2025: 10e9}, quarterly=True),
        "Revenues": _revenue_facts({2025: 50e9}, quarterly=True),
    }
    quarters = parse_companyfacts_to_quarterly_statements(
        ticker="ZZZ", cik="0000000001", payload={"facts": {"us-gaap": gaap}}, quarters=4
    )
    assert [q.revenue for q in quarters] == pytest.approx([10e9, 10e9, 10e9, 20e9])
    assert {q.source_tags["revenue"] for q in quarters} == {"Revenues", "Revenues(derived_Q4)"}


@pytest.mark.unit
@pytest.mark.parametrize(
    ("contract", "total", "parts", "expected"),
    [
        # `Revenues` before eliminations between segments: costs and profit add up to the other
        (4.7e9, 5.4e9, {"CostsAndExpenses": 4.0e9, "OperatingIncomeLoss": 0.7e9}, 4.7e9),
        # Contract revenue before eliminations: `Revenues` is what the statement adds up to
        (14.9e9, 11.95e9, {"CostsAndExpenses": 7.95e9, "OperatingIncomeLoss": 4.0e9}, 11.95e9),
        (2.75e9, 2.66e9, {"CostOfRevenue": 2.39e9, "GrossProfit": 0.27e9}, 2.66e9),
        # No expense total is filed, so the expense lines are added up
        (
            16.6e9,
            19.0e9,
            {
                "CostOfGoodsAndServicesSold": 9.6e9,
                "DepreciationDepletionAndAmortization": 1.8e9,
                "SellingGeneralAndAdministrativeExpense": 1.8e9,
                "AssetRetirementObligationAccretionExpense": 0.1e9,
                "OperatingIncomeLoss": 3.3e9,
            },
            16.6e9,
        ),
        # Adds up to neither: the larger figure
        (2.4e9, 77e9, {"CostsAndExpenses": 60e9, "OperatingIncomeLoss": 5e9}, 77e9),
    ],
)
def test_revenue_is_the_figure_that_adds_up_with_costs_and_profit(
    contract: float, total: float, parts: dict[str, float], expected: float
) -> None:
    gaap = {
        tag: _revenue_facts({2025: val})
        for tag, val in {_CONTRACT_REVENUE: contract, "Revenues": total, **parts}.items()
    }
    (latest,) = parse_companyfacts_to_annual_statements(
        ticker="ZZZ", cik="0000000001", payload={"facts": {"us-gaap": gaap}}, years=5
    )
    assert latest.revenue == expected


@pytest.mark.unit
def test_gross_profit_is_revenue_minus_cost_in_quarters_as_in_years() -> None:
    gaap = {
        "Revenues": _revenue_facts({2025: 100e9}, quarterly=True),
        "CostOfRevenue": _revenue_facts({2025: 75e9}, quarterly=True),
    }
    quarters = parse_companyfacts_to_quarterly_statements(
        ticker="ZZZ", cik="0000000001", payload={"facts": {"us-gaap": gaap}}, quarters=4
    )
    assert [q.gross_profit for q in quarters] == pytest.approx([5e9, 5e9, 5e9, 10e9])
    assert quarters[0].source_tags["gross_profit"] == "Revenues-CostOfRevenue"
    ttm = compute_ttm_and_quarterly_metrics(quarters)
    assert ttm.metrics["ttm_gross_margin_pct"].value == pytest.approx(25.0)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("goods", "total"),
    [
        (0.05e9, 45e9),  # the goods tag holds a sliver: the margin would read 99.9%
        (45e9, 38e9),  # `CostOfRevenue` before depreciation
    ],
)
def test_cost_of_revenue_is_the_larger_of_two_filed_figures(goods: float, total: float) -> None:
    gaap = {
        "Revenues": _revenue_facts({2025: 67e9}),
        "CostOfGoodsAndServicesSold": _revenue_facts({2025: goods}),
        "CostOfRevenue": _revenue_facts({2025: total}),
    }
    (latest,) = parse_companyfacts_to_annual_statements(
        ticker="ZZZ", cik="0000000001", payload={"facts": {"us-gaap": gaap}}, years=5
    )
    assert latest.cost_of_revenue == 45e9
    assert latest.gross_profit == pytest.approx(22e9)


@pytest.mark.unit
def test_growth_compares_one_tag_when_the_newest_year_drops_contract_revenue() -> None:
    gaap = {
        "RevenueFromContractWithCustomerExcludingAssessedTax": _revenue_facts({2024: 14.1e9}),
        "Revenues": _revenue_facts({2024: 16.4e9, 2025: 17.0e9}),
    }
    statements = parse_companyfacts_to_annual_statements(
        ticker="ZZZ", cik="0000000001", payload={"facts": {"us-gaap": gaap}}, years=5
    )
    assert [s.revenue for s in statements] == [16.4e9, 17.0e9]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("purchases", "expected"),
    [
        # Lilly's only purchase of long-lived assets
        ({"PaymentsToAcquireOtherPropertyPlantAndEquipment": 7.8e9}, 7.8e9),
        # One kind of several is not all of it
        (
            {
                "PaymentsToAcquireOtherPropertyPlantAndEquipment": 0.1e9,
                "PaymentsToAcquireOilAndGasPropertyAndEquipment": 4e9,
            },
            None,
        ),
        # Corning's only one. Landlords file improvements under it and purchases under their own
        ({"PaymentsForCapitalImprovements": 1.3e9}, 1.3e9),
        (
            {
                "PaymentsForCapitalImprovements": 0.3e9,
                "RealEstateInvestmentPropertyNet": 9e9,
            },
            None,
        ),
        (
            {
                "PaymentsToAcquirePropertyPlantAndEquipment": 2e9,
                "PaymentsToAcquireMachineryAndEquipment": 0.5e9,
            },
            2e9,
        ),
    ],
)
def test_one_kind_of_capital_expenditure_counts_only_when_it_is_the_only_one(
    purchases: dict[str, float], expected: float | None
) -> None:
    gaap = {
        "Revenues": _revenue_facts({2025: 50e9}),
        **{tag: _revenue_facts({2025: value}) for tag, value in purchases.items()},
    }
    statements = parse_companyfacts_to_annual_statements(
        ticker="TEST", cik="0000000001", payload={"facts": {"us-gaap": gaap}}
    )
    assert statements[-1].capex == expected


@pytest.mark.unit
def test_a_year_split_by_a_merger_is_no_single_kind_of_capital_expenditure() -> None:
    buyers_part = {"start": "2025-02-08", "end": "2025-12-31", "val": 168e6}  # BALY
    split = {"units": {"USD": [buyers_part | {"form": "10-K", "filed": "2026-02-20"}]}}
    gaap = {
        "Revenues": _revenue_facts({2025: 2.5e9}),
        "PaymentsForCapitalImprovements": _revenue_facts({2025: 161e6}),
        "PaymentsToAcquirePropertyPlantAndEquipment": split,
    }
    statements = parse_companyfacts_to_annual_statements(
        ticker="TEST", cik="0000000001", payload={"facts": {"us-gaap": gaap}}
    )
    assert statements[-1].capex is None


def _annuals(**tags: float) -> list[AnnualFinancialStatement]:
    """The statements of a company whose 10-K for 2025 files these flows, on 100 of revenue."""
    gaap = {tag: _revenue_facts({2025: val}) for tag, val in {"Revenues": 100.0, **tags}.items()}
    return parse_companyfacts_to_annual_statements(
        ticker="ZZZ", cik="0000000001", payload={"facts": {"us-gaap": gaap}}
    )


@pytest.mark.unit
@pytest.mark.parametrize(
    ("tags", "expected", "source"),
    [
        ({"Depreciation": 5.0}, 5.0, "Depreciation"),
        # Depreciation of property is one of several combined tags, CRM
        (
            {"DepreciationDepletionAndAmortization": 1.2, "DepreciationAndAmortization": 3.6},
            3.6,
            "DepreciationAndAmortization",
        ),
        # Amortization of acquired intangibles is filed apart, AVGO
        (
            {"Depreciation": 0.7, "AmortizationOfIntangibleAssets": 8.1},
            8.8,
            "Depreciation+AmortizationOfIntangibleAssets",
        ),
        # A combined tag holds the rest beside depreciation, ACN
        (
            {
                "OtherDepreciationAndAmortization": 0.1,
                "Depreciation": 5.8,
                "AmortizationOfIntangibleAssets": 6.6,
            },
            12.4,
            "Depreciation+AmortizationOfIntangibleAssets",
        ),
        # The combined tag is too small to contain it, AMD
        (
            {"DepreciationDepletionAndAmortization": 0.75, "AmortizationOfIntangibleAssets": 2.25},
            3.0,
            "DepreciationDepletionAndAmortization+AmortizationOfIntangibleAssets",
        ),
        (
            {"DepreciationDepletionAndAmortization": 9.0, "AmortizationOfIntangibleAssets": 2.0},
            9.0,
            "DepreciationDepletionAndAmortization",
        ),
        # Filed in the wrong scale: more than all assets, EDSA
        (
            {"Depreciation": 0.2, "AmortizationOfIntangibleAssets": 101_172.0, "Assets": 50.0},
            0.2,
            "Depreciation",
        ),
        ({"AmortizationOfIntangibleAssets": 2.0}, None, None),
    ],
)
def test_depreciation_and_amortization_is_the_whole_figure(
    tags: dict[str, float], expected: float | None, source: str | None
) -> None:
    latest = _annuals(**tags)[-1]
    assert latest.depreciation_and_amortization == (expected and pytest.approx(expected))
    assert latest.source_tags.get("depreciation_and_amortization") == source


@pytest.mark.unit
@pytest.mark.parametrize(
    ("tags", "expected"),
    [
        ({"MarketableSecuritiesCurrent": 5.0}, 15.0),
        ({"DebtSecuritiesCurrent": 5.0, "AssetsCurrent": 40.0}, 15.0),  # NVDA's quarters
        ({"DebtSecuritiesCurrent": 5.0}, 10.0),  # an insurer's bonds, HMN
    ],
)
def test_cash_takes_in_securities_only_where_they_are_current(
    tags: dict[str, float], expected: float
) -> None:
    latest = _annuals(CashAndCashEquivalentsAtCarryingValue=10.0, **tags)[-1]
    assert latest.cash_and_equivalents == expected


@pytest.mark.unit
def test_banks_report_revenue_net_of_interest_expense() -> None:
    gaap = {"RevenuesNetOfInterestExpense": _revenue_facts({2025: 58.0})}
    (latest,) = parse_companyfacts_to_annual_statements(
        ticker="GS", cik="0000000001", payload={"facts": {"us-gaap": gaap}}
    )
    assert latest.revenue == 58.0


@pytest.mark.unit
@pytest.mark.parametrize(
    ("ends", "labels", "expected"),
    [
        # HD: the year ended 2026-02-01 is its fiscal 2025
        (("2025-02-02", "2026-02-01"), (2024, 2025), [2024, 2025]),
        # NVDA: the year ended 2026-01-25 is its fiscal 2026
        (("2025-01-26", "2026-01-25"), (2025, 2026), [2025, 2026]),
    ],
)
def test_a_year_that_ends_in_january_has_the_number_the_company_gives_it(
    ends: tuple[str, str], labels: tuple[int, int], expected: list[int]
) -> None:
    facts = [
        {
            "start": (date.fromisoformat(end) - timedelta(days=363)).isoformat(),
            "end": end,
            "val": 100.0,
            "fy": label,
            "fp": "FY",
            "form": "10-K",
            "filed": f"{end[:4]}-03-20",
        }
        for end, label in zip(ends, labels, strict=True)
    ]
    quarter = {
        "start": "2026-02-02",
        "end": "2026-05-03",
        "val": 30.0,
        "fy": labels[-1] + 1,
        "fp": "Q1",
        "form": "10-Q",
        "filed": "2026-05-26",
    }
    # The label of a year stands in the first 10-K that reports its balance sheet date
    gaap = {"Revenues": {"units": {"USD": [*facts, quarter]}}, "Assets": {"units": {"USD": facts}}}
    payload = {"facts": {"us-gaap": gaap}}
    annuals = parse_companyfacts_to_annual_statements(
        ticker="ZZZ", cik="0000000001", payload=payload
    )
    assert [s.fiscal_year for s in annuals] == expected
    (first,) = parse_companyfacts_to_quarterly_statements(
        ticker="ZZZ", cik="0000000001", payload=payload, annual_statements=annuals
    )
    assert (first.fiscal_year, first.fiscal_quarter) == (expected[-1] + 1, "Q1")


@pytest.mark.unit
@pytest.mark.parametrize(
    ("annual_labels", "quarter_lag", "newest"),
    [
        ((2022, 2023, 2023, 2024, 2026), 0, 2026),  # CRWD: divided, and its 10-Qs say 2026
        ((2021, 2022, 2023, 2023, 2023), 1, 2025),  # CNM: divided, and its 10-Qs say 2025
        ((2021, 2022, 2023, 2024, 2026), 0, 2025),  # DLTH: one wrong label, and wrong 10-Qs
        ((2022, 2023, 2024, 2025, 2026), 1, 2026),  # CRVL: only its 10-Qs are behind
    ],
)
def test_divided_labels_of_the_annual_reports_are_settled_by_the_quarterly_ones(
    annual_labels: tuple[int, ...], quarter_lag: int, newest: int
) -> None:
    def assets(end: str, form: str, label: int, filed: str) -> dict[str, Any]:
        return {"end": end, "val": 100.0, "fy": label, "form": form, "filed": filed}

    years = range(2022, 2027)
    facts = [
        assets(f"{year}-01-31", "10-K", label, f"{year}-03-20")
        for year, label in zip(years, annual_labels, strict=True)
    ] + [
        assets(f"{year - 1}-{end}", "10-Q", year - quarter_lag, f"{year - 1}-{filed}")
        for year in years
        for end, filed in (("04-30", "06-01"), ("07-31", "09-01"), ("10-31", "12-01"))
    ]
    revenue = [
        {
            **assets(f"{year}-01-31", "10-K", year, f"{year}-03-20"),
            "start": f"{year - 1}-02-01",
            "fp": "FY",
        }
        for year in years
    ]
    gaap = {"Assets": {"units": {"USD": facts}}, "Revenues": {"units": {"USD": revenue}}}
    annuals = parse_companyfacts_to_annual_statements(
        ticker="ZZZ", cik="0000000001", payload={"facts": {"us-gaap": gaap}}
    )
    assert annuals[-1].fiscal_year == newest


@pytest.mark.unit
def test_quarterly_extended_flows_and_instant_balances() -> None:
    import copy

    payload = json.loads((FIXTURES_DIR / "nvda_companyfacts_sample.json").read_text())
    tags = payload["facts"]["us-gaap"]
    for name in ("ResearchAndDevelopmentExpense", "ShareBasedCompensation"):
        tags[name] = copy.deepcopy(tags["NetCashProvidedByUsedInOperatingActivities"])
    for name, value in (
        ("LongTermDebtNoncurrent", 80),
        ("LongTermDebtCurrent", 7),
        ("Liabilities", 201),
        ("CashAndCashEquivalentsAtCarryingValue", 60),
        ("ShortTermInvestments", 35),
    ):
        tags.setdefault(name, {"units": {"USD": []}})["units"]["USD"].append(
            {"end": "2024-07-28", "val": value, "form": "10-Q", "filed": "2024-08-28"}
        )
    rows = parse_companyfacts_to_quarterly_statements(
        ticker="NVDA", cik="0001045810", payload=payload
    )
    assert rows[1].share_based_compensation == 14_489_000_000
    assert rows[2].rd_expense == 17_627_000_000
    assert rows[1].total_debt == 87 and rows[1].total_liabilities == 201
    assert rows[1].cash_and_equivalents == 95
    assert rows[0].total_debt is None
    assert rows[-1].total_debt == 8_463_000_000
    assert rows[-1].rd_expense == 64_089_000_000 - 47_461_000_000
    assert "derived_Q4" in rows[-1].source_tags["share_based_compensation"]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("info", "price", "day"),
    [
        # 21 Dec, 16:00 in New York, while the last daily bar is of the 18th
        ({"currentPrice": 290.16, "regularMarketTime": 1797886800}, 290.16, date(2026, 12, 21)),
        # 21 Dec, 21:30 in New York is already the 22nd in UTC
        ({"currentPrice": 290.16, "regularMarketTime": 1797906600}, 290.16, date(2026, 12, 21)),
        ({"currentPrice": 290.16}, 290.16, date(2026, 12, 18)),
        ({"regularMarketTime": 1797886800}, 282.49, date(2026, 12, 18)),  # the bar's own price
    ],
)
async def test_a_quote_has_its_own_date_and_counts_every_share_class(
    monkeypatch: pytest.MonkeyPatch, info: dict[str, object], price: float, day: date
) -> None:
    import pandas as pd

    from finlens.providers.market_data import YFinanceMarketProvider

    class Quote:
        def __init__(self, symbol: str) -> None:
            self.info = {
                "exchangeTimezoneName": "America/New_York",
                "sharesOutstanding": 5.888e9,  # class A alone
                "impliedSharesOutstanding": 12.294e9,
                **info,
            }

        def history(self, *, period: str, auto_adjust: bool) -> pd.DataFrame:
            row = dict.fromkeys(("Open", "High", "Low", "Close", "Adj Close"), 282.49)
            return pd.DataFrame([{**row, "Volume": 10}], index=pd.to_datetime(["2026-12-18"]))

    monkeypatch.setattr("finlens.providers.market_data.yf.Ticker", Quote)
    snapshot = await YFinanceMarketProvider().fetch_market_snapshot("GOOGL")
    assert (snapshot.current_price, snapshot.as_of_date) == (price, day)
    assert snapshot.shares_outstanding == 12.294e9
