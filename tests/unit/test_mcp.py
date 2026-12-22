"""The draft check and the MCP tools, offline on the benchmark's frozen figures."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any, cast

import psycopg
import pytest
from fastapi.testclient import TestClient
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from finlens.agents.drafts import check_company_draft
from finlens.agents.graph import FinLensOrchestrator
from finlens.agents.llm_client import ReplayLLMClient
from finlens.agents.state import FinLensState
from finlens.api.app import create_app
from finlens.api.deps import AppRuntime
from finlens.config import Settings
from finlens.domain.history import RunPage, RunQuery
from finlens.domain.schemas import EquityResearchReport, FilingChunk, VerificationResult
from finlens.domain.screener import (
    CompanyCategories,
    CompanyFilters,
    CompanyMatch,
    CompanyPage,
    CompanyQuery,
)
from finlens.evals.run_eval import FrozenSnapshotProviders
from finlens.mcp.server import build_server
from finlens.providers.protocols import ResearchMarketProvider
from finlens.rag.embeddings import DeterministicHashEmbedder
from finlens.rag.retriever import HybridFilingRetriever
from finlens.storage.company_repo import CompanyRepository
from finlens.storage.filing_repo import FilingRepository
from finlens.storage.run_repo import AnalysisRunRepository

SNAPSHOT = Path(__file__).resolve().parents[2] / "evals" / "dataset" / "eval_snapshot_15.json"
# NVDA in the frozen figures: FY2026 revenue 215.938e9, FY2025 revenue 130.497e9
TRUE_DRAFT = (
    "NVDA FY2026 revenue was $215.94B at a gross margin of 71.07%. "
    "A year earlier, FY2025 revenue was $130.50B."
)
WRONG_DRAFT = "NVDA revenue was USD 315.94 billion, or 3159 亿, at 48.5 times earnings."


class _Providers(FrozenSnapshotProviders):
    """Counts the fetches, and fails the market on request."""

    def __init__(self) -> None:
        super().__init__(json.loads(SNAPSHOT.read_bytes()))
        self.fetches = 0
        self.market_down = False

    async def resolve_company(self, ticker: str) -> Any:
        self.fetches += 1
        return await super().resolve_company(ticker)

    async def fetch_market_snapshot(self, ticker: str, *, period: str = "1y") -> Any:
        if self.market_down:
            raise TimeoutError("quote timed out")
        return await super().fetch_market_snapshot(ticker, period=period)


class _Filings:
    def __init__(self, chunks: Sequence[FilingChunk], *, down: bool = False) -> None:
        self._chunks = {chunk.chunk_id: chunk for chunk in chunks}
        self._down = down

    def _answer(self) -> None:
        if self._down:
            raise psycopg.OperationalError("connection refused")

    def latest_filing_dates(self, ticker: str) -> dict[str, date]:
        self._answer()
        return {}

    def by_ids(self, chunk_ids: Sequence[str]) -> list[FilingChunk]:
        self._answer()
        return [self._chunks[i] for i in chunk_ids if i in self._chunks]


class _Catalog:
    def __init__(self) -> None:
        self.asked: CompanyQuery | None = None

    def search(self, query: CompanyQuery) -> CompanyPage:
        self.asked = query
        company = CompanyMatch(
            ticker="NVDA",
            cik="0001045810",
            company_name="NVIDIA CORP",
            tickers=["NVDA"],
            sector="Technology",
            industry="Semiconductors",
            coverage="full",
            reasons=[],
            latest_fy_end=date(2026, 1, 25),
            ttm_available=True,
            as_of_date=date(2026, 12, 21),
            metrics={"market_cap_usd": 3.4e12, "pe_ratio": 28.4, "roe_pct": 76.3},
        )
        return CompanyPage(
            items=[company], total=1, offset=0, limit=query.limit, as_of_date=date(2026, 12, 21)
        )

    def categories(self, filters: CompanyFilters) -> CompanyCategories:
        return CompanyCategories(
            total=1,
            ticker_count=1,
            as_of_date=date(2026, 12, 21),
            coverage={"full": 1},
            sectors={"Technology": 1},
            industries={"Semiconductors": 1},
            metric_units={},
            metric_counts={},
        )


class _Archive:
    def __init__(self) -> None:
        report = EquityResearchReport(
            run_id="run-1",
            mode="single_stock",
            tickers=["NVDA"],
            as_of_date=date(2026, 12, 21),
            executive_summary="Summary",
            report_markdown="Memo",
            verification=VerificationResult(
                status="verified", numeric_pass_rate=1.0, citation_pass_rate=1.0
            ),
        )
        self.saved = {
            "run_id": "run-1",
            "created_at": "2026-12-21T08:00:00+00:00",
            "query": "How is NVDA doing?",
            "report": report.model_dump(mode="json"),
        }

    def page(self, query: RunQuery) -> RunPage:
        row = {
            "run_id": "run-1",
            "created_at": self.saved["created_at"],
            "query": self.saved["query"],
            "mode": "single_stock",
            "tickers": ["NVDA"],
            "verification_status": "verified",
            "revision_count": 0,
            "refresh_count": 0,
        }
        return RunPage(
            items=[row] if query.ticker in (None, "NVDA") else [], total=1, source="postgres"
        )

    def get(self, run_id: str) -> dict[str, Any] | None:
        return self.saved if run_id == "run-1" else None


class _Service:
    """A runtime on the frozen figures and the tools built on it."""

    def __init__(self, *, filings_down: bool = False, stored: bool = True) -> None:
        self.providers = _Providers()
        self.llm = ReplayLLMClient(lambda *_: "{}")
        self.chunks = self.providers.all_chunks
        retriever = HybridFilingRetriever(embedder=DeterministicHashEmbedder(dimension=64))
        retriever.index_chunks(self.chunks)
        self.catalog = _Catalog()
        self.runtime = AppRuntime(
            settings=Settings(_env_file=None),  # type: ignore[call-arg]
            orchestrator=FinLensOrchestrator(
                llm_client=self.llm,
                sec_provider=self.providers,
                market_provider=self.providers,
                macro_provider=self.providers,
                retriever=retriever,
            ),
            llm_client=self.llm,
            market=cast(ResearchMarketProvider, self.providers),
            filing_repo=cast(FilingRepository, _Filings(self.chunks, down=filings_down))
            if stored
            else None,
            company_repo=cast(CompanyRepository, self.catalog) if stored else None,
            run_repo=cast(AnalysisRunRepository, _Archive()) if stored else None,
        )
        self.server: MCPServer = build_server(self.runtime)

    async def call(self, tool: str, **arguments: Any) -> Any:
        result = await self.server.call_tool(tool, arguments)
        return result.structured_content  # type: ignore[union-attr]

    async def text(self, tool: str, **arguments: Any) -> str:
        result = await self.server.call_tool(tool, arguments)
        return result.content[0].text  # type: ignore[union-attr]


@pytest.mark.unit
async def test_the_tools_are_documented_typed_and_none_writes_a_report() -> None:
    tools = {tool.name: tool for tool in await _Service().server.list_tools()}
    assert set(tools) == {
        "company_snapshot",
        "financial_history",
        "price_history",
        "value_dcf",
        "screen_companies",
        "search_filings",
        "read_filing_excerpts",
        "verify_draft",
        "list_reports",
        "read_report",
    }
    for tool in tools.values():
        assert tool.description and tool.output_schema and tool.annotations
    # Only the filing search changes anything, and that is FinLens's own index
    assert [name for name, tool in tools.items() if not tool.annotations.read_only_hint] == [  # type: ignore[union-attr]
        "search_filings"
    ]


@pytest.mark.unit
async def test_a_snapshot_names_the_source_of_each_figure_and_fits_a_context() -> None:
    service = _Service()
    snapshot = await service.call("company_snapshot", ticker="nvda")
    revenue = snapshot["figures"]["revenue_usd"]
    assert (revenue["value"], revenue["unit"], revenue["period"]) == (215.938e9, "USD", "FY2026")
    assert revenue["source"] == "CIK0001045810:Revenues:FY2026"
    assert snapshot["figures"]["gross_margin_pct"]["formula"]
    assert (snapshot["ticker"], snapshot["errors"]) == ("NVDA", [])
    # The web client's payload for the same company is about 90 KB
    assert len(await service.text("company_snapshot", ticker="NVDA")) < 20_000


@pytest.mark.unit
async def test_the_tools_about_one_company_share_one_fetch() -> None:
    service = _Service()
    await service.call("company_snapshot", ticker="NVDA")
    await service.call("financial_history", ticker="NVDA")
    await service.call("value_dcf", ticker="NVDA")
    await service.call("verify_draft", draft=TRUE_DRAFT, tickers=["NVDA"])
    assert service.providers.fetches == 1
    # The web client's own button always fetches again
    await service.runtime.live_snapshot("NVDA")
    assert service.providers.fetches == 2
    assert not service.llm.call_records


@pytest.mark.unit
async def test_a_snapshot_that_a_source_failed_for_is_fetched_again() -> None:
    service = _Service()
    service.providers.market_down = True
    failed = await service.call("company_snapshot", ticker="NVDA")
    assert "pe_ratio" not in failed["figures"] and "quote unavailable" in " ".join(failed["notes"])
    service.providers.market_down = False
    assert "pe_ratio" in (await service.call("company_snapshot", ticker="NVDA"))["figures"]


@pytest.mark.unit
async def test_statement_history_returns_the_asked_columns_with_their_tags() -> None:
    service = _Service()
    history = await service.call(
        "financial_history", ticker="NVDA", periods=2, fields=["revenue", "gross_margin_pct"]
    )
    assert [row["period"] for row in history["rows"]] == ["FY2025", "FY2026"]
    assert history["rows"][-1]["values"] == {"revenue": 215.938e9, "gross_margin_pct": 71.07}
    assert history["rows"][-1]["sec_tags"] == {"revenue": "Revenues"}
    quarters = await service.call("financial_history", ticker="NVDA", frequency="quarterly")
    assert quarters["rows"][-1]["period"] == "FY2027Q3" and len(quarters["rows"]) == 5
    with pytest.raises(ToolError, match="Unknown fields: bogus"):
        await service.call("financial_history", ticker="NVDA", fields=["bogus"])


@pytest.mark.unit
async def test_prices_are_sampled_with_both_ends_and_the_trough() -> None:
    prices = await _Service().call("price_history", ticker="NVDA", max_points=12)
    days = [point["date"] for point in prices["points"]]
    assert prices["trading_days"] == 250 and len(days) <= 12 and days == sorted(days)
    assert prices["base_date"] == days[0] and days[-1] == "2026-12-18"
    assert prices["trough"]["drawdown_pct"] == min(p["drawdown_pct"] for p in prices["points"]) or (
        prices["trough"]["date"] not in days
    )


@pytest.mark.unit
async def test_a_valuation_gives_three_cases_or_the_one_the_caller_sets() -> None:
    service = _Service()
    cases = await service.call("value_dcf", ticker="NVDA")
    assert list(cases["cases"]) == ["base", "bear", "bull"]
    assert (
        cases["cases"]["bear"]["implied_share_price"]
        < cases["cases"]["base"]["implied_share_price"]
    )
    assert len(cases["sensitivity"]) == 25 and cases["implied_growth_rate"] > 0.18
    custom = await service.call("value_dcf", ticker="NVDA", wacc=0.10)
    assert list(custom["cases"]) == ["custom"]
    inputs = custom["cases"]["custom"]["inputs"]
    assert (inputs["wacc"], inputs["fcf_growth_rate"]) == (0.10, 0.18)
    assert (
        custom["cases"]["custom"]["implied_share_price"]
        > cases["cases"]["base"]["implied_share_price"]
    )
    with pytest.raises(ToolError, match="wacc"):
        await service.call("value_dcf", ticker="NVDA", wacc=0.02)


@pytest.mark.unit
async def test_a_draft_is_checked_against_figures_the_caller_cannot_supply() -> None:
    service = _Service()
    backed = await service.call("verify_draft", draft=TRUE_DRAFT, tickers=["NVDA"])
    assert (backed["status"], backed["figures_checked"]) == ("backed", 3)
    wrong = await service.call("verify_draft", draft=WRONG_DRAFT, tickers=["nvda"])
    assert (wrong["status"], len(wrong["unbacked_figures"])) == ("unbacked", 2)
    assert wrong["unread_numbers"] == ["3159 亿"]
    # Each company's figures back only what the draft says about that company
    swapped = await service.call(
        "verify_draft",
        draft="AMD's revenue was $215.94B while NVDA made $34.64B.",
        tickers=["NVDA", "AMD"],
    )
    assert len(swapped["unbacked_figures"]) == 2
    with pytest.raises(ToolError, match="Unknown SEC ticker"):
        await service.call("verify_draft", draft=TRUE_DRAFT, tickers=["NVDA", "ZZZZ"])


@pytest.mark.unit
async def test_a_citation_is_checked_against_the_stored_excerpt() -> None:
    service = _Service()
    chunk = next(c for c in service.chunks if c.ticker == "NVDA")
    cited = await service.call(
        "verify_draft",
        draft=f"Risks are disclosed [{chunk.chunk_id}] and [NVDA:10-K:2026-02-25:Item9Z:999].",
        tickers=["NVDA"],
    )
    assert (cited["citations_checked"], len(cited["unbacked_citations"])) == (2, 1)
    read = await service.call("read_filing_excerpts", chunk_ids=[chunk.chunk_id, "missing"])
    assert [e["text"] for e in read["excerpts"]] == [chunk.content] and read["missing"] == [
        "missing"
    ]
    found = await service.call("search_filings", ticker="NVDA", query="export controls", top_k=3)
    assert 1 <= len(found["result"]) <= 3
    assert {e["ticker"] for e in found["result"]} == {"NVDA"}


@pytest.mark.unit
async def test_a_stored_tool_says_so_when_the_database_does_not_answer() -> None:
    down = _Service(filings_down=True)
    for tool, arguments in (
        ("search_filings", {"ticker": "NVDA", "query": "export controls"}),
        ("read_filing_excerpts", {"chunk_ids": ["x"]}),
        ("verify_draft", {"draft": "See [NVDA:10-K:2026-02-25:Item1A:000].", "tickers": ["NVDA"]}),
    ):
        with pytest.raises(ToolError, match="docker compose up"):
            await down.call(tool, **arguments)
    # A draft that cites nothing needs no database
    assert (await down.call("verify_draft", draft=TRUE_DRAFT, tickers=["NVDA"]))[
        "status"
    ] == "backed"
    bare = _Service(stored=False)
    for tool, arguments in (
        ("screen_companies", {}),
        ("list_reports", {}),
        ("read_report", {"run_id": "run-1"}),
    ):
        with pytest.raises(ToolError, match="not configured"):
            await bare.call(tool, **arguments)


@pytest.mark.unit
async def test_a_screen_returns_the_columns_it_was_filtered_and_sorted_on() -> None:
    service = _Service()
    screen = await service.call(
        "screen_companies", filters=["pe_ratio:lt:30"], sort_by="roe_pct", order="desc"
    )
    assert service.catalog.asked is not None and service.catalog.asked.filter == ["pe_ratio:lt:30"]
    assert screen["rows"][0]["metrics"] == {
        "market_cap_usd": 3.4e12,
        "pe_ratio": 28.4,
        "roe_pct": 76.3,
    }
    assert screen["units"] == {"market_cap_usd": "USD", "pe_ratio": "multiple", "roe_pct": "pct"}
    assert (screen["total"], screen["sectors"]) == (1, {"Technology": 1})
    with pytest.raises(ToolError, match="metric:operator:number"):
        await service.call("screen_companies", filters=["pe below 20"])
    with pytest.raises(ToolError, match="Unknown metrics: beta"):
        await service.call("screen_companies", metrics=["beta"])


@pytest.mark.unit
async def test_saved_reports_are_listed_and_read_without_their_charts() -> None:
    service = _Service()
    listed = await service.call("list_reports", ticker="NVDA")
    assert [row["run_id"] for row in listed["result"]] == ["run-1"]
    report = await service.call("read_report", run_id="run-1")
    assert (report["report_markdown"], report["verification"]["status"]) == ("Memo", "verified")
    assert "price_series" not in report
    with pytest.raises(ToolError, match="No saved report"):
        await service.call("read_report", run_id="run-2")


@pytest.mark.unit
async def test_the_draft_check_refuses_what_it_cannot_check() -> None:
    service = _Service()

    async def figures(ticker: str) -> FinLensState:
        return await service.runtime.live_snapshot(ticker)

    with pytest.raises(ValueError, match="1 to 4 tickers"):
        await check_company_draft("x", [], snapshot=figures, load_chunks=None)
    with pytest.raises(ConnectionError, match="citations cannot be checked"):
        await check_company_draft(
            "See [NVDA:10-K:2026-02-25:Item1A:000].", ["NVDA"], snapshot=figures, load_chunks=None
        )
    # A source that failed is named: the figures it feeds are reported as unbacked
    service.providers.market_down = True
    check = await check_company_draft(
        "NVDA trades at a P/E of 28.40x.", ["NVDA"], snapshot=figures, load_chunks=None
    )
    assert check.status == "unbacked" and check.data_errors


@pytest.mark.unit
def test_the_draft_check_is_served_over_http() -> None:
    service = _Service()
    with TestClient(create_app(runtime=service.runtime), base_url="http://localhost") as client:
        backed = client.post("/api/drafts/check", json={"draft": TRUE_DRAFT, "tickers": ["nvda"]})
        assert backed.status_code == 200 and backed.json()["status"] == "backed"
        wrong = client.post("/api/drafts/check", json={"draft": WRONG_DRAFT, "tickers": ["NVDA"]})
        assert wrong.json()["status"] == "unbacked"
        unknown = client.post("/api/drafts/check", json={"draft": "x", "tickers": ["ZZZZ"]})
        assert unknown.status_code == 404
        many = client.post(
            "/api/drafts/check", json={"draft": "x", "tickers": ["A", "B", "C", "D", "E"]}
        )
        assert many.status_code == 422
    assert not service.llm.call_records
