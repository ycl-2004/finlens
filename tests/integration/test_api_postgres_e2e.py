"""End-to-end FastAPI + LangGraph + PostgreSQL/pgvector integration tests."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from finlens.agents.graph import FinLensOrchestrator
from finlens.agents.llm_client import ModelTier, ReplayLLMClient
from finlens.api.app import create_app
from finlens.api.deps import AppRuntime
from finlens.config import Settings
from finlens.domain.schemas import (
    AnnualFinancialStatement,
    CompanyIdentity,
    FilingChunk,
    LLMCallRecord,
    MarketSnapshot,
    PriceBar,
    Provenance,
    QuarterlyFinancialStatement,
    RiskFreeRateQuote,
)
from finlens.rag.embeddings import DeterministicHashEmbedder
from finlens.rag.retriever import HybridFilingRetriever
from finlens.storage.db import DatabaseManager
from finlens.storage.filing_repo import FilingRepository
from finlens.storage.llmops_repo import LLMOpsRepository
from finlens.storage.run_repo import AnalysisRunRepository


class _FixtureSecProvider:
    async def resolve_company(self, ticker: str) -> CompanyIdentity:
        names = {
            "NVDA": ("0001045810", "NVIDIA CORP"),
            "AMD": ("0000002488", "ADVANCED MICRO DEVICES"),
        }
        cik, name = names.get(ticker.upper(), ("0000000001", f"{ticker.upper()} CORP"))
        return CompanyIdentity(ticker=ticker.upper(), cik=cik, company_name=name)

    async def fetch_all_statements(
        self, ticker: str, *, years: int = 5, quarters: int = 8
    ) -> tuple[CompanyIdentity, list[AnnualFinancialStatement], list[QuarterlyFinancialStatement]]:
        identity = await self.resolve_company(ticker)
        rev = 130_497_000_000.0 if identity.ticker == "NVDA" else 25_785_000_000.0
        annual = [
            AnnualFinancialStatement(
                ticker=identity.ticker,
                cik=identity.cik,
                fiscal_year=2025,
                period_end=date(2025, 1, 26),
                filed_date=date(2025, 2, 26),
                revenue=rev,
                gross_profit=rev * 0.70,
                operating_income=rev * 0.50,
                net_income=rev * 0.45,
                operating_cash_flow=rev * 0.48,
                capex=rev * 0.03,
                free_cash_flow=rev * 0.45,
                total_assets=rev * 0.90,
                shareholders_equity=rev * 0.60,
                cash_and_equivalents=8_589_000_000.0,
                total_debt=8_463_000_000.0,
                diluted_shares=24_804_000_000.0,
                source_tags={"revenue": "Revenues", "net_income": "NetIncomeLoss"},
            )
        ]
        return identity, annual, []


class _FixtureMarketProvider:
    def _bars(self, scale: float = 1.0) -> list[PriceBar]:
        start = date(2025, 1, 2)
        closes = [100.0 + (i % 4) * 2.0 + i * 0.5 for i in range(15)]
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
            current_price=130.0,
            market_cap=3_200_000_000_000.0,
            shares_outstanding=24_804_000_000.0,
            bars=bars,
        )


class _FixtureMacroProvider:
    async def fetch_risk_free_rate(self) -> RiskFreeRateQuote:
        return RiskFreeRateQuote(
            series_id="DGS10",
            rate=0.043,
            as_of_date=date(2025, 2, 14),
            is_fallback=False,
            provenance=Provenance(
                source="fred", identifier="fred:DGS10:2025-02-14", as_of_date=date(2025, 2, 14)
            ),
        )


def _responder(node_name: str, tier: ModelTier, user_prompt: str) -> str:
    if node_name == "planner":
        is_compare = "AMD" in user_prompt
        return json.dumps(
            {
                "mode": "peer_compare" if is_compare else "single_stock",
                "tickers": ["NVDA", "AMD"] if is_compare else ["NVDA"],
                "focus_questions": ["Analyze revenue and risk"],
                "rag_queries": ["TSMC foundry export controls"],
            }
        )
    return json.dumps(
        {
            "executive_summary": "NVDA FY2025 revenue reached $130.50B.",
            "report_markdown": (
                "## Findings\nNVDA FY2025 revenue reached $130.50B "
                "[NVDA:10-K:2025-02-26:Item1A:000]."
            ),
            "numeric_claims": [
                {
                    "claim_text": "NVDA FY2025 revenue $130.50B",
                    "metric_name": "revenue_usd",
                    "reported_value": 130.497,
                    "unit": "USD_B",
                    "source_metric_id": "NVDA:revenue_usd",
                }
            ],
            "citation_claims": [
                {
                    "statement": "TSMC foundry concentration and export control risks",
                    "chunk_id": "NVDA:10-K:2025-02-26:Item1A:000",
                }
            ],
        }
    )


def _build_pg_runtime(pg_db: DatabaseManager) -> AppRuntime:
    filing_repo = FilingRepository(pg_db)
    llmops_repo = LLMOpsRepository(pg_db)
    run_repo = AnalysisRunRepository(pg_db)
    retriever = HybridFilingRetriever(
        embedder=DeterministicHashEmbedder(dimension=384),
        filing_repo=filing_repo,
    )
    llm = ReplayLLMClient(_responder)
    orch = FinLensOrchestrator(
        llm_client=llm,
        sec_provider=_FixtureSecProvider(),
        market_provider=_FixtureMarketProvider(),
        macro_provider=_FixtureMacroProvider(),
        retriever=retriever,
    )
    return AppRuntime(
        settings=Settings(),
        orchestrator=orch,
        llm_client=llm,
        llmops_repo=llmops_repo,
        run_repo=run_repo,
    )


@pytest.mark.integration
def test_api_persists_runs_and_replays_across_simulated_server_restart(
    pg_db: DatabaseManager,
) -> None:
    # 1. Seed SEC filing chunk into real PostgreSQL + pgvector
    filing_repo = FilingRepository(pg_db)
    embedder = DeterministicHashEmbedder(dimension=384)
    chunk = FilingChunk(
        chunk_id="NVDA:10-K:2025-02-26:Item1A:000",
        ticker="NVDA",
        cik="0001045810",
        filing_type="10-K",
        filing_date=date(2025, 2, 26),
        section="Item1A",
        chunk_index=0,
        content="TSMC foundry concentration and export controls pose material supply chain risks.",
        token_count=12,
    )
    filing_repo.upsert_chunks([chunk], embedder.embed_texts([chunk.content]))

    # 2. Run single-stock REST + peer-compare SSE against real PostgreSQL
    runtime_1 = _build_pg_runtime(pg_db)
    client_1 = TestClient(create_app(runtime=runtime_1), base_url="http://localhost")

    resp = client_1.post("/api/analyze", json={"ticker": "NVDA"})
    assert resp.status_code == 200
    body = resp.json()
    run_id = body["run_id"]
    assert body["report"]["verification"]["status"] == "verified"
    assert body["retrieved_chunks"]
    assert body["retrieved_chunks"][0]["chunk"]["chunk_id"] == "NVDA:10-K:2025-02-26:Item1A:000"

    sse_compare = client_1.post("/api/compare/stream", json={"tickers": ["NVDA", "AMD"]})
    assert sse_compare.status_code == 200
    assert "event: started" in sse_compare.text
    assert "event: result" in sse_compare.text
    assert "event: done" in sse_compare.text

    # 3. Record real LLM telemetry rows in PostgreSQL
    llmops_repo = LLMOpsRepository(pg_db)
    llmops_repo.log_call(
        LLMCallRecord(
            run_id=run_id,
            node_name="synthesizer",
            provider="deepseek",
            model="deepseek-flash",
            tier="strong",
            prompt_tokens=1500,
            completion_tokens=600,
            latency_ms=420.5,
            estimated_cost_usd=0.000378,
            status="ok",
            created_at=datetime.now(UTC),
        )
    )

    # 4. Simulate full server restart: fresh AppRuntime with empty in-memory LRU!
    runtime_2 = _build_pg_runtime(pg_db)
    assert len(runtime_2.runs) == 0
    client_2 = TestClient(create_app(runtime=runtime_2), base_url="http://localhost")

    # History list, single run fetch, SSE replay, and LLMOps metrics all survive restart via PG
    runs = client_2.get("/api/runs").json()
    assert len(runs) == 2
    assert any(r["run_id"] == run_id for r in runs)

    fetched = client_2.get(f"/api/runs/{run_id}")
    assert fetched.status_code == 200
    assert fetched.json()["report"]["verification"]["status"] == "verified"
    assert len(fetched.json()["trace_events"]) >= 5

    replay = client_2.get(f"/api/runs/{run_id}/stream")
    assert replay.status_code == 200
    assert "event: trace" in replay.text
    assert "event: report" in replay.text
    assert "event: result" in replay.text
    assert "event: done" in replay.text

    metrics = client_2.get("/api/llmops/metrics").json()
    assert metrics["summary"]["total_calls"] == 1
    assert metrics["summary"]["total_prompt_tokens"] == 1500
    assert metrics["recent_calls"][0]["run_id"] == run_id
    with TestClient(create_app(runtime=runtime_2), base_url="http://localhost") as client:
        refresh = client.post(f"/api/runs/{run_id}/refresh")
        assert refresh.status_code == 202
        replay = client.get(f"/api/runs/{run_id}/stream")
        assert "event: result" in replay.text and "event: done" in replay.text
        assert client.get(refresh.headers["Location"]).json()["state"] == "completed"
        new = client.get(f"/api/runs/{run_id}").json()
        assert new["refresh_count"] == 1
        assert new["report"]["verification"]["status"] == "verified"
        assert len(client.get("/api/runs").json()) == 2


@pytest.mark.integration
def test_latest_only_report_refresh_survives_restart_and_rejects_stale_writers(
    pg_db: DatabaseManager,
) -> None:
    runtime = _build_pg_runtime(pg_db)
    with TestClient(create_app(runtime=runtime), base_url="http://localhost") as client:
        initial = client.post(
            "/api/analyze", json={"ticker": "NVDA", "mode": "filing_diff", "enable_verifier": False}
        ).json()
        other = client.post(
            "/api/analyze",
            json={"ticker": "NVDA", "query": "a different question", "enable_verifier": False},
        ).json()
        url = "/api/runs/" + initial["run_id"]
        for attempt in (1, 2):
            result = client.post(url + "/refresh?background=false")
            assert result.status_code == 200, result.text
            updated = result.json()
            assert updated["refresh_count"] == attempt
            assert updated["plan"]["mode"] == "filing_diff"
            assert updated["report"]["verification"]["status"] == "skipped"
        assert len(client.get("/api/runs").json()) == 2
        assert client.get(url + "/status").json()["archived"] is True
        assert client.get("/api/runs/" + other["run_id"]).json() == other
        assert not AnalysisRunRepository(pg_db).replace_report(initial, initial["created_at"])
    with TestClient(
        create_app(runtime=_build_pg_runtime(pg_db)), base_url="http://localhost"
    ) as after_restart:
        assert after_restart.get(url).json() == updated
        status = after_restart.get(url + "/status").json()
        assert status["state"] == "completed" and status["refresh"] is True
        assert after_restart.get("/api/runs").json()[0]["refresh_count"] == 2
        assert after_restart.get(url + "/export").status_code == 200


@pytest.mark.integration
def test_browse_existing_chunks_by_ticker_form_section_and_query(pg_db: DatabaseManager) -> None:
    runtime = _build_pg_runtime(pg_db)
    repo = FilingRepository(pg_db)
    runtime.filing_repo = repo
    seed = FilingChunk(
        chunk_id="a",
        ticker="NVDA",
        cik="0001045810",
        filing_type="10-K",
        filing_date=date(2025, 2, 26),
        section="Item1A",
        chunk_index=0,
        content="Foundry export restrictions.",
        token_count=3,
    )
    repo.upsert_chunks(
        [
            seed,
            seed.model_copy(
                update={"chunk_id": "b", "chunk_index": 1, "content": "Supply chain risk."}
            ),
            seed.model_copy(update={"chunk_id": "c", "ticker": "AMD"}),
            seed.model_copy(update={"chunk_id": "d", "filing_type": "10-Q", "section": "Item2"}),
            seed.model_copy(
                update={"chunk_id": "e", "filing_type": "8-K", "filing_date": date(2025, 3, 7)}
            ),
        ]
    )
    with TestClient(create_app(runtime=runtime), base_url="http://localhost") as client:
        path = "/api/companies/nvda/filings"
        first = client.get(path, params={"limit": 1}).json()
        assert first["total"] == 4 and first["items"][0]["chunk_id"] == "e"
        filtered = client.get(
            path, params={"filing_type": "10-K", "section": "Item1A", "q": "supply chain"}
        ).json()
        assert filtered["items"] == [
            seed.model_copy(
                update={"chunk_id": "b", "chunk_index": 1, "content": "Supply chain risk."}
            ).model_dump(mode="json")
        ]
        assert client.get(path, params={"chunk_id": "c"}).json()["total"] == 0
        assert client.get(path, params={"chunk_id": "d"}).json()["items"][0]["section"] == "Item2"
        end = client.get(path, params={"offset": 500}).json()
        assert end["items"] == [] and end["total"] == 4
        assert client.get(path, params={"filing_type": "10-Q", "q": "foundry"}).json()["total"] == 1
        assert client.get(path, params={"filing_type": "20-F"}).status_code == 422
        assert client.get(path, params={"limit": 101}).status_code == 422
        assert not runtime.llm_client.call_records and not runtime.runs
