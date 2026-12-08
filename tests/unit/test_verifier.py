"""Offline fault-injection unit tests for the pure Dual-Layer Verifier."""

from __future__ import annotations

from datetime import date

import pytest

from finlens.domain.schemas import (
    CitationClaim,
    FilingChunk,
    MetricValue,
    NumericClaim,
    Provenance,
)
from finlens.domain.verifier import verify_report_claims


def _ground_truth() -> tuple[dict[str, MetricValue], list[FilingChunk]]:
    metrics = {
        "NVDA:revenue_usd": MetricValue(
            name="revenue_usd",
            value=215_940_000_000.0,
            unit="USD",
            period="FY2026",
            provenance=Provenance(
                source="sec_xbrl",
                identifier="CIK0001045810:Revenues:FY2026",
                as_of_date=date(2026, 1, 25),
            ),
        ),
        "NVDA:gross_margin_pct": MetricValue(
            name="gross_margin_pct",
            value=71.07,
            unit="pct",
            period="FY2026",
            provenance=Provenance(
                source="computed",
                identifier="computed:NVDA:gross_margin_pct:FY2026",
                as_of_date=date(2026, 1, 25),
            ),
        ),
    }
    chunks = [
        FilingChunk(
            chunk_id="NVDA:10-K:2026-02-26:Item1A:000",
            ticker="NVDA",
            cik="0001045810",
            filing_type="10-K",
            filing_date=date(2026, 2, 26),
            section="Item1A",
            chunk_index=0,
            content="Export control risk factors.",
            token_count=10,
        )
    ]
    return metrics, chunks


@pytest.mark.unit
def test_verifier_passes_with_usd_billion_scaling_and_valid_citations() -> None:
    metrics, chunks = _ground_truth()
    res = verify_report_claims(
        numeric_claims=[
            NumericClaim(
                claim_text="FY2026 revenue reached $215.94B",
                metric_name="revenue_usd",
                reported_value=215.94,
                unit="USD_B",
                source_metric_id="NVDA:revenue_usd",
            ),
            NumericClaim(
                claim_text="Gross margin was 71.1%",
                metric_name="gross_margin_pct",
                reported_value=71.1,
                unit="pct",
                source_metric_id="NVDA:gross_margin_pct",
            ),
        ],
        citation_claims=[
            CitationClaim(
                statement="Export controls remain a material risk.",
                chunk_id="NVDA:10-K:2026-02-26:Item1A:000",
            )
        ],
        ground_truth_metrics=metrics,
        retrieved_chunks=chunks,
    )
    assert res.status == "verified"
    assert res.numeric_pass_rate == 1.0
    assert res.citation_pass_rate == 1.0


@pytest.mark.unit
def test_verifier_catches_5pct_hallucination_and_fabricated_citation_then_flags() -> None:
    metrics, chunks = _ground_truth()
    bad_numeric = [
        NumericClaim(
            claim_text="FY2026 revenue was $226.74B",  # +5% hallucinated error
            metric_name="revenue_usd",
            reported_value=226.74,
            unit="USD_B",
            source_metric_id="NVDA:revenue_usd",
        )
    ]
    bad_cites = [
        CitationClaim(
            statement="Invented risk claim",
            chunk_id="NVDA:10-K:2026-02-26:Item1A:999",
        )
    ]

    # Attempt 0 (< max_revisions=2) -> needs_revision with exact diff feedback
    res_retry = verify_report_claims(
        numeric_claims=bad_numeric,
        citation_claims=bad_cites,
        ground_truth_metrics=metrics,
        retrieved_chunks=chunks,
        revision_count=0,
        max_revisions=2,
    )
    assert res_retry.status == "needs_revision"
    assert len(res_retry.unverified_numeric) == 1
    assert len(res_retry.unverified_citations) == 1
    assert "NVDA:10-K:2026-02-26:Item1A:000" in res_retry.revision_feedback

    # Attempt 2 (== max_revisions=2) -> flagged (never silently passes!)
    res_flagged = verify_report_claims(
        numeric_claims=bad_numeric,
        citation_claims=bad_cites,
        ground_truth_metrics=metrics,
        retrieved_chunks=chunks,
        revision_count=2,
        max_revisions=2,
    )
    assert res_flagged.status == "flagged"
    assert res_flagged.numeric_pass_rate == 0.0
    assert res_flagged.citation_pass_rate == 0.0


@pytest.mark.unit
def test_prose_figure_keeps_decimals_after_thousands_separator() -> None:
    from finlens.domain.verifier import _extract_prose_financial_figures

    figures = _extract_prose_financial_figures("revenue of $1,234.5 million and $2,150.75 cash")
    assert figures == [
        ("$1,234.5 million", 1_234_500_000.0, "USD"),
        ("$2,150.75", 2150.75, "USD"),
    ]


@pytest.mark.unit
def test_adversarial_verifier_40_cases_100pct_catch() -> None:
    from finlens.evals.adversarial_verifier import run_adversarial_verifier_benchmark

    summary = run_adversarial_verifier_benchmark()
    assert summary["total_cases"] == 40
    assert summary["caught"] == 40
    assert summary["catch_recall_pct"] == 100.0
