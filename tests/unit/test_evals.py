"""Offline unit tests for evaluation scoring, aggregation, and the 3-way ablation runner."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from finlens.agents.llm_client import ModelTier, ReplayLLMClient
from finlens.config import Settings
from finlens.domain.schemas import NumericClaim
from finlens.evals.metrics import (
    aggregate_mode_outcomes,
    render_ablation_markdown,
    score_expected_metrics,
    values_match_within_tolerance,
)
from finlens.evals.run_eval import run_ablation_suite
from finlens.evals.schemas import (
    AblationReport,
    EvalQuestion,
    ExpectedMetricTarget,
    QuestionEvalOutcome,
)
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


@pytest.mark.unit
async def test_run_ablation_suite_offline_end_to_end(tmp_path: Path) -> None:
    dataset_path = tmp_path / "mini.jsonl"
    snapshot_path = tmp_path / "snap.json"
    out_dir = tmp_path / "results"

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
    dataset_path.write_text(q.model_dump_json() + "\n", encoding="utf-8")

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
                    "content": "Data center AI demand drove strong revenue growth.",
                    "token_count": 12,
                }
            ]
        },
    }
    snapshot_path.write_text(json.dumps(snap), encoding="utf-8")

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
                    "numeric_claims": [
                        {
                            "claim_text": "Revenue $110B",
                            "metric_name": "revenue_usd",
                            "reported_value": 110.0,
                            "unit": "USD_B",
                            "source_metric_id": "NVDA:revenue_usd",
                        }
                    ],
                    "citation_claims": [],
                }
            )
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

    report = await run_ablation_suite(
        dataset_path=dataset_path,
        snapshot_path=snapshot_path,
        output_dir=out_dir,
        modes=("baseline", "full_verified"),
        settings=Settings(),
        llm_client=ReplayLLMClient(responder),
        embedder=DeterministicHashEmbedder(dimension=64),
    )

    assert len(report.summaries) == 2
    assert report.summaries[0].numerical_accuracy_pct == 0.0
    assert report.summaries[1].numerical_accuracy_pct == 100.0
    assert (out_dir / "latest_ablation.md").exists()
    assert (out_dir / "latest_ablation.json").exists()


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
