"""What keeps a long-running server honest: time limits, call logs, refusals before paid work,
reports without data, health and logging."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import psycopg
import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel
from typer.testing import CliRunner

from finlens.agents.graph import FinLensOrchestrator
from finlens.agents.llm_client import LLMClient, OpenAICompatLLMClient, ReplayLLMClient
from finlens.agents.reports import ReportJob, ReportJobs
from finlens.api.app import create_app
from finlens.api.archive import ReportRun
from finlens.api.deps import AppRuntime, serialize_run_state
from finlens.cli import main as cli_main
from finlens.config import Settings, configure_logging
from finlens.domain.history import ReportRequest
from finlens.domain.schemas import LLMCallRecord
from finlens.domain.screener import CatalogState
from finlens.evals.run_eval import FrozenSnapshotProviders
from finlens.rag.embeddings import DeterministicHashEmbedder
from finlens.rag.retriever import HybridFilingRetriever
from finlens.storage.company_repo import CatalogUnavailableError

SNAPSHOT = Path(__file__).resolve().parents[2] / "evals" / "dataset" / "eval_snapshot_15.json"


def _settings(**values: Any) -> Settings:
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


def _orchestrator(llm: LLMClient) -> FinLensOrchestrator:
    providers = FrozenSnapshotProviders(json.loads(SNAPSHOT.read_bytes()))
    return FinLensOrchestrator(
        llm_client=llm,
        sec_provider=providers,
        market_provider=providers,
        macro_provider=providers,
        retriever=HybridFilingRetriever(embedder=DeterministicHashEmbedder(dimension=64)),
    )


def _plan(*tickers: str) -> str:
    mode = "peer_compare" if len(tickers) > 1 else "single_stock"
    return json.dumps({"mode": mode, "tickers": list(tickers)})


def _replay(*tickers: str) -> ReplayLLMClient:
    memo = json.dumps({"executive_summary": "Summary", "report_markdown": "Memo"})
    return ReplayLLMClient(lambda node, *_: _plan(*tickers) if node == "planner" else memo)


class _HangingChat:
    """An OpenAI chat endpoint that plans at once and never answers the writer."""

    def __init__(self) -> None:
        self.completions = self
        self.writing = asyncio.Event()

    async def create(self, **kwargs: Any) -> SimpleNamespace:
        if "Planner" not in kwargs["messages"][0]["content"]:
            self.writing.set()
            await asyncio.Event().wait()
        message = SimpleNamespace(content=_plan("NVDA"))
        return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=None)


class _CallLog:
    def __init__(self) -> None:
        self.records: list[LLMCallRecord] = []

    def log_call(self, record: LLMCallRecord) -> None:
        self.records.append(record)


def _live_client(chat: object, repo: object, **values: Any) -> OpenAICompatLLMClient:
    client = OpenAICompatLLMClient(
        settings=_settings(LLM_API_KEY="test", **values), llmops_repo=cast(Any, repo)
    )
    client._client = cast(Any, SimpleNamespace(chat=chat))
    return client


@pytest.mark.unit
@pytest.mark.parametrize("path", ["/api/analyze", "/api/analyze/stream"])
def test_a_report_past_its_time_limit_fails_and_stops_its_model_call(path: str) -> None:
    log = _CallLog()
    llm = _live_client(_HangingChat(), log)
    settings = _settings(REPORT_TIME_LIMIT_SECONDS=0.5)
    runtime = AppRuntime(settings=settings, orchestrator=_orchestrator(llm), llm_client=llm)

    with TestClient(create_app(runtime=runtime), base_url="http://localhost") as client:
        answer = client.post(path, json={"ticker": "NVDA"})
        assert "time limit of 0.5 seconds" in answer.text
        assert answer.status_code == (200 if path.endswith("stream") else 503)
        assert client.get("/api/runs/active").json() == []
        (job,) = runtime.jobs.recent.values()
        status = client.get(f"/api/runs/{job.status.run_id}/status").json()

    assert status["state"] == "failed" and status["finished_at"]
    assert [(r.node_name, r.status) for r in log.records] == [
        ("planner", "ok"),
        ("synthesizer", "error"),
    ]
    assert (log.records[-1].error_message or "").startswith("Cancelled")
    assert not runtime.runs


@pytest.mark.unit
async def test_a_cancelled_call_is_logged_and_stays_cancelled() -> None:
    chat, log = _HangingChat(), _CallLog()
    client = _live_client(chat, log)

    class _Memo(BaseModel):
        text: str

    call = asyncio.create_task(
        client.complete_json(
            run_id="r",
            node_name="synthesizer",
            tier="strong",
            system_prompt="s",
            user_prompt="u",
            response_model=_Memo,
        )
    )
    await asyncio.wait_for(chat.writing.wait(), timeout=2)
    call.cancel()
    with pytest.raises(asyncio.CancelledError):
        await call
    assert [r.status for r in log.records] == ["error"]
    assert client.call_records == log.records


@pytest.mark.unit
async def test_a_call_log_that_cannot_be_written_is_warned_about_not_raised(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class _Broken:
        def log_call(self, record: LLMCallRecord) -> None:
            raise psycopg.OperationalError("connection refused")

    client = _live_client(_HangingChat(), _Broken())

    class _Plan(BaseModel):
        mode: str
        tickers: list[str]

    plan = await client.complete_json(
        run_id="r",
        node_name="planner",
        tier="fast",
        system_prompt="You are the Planner",
        user_prompt="u",
        response_model=_Plan,
    )
    assert plan.tickers == ["NVDA"]
    assert "was not written to llm_call_logs" in caplog.text


@pytest.mark.unit
async def test_the_time_limit_stops_at_saving_and_is_not_blamed_for_other_timeouts() -> None:
    spec = ReportRequest(query="q", tickers=["NVDA"], mode="single_stock", enable_verifier=True)

    async def saving(job: ReportJob) -> None:
        job.start_saving()
        await asyncio.sleep(0.2)

    async def provider_timeout(job: ReportJob) -> None:
        raise TimeoutError

    async def outcome(execute: Any) -> ReportJob:
        job = ReportJobs().start(spec, execute, refresh_id=None, key=None, time_limit_s=0.05)
        assert job.task
        await job.task
        return job

    assert (await outcome(saving)).status.state == "completed"
    failed = (await outcome(provider_timeout)).status
    assert failed.state == "failed" and "time limit" not in (failed.error or "")


@pytest.mark.unit
@pytest.mark.parametrize("enable_verifier", [True, False])
async def test_a_report_without_any_company_data_calls_no_writer_and_is_flagged(
    enable_verifier: bool,
) -> None:
    llm = _replay("ZZZZ")
    state = await _orchestrator(llm).run(
        query="q", tickers=["ZZZZ"], mode="single_stock", enable_verifier=enable_verifier
    )

    report = state["final_report"]
    assert [r.node_name for r in llm.call_records] == ["planner"]
    assert report.verification.status == "flagged" and report.revision_count == 0
    assert report.verification.unverified_numeric[0].startswith("No verified metrics for ZZZZ")
    assert report.verification.unverified_citations == []
    assert "Failing sources: " in report.report_markdown
    for source in ("fundamentals(ZZZZ)", "quant_risk(ZZZZ)"):
        assert source in report.report_markdown
    assert [e.node for e in state["trace_events"]][-2:] == ["synthesizer", "verifier"]
    ReportRun.read(serialize_run_state(state))  # the archive and the web client read it


@pytest.mark.unit
async def test_a_comparison_with_data_for_one_company_is_still_written() -> None:
    llm = _replay("NVDA", "ZZZZ")
    await _orchestrator(llm).run(query="q", tickers=["NVDA", "ZZZZ"], mode="peer_compare")
    assert "synthesizer" in [r.node_name for r in llm.call_records]


class _Index:
    """The two reads the API makes of the company index."""

    def __init__(
        self, *, error: Exception | None = None, listed: tuple[str, ...] = ("NVDA", "AMD")
    ) -> None:
        self.error = error
        self.listed = listed

    def annual_periods(self, tickers: list[str]) -> tuple[date, dict[str, date | None]]:
        if self.error:
            raise self.error
        return date(2026, 12, 22), {t: None for t in tickers if t in self.listed}

    def state(self) -> CatalogState:
        if self.error:
            raise self.error
        return CatalogState(companies=2, checked_at=datetime(2026, 12, 22, 10, tzinfo=UTC))


def _runtime_with_index(index: _Index, llm: ReplayLLMClient, **values: Any) -> AppRuntime:
    return AppRuntime(
        settings=_settings(**values),
        orchestrator=_orchestrator(llm),
        llm_client=llm,
        company_repo=cast(Any, index),
    )


def _paid_requests() -> list[tuple[str, dict[str, Any] | None]]:
    one, two = {"ticker": "ZZZZ"}, {"tickers": ["NVDA", "ZZZZ"]}
    return [
        ("/api/analyze", one),
        ("/api/analyze/stream", one),
        ("/api/analyze?background=true", one),
        ("/api/compare", two),
        ("/api/compare/stream", two),
        ("/api/runs/old/refresh", None),
    ]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("error", "status", "reason"),
    [
        (None, 422, "Not in the company index: ZZZZ."),
        (psycopg.OperationalError("connection refused"), 503, "Database unavailable"),
        (psycopg.errors.UndefinedTable("company_screen"), 503, "finlens db-init"),
    ],
)
def test_paid_work_is_refused_before_any_model_call(
    error: Exception | None, status: int, reason: str
) -> None:
    llm = _replay("ZZZZ")
    runtime = _runtime_with_index(_Index(error=error), llm)
    runtime.runs["old"] = {
        "run_id": "old",
        "query": "q",
        "report": {"mode": "single_stock", "tickers": ["ZZZZ"]},
    }
    client = TestClient(create_app(runtime=runtime), base_url="http://localhost")

    for path, body in _paid_requests():
        answer = client.post(path, json=body)
        assert (answer.status_code, reason in answer.json()["detail"]) == (status, True), path
    assert not llm.call_records and not runtime.jobs.recent


@pytest.mark.unit
def test_without_an_index_yet_a_report_starts_and_a_listed_ticker_always_does() -> None:
    for index, ticker in (
        (_Index(error=CatalogUnavailableError("not built")), "ZZZZ"),
        (_Index(), "NVDA"),
    ):
        llm = _replay(ticker)
        app = create_app(runtime=_runtime_with_index(index, llm))
        answer = TestClient(app, base_url="http://localhost").post(
            "/api/analyze", json={"ticker": ticker}
        )
        assert answer.status_code == 200, ticker
        assert llm.call_records


@pytest.mark.unit
@pytest.mark.parametrize(
    ("error", "reachable", "published"),
    [
        (None, True, True),
        (psycopg.OperationalError("connection refused"), False, False),
        (psycopg.errors.UndefinedTable("company_screen"), True, False),
    ],
)
def test_health_says_what_a_report_needs_without_giving_a_secret(
    error: Exception | None, reachable: bool, published: bool
) -> None:
    runtime = _runtime_with_index(
        _Index(error=error),
        _replay("NVDA"),
        LLM_API_KEY="sk-do-not-show",
        SEC_USER_AGENT="FinLens owner@finlens.test",
    )
    answer = TestClient(create_app(runtime=runtime), base_url="http://localhost").get("/health")

    assert answer.status_code == 200
    assert "sk-do-not-show" not in answer.text and "owner@" not in answer.text
    body = answer.json()
    assert body.pop("version")
    assert body == {
        "status": "ok",
        "database_reachable": reachable,
        "company_index_published": published,
        "company_index_checked_at": "2026-12-22T10:00:00Z" if published else None,
        "model_key_configured": True,
        "sec_user_agent_placeholder": False,
    }


@pytest.mark.unit
def test_server_logging_is_set_up_once_and_keeps_request_urls_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = logging.getLogger()
    monkeypatch.setattr(root, "handlers", [])
    levels = {name: logging.getLogger(name).level for name in ("", "httpx", "httpcore")}
    try:
        configure_logging("INFO")
        configure_logging("INFO")
        (handler,) = root.handlers
        assert handler.formatter and handler.formatter._fmt
        for part in ("asctime", "levelname", "name", "message"):
            assert f"%({part})s" in handler.formatter._fmt
        assert root.level == logging.INFO
        assert not logging.getLogger("httpx").isEnabledFor(logging.INFO)
        assert not logging.getLogger("httpcore").isEnabledFor(logging.INFO)
    finally:
        for name, level in levels.items():
            logging.getLogger(name).setLevel(level)


@pytest.mark.unit
def test_serve_warns_about_settings_that_will_fail(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import uvicorn

    import finlens.api.app as api_app

    served: dict[str, Any] = {}
    levels: list[str] = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **kwargs: served.update(kwargs))
    monkeypatch.setattr(api_app, "create_app", lambda **_: object())
    monkeypatch.setattr(cli_main, "configure_logging", levels.append)

    monkeypatch.setattr(cli_main, "get_settings", lambda: _settings(LOG_LEVEL="warning"))
    assert CliRunner().invoke(cli_main.app, ["serve"]).exit_code == 0
    warned = [r.getMessage() for r in caplog.records if r.name == cli_main.__name__]
    assert [w.split()[0] for w in warned] == ["SEC_USER_AGENT", "LLM_API_KEY"]
    assert levels == ["WARNING"] and served["log_config"] is None

    caplog.clear()
    ready = _settings(LLM_API_KEY="k", SEC_USER_AGENT="FinLens owner@finlens.test")
    monkeypatch.setattr(cli_main, "get_settings", lambda: ready)
    assert CliRunner().invoke(cli_main.app, ["serve"]).exit_code == 0
    assert not [r for r in caplog.records if r.name == cli_main.__name__]


@pytest.mark.unit
def test_a_server_that_writes_no_report_does_not_ask_for_the_model_key() -> None:
    unset = _settings()

    assert [w.split()[0] for w in unset.setup_warnings()] == ["SEC_USER_AGENT", "LLM_API_KEY"]
    assert [w.split()[0] for w in unset.setup_warnings(writes_reports=False)] == ["SEC_USER_AGENT"]
