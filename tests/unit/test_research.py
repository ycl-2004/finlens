"""Offline regressions for verification, typed chart payloads and forecasting."""

from __future__ import annotations

import asyncio
import json
from datetime import date
from pathlib import Path
from typing import Any, ClassVar

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from finlens.agents.graph import FinLensOrchestrator
from finlens.agents.llm_client import ReplayLLMClient
from finlens.agents.reports import ReportConflictError, ReportJob, ReportJobs
from finlens.api.app import create_app
from finlens.api.deps import AppRuntime, serialize_run_state
from finlens.config import Settings
from finlens.domain.charts import price_history
from finlens.domain.history import RefreshRejectedError, ReportRequest, validate_replacement
from finlens.domain.schemas import PriceBar
from finlens.evals.run_eval import FrozenSnapshotProviders
from finlens.providers.market_data import YFinanceMarketProvider
from finlens.rag.embeddings import DeterministicHashEmbedder
from finlens.rag.retriever import HybridFilingRetriever

pytestmark = pytest.mark.unit
DATA = Path(__file__).resolve().parents[2] / "evals" / "dataset"


def test_refresh_can_change_excerpts_but_must_keep_both_issuers() -> None:
    def report(tickers: list[str]) -> dict[str, Any]:
        return {
            "run_id": "example",
            "query": "compare",
            "report": {
                "verification": {"status": "verified"},
                "mode": "peer_compare",
                "tickers": ["NVDA", "AMD"],
            },
            "errors": [],
            "retrieved_chunks": [{"chunk": {"ticker": t}} for t in tickers],
        }

    old = report(["NVDA", "AMD"])
    validate_replacement(old, report(["AMD", "NVDA"]))
    with pytest.raises(RefreshRejectedError, match="retained"):
        validate_replacement(old, report(["NVDA", "NVDA"]))
    updated = {
        **old,
        "quarterly_history": {"NVDA": [{"period_end": "2026-04-30"}]},
        "retrieved_chunks": [{"ticker": "NVDA"}, {"ticker": "AMD"}],
    }
    validate_replacement(old, updated)  # Legacy archives lack quarterly history.
    for history in ({}, {"NVDA": [{"period_end": "2026-01-31"}]}):
        with pytest.raises(RefreshRejectedError, match="older data for NVDA"):
            validate_replacement(updated, {**old, "quarterly_history": history})


async def test_all_retry_keys_of_a_joined_job_are_retained() -> None:
    jobs = ReportJobs()
    spec = ReportRequest(
        tickers=["NVDA"], query="forecast", mode="single_stock", enable_verifier=True
    )
    runs = []

    async def execute(job: ReportJob) -> None:
        runs.append(job.status.run_id)

    first = jobs.start(spec, execute, refresh_id=None, key="first")
    joined = jobs.start(spec, execute, refresh_id=None, key="joined")
    assert first is joined and first.task
    await first.task
    assert jobs.start(spec, execute, refresh_id=None, key="joined") is first
    alt = spec.model_copy(update={"query": "different"})
    jobs.start(alt, execute, refresh_id=None, key="new")
    with pytest.raises(ReportConflictError):
        jobs.start(alt, execute, refresh_id=None, key="joined")
    await asyncio.sleep(0)
    await jobs.close()
    assert len(runs) == 2


@pytest.fixture
def runtime() -> AppRuntime:
    providers = FrozenSnapshotProviders(json.loads((DATA / "eval_snapshot_15.json").read_text()))
    client = ReplayLLMClient(
        lambda node, *_: json.dumps(
            {"tickers": ["NVDA"], "mode": "single_stock"}
            if node == "planner"
            else {"executive_summary": "NVDA", "report_markdown": "NVDA operating trends"}
        )
    )
    orch = FinLensOrchestrator(
        llm_client=client,
        sec_provider=providers,
        market_provider=providers,
        macro_provider=providers,
        retriever=HybridFilingRetriever(embedder=DeterministicHashEmbedder(dimension=384)),
    )
    return AppRuntime(settings=Settings(), orchestrator=orch, llm_client=client)


def test_frozen_company_snapshot_quarters_and_negative_ttm(runtime: AppRuntime) -> None:
    with TestClient(create_app(runtime=runtime), base_url="http://localhost") as client:
        data = client.post("/api/companies/AMZN/snapshot").json()
        assert data["ground_truth_metrics"]["AMZN:ttm_free_cash_flow_usd"]["value"] < 0
        assert data["annual_history"]["AMZN"][-1]["free_cash_flow"] > 0
        assert not data["dcf_results"] and "non-positive" in str(data["worker_notes"])
        nvda = client.post("/api/companies/NVDA/snapshot").json()
        assert len(nvda["annual_history"]["NVDA"]) == 5
        quarters = nvda["quarterly_history"]["NVDA"]
        assert len(quarters) == 8 and quarters[-1]["period_end"] > quarters[0]["period_end"]
        assert "capex" in quarters[-1] and "source_tags" in quarters[-1]
        assert nvda["price_series"]["NVDA"][0]["spy_index"] == 100
        assert not runtime.runs and not runtime.llm_client.call_records


async def test_quarterly_series_survives_report_and_stream(runtime: AppRuntime) -> None:
    orch = runtime.orchestrator
    single = await orch.run(query="Analyze NVDA", tickers=["NVDA"], enable_verifier=False)
    report = serialize_run_state(single)
    assert len(report["quarterly_history"]["NVDA"]) == 8
    stream = [
        serialize_run_state(state)
        async for _, _, state in orch.stream_run(
            query="Analyze NVDA", tickers=["NVDA"], enable_verifier=False
        )
    ]
    assert stream[-1]["report"] and report["report"]
    for series in ("quarterly_history", "annual_history", "price_series"):
        assert stream[-1][series] == report[series]


def _bar(day: int, close: float) -> PriceBar:
    return PriceBar(
        trade_date=date(2026, 1, day),
        open=close,
        high=close,
        low=close,
        close=close,
        adj_close=close,
        volume=1,
    )


def test_index_alignment_and_missing_spy() -> None:
    bars = [_bar(1, 20), _bar(2, 10), _bar(3, 12), _bar(4, 13)]
    chart = price_history("TEST", "3mo", bars, [_bar(2, 200), _bar(4, 220)])
    assert chart.base_date == date(2026, 1, 2)
    assert [p.stock_index for p in chart.points] == [None, 100, 120, 130]
    assert [p.spy_index for p in chart.points] == [None, 100, None, 110]
    assert [p.excess_return_pp for p in chart.points] == [None, 0, None, 20]
    assert chart.points[1].drawdown_pct == -50
    assert price_history("TEST", "3mo", bars, []).warnings


def test_research_apis_normalize_live_shapes(
    runtime: AppRuntime, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = []

    class Quote:
        def __init__(self, symbol: str) -> None:
            self.symbol = symbol

        def history(self, *, period: str, auto_adjust: bool) -> pd.DataFrame:
            calls.append((self.symbol, period))
            if self.symbol == "SPY" and period == "3mo":
                raise ValueError("malformed response from upstream")
            if self.symbol == "OFF":
                raise OSError("offline")
            return pd.DataFrame(
                [{"Open": 10, "High": 10, "Low": 10, "Close": 10, "Adj Close": 9, "Volume": 10}],
                index=pd.to_datetime(["2026-01-02"]),
            )

        analyst_price_targets: ClassVar[dict[str, object]] = {
            "current": 20,
            "mean": 25,
            "low": float("nan"),
            "high": {"raw": 30},
        }
        earnings_estimate = pd.DataFrame(
            {"avg": [-0.25, 0.0], "numberOfAnalysts": [3, 4], "currency": ["USD", "USD"]},
            index=["0q", "+1q"],
        )

    monkeypatch.setattr("finlens.providers.market_data.yf.Ticker", Quote)
    runtime.market = YFinanceMarketProvider()
    with TestClient(create_app(runtime=runtime), base_url="http://localhost") as client:
        route = "/api/companies/BRK.B"
        assert client.get(route + "/prices?period=2y").json()["points"][0]["close"] == 9
        assert set(calls) == {("BRK-B", "2y"), ("SPY", "2y")}
        partial_chart = client.get(route + "/prices?period=3mo").json()
        assert partial_chart["warnings"] and partial_chart["points"][0]["spy_index"] is None
        assert partial_chart["points"][0]["close"] == 9
        assert client.get("/api/companies/OFF/prices").status_code == 503
        assert client.get(route + "/prices?period=invalid").status_code == 422
        result = client.get(route + "/consensus").json()
        assert result["price_targets"]["mean"] == 25 and result["price_targets"]["low"] is None
        assert [r["mean"] for r in result["eps_estimates"]] == [-0.25, 0]
        assert not result["warnings"]
        Quote.earnings_estimate = pd.DataFrame()
        partial = client.get("/api/companies/ACME/consensus").json()
        assert partial["warnings"] and partial["price_targets"]["high"] == 30
        assert not runtime.runs and not runtime.llm_client.call_records


def _base() -> dict[str, Any]:
    return dict(
        ticker="ACME",
        as_of_date="2026-01-01",
        base_fcf=100.0,
        wacc=0.1,
        fcf_growth_rate=0.1,
        projection_years=5,
        cash_and_equivalents=50.0,
        total_debt=20.0,
        diluted_shares=10.0,
        current_price=180.0,
    )


@pytest.mark.parametrize(
    "terminal",
    [
        {"terminal_growth_rate": 0.025},
        {"exit_metric": "ev_ebitda", "exit_multiple": 10.0, "terminal_ebitda": 200.0},
        {"exit_metric": "ev_fcf", "exit_multiple": 12.0},
    ],
)
def test_terminal_modes_reverse_and_scenarios(
    runtime: AppRuntime, terminal: dict[str, Any]
) -> None:
    base = {**_base(), **terminal}
    route = "/api/valuation/dcf"
    with TestClient(create_app(runtime=runtime), base_url="http://localhost") as client:
        res = client.post(route, json=base)
        assert res.status_code == 200
        direct = res.json()
        final_fcf = 100 * 1.1**5
        expected_tv = {
            "ev_fcf": 12 * final_fcf,
            "ev_ebitda": 2000.0,
            None: final_fcf * 1.025 / 0.075,
        }[terminal.get("exit_metric")]
        assert direct["terminal_value"] == pytest.approx(expected_tv, abs=0.005)
        spot = (500.0 + expected_tv / 1.1**5 + 30.0) / 10.0
        assert direct["implied_share_price"] == pytest.approx(spot, abs=0.005)
        grid = (
            direct["exit_sensitivity_grid"]
            if "exit_metric" in terminal
            else direct["sensitivity_grid"]
        )
        assert len(grid) == 25 and grid[12]["implied_share_price"] == direct["implied_share_price"]
        assert bool(direct["exit_sensitivity_grid"]) != bool(direct["sensitivity_grid"])
        reverse = client.post(
            route + "/reverse",
            json={**direct["inputs"], "current_price": spot, "fcf_growth_rate": 0.06},
        ).json()
        assert reverse["implied_growth_rate"] == pytest.approx(0.1, abs=1e-10)
        assert reverse["matched_price"] == pytest.approx(spot)
        assert reverse["warning"] is None
        outside = client.post(route + "/reverse", json={**base, "current_price": 1e8}).json()
        assert outside["implied_growth_rate"] is None and outside["warning"]
        scenarios = client.post(
            route + "/scenarios",
            json={
                "base": base,
                "bear": {"wacc": 0.12},
                "bull": {
                    "growth_stages": [
                        {"years": 2, "growth_rate": 0.2},
                        {"years": 3, "growth_rate": 0.1},
                    ]
                },
            },
        ).json()
        assert scenarios["base"] == direct
        assert scenarios["bull"]["projected_fcfs"] == [120.0, 144.0, 158.4, 174.24, 191.66]
        assert (
            scenarios["bear"]["implied_share_price"]
            < spot
            < scenarios["bull"]["implied_share_price"]
        )
        assert not runtime.llm_client.call_records


def test_forecast_contracts_reject_ambiguous_inputs(runtime: AppRuntime) -> None:
    route = "/api/valuation/dcf"
    base = {**_base(), "terminal_growth_rate": 0.025}
    with TestClient(create_app(runtime=runtime), base_url="http://localhost") as client:
        for name in ("total_debt", "cash_and_equivalents"):
            body = {k: v for k, v in base.items() if k != name}
            assert client.post(route, json=body).status_code == 422
        assert (
            client.post(
                route, json={**base, "total_debt": 0.0, "cash_and_equivalents": 0.0}
            ).status_code
            == 200
        )
        invalid_cases: list[dict[str, Any]] = [
            {"fcf_growth_rate": None, "growth_stages": [{"years": 1, "growth_rate": 0.1}]},
            {"growth_stages": [{"years": 5, "growth_rate": 0.1}]},
            {"exit_metric": "ev_fcf", "exit_multiple": 10},
            {
                "exit_metric": "ev_fcf",
                "exit_multiple": 10,
                "terminal_ebitda": 20,
                "terminal_growth_rate": None,
            },
            {"exit_metric": "ev_ebitda", "exit_multiple": 10, "terminal_growth_rate": None},
            {"terminal_growth_rate": None, "exit_multiple": 10},
            {"wacc": 0.025},
        ]
        for invalid in invalid_cases:
            assert client.post(route, json={**base, **invalid}).status_code == 422
        assert (
            client.post(route + "/reverse", json={**base, "current_price": None}).status_code == 422
        )
        comparison = {
            "base": base,
            "bear": {"exit_metric": "ev_fcf", "exit_multiple": 8},
            "bull": {"exit_metric": "ev_ebitda", "exit_multiple": 14, "terminal_ebitda": 210},
        }
        response = client.post(route + "/scenarios", json=comparison).json()
        assert response["bear"]["inputs"]["terminal_growth_rate"] is None
        assert response["bull"]["terminal_value"] == 2940
        assert (
            client.post(
                route + "/scenarios", json={**comparison, "bear": {"base_fcf": 2}}
            ).status_code
            == 422
        )
