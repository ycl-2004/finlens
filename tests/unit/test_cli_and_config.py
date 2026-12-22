"""Offline unit tests for typed Settings configuration and Typer CLI commands."""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError
from typer.testing import CliRunner

from finlens.cli import main as cli_main
from finlens.config import Settings
from finlens.domain.schemas import (
    AnnualFinancialStatement,
    CompanyIdentity,
    EquityResearchReport,
    MarketSnapshot,
    PriceBar,
    Provenance,
    QuarterlyFinancialStatement,
    RiskFreeRateQuote,
    VerificationResult,
)

runner = CliRunner()


@pytest.mark.unit
def test_settings_env_overrides_and_validation_bounds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SEC_RATE_LIMIT_RPS", "5.5")
    monkeypatch.setenv("EMBEDDING_DIM", "512")
    monkeypatch.setenv("LLM_FAST_MODEL", "custom-fast")
    cfg = Settings(_env_file=None)  # type: ignore[call-arg]
    assert cfg.sec_rate_limit_rps == pytest.approx(5.5)
    assert cfg.embedding_dim == 512
    assert cfg.llm_fast_model == "custom-fast"

    with pytest.raises(ValidationError):
        Settings(_env_file=None, SEC_RATE_LIMIT_RPS=25.0)  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        Settings(_env_file=None, EMBEDDING_DIM=16)  # type: ignore[call-arg]
    with pytest.raises(ValidationError):  # above the HNSW index limit (text-embedding-3-large)
        Settings(_env_file=None, EMBEDDING_DIM=3072)  # type: ignore[call-arg]


@pytest.mark.unit
def test_cli_db_init_prints_redacted_url_without_password(monkeypatch: pytest.MonkeyPatch) -> None:
    called = {"init": False}

    class _FakeDb:
        def __init__(self, url: str, *, embedding_dim: int = 384) -> None:
            self._url = url

        @property
        def redacted_url(self) -> str:
            return "host=localhost port=5433 dbname=finlens user=finlens"

        def init_schema(self) -> None:
            called["init"] = True

    monkeypatch.setattr(
        cli_main,
        "get_settings",
        lambda: Settings(DATABASE_URL="postgresql://finlens:topsecret@localhost:5433/finlens"),
    )
    monkeypatch.setattr(cli_main, "DatabaseManager", _FakeDb)

    res = runner.invoke(cli_main.app, ["db-init"])
    assert res.exit_code == 0
    assert called["init"] is True
    assert "topsecret" not in res.output
    assert "host=localhost" in res.output


def _sample_bars() -> list[PriceBar]:
    start = date(2025, 1, 2)
    closes = [100.0, 102.0, 101.0, 105.0, 107.0, 106.0]
    return [
        PriceBar(
            trade_date=start + timedelta(days=i),
            open=c,
            high=c,
            low=c,
            close=c,
            adj_close=c,
            volume=1_000_000,
        )
        for i, c in enumerate(closes)
    ]


@pytest.mark.unit
def test_cli_snapshot_renders_dcf_ttm_skips_missing_debt_and_exits_on_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stmt_full = AnnualFinancialStatement(
        ticker="NVDA",
        cik="0001045810",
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
        cash_and_equivalents=8_589_000_000.0,
        total_debt=8_463_000_000.0,
        diluted_shares=24_804_000_000.0,
    )
    q1 = QuarterlyFinancialStatement(
        ticker="NVDA",
        cik="0001045810",
        fiscal_year=2026,
        fiscal_quarter="Q1",
        period_end=date(2025, 4, 27),
        filed_date=date(2025, 5, 28),
        revenue=44_062_000_000.0,
    )
    mode_state: dict[str, Any] = {"statements": [stmt_full], "quarters": [q1]}

    class _FakeSec:
        def __init__(self, **kwargs: object) -> None:
            pass

        async def fetch_all_statements(
            self, ticker: str, *, years: int = 5, quarters: int = 8
        ) -> tuple[
            CompanyIdentity, list[AnnualFinancialStatement], list[QuarterlyFinancialStatement]
        ]:
            return (
                CompanyIdentity(ticker=ticker, cik="0001045810", company_name="NVIDIA CORP"),
                mode_state["statements"],
                mode_state["quarters"],
            )

    class _FakeMarket:
        async def fetch_market_snapshot(self, ticker: str, *, period: str = "1y") -> MarketSnapshot:
            bars = _sample_bars()
            return MarketSnapshot(
                ticker=ticker,
                as_of_date=bars[-1].trade_date,
                current_price=106.0,
                market_cap=2_600_000_000_000.0,
                bars=bars,
            )

        async def fetch_price_bars(self, ticker: str, *, period: str = "1y") -> list[PriceBar]:
            return _sample_bars()

    class _FakeFred:
        def __init__(self, **kwargs: object) -> None:
            pass

        async def fetch_risk_free_rate(self) -> RiskFreeRateQuote:
            return RiskFreeRateQuote(
                series_id="DGS10",
                rate=0.0425,
                as_of_date=date(2025, 2, 1),
                is_fallback=True,
                provenance=Provenance(
                    source="fred", identifier="fallback:DGS10:test", as_of_date=date(2025, 2, 1)
                ),
            )

    monkeypatch.setattr(cli_main, "SecEdgarProvider", _FakeSec)
    monkeypatch.setattr(cli_main, "YFinanceMarketProvider", _FakeMarket)
    monkeypatch.setattr(cli_main, "FredMacroProvider", _FakeFred)

    # Full data -> renders metrics, Illustrative 5Y DCF, and Quarterly summary
    res = runner.invoke(cli_main.app, ["snapshot", "nvda"])
    assert res.exit_code == 0
    assert "NVIDIA CORP (NVDA)" in res.output
    assert "Illustrative 5Y DCF" in res.output
    assert "Recent Quarterly" in res.output
    # One fiscal year and one quarter: the defaulted growth and the missing TTM are stated
    assert "DCF growth uses a default of 10%" in res.output
    assert "need 4 quarters for TTM" in res.output

    # A quarter older than the latest 10-K is not shown as the recent quarter
    mode_state["quarters"] = [
        q1.model_copy(update={"fiscal_year": 2025, "period_end": date(2024, 4, 28)})
    ]
    res_stale = runner.invoke(cli_main.app, ["snapshot", "NVDA"])
    assert res_stale.exit_code == 0
    assert "Recent Quarterly" not in res_stale.output
    assert "Quarterly data ends 2024-04-28 (FY2025Q1)" in res_stale.output

    # Missing debt -> explicitly announces DCF skipped
    mode_state["statements"] = [stmt_full.model_copy(update={"total_debt": None})]
    mode_state["quarters"] = []
    res_no_debt = runner.invoke(cli_main.app, ["snapshot", "NVDA"])
    assert res_no_debt.exit_code == 0
    assert "Illustrative 5Y DCF" not in res_no_debt.output
    assert "FCFF DCF skipped because total debt or cash is missing" in res_no_debt.output

    # Empty statements -> exits with code 1
    mode_state["statements"] = []
    res_empty = runner.invoke(cli_main.app, ["snapshot", "NVDA"])
    assert res_empty.exit_code == 1
    assert "No annual SEC XBRL statements found" in res_empty.output

    # An unreachable source -> one line that names the reason, no traceback
    async def _quote_outage(*args: object, **kwargs: object) -> MarketSnapshot:
        raise ConnectionError("Yahoo Finance timed out. Retry later.")

    monkeypatch.setattr(_FakeMarket, "fetch_market_snapshot", _quote_outage)
    res_outage = runner.invoke(cli_main.app, ["snapshot", "NVDA"])
    assert res_outage.exit_code == 1
    assert isinstance(res_outage.exception, SystemExit)
    assert "Yahoo Finance timed out" in res_outage.output


@pytest.mark.unit
def test_cli_analyze_compare_and_eval_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    import finlens.api.deps as api_deps

    # compare outside 2 to 4 distinct tickers fails fast before building runtime, like the API
    for bad in (["NVDA"], ["NVDA", "nvda"], ["NVDA", "AMD", "AAPL", "MSFT", "GOOGL"]):
        res_bad = runner.invoke(cli_main.app, ["compare", *bad])
        assert res_bad.exit_code == 1, bad
        assert "2 to 4 distinct US tickers" in res_bad.output
    res_bad_ticker = runner.invoke(cli_main.app, ["analyze", "NV DA;"])
    assert res_bad_ticker.exit_code == 1
    assert "Provide one US ticker" in res_bad_ticker.output

    # eval with invalid mode fails fast
    res_bad_mode = runner.invoke(cli_main.app, ["eval", "--modes", "nonexistent_mode"])
    assert res_bad_mode.exit_code == 1
    assert "Invalid mode" in res_bad_mode.output
    res_no_mode = runner.invoke(cli_main.app, ["eval", "--modes", ","])
    assert res_no_mode.exit_code == 1
    assert "No mode given" in res_no_mode.output

    # analyze & compare happy path with mocked runtime (archive False vs True)
    captured: list[dict[str, Any]] = []
    archived_flag = {"ok": True}

    class _FakeOrch:
        async def run(self, **kwargs: Any) -> dict[str, Any]:
            from typing import Literal

            captured.append(kwargs)
            status: Literal["verified", "skipped"] = (
                "verified" if kwargs["enable_verifier"] else "skipped"
            )
            return {
                "run_id": "run-cli-1",
                "query": kwargs["query"],
                "final_report": EquityResearchReport(
                    run_id="run-cli-1",
                    mode=kwargs["mode"],
                    tickers=kwargs["tickers"],
                    as_of_date=date(2026, 12, 13),
                    executive_summary="Summary.",
                    report_markdown="## Verified Report",
                    verification=VerificationResult(
                        status=status,
                        numeric_pass_rate=1.0 if status == "verified" else 0.0,
                        citation_pass_rate=1.0 if status == "verified" else 0.0,
                    ),
                ),
            }

    async def _save_run(payload: dict[str, Any]) -> bool:
        return archived_flag["ok"]

    fake_runtime = SimpleNamespace(orchestrator=_FakeOrch(), save_run=_save_run)
    monkeypatch.setattr(api_deps, "build_runtime", lambda: fake_runtime)

    res_an = runner.invoke(cli_main.app, ["analyze", "nvda", "--no-verify"])
    assert res_an.exit_code == 0
    assert "SKIPPED" in res_an.output
    assert "Run saved: GET /api/runs/run-cli-1" in res_an.output
    assert captured[-1]["enable_verifier"] is False
    assert captured[-1]["tickers"] == ["NVDA"]

    # A share class is canonicalized the way the API and the filing index key it
    assert runner.invoke(cli_main.app, ["analyze", "brk.b"]).exit_code == 0
    assert captured[-1]["tickers"] == ["BRK-B"]

    archived_flag["ok"] = False
    res_cmp = runner.invoke(cli_main.app, ["compare", "nvda", "amd", "-q", "Check margins"])
    assert res_cmp.exit_code == 0
    assert "VERIFIED" in res_cmp.output
    assert "Run not saved" in res_cmp.output
    assert captured[-1]["mode"] == "peer_compare"
    assert captured[-1]["tickers"] == ["NVDA", "AMD"]


@pytest.mark.unit
def test_cli_ingest_exits_nonzero_when_nothing_is_stored(monkeypatch: pytest.MonkeyPatch) -> None:
    import psycopg

    import finlens.agents.nodes.filing_rag as filing_rag
    import finlens.rag.embeddings as embeddings
    from finlens.rag.embeddings import DeterministicHashEmbedder

    monkeypatch.setattr(
        embeddings, "create_embedding_provider", lambda _: DeterministicHashEmbedder(dimension=64)
    )
    identity = CompanyIdentity(ticker="NVDA", cik="0001045810", company_name="NVIDIA CORP")
    outcome: dict[str, Any] = {}

    async def _ingest(ticker: str, **_: object) -> tuple[CompanyIdentity, int, int]:
        if "error" in outcome:
            raise outcome["error"]
        return identity, outcome["docs"], outcome["chunks"]

    monkeypatch.setattr(filing_rag, "ingest_latest_filings", _ingest)

    # The database rejected the write: say so and fail, never a green "Ingested"
    outcome["error"] = psycopg.OperationalError("connection refused")
    res_db_down = runner.invoke(cli_main.app, ["ingest", "NVDA"])
    assert res_db_down.exit_code == 1
    assert "nothing was stored" in res_db_down.output
    assert "Ingested" not in res_db_down.output

    # Nothing downloaded or chunked: the stored index was not replaced
    outcome.clear()
    outcome.update(docs=0, chunks=0)
    res_empty = runner.invoke(cli_main.app, ["ingest", "NVDA"])
    assert res_empty.exit_code == 1
    assert "No filing text was indexed" in res_empty.output

    outcome.update(docs=3, chunks=41)
    res_ok = runner.invoke(cli_main.app, ["ingest", "NVDA"])
    assert res_ok.exit_code == 0
    assert "Ingested 41 SEC filing chunks" in res_ok.output
