"""Offline unit tests for evaluation scoring, aggregation, and the 3-way ablation runner."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path

import pytest

from finlens.agents.llm_client import LLMClient, ModelTier, ReplayLLMClient
from finlens.config import Settings
from finlens.domain.schemas import LLMCallRecord, NumericClaim, PriceBar, RiskFreeRateQuote
from finlens.evals.metrics import (
    aggregate_mode_outcomes,
    render_ablation_markdown,
    score_expected_metrics,
    values_match_within_tolerance,
)
from finlens.evals.run_eval import load_eval_questions, run_ablation_suite
from finlens.evals.schemas import (
    AblationReport,
    EvalMode,
    EvalQuestion,
    ExpectedMetricTarget,
    QuestionEvalOutcome,
)
from finlens.providers.fred import FredMacroProvider
from finlens.providers.market_data import YFinanceMarketProvider
from finlens.rag.embeddings import DeterministicHashEmbedder


@pytest.mark.unit
def test_tolerance_and_prose_fallback_scoring() -> None:
    assert values_match_within_tolerance(
        reported=215.94,
        reported_unit="USD_B",
        expected=215_938_000_000.0,
        expected_unit="USD",
    )
    assert not values_match_within_tolerance(
        reported=230.0,
        reported_unit="USD_B",
        expected=215_938_000_000.0,
        expected_unit="USD",
    )
    assert values_match_within_tolerance(
        reported=71.10,
        reported_unit="pct",
        expected=71.07,
        expected_unit="pct",
    )

    targets = [
        ExpectedMetricTarget(
            metric_key="NVDA:revenue_usd",
            expected_value=215_938_000_000.0,
            unit="USD",
            provenance_id="CIK0001045810:Revenues:FY2026",
        ),
        ExpectedMetricTarget(
            metric_key="NVDA:gross_margin_pct",
            expected_value=71.07,
            unit="pct",
            provenance_id="computed:NVDA:gross_margin_pct:FY2026",
        ),
    ]
    matched, total = score_expected_metrics(
        expected_targets=targets,
        numeric_claims=[
            NumericClaim(
                claim_text="Revenue $215.94B",
                metric_name="revenue_usd",
                reported_value=215.94,
                unit="USD_B",
                source_metric_id="NVDA:revenue_usd",
            )
        ],
        report_markdown="FY2026 gross margin reached 71.07%.",
    )
    assert (matched, total) == (2, 2)

    # A prose-only answer may spell the scale as bn, mn or thousand
    for prose in (
        "Revenue was $215.94bn.",
        "Revenue was $215,938mn.",
        "Revenue: 215,938,000 thousand",
    ):
        assert score_expected_metrics(
            expected_targets=targets[:1], numeric_claims=[], report_markdown=prose
        ) == (1, 1), prose
    assert score_expected_metrics(
        expected_targets=targets[:1], numeric_claims=[], report_markdown="Revenue was $115.94bn."
    ) == (0, 1)

    # A plain ratio may be written as a multiple, in the text and in a claim
    beta = ExpectedMetricTarget(
        metric_key="NVDA:beta", expected_value=2.45, unit="ratio", provenance_id="computed:beta"
    )
    claim = NumericClaim(
        claim_text="Beta",
        metric_name="beta",
        reported_value=2.45,
        unit="multiple",
        source_metric_id="NVDA:beta",
    )
    for claims, prose, found in (
        ([], "Beta of 2.45x versus SPY.", 1),
        ([], "Beta of 2.95x versus SPY.", 0),
        ([], "Volatility of 2.45%.", 0),
        ([claim], "", 1),
    ):
        assert score_expected_metrics(
            expected_targets=[beta], numeric_claims=claims, report_markdown=prose
        ) == (found, 1), prose


@pytest.mark.unit
def test_aggregate_and_render_markdown() -> None:
    outcomes = [
        QuestionEvalOutcome(
            question_id="Q001",
            category="fundamentals_ttm",
            ablation_mode="full_verified",
            success=True,
            numerical_matched=2,
            numerical_total=2,
            hallucinated_claims=0,
            total_numeric_claims=2,
            valid_citations=1,
            total_citations=1,
            keyword_recall=1.0,
            verification_status="verified",
            revision_count=1,
            verifier_repaired=True,
            latency_ms=1200.0,
            cost_usd=0.0005,
        )
    ]
    summary = aggregate_mode_outcomes("full_verified", outcomes)
    assert summary.numerical_accuracy_pct == 100.0
    assert summary.numeric_hallucination_rate_pct == 0.0
    assert summary.verifier_repair_count == 1

    report = AblationReport(
        generated_at="2026-12-08T00:00:00Z",
        dataset_name="sp500_golden_100.jsonl",
        question_count=1,
        model_fast="deepseek-flash",
        model_strong="deepseek-flash",
        serial_worker_p95_ms=260.0,
        parallel_worker_p95_ms=100.0,
        parallel_speedup_x=2.6,
        summaries=[summary],
        outcomes=outcomes,
    )
    md = render_ablation_markdown(report)
    assert "full_verified" in md
    assert "2.60x" in md
    assert "Verifier Findings" not in md
    assert "| `full_verified` | 2 | 2 | 0 | 0 | 0 |" in md

    mixed = aggregate_mode_outcomes(
        "full_verified",
        [
            outcomes[0].model_copy(
                update={
                    "total_numeric_claims": 10,
                    "hallucinated_claims": 3,
                    "contradicted_claims": 1,
                    "filing_backed_claims": 4,
                }
            )
        ],
    )
    assert mixed.numeric_hallucination_rate_pct == 30.0
    md = render_ablation_markdown(report.model_copy(update={"summaries": [mixed]}))
    assert "| `full_verified` | 10 | 3 | 4 | 1 | 2 |" in md

    flagged = outcomes[0].model_copy(
        update={
            "question_id": "Q037",
            "hallucinated_claims": 1,
            "verification_status": "flagged",
            "unverified_claims": ["Numeric mismatch on 'AVGO:roe_pct' (ROE): reported 28.4"],
        }
    )
    failed = outcomes[0].model_copy(
        update={"question_id": "Q100", "success": False, "error": "Invalid JSON: EOF"}
    )
    md = render_ablation_markdown(report.model_copy(update={"outcomes": [flagged, failed]}))
    assert "- `full_verified` `Q037`: flagged: Numeric mismatch on 'AVGO:roe_pct'" in md
    assert "- `full_verified` `Q100`: run failed: Invalid JSON: EOF" in md


_ALL_MODES: tuple[EvalMode, ...] = ("baseline", "tools_parallel", "full_verified")

_WRONG_REVENUE: dict[str, object] = {
    "claim_text": "Revenue $110B",
    "metric_name": "revenue_usd",
    "reported_value": 110.0,
    "unit": "USD_B",
    "source_metric_id": "NVDA:revenue_usd",
}


def _write_mini_eval(tmp_path: Path, *, question_count: int = 1) -> tuple[Path, Path]:
    """Write an NVDA revenue question (repeated `question_count` times) and its frozen snapshot."""
    dataset_path = tmp_path / "mini.jsonl"
    snapshot_path = tmp_path / "snap.json"

    q = EvalQuestion(
        question_id="Q001",
        category="fundamentals_ttm",
        mode="single_stock",
        tickers=["NVDA"],
        question="What was NVDA FY2025 revenue?",
        expected_metrics=[
            ExpectedMetricTarget(
                metric_key="NVDA:revenue_usd",
                expected_value=130_497_000_000.0,
                unit="USD",
                provenance_id="CIK0001045810:Revenues:FY2025",
            )
        ],
        snapshot_date=date(2025, 2, 26),
    )
    dataset_path.write_text(
        "".join(
            q.model_copy(update={"question_id": f"Q{i:03d}"}).model_dump_json() + "\n"
            for i in range(1, question_count + 1)
        ),
        encoding="utf-8",
    )

    bars = [
        {
            "trade_date": (date(2025, 1, 2) + timedelta(days=i)).isoformat(),
            "open": 100.0 + i,
            "high": 101.0 + i,
            "low": 99.0 + i,
            "close": 100.5 + i,
            "adj_close": 100.5 + i,
            "volume": 1000000,
        }
        for i in range(6)
    ]
    snap = {
        "snapshot_date": "2025-02-26",
        "risk_free_rate": {
            "series_id": "DGS10",
            "rate": 0.045,
            "as_of_date": "2025-02-14",
            "is_fallback": False,
            "provenance": {
                "source": "fred",
                "identifier": "fred:DGS10:2025-02-14",
                "as_of_date": "2025-02-14",
                "formula": None,
            },
        },
        "spy_bars": bars,
        "identities": {
            "NVDA": {"ticker": "NVDA", "cik": "0001045810", "company_name": "NVIDIA CORP"}
        },
        "annuals": {
            "NVDA": [
                {
                    "ticker": "NVDA",
                    "cik": "0001045810",
                    "fiscal_year": 2025,
                    "period_end": "2025-01-26",
                    "filed_date": "2025-02-26",
                    "revenue": 130_497_000_000.0,
                    "gross_profit": 97_858_000_000.0,
                    "operating_income": 81_453_000_000.0,
                    "net_income": 72_880_000_000.0,
                    "operating_cash_flow": 64_089_000_000.0,
                    "capex": 3_236_000_000.0,
                    "free_cash_flow": 60_853_000_000.0,
                    "source_tags": {"revenue": "Revenues"},
                }
            ]
        },
        "quarters": {"NVDA": []},
        "market_snapshots": {
            "NVDA": {
                "ticker": "NVDA",
                "as_of_date": "2025-01-07",
                "current_price": 105.5,
                "market_cap": 3_000_000_000_000.0,
                "bars": bars,
            }
        },
        "filing_chunks": {
            "NVDA": [
                {
                    "chunk_id": "NVDA:10-K:2025-02-26:Item7:000",
                    "ticker": "NVDA",
                    "cik": "0001045810",
                    "filing_type": "10-K",
                    "filing_date": "2025-02-26",
                    "section": "Item7",
                    "chunk_index": 0,
                    "content": "Data center AI demand drove strong revenue growth. "
                    "Data Center revenue was $115.2 billion.",
                    "token_count": 12,
                }
            ]
        },
    }
    snapshot_path.write_text(json.dumps(snap), encoding="utf-8")

    return dataset_path, snapshot_path


def _mini_responder(
    baseline_claims: list[dict[str, object]], *, writer_reply: str | None = None
) -> Callable[[str, ModelTier, str], str]:
    """Replay a planner, a baseline answer with the given claims, and a correct graph report."""

    def responder(node_name: str, tier: ModelTier, user_prompt: str) -> str:
        if node_name == "planner":
            return json.dumps(
                {
                    "mode": "single_stock",
                    "tickers": ["NVDA"],
                    "focus_questions": ["Revenue"],
                    "rag_queries": ["revenue growth"],
                }
            )
        if node_name == "baseline_synthesizer":
            return json.dumps(
                {
                    "executive_summary": "Estimated revenue was $110B.",
                    "report_markdown": "Estimated revenue was $110B.",
                    "numeric_claims": baseline_claims,
                    "citation_claims": [],
                }
            )
        if writer_reply is not None:
            return writer_reply
        return json.dumps(
            {
                "executive_summary": "Verified revenue was $130.50B.",
                "report_markdown": "Verified revenue was $130.50B [NVDA:10-K:2025-02-26:Item7:000].",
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
                        "statement": "AI demand drove revenue growth",
                        "chunk_id": "NVDA:10-K:2025-02-26:Item7:000",
                    }
                ],
            }
        )

    return responder


async def _run_mini(
    tmp_path: Path,
    *,
    modes: tuple[EvalMode, ...] = _ALL_MODES,
    question_count: int = 1,
    limit: int | None = None,
    llm_client: LLMClient | None = None,
) -> AblationReport:
    dataset_path, snapshot_path = _write_mini_eval(tmp_path, question_count=question_count)
    return await run_ablation_suite(
        dataset_path=dataset_path,
        snapshot_path=snapshot_path,
        output_dir=tmp_path / "results",
        modes=modes,
        limit=limit,
        settings=Settings(),
        llm_client=llm_client or ReplayLLMClient(_mini_responder([_WRONG_REVENUE])),
        embedder=DeterministicHashEmbedder(dimension=64),
    )


@pytest.mark.unit
async def test_run_ablation_suite_offline_end_to_end(tmp_path: Path) -> None:
    report = await _run_mini(tmp_path)
    out_dir = tmp_path / "results"

    baseline, tools, full = report.summaries
    assert [s.ablation_mode for s in report.summaries] == list(_ALL_MODES)
    assert (baseline.numerical_accuracy_pct, baseline.numeric_hallucination_rate_pct) == (
        0.0,
        100.0,
    )
    assert (tools.numerical_accuracy_pct, tools.numeric_hallucination_rate_pct) == (100.0, 0.0)
    assert (full.numerical_accuracy_pct, full.numeric_hallucination_rate_pct) == (100.0, 0.0)
    assert all(o.success and o.error is None for o in report.outcomes)

    # The rendered counts come from the run, not from the size of the published benchmark
    md = (out_dir / "latest_ablation.md").read_text(encoding="utf-8")
    assert "`1` ground-truth questions across 1 S&P 500 issuers" in md
    assert "Fundamentals & TTM (1Q) | Quant Risk (0Q) | Peer Compare (0Q)" in md
    assert (out_dir / "latest_ablation.json").exists()
    assert not (out_dir / "partial_ablation.md").exists()


@pytest.mark.unit
@pytest.mark.parametrize(
    ("modes", "limit"),
    [(("baseline",), None), (_ALL_MODES, 1)],
    ids=["subset of modes", "subset of questions"],
)
async def test_partial_run_leaves_the_published_result_alone(
    tmp_path: Path, modes: tuple[EvalMode, ...], limit: int | None
) -> None:
    out_dir = tmp_path / "results"
    out_dir.mkdir()
    published = out_dir / "latest_ablation.json"
    published.write_text("published", encoding="utf-8")

    await _run_mini(tmp_path, modes=modes, question_count=2, limit=limit)

    assert published.read_text(encoding="utf-8") == "published"
    assert not (out_dir / "latest_ablation.md").exists()
    assert (out_dir / "partial_ablation.md").exists()
    assert (out_dir / "partial_ablation.json").exists()


@pytest.mark.unit
async def test_baseline_claims_are_audited_against_every_figure_computed_for_the_issuer(
    tmp_path: Path,
) -> None:
    # The question asks only for revenue; a correct gross margin is still a backed claim
    correct_margin: dict[str, object] = {
        "claim_text": "Gross margin 74.99%",
        "metric_name": "gross_margin_pct",
        "reported_value": 74.99,
        "unit": "pct",
        "source_metric_id": "NVDA:gross_margin_pct",
    }
    # No figure was computed for the segment; the excerpt the baseline was shown prints it
    quoted_segment: dict[str, object] = {
        "claim_text": "Data Center revenue was $115.2 billion",
        "metric_name": "data_center_revenue_usd",
        "reported_value": 115.2,
        "unit": "USD_B",
        "source_metric_id": "NVDA:data_center_revenue_usd",
    }
    report = await _run_mini(
        tmp_path,
        modes=("baseline",),
        llm_client=ReplayLLMClient(
            _mini_responder([_WRONG_REVENUE, correct_margin, quoted_segment, quoted_segment])
        ),
    )
    outcome = report.outcomes[0]
    assert (outcome.hallucinated_claims, outcome.total_numeric_claims) == (1, 3)
    assert (outcome.contradicted_claims, outcome.filing_backed_claims) == (1, 1)
    summary = report.summaries[0]
    assert summary.numeric_hallucination_rate_pct == 33.33
    assert (
        summary.numeric_claims,
        summary.filing_backed_claims,
        summary.contradicted_claims,
        summary.unsupported_claims,
    ) == (3, 1, 1, 0)

    # An answer with no structured claim states nothing to audit: it misses, it does not hallucinate
    silent = await _run_mini(
        tmp_path, modes=("baseline",), llm_client=ReplayLLMClient(_mini_responder([]))
    )
    assert (silent.outcomes[0].hallucinated_claims, silent.outcomes[0].total_numeric_claims) == (
        0,
        0,
    )
    assert silent.summaries[0].numerical_accuracy_pct == 0.0


class _PaidReplayClient(ReplayLLMClient):
    """Replay client whose calls cost money, to see what a run that fails is charged."""

    @property
    def call_records(self) -> list[LLMCallRecord]:
        return [r.model_copy(update={"estimated_cost_usd": 0.002}) for r in super().call_records]


@pytest.mark.unit
async def test_failed_run_keeps_its_cost_and_adds_no_claims(tmp_path: Path) -> None:
    client = _PaidReplayClient(_mini_responder([_WRONG_REVENUE], writer_reply="not json"))
    report = await _run_mini(tmp_path, modes=("tools_parallel",), llm_client=client)

    outcome = report.outcomes[0]
    assert outcome.success is False
    assert outcome.error
    # Planner and writer were both called and billed before the run failed
    assert outcome.cost_usd == pytest.approx(0.004)
    assert (outcome.numerical_matched, outcome.numerical_total) == (0, 1)
    assert (outcome.hallucinated_claims, outcome.total_numeric_claims) == (0, 0)
    assert "run failed:" in (tmp_path / "results" / "partial_ablation.md").read_text(
        encoding="utf-8"
    )


@pytest.mark.unit
async def test_run_with_a_failed_data_tool_is_not_a_success(tmp_path: Path) -> None:
    dataset_path, snapshot_path = _write_mini_eval(tmp_path)
    # Two price bars are too few for any risk metric: the risk tool fails, the others work
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    snapshot["market_snapshots"]["NVDA"]["bars"] = snapshot["market_snapshots"]["NVDA"]["bars"][:2]
    snapshot_path.write_text(json.dumps(snapshot), encoding="utf-8")

    report = await run_ablation_suite(
        dataset_path=dataset_path,
        snapshot_path=snapshot_path,
        output_dir=tmp_path / "results",
        modes=("tools_parallel",),
        settings=Settings(),
        llm_client=ReplayLLMClient(_mini_responder([])),
        embedder=DeterministicHashEmbedder(dimension=64),
    )

    outcome = report.outcomes[0]
    assert outcome.success is False
    assert outcome.error is not None and outcome.error.startswith("quant_risk(NVDA)")
    # The fundamentals tool still worked, so the revenue the report states is scored as usual
    assert (outcome.numerical_matched, outcome.numerical_total) == (1, 1)
    assert report.summaries[0].tool_success_rate_pct == 0.0


@pytest.mark.unit
def test_golden_dataset_asks_every_template_and_every_issuer() -> None:
    from finlens.evals.build_dataset import DEFAULT_EVAL_TICKERS, EVAL_DATASET_PATH

    root = Path(__file__).resolve().parents[2]
    questions = load_eval_questions(root / EVAL_DATASET_PATH)
    by_category = Counter(q.category for q in questions)
    assert by_category == {
        "fundamentals_ttm": 40,
        "quant_risk": 25,
        "peer_compare": 20,
        "filing_rag": 15,
    }

    asked = {
        (q.category, em.metric_key.split(":", 1)[1]) for q in questions for em in q.expected_metrics
    }
    # One metric from each fundamentals and risk template: annual, growth, valuation, TTM,
    # quarterly, leverage, and each of the three risk questions
    for category, metric in [
        ("fundamentals_ttm", "revenue_usd"),
        ("fundamentals_ttm", "free_cash_flow_usd"),
        ("fundamentals_ttm", "roe_pct"),
        ("fundamentals_ttm", "revenue_yoy_pct"),
        ("fundamentals_ttm", "pe_ratio"),
        ("fundamentals_ttm", "ttm_revenue_usd"),
        ("fundamentals_ttm", "revenue_qoq_pct"),
        ("fundamentals_ttm", "p_fcf_ratio"),
        ("fundamentals_ttm", "debt_to_equity"),
        ("quant_risk", "beta"),
        ("quant_risk", "max_drawdown_pct"),
        ("quant_risk", "sharpe_ratio"),
    ]:
        assert (category, metric) in asked, f"no {category} question asks for {metric}"

    for category in ("fundamentals_ttm", "quant_risk"):
        issuers = {t for q in questions if q.category == category for t in q.tickers}
        assert issuers == set(DEFAULT_EVAL_TICKERS), category


@pytest.mark.unit
def test_eval_cli_refuses_to_rebuild_missing_snapshot_implicitly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from typer.testing import CliRunner

    import finlens.evals.build_dataset as build_dataset
    from finlens.cli.main import app

    async def _must_not_rebuild(**_: object) -> None:
        raise AssertionError("eval must not rebuild the golden dataset without --rebuild-dataset")

    monkeypatch.setattr(build_dataset, "build_live_dataset_and_snapshot", _must_not_rebuild)
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(app, ["eval", "--limit", "1"])
    assert result.exit_code == 1
    assert "--rebuild-dataset" in result.output


@pytest.mark.unit
async def test_rebuild_without_prices_keeps_the_old_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from finlens.evals.build_dataset import (
        EVAL_SNAPSHOT_PATH,
        build_live_dataset_and_snapshot,
    )

    frozen = json.loads((Path(__file__).resolve().parents[2] / EVAL_SNAPSHOT_PATH).read_text())

    async def rate(_: object) -> RiskFreeRateQuote:
        return RiskFreeRateQuote.model_validate(frozen["risk_free_rate"])

    async def no_bars(*_: object, **__: object) -> list[PriceBar]:
        return []

    monkeypatch.setattr(FredMacroProvider, "fetch_risk_free_rate", rate)
    monkeypatch.setattr(YFinanceMarketProvider, "fetch_price_bars", no_bars)
    snapshot = tmp_path / "snapshot.json"
    snapshot.write_text("old")
    with pytest.raises(RuntimeError, match="SPY"):
        await build_live_dataset_and_snapshot(
            tickers=(), snapshot_path=snapshot, dataset_path=tmp_path / "questions.jsonl"
        )
    assert snapshot.read_text() == "old"


@pytest.mark.unit
def test_golden_dataset_matches_engine_on_frozen_snapshot() -> None:
    from finlens.evals.build_dataset import (
        EVAL_DATASET_PATH,
        EVAL_SNAPSHOT_PATH,
        questions_from_snapshot,
    )

    root = Path(__file__).resolve().parents[2]
    snapshot = json.loads((root / EVAL_SNAPSHOT_PATH).read_text(encoding="utf-8"))
    recomputed = [q.model_dump_json() for q in questions_from_snapshot(snapshot)]
    committed = (root / EVAL_DATASET_PATH).read_text(encoding="utf-8").splitlines()
    # A formula change without regenerating expectations makes the benchmark silently wrong
    assert committed == recomputed, "Golden dataset is stale: run `finlens eval --refresh-dataset`"


@pytest.mark.unit
def test_keyword_recall_reads_hyphens_and_line_breaks_as_spaces_without_stemming() -> None:
    from finlens.evals.metrics import score_citations_and_keywords

    q = EvalQuestion(
        question_id="Q999",
        category="filing_rag",
        mode="filing_diff",
        tickers=["AMD"],
        question="Summarize risk factors.",
        expected_keywords=["supply chain", "regulatory", "competition"],
        snapshot_date=date(2026, 12, 7),
    )
    _, _, recall = score_citations_and_keywords(
        question=q,
        citation_claims=[],
        retrieved_chunks=[],
        report_markdown="Risks include Supply-chain efficiency, new\nregulatory regimes and competitive pricing.",
    )
    # "competitive" is a different word form and does not count for "competition"
    assert recall == pytest.approx(0.6667)
