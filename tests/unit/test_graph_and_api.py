"""Offline end-to-end tests for parallel LangGraph self-correction loop and FastAPI REST/SSE API."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from finlens.agents.graph import FinLensOrchestrator
from finlens.agents.llm_client import ModelTier, OpenAICompatLLMClient, ReplayLLMClient
from finlens.api.app import api_contract, create_app
from finlens.api.archive import ReportRun
from finlens.api.deps import AppRuntime, serialize_run_state
from finlens.config import Settings
from finlens.domain.history import RefreshRejectedError, RunPage, RunQuery
from finlens.domain.schemas import (
    AnnualFinancialStatement,
    CompanyIdentity,
    EquityResearchReport,
    FilingChunk,
    MarketSnapshot,
    MetricValue,
    PriceBar,
    Provenance,
    QuarterlyFinancialStatement,
    RiskFreeRateQuote,
)
from finlens.rag.embeddings import DeterministicHashEmbedder
from finlens.rag.retriever import HybridFilingRetriever


class _FakeSecProvider:
    async def resolve_company(self, ticker: str) -> CompanyIdentity:
        return CompanyIdentity(ticker=ticker.upper(), cik="0001045810", company_name="NVIDIA CORP")

    async def fetch_all_statements(
        self, ticker: str, *, years: int = 5, quarters: int = 8
    ) -> tuple[
        CompanyIdentity,
        list[AnnualFinancialStatement],
        list[QuarterlyFinancialStatement],
    ]:
        identity = await self.resolve_company(ticker)
        annual = [
            AnnualFinancialStatement(
                ticker=identity.ticker,
                cik=identity.cik,
                fiscal_year=2025,
                period_end=date(2025, 1, 26),
                filed_date=date(2025, 2, 26),
                revenue=130_497_000_000.0,
                gross_profit=97_858_000_000.0,
                operating_income=81_453_000_000.0,
                net_income=72_880_000_000.0,
                operating_cash_flow=64_089_000_000.0,
                capex=3_236_000_000.0,
                free_cash_flow=60_853_000_000.0,
                total_assets=111_601_000_000.0,
                shareholders_equity=79_327_000_000.0,
                cash_and_equivalents=8_589_000_000.0,
                total_debt=8_463_000_000.0,
                diluted_shares=24_804_000_000.0,
                source_tags={"revenue": "Revenues", "net_income": "NetIncomeLoss"},
            )
        ]
        return identity, annual, []


class _FakeMarketProvider:
    def _bars(self, scale: float = 1.0) -> list[PriceBar]:
        start = date(2025, 1, 2)
        closes = [100.0, 102.0, 99.0, 104.0, 103.0, 107.0, 105.0, 110.0, 108.0, 112.0]
        return [
            PriceBar(
                trade_date=start + timedelta(days=i),
                open=c * scale,
                high=c * scale,
                low=c * scale,
                close=c * scale,
                adj_close=c * scale,
                volume=1_000_000,
            )
            for i, c in enumerate(closes)
        ]

    async def fetch_price_bars(self, ticker: str, *, period: str = "1y") -> list[PriceBar]:
        return self._bars(scale=1.0 if ticker == "SPY" else 1.2)

    async def fetch_market_snapshot(self, ticker: str, *, period: str = "1y") -> MarketSnapshot:
        bars = self._bars(scale=1.2)
        return MarketSnapshot(
            ticker=ticker.upper(),
            as_of_date=bars[-1].trade_date,
            current_price=134.4,
            market_cap=3_300_000_000_000.0,
            shares_outstanding=24_804_000_000.0,
            bars=bars,
        )


class _FakeMacroProvider:
    async def fetch_risk_free_rate(self) -> RiskFreeRateQuote:
        return RiskFreeRateQuote(
            series_id="DGS10",
            rate=0.045,
            as_of_date=date(2025, 2, 14),
            is_fallback=False,
            provenance=Provenance(
                source="fred",
                identifier="fred:DGS10:2025-02-14",
                as_of_date=date(2025, 2, 14),
            ),
        )


def _seeded_retriever() -> HybridFilingRetriever:
    retriever = HybridFilingRetriever(embedder=DeterministicHashEmbedder(dimension=64))
    retriever.index_chunks(
        [
            FilingChunk(
                chunk_id="NVDA:10-K:2025-02-26:Item1A:000",
                ticker="NVDA",
                cik="0001045810",
                filing_type="10-K",
                filing_date=date(2025, 2, 26),
                section="Item1A",
                chunk_index=0,
                content="Supply chain concentration at TSMC and export controls pose material risks.",
                token_count=20,
            )
        ]
    )
    return retriever


@pytest.mark.unit
async def test_langgraph_parallel_fanout_and_verifier_self_correction_loop() -> None:
    synth_attempts = {"count": 0}

    def responder(node_name: str, tier: ModelTier, user_prompt: str) -> str:
        if node_name == "planner":
            return json.dumps(
                {
                    "mode": "single_stock",
                    "tickers": ["NVDA"],
                    "focus_questions": ["Analyze NVDA revenue and risks"],
                    "rag_queries": ["TSMC supply chain export controls risk"],
                }
            )
        if node_name == "synthesizer":
            synth_attempts["count"] += 1
            if synth_attempts["count"] == 1:
                # Attempt 1: deliberately inject +5% numeric hallucination AND fake chunk_id
                return json.dumps(
                    {
                        "executive_summary": "NVDA generated $137.02B in FY2025 revenue.",
                        "report_markdown": "## Summary\nRevenue was $137.02B [FAKE:000].",
                        "numeric_claims": [
                            {
                                "claim_text": "Revenue $137.02B",
                                "metric_name": "revenue_usd",
                                "reported_value": 137.02,
                                "unit": "USD_B",
                                "source_metric_id": "NVDA:revenue_usd",
                            }
                        ],
                        "citation_claims": [
                            {
                                "statement": "Export control risks",
                                "chunk_id": "FAKE:000",
                            }
                        ],
                    }
                )
            # Attempt 2: must see Verifier feedback and self-correct to exact verified numbers
            assert "VERIFIER REVISION FEEDBACK" in user_prompt
            return json.dumps(
                {
                    "executive_summary": "NVDA generated $130.50B in FY2025 revenue.",
                    "report_markdown": "## Summary\nRevenue was $130.50B [NVDA:10-K:2025-02-26:Item1A:000].",
                    "numeric_claims": [
                        {
                            "claim_text": "Revenue $130.50B",
                            "metric_name": "revenue_usd",
                            "reported_value": 130.497,
                            "unit": "USD_B",
                            "source_metric_id": "NVDA:revenue_usd",
                        }
                    ],
                    "citation_claims": [
                        {
                            "statement": "TSMC supply chain and export control risks",
                            "chunk_id": "NVDA:10-K:2025-02-26:Item1A:000",
                        }
                    ],
                }
            )
        raise AssertionError(f"Unexpected node: {node_name}")

    llm = ReplayLLMClient(responder)
    orch = FinLensOrchestrator(
        llm_client=llm,
        sec_provider=_FakeSecProvider(),
        market_provider=_FakeMarketProvider(),
        macro_provider=_FakeMacroProvider(),
        retriever=_seeded_retriever(),
    )

    state = await orch.run(query="Analyze NVDA", tickers=["NVDA"], mode="single_stock")
    report = state["final_report"]
    assert report.verification.status == "verified"
    assert report.revision_count == 1
    assert synth_attempts["count"] == 2

    node_names = [ev.node for ev in state["trace_events"]]
    assert "planner" in node_names
    assert "fundamentals" in node_names
    assert "filing_rag" in node_names
    assert "quant_risk" in node_names
    assert node_names.count("synthesizer") == 2
    assert node_names.count("verifier") == 2


@pytest.mark.unit
async def test_a_raw_dollar_claim_called_billions_needs_no_revision() -> None:
    def responder(node_name: str, tier: ModelTier, user_prompt: str) -> str:
        if node_name == "planner":
            return json.dumps(
                {
                    "mode": "single_stock",
                    "tickers": ["NVDA"],
                    "focus_questions": ["Analyze NVDA revenue"],
                    "rag_queries": ["TSMC supply chain export controls risk"],
                }
            )
        assert node_name == "synthesizer"
        return json.dumps(
            {
                "executive_summary": "NVDA generated $130.50B in FY2025 revenue.",
                "report_markdown": "## Summary\nRevenue was $130.50B [NVDA:10-K:2025-02-26:Item1A:000].",
                "numeric_claims": [
                    {
                        "claim_text": "Revenue $130.50B",
                        "metric_name": "revenue_usd",
                        "reported_value": 130_497_000_000.0,  # the ledger's raw dollars
                        "unit": "USD_B",
                        "source_metric_id": "NVDA:revenue_usd",
                    }
                ],
                "citation_claims": [
                    {
                        "statement": "TSMC supply chain and export control risks",
                        "chunk_id": "NVDA:10-K:2025-02-26:Item1A:000",
                    }
                ],
            }
        )

    orch = FinLensOrchestrator(
        llm_client=ReplayLLMClient(responder),
        sec_provider=_FakeSecProvider(),
        market_provider=_FakeMarketProvider(),
        macro_provider=_FakeMacroProvider(),
        retriever=_seeded_retriever(),
    )

    state = await orch.run(query="Analyze NVDA", tickers=["NVDA"], mode="single_stock")
    report = state["final_report"]
    assert report.verification.status == "verified"
    assert report.revision_count == 0
    assert [(c.reported_value, c.unit) for c in report.numeric_claims] == [
        (130_497_000_000.0, "USD")
    ]
    drafted = next(ev for ev in state["trace_events"] if ev.node == "synthesizer")
    assert drafted.details["claims_relabelled_usd"] == 1


@pytest.mark.unit
def test_fastapi_analyze_sse_stream_and_llmops_metrics() -> None:
    def responder(node_name: str, tier: ModelTier, user_prompt: str) -> str:
        if node_name == "planner":
            return json.dumps(
                {
                    "mode": "single_stock",
                    "tickers": ["NVDA"],
                    "focus_questions": ["Revenue"],
                    "rag_queries": ["TSMC export controls"],
                }
            )
        return json.dumps(
            {
                "executive_summary": "NVDA FY2025 revenue reached $130.50B.",
                "report_markdown": "## NVDA\nVerified $130.50B [NVDA:10-K:2025-02-26:Item1A:000].",
                "numeric_claims": [
                    {
                        "claim_text": "Revenue $130.50B",
                        "metric_name": "revenue_usd",
                        "reported_value": 130.497,
                        "unit": "USD_B",
                        "source_metric_id": "NVDA:revenue_usd",
                    }
                ],
                "citation_claims": [
                    {
                        "statement": "Export control risks",
                        "chunk_id": "NVDA:10-K:2025-02-26:Item1A:000",
                    }
                ],
            }
        )

    llm = ReplayLLMClient(responder)
    orch = FinLensOrchestrator(
        llm_client=llm,
        sec_provider=_FakeSecProvider(),
        market_provider=_FakeMarketProvider(),
        macro_provider=_FakeMacroProvider(),
        retriever=_seeded_retriever(),
    )
    runtime = AppRuntime(settings=Settings(), orchestrator=orch, llm_client=llm, llmops_repo=None)
    app = create_app(runtime=runtime)
    client = TestClient(app, base_url="http://localhost")

    assert client.get("/health").status_code == 200

    resp = client.post("/api/analyze", json={"ticker": "NVDA"})
    assert resp.status_code == 200
    body = resp.json()
    run_id = body["run_id"]
    assert body["report"]["verification"]["status"] == "verified"
    assert "NVDA" in body["dcf_results"]

    # Stream trace via SSE
    sse_resp = client.get(f"/api/runs/{run_id}/stream")
    assert sse_resp.status_code == 200
    assert "event: trace" in sse_resp.text
    assert "event: report" in sse_resp.text
    assert "event: done" in sse_resp.text

    # LLMOps metrics reflect replayed calls
    m_resp = client.get("/api/llmops/metrics")
    assert m_resp.status_code == 200
    assert m_resp.json()["summary"]["total_calls"] >= 2

    # Run history list + Live SSE stream + Instant DCF recomputation
    runs_resp = client.get("/api/runs")
    assert runs_resp.status_code == 200
    assert any(r["run_id"] == run_id for r in runs_resp.json())

    live_sse = client.post("/api/analyze/stream", json={"ticker": "NVDA"})
    assert live_sse.status_code == 200
    assert "event: started" in live_sse.text
    assert "event: trace" in live_sse.text
    assert "event: result" in live_sse.text
    assert "event: done" in live_sse.text

    dcf_resp = client.post(
        "/api/valuation/dcf",
        json={
            "ticker": "NVDA",
            "as_of_date": "2026-01-25",
            "base_fcf": 96_000_000_000.0,
            "fcf_growth_rate": 0.12,
            "wacc": 0.10,
            "terminal_growth_rate": 0.025,
            "projection_years": 5,
            "cash_and_equivalents": 40_000_000_000.0,
            "total_debt": 8_500_000_000.0,
            "diluted_shares": 24_800_000_000.0,
            "current_price": 130.0,
        },
    )
    assert dcf_resp.status_code == 200
    assert len(dcf_resp.json()["sensitivity_grid"]) == 25


@pytest.mark.unit
async def test_planner_canonicalizes_share_class_tickers() -> None:
    from finlens.agents.nodes.planner import run_planner_node
    from finlens.domain.schemas import AnalysisPlan

    def responder(node_name: str, tier: ModelTier, user_prompt: str) -> str:
        return json.dumps(
            {
                "mode": "peer_compare",
                "tickers": ["brk.b", "BRK-B", "BF.B"],
                "focus_questions": [],
                "rag_queries": [],
            }
        )

    out = await run_planner_node(
        {"run_id": "r1", "query": "Compare BRK.B and BF.B"},
        llm_client=ReplayLLMClient(responder),
    )
    plan = out["plan"]
    assert isinstance(plan, AnalysisPlan)
    assert plan.tickers == ["BRK-B", "BF-B"]


@pytest.mark.unit
async def test_failed_revision_keeps_previous_draft_and_flags_it() -> None:
    def responder(node_name: str, tier: ModelTier, user_prompt: str) -> str:
        if node_name == "planner":
            return json.dumps(
                {
                    "mode": "single_stock",
                    "tickers": ["NVDA"],
                    "focus_questions": [],
                    "rag_queries": ["TSMC supply chain export controls risk"],
                }
            )
        if "VERIFIER REVISION FEEDBACK" in user_prompt:
            raise RuntimeError("strong-tier timeout")
        return json.dumps(
            {
                "executive_summary": "NVDA generated $137.02B in FY2025 revenue.",
                "report_markdown": "## Summary\nRevenue was $137.02B.",
                "numeric_claims": [
                    {
                        "claim_text": "Revenue $137.02B",
                        "metric_name": "revenue_usd",
                        "reported_value": 137.02,
                        "unit": "USD_B",
                        "source_metric_id": "NVDA:revenue_usd",
                    }
                ],
                "citation_claims": [],
            }
        )

    orch = FinLensOrchestrator(
        llm_client=ReplayLLMClient(responder),
        sec_provider=_FakeSecProvider(),
        market_provider=_FakeMarketProvider(),
        macro_provider=_FakeMacroProvider(),
        retriever=_seeded_retriever(),
    )
    state = await orch.run(query="Analyze NVDA", tickers=["NVDA"], mode="single_stock")
    report = state["final_report"]
    assert report.verification.status == "flagged"
    assert report.executive_summary == "NVDA generated $137.02B in FY2025 revenue."
    assert any("strong-tier timeout" in e for e in state["errors"])


class _TokenCappedChat:
    """Fake OpenAI chat endpoint: thinking burns the whole budget, otherwise ~3 chars/token."""

    def __init__(self, answer: str) -> None:
        self.answer = answer
        self.calls: list[dict[str, Any]] = []
        self.completions = self

    async def create(self, **kwargs: Any) -> SimpleNamespace:
        self.calls.append(kwargs)
        thinking = kwargs.get("extra_body", {}).get("thinking", {}).get("type") == "enabled"
        content = "" if thinking else self.answer[: kwargs["max_tokens"] * 3]
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
            usage=SimpleNamespace(prompt_tokens=10, completion_tokens=kwargs["max_tokens"]),
        )


class _LongMemo(BaseModel):
    items: list[str]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_json_retry_without_thinking_recovers_a_memo_longer_than_4096_tokens() -> None:
    settings = Settings().model_copy(
        update={
            "llm_base_url": "https://api.deepseek.com/v1",
            "llm_strong_reasoning_effort": "high",
        }
    )
    client = OpenAICompatLLMClient(settings=settings, llmops_repo=None)
    answer = json.dumps({"items": ["x" * 50] * 350})  # ~19k chars, more than 4096 * 3
    chat = _TokenCappedChat(answer)
    client._client = cast(Any, SimpleNamespace(chat=chat))

    memo = await client.complete_json(
        run_id="r",
        node_name="synthesizer",
        tier="strong",
        system_prompt="s",
        user_prompt="u",
        response_model=_LongMemo,
    )

    assert len(memo.items) == 350
    assert [c["extra_body"]["thinking"]["type"] for c in chat.calls] == ["enabled", "disabled"]


class _LongHistoryMarketProvider(_FakeMarketProvider):
    """30 trading days, enough for a beta vs SPY (the base fake has 10)."""

    def _bars(self, scale: float = 1.0) -> list[PriceBar]:
        start = date(2025, 1, 2)
        closes = [100.0 + (i % 5) * 1.5 + i * 0.4 for i in range(30)]
        return [
            PriceBar(
                trade_date=start + timedelta(days=i),
                open=c * scale,
                high=c * scale,
                low=c * scale,
                close=c * scale,
                adj_close=c * scale,
                volume=1_000_000,
            )
            for i, c in enumerate(closes)
        ]


@pytest.mark.unit
async def test_fundamentals_wacc_discloses_default_beta_when_spy_missing() -> None:
    from finlens.agents.nodes.fundamentals import _analyze_one_ticker_fundamentals

    market = _LongHistoryMarketProvider()
    spy = await market.fetch_price_bars("SPY")

    with_spy, _, seed_with_spy, _, notes_with_spy = await _analyze_one_ticker_fundamentals(
        "NVDA",
        sec_provider=_FakeSecProvider(),
        market_provider=market,
        macro_provider=_FakeMacroProvider(),
        spy_bars=list(spy),
    )
    assert with_spy["NVDA:dcf_wacc_pct"].provenance.formula == (
        "rf + blume_beta * 0.05 (clamped 7%-14.5%)"
    )
    assert "default beta" not in notes_with_spy
    assert "default beta" not in str(seed_with_spy.notes)

    without_spy, _, seed_without_spy, _, notes_without_spy = await _analyze_one_ticker_fundamentals(
        "NVDA",
        sec_provider=_FakeSecProvider(),
        market_provider=market,
        macro_provider=_FakeMacroProvider(),
        spy_bars=[],
    )
    wacc = without_spy["NVDA:dcf_wacc_pct"]
    assert wacc.value == pytest.approx(10.0)  # 4.5% + 1.1 * 5%
    assert wacc.provenance.formula is not None
    assert "default beta" in wacc.provenance.formula
    assert "default beta of 1.1" in notes_without_spy
    assert "default beta of 1.1" in str(seed_without_spy.notes)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("has_annuals", "quarter_end", "charted"),
    [
        (False, None, 0),  # XOM: the quote stands without a statement
        (True, date(2024, 9, 30), 0),  # quarters that stop before the latest 10-K
        (True, date(2025, 4, 27), 1),
    ],
)
async def test_a_company_page_shows_the_quote_and_only_current_quarters(
    has_annuals: bool, quarter_end: date | None, charted: int
) -> None:
    from finlens.agents.nodes.fundamentals import _analyze_one_ticker_fundamentals

    class _Sec(_FakeSecProvider):
        async def fetch_all_statements(
            self, ticker: str, *, years: int = 5, quarters: int = 8
        ) -> tuple[
            CompanyIdentity, list[AnnualFinancialStatement], list[QuarterlyFinancialStatement]
        ]:
            identity, annuals, rows = await super().fetch_all_statements(ticker)
            if quarter_end:
                quarter = QuarterlyFinancialStatement(
                    ticker="NVDA",
                    cik=identity.cik,
                    fiscal_year=2026,
                    fiscal_quarter="Q1",
                    period_end=quarter_end,
                    filed_date=quarter_end,
                    revenue=44e9,
                )
                rows = [quarter]
            return identity, annuals if has_annuals else [], rows

    metrics, _, _, history, _ = await _analyze_one_ticker_fundamentals(
        "NVDA",
        sec_provider=_Sec(),
        market_provider=_FakeMarketProvider(),
        macro_provider=_FakeMacroProvider(),
        spy_bars=[],
    )
    assert metrics["NVDA:current_price_usd"].value == 134.4
    assert metrics["NVDA:market_cap_usd"].value == 3_300_000_000_000.0
    assert len(history.quarterly) == charted


class _FakeRunRepo:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.saved: dict[str, dict[str, Any]] = {}

    def _check(self) -> None:
        if self.fail:
            raise ConnectionError("database unreachable")

    def save(self, payload: dict[str, Any], *, only_if_missing: bool = False) -> None:
        self._check()
        if not only_if_missing or payload["run_id"] not in self.saved:
            self.saved[payload["run_id"]] = payload

    def page(self, query: RunQuery) -> RunPage:
        self._check()
        from finlens.storage.run_repo import summarize_run

        rows = [summarize_run(p) for p in reversed(self.saved.values())]
        return RunPage(rows[query.offset : query.offset + query.limit], len(rows), "postgres")

    def get(self, run_id: str) -> dict[str, Any] | None:
        self._check()
        return self.saved.get(run_id)


def _run_payload(run_id: str) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "created_at": "2026-12-10T21:00:00+00:00",
        "query": "q",
        "plan": {"mode": "peer_compare", "tickers": ["NVDA", "AMD"]},
        "report": None,
        "trace_events": [{"node": "planner", "status": "completed"}],
    }


def _saved_report(status: str = "verified") -> dict[str, Any]:
    return {
        "run_id": "r1",
        "mode": "peer_compare",
        "tickers": ["NVDA", "AMD"],
        "as_of_date": "2026-12-10",
        "executive_summary": "Summary",
        "report_markdown": "memo",
        "verification": {"status": status, "numeric_pass_rate": 1.0, "citation_pass_rate": 1.0},
    }


def _bare_runtime(run_repo: object | None) -> AppRuntime:
    llm = ReplayLLMClient(lambda *_: "{}")
    return AppRuntime(
        settings=Settings(),
        orchestrator=cast(FinLensOrchestrator, SimpleNamespace()),
        llm_client=llm,
        run_repo=cast(Any, run_repo),
    )


@pytest.mark.unit
@pytest.mark.parametrize(
    ("host", "extra_hosts", "status"),
    [
        ("localhost:8000", (), 200),
        ("127.0.0.1:8000", (), 200),
        ("[::1]:8000", (), 200),
        # A page on another domain that resolves to this machine names that domain as Host
        ("rebind.attacker.example:8000", (), 400),
        ("192.168.1.20:8000", (), 400),
        # `finlens serve --host 192.168.1.20` accepts the address it was bound to
        ("192.168.1.20:8000", ("192.168.1.20",), 200),
    ],
)
def test_api_answers_only_requests_addressed_to_a_name_it_serves(
    host: str, extra_hosts: tuple[str, ...], status: int
) -> None:
    app = create_app(runtime=_bare_runtime(None), extra_hosts=extra_hosts)
    client = TestClient(app, base_url=f"http://{host}")
    assert client.get("/health").status_code == status
    assert client.get("/api/runs").status_code == status


@pytest.mark.unit
def test_the_built_web_client_is_served_beside_the_api(tmp_path: Path) -> None:
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<div id=root></div>")
    (tmp_path / "assets" / "app.js").write_text("start()")
    app = create_app(runtime=_bare_runtime(None), web_dist=tmp_path)
    client = TestClient(app, base_url="http://localhost")

    assert client.get("/").text == "<div id=root></div>"
    # An address only the client's router knows: a reload must open the client there
    page = client.get("/companies/NVDA")
    assert page.text == "<div id=root></div>"
    assert page.headers["cache-control"] == "no-cache"
    assert client.get("/assets/app.js").text == "start()"
    assert client.get("/assets/missing.js").status_code == 404
    # The API keeps its own answers, for known and unknown routes alike
    assert client.get("/health").json()["status"] == "ok"
    assert client.get("/api/runs").headers["content-type"] == "application/json"
    unknown = client.get("/api/no-such-route")
    assert (unknown.status_code, unknown.json()) == (404, {"detail": "Not Found"})

    # Without a build the application is the API alone
    bare = create_app(runtime=_bare_runtime(None), web_dist=tmp_path / "not-built")
    assert TestClient(bare, base_url="http://localhost").get("/").status_code == 404


@pytest.mark.unit
def test_the_committed_api_contract_is_current() -> None:
    committed = Path(__file__).resolve().parents[2] / "web" / "src" / "api" / "openapi.json"
    assert json.loads(committed.read_text()) == api_contract(), (
        "The API changed: run `npm run gen:api` in web/ to rewrite the contract and its types."
    )


@pytest.mark.unit
async def test_runs_are_archived_and_read_back_from_the_run_repository() -> None:
    repo = _FakeRunRepo()
    runtime = _bare_runtime(repo)
    assert await runtime.save_run(_run_payload("r1")) is True
    assert "r1" in repo.saved

    # A run from another process (e.g. the CLI) is only in the archive
    repo.saved["cli-run"] = _run_payload("cli-run")
    history = await runtime.list_runs()
    assert [h["run_id"] for h in history] == ["cli-run", "r1"]
    assert history[0]["mode"] == "peer_compare"
    assert history[0]["tickers"] == ["NVDA", "AMD"]
    assert history[0]["verification_status"] == "unknown"
    fetched = await runtime.get_run("cli-run")
    assert fetched is not None and fetched["trace_events"][0]["node"] == "planner"
    assert await runtime.get_run("missing") is None


@pytest.mark.unit
async def test_run_archive_falls_back_to_memory_when_the_database_is_down() -> None:
    repo = _FakeRunRepo(fail=True)
    runtime = _bare_runtime(repo)
    assert await runtime.save_run(_run_payload("r1")) is False
    assert [h["run_id"] for h in await runtime.list_runs()] == ["r1"]
    assert await runtime.get_run("r1") is not None
    assert await runtime.get_run("elsewhere") is None
    client = TestClient(create_app(runtime=runtime), base_url="http://localhost")
    assert client.get("/api/runs/elsewhere").status_code == 503
    assert client.get("/api/runs/r1").status_code == 200
    assert client.post("/api/runs/r1/refresh").status_code == 503
    assert not runtime.jobs.recent
    repo.fail = False
    assert await runtime.refresh_base("r1") == repo.saved["r1"] == _run_payload("r1")


@pytest.mark.unit
async def test_a_saved_report_is_read_as_it_was_saved_whatever_its_chart_rows_look_like() -> None:
    runtime = _bare_runtime(None)
    # A report of 2026-12-10: no quarterly rows, and annual rows and a DCF with other columns
    old = {
        **_run_payload("old"),
        "report": _saved_report("flagged"),
        "annual_history": {"NVDA": [{"year": "FY2026", "revenue_b": 215.94}]},
        "dcf_results": {"NVDA": {"implied_share_price": 94.98}},
    }
    await runtime.save_run(old)
    # What the reader does need has to be there: half a report is refused with the reason
    await runtime.save_run({**_run_payload("broken"), "report": {"mode": "peer_compare"}})
    client = TestClient(create_app(runtime=runtime), base_url="http://localhost")
    read = client.get("/api/runs/old").json()
    assert read["annual_history"] == old["annual_history"]
    assert read["dcf_results"] == old["dcf_results"]
    assert read["created_at"] == old["created_at"]
    assert read["report"]["verification"]["status"] == "flagged"
    # What it lacks is there all the same, empty: the client's types say so
    assert (read["quarterly_history"], read["refresh_count"]) == ({}, 0)
    broken = client.get("/api/runs/broken")
    assert broken.status_code == 409 and "cannot read" in broken.json()["detail"]
    # The list needs no more than the summary columns, so it shows both
    assert {row["run_id"] for row in client.get("/api/runs").json()} == {"old", "broken"}


@pytest.mark.unit
def test_every_field_of_a_new_report_reaches_the_reader() -> None:
    state: Any = {"run_id": "r1", "final_report": EquityResearchReport(**_saved_report())}
    saved = serialize_run_state(state)
    assert ReportRun.read(saved).model_dump(mode="json") == saved


@pytest.mark.unit
@pytest.mark.parametrize("peak_now", [False, True])
def test_the_price_of_a_report_comes_from_the_latest_benchmark(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peak_now: bool
) -> None:
    from finlens.api.routes import llmops

    client = TestClient(create_app(runtime=_bare_runtime(None)), base_url="http://localhost")
    published = client.get("/api/llmops/evals").json()
    full = next(s for s in published["summaries"] if s["ablation_mode"] == "full_verified")
    measured_at = datetime.fromisoformat(published["generated_at"])
    # Measured off-peak, and shown at the price of the moment
    monkeypatch.setattr(
        llmops, "deepseek_price_factor", lambda at: 1 if at == measured_at or not peak_now else 2
    )
    assert client.get("/api/llmops/report-estimate").json() == {
        "avg_cost_usd": pytest.approx(full["avg_cost_usd"] * (2 if peak_now else 1)),
        "is_peak_price": peak_now,
        "typical_seconds": round(full["p50_latency_ms"] / 1000),
        "slow_seconds": round(full["p95_latency_ms"] / 1000),
        "measured_on": published["generated_at"][:10],
    }
    monkeypatch.setattr(llmops, "_ABLATION_PATHS", (tmp_path / "none.json",))
    assert client.get("/api/llmops/report-estimate").status_code == 404
    assert client.get("/api/llmops/evals").status_code == 404


@pytest.mark.unit
def test_llmops_recent_calls_come_from_the_same_source_as_the_summary() -> None:
    from datetime import UTC, datetime

    from finlens.domain.schemas import LLMCallRecord

    db_call = LLMCallRecord(
        run_id="cli-run",
        node_name="synthesizer",
        provider="deepseek",
        model="deepseek-flash",
        tier="strong",
        prompt_tokens=10,
        completion_tokens=20,
        latency_ms=5.0,
        estimated_cost_usd=0.001,
        status="ok",
        created_at=datetime(2026, 12, 10, tzinfo=UTC),
    )

    class _Repo:
        def get_summary(self, *, days: int = 7) -> dict[str, Any]:
            return {"total_calls": 1, "total_cost_usd": 0.001}

        def list_recent_calls(self, *, days: int = 7, limit: int = 30) -> list[LLMCallRecord]:
            return [db_call]

    runtime = _bare_runtime(None)
    runtime.llmops_repo = cast(Any, _Repo())
    client = TestClient(create_app(runtime=runtime), base_url="http://localhost")
    body = client.get("/api/llmops/metrics").json()
    assert body["summary"]["total_calls"] == 1
    assert [c["run_id"] for c in body["recent_calls"]] == ["cli-run"]
    runtime.llmops_repo = None
    now = datetime.now(UTC)
    runtime.llm_client = cast(
        Any,
        SimpleNamespace(
            call_records=[
                db_call.model_copy(update={"created_at": now - timedelta(days=2)}),
                db_call.model_copy(update={"run_id": "current", "created_at": now}),
            ]
        ),
    )
    today = client.get("/api/llmops/metrics?days=1").json()
    assert today["summary"]["total_calls"] == 1
    assert [c["run_id"] for c in today["recent_calls"]] == ["current"]
    assert client.get("/api/llmops/metrics?days=3").json()["summary"]["total_calls"] == 2


@pytest.mark.unit
def test_synthesizer_prompt_carries_each_retrieved_chunk_whole() -> None:
    from finlens.agents.nodes.synthesizer import _format_filing_excerpts
    from finlens.domain.schemas import RetrievedChunk

    tail = "Competition from larger rivals and regulatory scrutiny of cloud services."
    content = ("Revenue grew on data center demand. " * 60) + tail  # ~2,200 characters
    chunk = FilingChunk(
        chunk_id="MSFT:10-K:2026-07-29:Item1A:001",
        ticker="MSFT",
        cik="0000789019",
        filing_type="10-K",
        filing_date=date(2026, 7, 29),
        section="Item1A",
        chunk_index=1,
        content=content,
        token_count=400,
    )
    hit = RetrievedChunk(chunk=chunk, rrf_score=0.03)
    text = _format_filing_excerpts(cast(Any, {"retrieved_chunks": [hit]}))
    assert tail in text


@pytest.mark.unit
def test_api_compare_stream_validation_404_422_503_and_evals() -> None:
    def responder(node_name: str, tier: ModelTier, user_prompt: str) -> str:
        if node_name == "planner":
            return json.dumps(
                {
                    "mode": "peer_compare",
                    "tickers": ["NVDA", "AMD"],
                    "focus_questions": ["Compare margins"],
                    "rag_queries": ["export controls"],
                }
            )
        return json.dumps(
            {
                "executive_summary": "NVDA and AMD both reported $130.50B revenue.",
                "report_markdown": "## Compare\nRevenue $130.50B [NVDA:10-K:2025-02-26:Item1A:000].",
                "numeric_claims": [
                    {
                        "claim_text": "NVDA revenue $130.50B",
                        "metric_name": "revenue_usd",
                        "reported_value": 130.497,
                        "unit": "USD_B",
                        "source_metric_id": "NVDA:revenue_usd",
                    }
                ],
                "citation_claims": [
                    {
                        "statement": "Export control risks",
                        "chunk_id": "NVDA:10-K:2025-02-26:Item1A:000",
                    }
                ],
            }
        )

    llm = ReplayLLMClient(responder)
    orch = FinLensOrchestrator(
        llm_client=llm,
        sec_provider=_FakeSecProvider(),
        market_provider=_FakeMarketProvider(),
        macro_provider=_FakeMacroProvider(),
        retriever=_seeded_retriever(),
    )
    runtime = AppRuntime(settings=Settings(), orchestrator=orch, llm_client=llm, llmops_repo=None)
    client = TestClient(create_app(runtime=runtime), base_url="http://localhost")

    # Peer compare REST + SSE stream
    comp = client.post("/api/compare", json={"tickers": ["nvda", "amd"]})
    assert comp.status_code == 200
    comp_body = comp.json()
    assert comp_body["plan"]["tickers"] == ["NVDA", "AMD"]
    assert client.get(f"/api/runs/{comp_body['run_id']}").status_code == 200

    comp_sse = client.post("/api/compare/stream", json={"tickers": ["NVDA", "AMD"]})
    assert comp_sse.status_code == 200
    assert "event: started" in comp_sse.text
    assert "event: result" in comp_sse.text
    assert "event: done" in comp_sse.text

    # Request contract validation errors (extra="forbid", duplicate tickers < 2, blank ticker)
    assert client.post("/api/analyze", json={"ticker": "   "}).status_code == 422
    assert client.post("/api/analyze", json={"ticker": "NVDA", "extra_key": 1}).status_code == 422
    assert client.post("/api/compare", json={"tickers": ["NVDA", "nvda"]}).status_code == 422
    # The question is sent to a paid model: an oversized one is refused before any call
    long_question = {"ticker": "NVDA", "query": "x" * 2001}
    assert client.post("/api/analyze", json=long_question).status_code == 422

    # 404 on unknown runs and stream replay
    assert client.get("/api/runs/nonexistent").status_code == 404
    assert client.get("/api/runs/nonexistent/stream").status_code == 404
    # An id no run can have is refused as a request error, never passed to storage
    for route in ("", "/status", "/export", "/stream"):
        assert client.get(f"/api/runs/bad%00id{route}").status_code == 422
    assert client.post("/api/runs/bad%00id/refresh").status_code == 422

    # 422 when DCF violates WACC > TGR
    bad_dcf = client.post(
        "/api/valuation/dcf",
        json={
            "ticker": "NVDA",
            "as_of_date": "2026-01-25",
            "base_fcf": 100.0,
            "fcf_growth_rate": 0.1,
            "wacc": 0.03,
            "terminal_growth_rate": 0.03,
            "cash_and_equivalents": 0,
            "total_debt": 0,
            "diluted_shares": 10.0,
        },
    )
    assert bad_dcf.status_code == 422

    # Committed latest_ablation.json is served by /api/llmops/evals
    evals_resp = client.get("/api/llmops/evals")
    assert evals_resp.status_code == 200
    assert "summaries" in evals_resp.json()

    # ValueError from orchestrator (e.g. missing LLM_API_KEY) maps to 503
    class _MissingKeyOrch:
        async def run(self, **kwargs: object) -> dict[str, object]:
            raise ValueError("LLM_API_KEY is required")

    err_runtime = AppRuntime(
        settings=Settings(),
        orchestrator=cast(FinLensOrchestrator, _MissingKeyOrch()),
        llm_client=llm,
    )
    err_client = TestClient(create_app(runtime=err_runtime), base_url="http://localhost")
    resp_503 = err_client.post("/api/analyze", json={"ticker": "NVDA"})
    assert resp_503.status_code == 503
    assert "LLM_API_KEY" in resp_503.json()["detail"]


@pytest.mark.unit
async def test_verifier_skipped_mode_planner_fallback_and_quant_risk_errors() -> None:
    from finlens.agents.nodes.planner import run_planner_node
    from finlens.agents.nodes.quant_risk import run_quant_risk_node
    from finlens.domain.schemas import AnalysisPlan

    # Planner falls back cleanly on LLM error, strips financial stopwords, detects mode
    def failing_llm(*_: object) -> str:
        raise RuntimeError("planner down")

    out_compare = await run_planner_node(
        {"run_id": "r1", "query": "Compare DCF and FCF for AAPL vs MSFT YoY"},
        llm_client=ReplayLLMClient(failing_llm),
    )
    plan_cmp = cast(AnalysisPlan, out_compare["plan"])
    assert plan_cmp.mode == "peer_compare"
    assert plan_cmp.tickers == ["AAPL", "MSFT"]

    out_diff = await run_planner_node(
        {"run_id": "r2", "query": "What is the YoY risk shift for COST?"},
        llm_client=ReplayLLMClient(failing_llm),
    )
    plan_diff = cast(AnalysisPlan, out_diff["plan"])
    assert plan_diff.mode == "filing_diff"
    assert plan_diff.tickers == ["COST"]

    # With no ticker to fall back on, the run fails instead of analysing a default company
    with pytest.raises(ValueError, match="No ticker"):
        await run_planner_node(
            {"run_id": "r3", "query": "how are margins trending this year?"},
            llm_client=ReplayLLMClient(failing_llm),
        )

    # Orchestrator with enable_verifier=False marks verification status='skipped' and never retries
    synth_calls = {"n": 0}

    def bad_number_responder(node_name: str, tier: ModelTier, user_prompt: str) -> str:
        if node_name == "planner":
            return json.dumps(
                {
                    "mode": "single_stock",
                    "tickers": ["NVDA"],
                    "focus_questions": ["Rev"],
                    "rag_queries": ["export controls"],
                }
            )
        synth_calls["n"] += 1
        return json.dumps(
            {
                "executive_summary": "Revenue was $999B.",
                "report_markdown": "Revenue was $999B.",
                "numeric_claims": [],
                "citation_claims": [],
            }
        )

    orch = FinLensOrchestrator(
        llm_client=ReplayLLMClient(bad_number_responder),
        sec_provider=_FakeSecProvider(),
        market_provider=_FakeMarketProvider(),
        macro_provider=_FakeMacroProvider(),
        retriever=_seeded_retriever(),
    )
    state = await orch.run(
        query="Analyze NVDA", tickers=["NVDA"], mode="single_stock", enable_verifier=False
    )
    assert state["final_report"].verification.status == "skipped"
    assert synth_calls["n"] == 1

    # Quant risk node handles benchmark failure gracefully
    class _BrokenMacro:
        async def fetch_risk_free_rate(self) -> RiskFreeRateQuote:
            raise RuntimeError("FRED timeout")

    qr_err = await run_quant_risk_node(
        cast(Any, {"plan": AnalysisPlan(mode="single_stock", tickers=["NVDA"])}),
        market_provider=_FakeMarketProvider(),
        macro_provider=_BrokenMacro(),
    )
    assert any("quant_risk(benchmark)" in e for e in cast(list[str], qr_err["errors"]))


@pytest.mark.unit
async def test_llm_client_cost_json_extraction_error_logging_and_lru_eviction() -> None:
    from finlens.agents.llm_client import estimate_llm_cost_usd, extract_json_object

    million = 1_000_000
    tuesday, saturday = datetime(2026, 12, 22, tzinfo=UTC), datetime(2026, 12, 26, tzinfo=UTC)
    for hour, factor in ((0, 1), (1, 2), (3, 2), (4, 1), (6, 2), (9, 2), (10, 1)):
        at = tuesday.replace(hour=hour, minute=59)
        cost = estimate_llm_cost_usd("deepseek-flash", million, million, at=at)
        assert cost == pytest.approx(0.75 * factor), hour
    at = saturday.replace(hour=2)
    assert estimate_llm_cost_usd("deepseek-flash", million, 0, at=at) == pytest.approx(0.15)
    cached = estimate_llm_cost_usd("deepseek-flash", million, 0, at=at, cached_tokens=900_000)
    assert cached == pytest.approx(0.0177)
    # Only DeepSeek has peak hours
    at = tuesday.replace(hour=2)
    assert estimate_llm_cost_usd("unknown-model", million, million, at=at) == pytest.approx(1.30)

    assert extract_json_object('Here you go:\n```json\n{"a": 1}\n```') == '{"a": 1}'
    assert extract_json_object('```\n{"b": 2}\n```') == '{"b": 2}'
    assert extract_json_object('prefix {"c": 3} suffix') == '{"c": 3}'
    # A bare object keeps a code fence that is part of the memo text
    fenced_memo = json.dumps({"report_markdown": "Run:\n```bash\nfinlens analyze NVDA\n```\nDone."})
    assert json.loads(extract_json_object(fenced_memo))["report_markdown"].count("```") == 2

    # Missing API key raises ValueError and logs an error call record
    no_key_client = OpenAICompatLLMClient(
        settings=Settings(
            _env_file=None,  # type: ignore[call-arg]
            LLM_API_KEY="",
            LLM_BASE_URL="https://api.openai.com/v1",
            LLM_FAST_MODEL="gpt-4o-mini",
        )
    )
    with pytest.raises(ValueError, match="LLM_API_KEY"):
        await no_key_client.complete_json(
            run_id="r-err",
            node_name="planner",
            tier="fast",
            system_prompt="s",
            user_prompt="u",
            response_model=_LongMemo,
        )
    assert no_key_client.call_records[-1].status == "error"
    assert no_key_client.call_records[-1].provider == "openai_compat"

    # AppRuntime in-process LRU evicts oldest entries past max_runs
    runtime = _bare_runtime(None)
    runtime.max_runs = 2
    await runtime.save_run(_run_payload("r1"))
    await runtime.save_run(_run_payload("r2"))
    await runtime.save_run(_run_payload("r3"))
    assert [r["run_id"] for r in await runtime.list_runs()] == ["r3", "r2"]
    assert await runtime.get_run("r1") is None


@pytest.mark.unit
def test_snapshot_dcf_round_trip_and_refresh_protocol() -> None:
    attempts = 0
    fresh: list[list[str]] = []
    fail = False

    def responder(node: str, tier: ModelTier, prompt: str) -> str:
        nonlocal attempts
        if node == "planner":
            return json.dumps({"mode": "single_stock", "tickers": ["NVDA"]})
        attempts += 1
        if fail:
            raise RuntimeError("provider response must not leak")
        return json.dumps(
            {
                "executive_summary": "Summary",
                "report_markdown": f"memo {attempts}",
                "numeric_claims": [],
                "citation_claims": [],
            }
        )

    async def prepare(tickers: list[str]) -> None:
        fresh.append(tickers)

    llm = ReplayLLMClient(responder)
    orch = FinLensOrchestrator(
        llm_client=llm,
        sec_provider=_FakeSecProvider(),
        market_provider=_FakeMarketProvider(),
        macro_provider=_FakeMacroProvider(),
        retriever=_seeded_retriever(),
    )
    runtime = AppRuntime(
        settings=Settings(), orchestrator=orch, llm_client=llm, prepare_refresh=prepare
    )
    with TestClient(create_app(runtime=runtime), base_url="http://localhost") as client:
        snap = client.post("/api/companies/nvda/snapshot")
        assert snap.status_code == 200
        dcf = snap.json()["dcf_results"]["NVDA"]
        assert client.post("/api/valuation/dcf", json=dcf["inputs"]).json() == dcf
        assert not llm.call_records and not runtime.runs
        assert client.post("/api/compare", json={"tickers": ["brk.b", "BRK-B"]}).status_code == 422
        assert (
            client.post(
                "/api/companies/refresh", headers={"Origin": "https://untrusted.invalid"}
            ).status_code
            == 403
        )
        original = client.post(
            "/api/compare",
            json={
                "tickers": ["AMD", "nvda"],
                "query": "compare cash flows",
                "enable_verifier": False,
            },
        ).json()
        path = "/api/runs/" + original["run_id"]
        headers = {"Idempotency-Key": "refresh-once"}
        refreshed = client.post(path + "/refresh?background=false", headers=headers)
        assert refreshed.status_code == 200
        updated = refreshed.json()
        assert updated["run_id"] == original["run_id"]
        assert updated["plan"]["tickers"] == ["AMD", "NVDA"]
        assert updated["query"] == original["query"]
        assert updated["report"]["mode"] == "peer_compare"
        assert updated["report"]["verification"]["status"] == "skipped"
        assert (
            updated["refresh_count"] == 1 and updated["first_created_at"] == original["created_at"]
        )
        assert updated["report"]["report_markdown"] == "memo 2"
        assert client.post(path + "/refresh?background=false", headers=headers).json() == updated
        assert attempts == 2 and fresh == [["NVDA"], ["AMD", "NVDA"]]
        assert (
            client.post("/api/analyze", json={"ticker": "AMD"}, headers=headers).status_code == 409
        )
        assert len(client.get("/api/runs").json()) == 1
        assert client.get(path + "/status").json()["state"] == "completed"
        assert client.post(path + "/cancel").status_code == 409
        assert "memo 2" in client.get(path + "/export").text
        assert "memo 1" not in client.get(path + "/stream").text
        assert client.post("/api/runs/missing/refresh").status_code == 404
        fail = True
        failure = client.post(path + "/refresh?background=false")
        assert failure.status_code == 503 and "must not leak" not in failure.text
        assert client.get(path + "/status").json()["state"] == "failed"
        assert client.get(path).json() == updated


@pytest.mark.unit
async def test_background_reconnect_cancel_and_duplicate_submits() -> None:
    import asyncio

    import httpx

    blocked = asyncio.Event()
    resumed = asyncio.Event()

    async def prepare(tickers: list[str]) -> None:
        blocked.set()
        await resumed.wait()

    runtime = _bare_runtime(None)
    runtime.prepare_refresh = prepare
    prior = _run_payload("r1")
    prior["report"] = _saved_report()
    prior = ReportRun.read(prior).model_dump(mode="json")
    await runtime.save_run(prior)
    app = create_app(runtime=runtime)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://localhost"
    ) as client:
        first = await client.post("/api/runs/r1/refresh")
        await asyncio.wait_for(blocked.wait(), timeout=2)
        assert first.status_code == 202 and first.headers["Location"] == "/api/runs/r1/status"
        second = await client.post("/api/runs/r1/refresh")
        assert first.json()["started_at"] == second.json()["started_at"]
        assert (await client.get("/api/runs/r1")).json() == prior
        assert len((await client.get("/api/runs/active")).json()) == 1
        running = (await client.get("/api/runs/r1/status")).json()
        assert (running["state"], running["query"]) == ("running", "q")
        cancelled = await client.post("/api/runs/r1/cancel")
        assert cancelled.json()["state"] == "cancelled"
        assert not (await client.get("/api/runs/active")).json()
        assert (await client.get("/api/runs/r1")).json() == prior
        assert (await client.get("/api/runs/missing/status")).status_code == 404


@pytest.mark.unit
async def test_shared_live_snapshot_and_renewal() -> None:
    import asyncio

    started = asyncio.Event()
    release = asyncio.Event()
    prepared: list[list[str]] = []

    async def prepare(tickers: list[str]) -> None:
        prepared.append(tickers)
        started.set()
        await release.wait()

    llm = ReplayLLMClient(lambda *_: "{}")
    runtime = AppRuntime(
        settings=Settings(),
        llm_client=llm,
        prepare_refresh=prepare,
        orchestrator=FinLensOrchestrator(
            llm_client=llm,
            sec_provider=_FakeSecProvider(),
            market_provider=_FakeMarketProvider(),
            macro_provider=_FakeMacroProvider(),
            retriever=_seeded_retriever(),
        ),
    )
    first = asyncio.create_task(runtime.live_snapshot("NVDA"))
    await asyncio.wait_for(started.wait(), timeout=2)
    second = asyncio.create_task(runtime.live_snapshot("NVDA"))
    await asyncio.sleep(0)
    first.cancel()
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await first
    assert (await second)["annual_history"]["NVDA"]
    assert prepared == [["NVDA"]] and not runtime._snapshots
    await runtime.live_snapshot("NVDA")
    assert prepared == [["NVDA"], ["NVDA"]] and not llm.call_records


@pytest.mark.unit
async def test_refresh_refuses_data_regression_and_failed_storage() -> None:
    import copy

    class Archive(_FakeRunRepo):
        def replace_report(self, payload: dict[str, Any], expected: str) -> bool:
            self._check()
            return False

    repo = Archive()
    runtime = _bare_runtime(repo)
    prior = _run_payload("r1")
    prior.update(
        report={**prior["plan"], "verification": {"status": "verified"}},
        annual_history={"AMD": [{"period_end": "2025-12-31"}]},
        price_series={"NVDA": [{"date": "2026-12-11"}]},
        ground_truth_metrics={"NVDA:current_price_usd": {"value": 10}},
        retrieved_chunks=[{"chunk_id": "c"}],
        errors=[],
    )
    await runtime.save_run(prior)
    regressions: list[dict[str, Any]] = [
        {"report": {**prior["report"], "verification": {"status": "flagged"}}},
        {"annual_history": {"AMD": [{"period_end": "2024-12-31"}]}},
        {"price_series": {}},
        {"retrieved_chunks": []},
        {"ground_truth_metrics": {}},
        {"errors": ["upstream failure"]},
    ]
    for changes in regressions:
        with pytest.raises(RefreshRejectedError, match="retained"):
            await runtime._replace_report(prior, {**copy.deepcopy(prior), **changes})
        assert await runtime.get_run("r1") == prior
    repo.fail = True
    with pytest.raises(ConnectionError):
        await runtime._replace_report(prior, copy.deepcopy(prior))
    assert await runtime.get_run("r1") == prior
    repo.fail = False
    repo.saved.clear()
    with pytest.raises(RefreshRejectedError, match="Archive changed"):
        await runtime._replace_report(prior, copy.deepcopy(prior))
    assert await runtime.get_run("r1") == prior


@pytest.mark.unit
def test_quote_timeout_keeps_sec_data_and_limits_followup_fetches() -> None:
    from finlens.providers.market_data import YFinanceMarketProvider

    class TimedOut(YFinanceMarketProvider):
        calls = 0

        def _fetch_bars_sync(self, ticker: str, period: str) -> list[PriceBar]:
            self.calls += 1
            raise TimeoutError

        def _fetch_snapshot_sync(self, ticker: str, period: str) -> tuple[MarketSnapshot, bool]:
            self.calls += 1
            raise TimeoutError

    market = TimedOut()
    llm = ReplayLLMClient(lambda *_: "{}")
    runtime = AppRuntime(
        settings=Settings(),
        llm_client=llm,
        prepare_refresh=market.invalidate,
        orchestrator=FinLensOrchestrator(
            llm_client=llm,
            sec_provider=_FakeSecProvider(),
            market_provider=market,
            macro_provider=_FakeMacroProvider(),
            retriever=_seeded_retriever(),
        ),
    )
    with TestClient(create_app(runtime=runtime), base_url="http://localhost") as client:
        for _ in range(2):
            response = client.post("/api/companies/nvda/snapshot")
            assert response.status_code == 200
            data = response.json()
            assert data["annual_history"]["NVDA"] and data["errors"]
            assert "Live quote unavailable" in data["worker_notes"][0]
            assert "NVDA:revenue_usd" in data["ground_truth_metrics"]
            assert "NVDA:current_price_usd" not in data["ground_truth_metrics"]
            assert not data["dcf_results"] and not data["price_series"]
            assert data["forecasts"]["NVDA"] == {
                "scenarios": None,
                "skip": "no_quote",
                "notes": [],
            }
    assert market.calls == 1 and not llm.call_records


@pytest.mark.unit
async def test_company_without_data_is_flagged_and_disclosed_to_the_writer() -> None:
    from finlens.agents.nodes.fundamentals import _compute_peer_spreads_via_safe_expr

    class _PartialSec(_FakeSecProvider):
        async def fetch_all_statements(
            self, ticker: str, *, years: int = 5, quarters: int = 8
        ) -> tuple[
            CompanyIdentity, list[AnnualFinancialStatement], list[QuarterlyFinancialStatement]
        ]:
            if ticker.upper() == "ZZZZ":
                raise ValueError("Unknown SEC ticker ZZZZ")
            return await super().fetch_all_statements(ticker, years=years, quarters=quarters)

    class _PartialMarket(_FakeMarketProvider):
        async def fetch_price_bars(self, ticker: str, *, period: str = "1y") -> list[PriceBar]:
            if ticker.upper() == "ZZZZ":
                raise ConnectionError("no quote for ZZZZ")
            return await super().fetch_price_bars(ticker, period=period)

    synth_prompts: list[str] = []
    chunk_id = "NVDA:10-K:2025-02-26:Item1A:000"

    def responder(node_name: str, tier: ModelTier, user_prompt: str) -> str:
        if node_name == "planner":
            return json.dumps(
                {
                    "mode": "peer_compare",
                    "tickers": ["NVDA", "ZZZZ"],
                    "focus_questions": ["Margins"],
                    "rag_queries": ["export controls"],
                }
            )
        synth_prompts.append(user_prompt)
        return json.dumps(
            {
                "executive_summary": "NVDA gross margin was 74.99%.",
                "report_markdown": f"NVDA gross margin was 74.99% [{chunk_id}].",
                "numeric_claims": [
                    {
                        "claim_text": "Gross margin",
                        "metric_name": "gross_margin_pct",
                        "reported_value": 74.988697,
                        "unit": "pct",
                        "source_metric_id": "NVDA:gross_margin_pct",
                    }
                ],
                "citation_claims": [{"statement": "Export controls", "chunk_id": chunk_id}],
            }
        )

    orch = FinLensOrchestrator(
        llm_client=ReplayLLMClient(responder),
        sec_provider=_PartialSec(),
        market_provider=_PartialMarket(),
        macro_provider=_FakeMacroProvider(),
        retriever=_seeded_retriever(),
    )
    state = await orch.run(query="Compare NVDA vs ZZZZ", tickers=["NVDA", "ZZZZ"])

    # Every figure in the memo is correct, yet half of the comparison has no evidence behind it
    verification = state["final_report"].verification
    assert verification.status == "flagged"
    assert "No verified metrics for ZZZZ" in verification.unverified_numeric[0]
    # Missing data cannot be revised into existence: one draft, no repair round
    assert len(synth_prompts) == 1
    assert state["final_report"].revision_count == 0
    assert "### Data Gaps" in synth_prompts[0]
    assert "fundamentals(ZZZZ): Unknown SEC ticker ZZZZ" in synth_prompts[0]

    # Omitted metrics and defaulted inputs reach the notes with their reason
    notes = " ".join(state["worker_notes"])
    assert "No FY2024 statement" in notes
    assert "DCF growth uses a default of 10%" in notes

    # A spread between different fiscal years names both, dated by the older side
    def _roe(ticker: str, year: int, value: float) -> MetricValue:
        return MetricValue(
            name="roe_pct",
            value=value,
            unit="pct",
            period=f"FY{year}",
            provenance=Provenance(
                source="computed",
                identifier=f"computed:{ticker}:roe_pct:FY{year}",
                as_of_date=date(year, 1, 31),
            ),
        )

    spreads = _compute_peer_spreads_via_safe_expr(
        ["NVDA", "AMD"],
        {"NVDA:roe_pct": _roe("NVDA", 2026, 101.49), "AMD:roe_pct": _roe("AMD", 2025, 7.19)},
    )
    spread = spreads["NVDA_vs_AMD:peer_spread_roe_pp"]
    assert spread.value == pytest.approx(94.3)
    assert spread.period == "FY2026 vs FY2025"
    assert spread.provenance.as_of_date == date(2025, 1, 31)
