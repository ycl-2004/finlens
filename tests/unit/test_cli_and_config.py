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
        fiscal_year=2025,
        fiscal_quarter="Q1",
        period_end=date(2024, 4, 28),
        filed_date=date(2024, 5, 29),
        revenue=26_044_000_000.0,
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

    # Missing debt -> explicitly announces DCF skipped
    mode_state["statements"] = [stmt_full.model_copy(update={"total_debt": None})]
    mode_state["quarters"] = []
    res_no_debt = runner.invoke(cli_main.app, ["snapshot", "NVDA"])
    assert res_no_debt.exit_code == 0
    assert "Illustrative DCF skipped" in res_no_debt.output

    # Empty statements -> exits with code 1
    mode_state["statements"] = []
    res_empty = runner.invoke(cli_main.app, ["snapshot", "NVDA"])
    assert res_empty.exit_code == 1
    assert "No annual SEC XBRL statements found" in res_empty.output


@pytest.mark.unit
def test_cli_analyze_compare_and_eval_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    import finlens.api.deps as api_deps

    # compare with < 2 tickers fails fast before building runtime
    res_one = runner.invoke(cli_main.app, ["compare", "NVDA"])
    assert res_one.exit_code == 1
    assert "at least 2 tickers" in res_one.output

    # eval with invalid mode fails fast
    res_bad_mode = runner.invoke(cli_main.app, ["eval", "--modes", "nonexistent_mode"])
    assert res_bad_mode.exit_code == 1
    assert "Invalid mode" in res_bad_mode.output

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

    archived_flag["ok"] = False
    res_cmp = runner.invoke(cli_main.app, ["compare", "nvda", "amd", "-q", "Check margins"])
    assert res_cmp.exit_code == 0
    assert "VERIFIED" in res_cmp.output
    assert "Run not saved" in res_cmp.output
    assert captured[-1]["mode"] == "peer_compare"
    assert captured[-1]["tickers"] == ["NVDA", "AMD"]
