"""Pure deterministic Dual-Layer Verifier auditing LLM numeric claims and SEC citations."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Literal

from finlens.domain.schemas import (
    CitationClaim,
    FilingChunk,
    MetricUnit,
    MetricValue,
    NumericClaim,
    VerificationResult,
)

_USD_SCALE: dict[MetricUnit, float] = {
    "USD": 1.0,
    "USD_M": 1_000_000.0,
    "USD_B": 1_000_000_000.0,
}


def _normalize_to_common_unit(
    reported_val: float,
    reported_unit: MetricUnit,
    actual_val: float,
    actual_unit: MetricUnit,
) -> tuple[float, float, str] | None:
    """Normalize compatible units (exact match or USD/USD_M/USD_B scaling). Returns None if incompatible."""
    if reported_unit == actual_unit:
        return reported_val, actual_val, actual_unit
    if reported_unit in _USD_SCALE and actual_unit in _USD_SCALE:
        return (
            reported_val * _USD_SCALE[reported_unit],
            actual_val * _USD_SCALE[actual_unit],
            "USD",
        )
    return None


def verify_report_claims(
    *,
    numeric_claims: Sequence[NumericClaim],
    citation_claims: Sequence[CitationClaim],
    ground_truth_metrics: Mapping[str, MetricValue],
    retrieved_chunks: Sequence[FilingChunk],
    revision_count: int = 0,
    max_revisions: int = 2,
    rel_tolerance: float = 0.005,
    pct_abs_tolerance: float = 0.05,
) -> VerificationResult:
    """Deterministically verify numeric accuracy (<=0.5% / <=0.05pp) and citation integrity.

    Zero LLM calls: compares every emitted NumericClaim against tool-computed MetricValues
    and every CitationClaim against actually retrieved FilingChunk IDs.
    """
    # Build dual lookup: by friendly key (e.g. "NVDA:revenue_usd") AND by provenance.identifier
    lookup: dict[str, MetricValue] = dict(ground_truth_metrics)
    for mv in ground_truth_metrics.values():
        lookup[mv.provenance.identifier] = mv

    unverified_numeric: list[str] = []
    numeric_passed = 0

    for claim in numeric_claims:
        actual_mv = lookup.get(claim.source_metric_id)
        if actual_mv is None:
            unverified_numeric.append(
                f"Unknown source_metric_id '{claim.source_metric_id}' for claim '{claim.claim_text}'."
            )
            continue

        normalized = _normalize_to_common_unit(
            claim.reported_value,
            claim.unit,
            actual_mv.value,
            actual_mv.unit,
        )
        if normalized is None:
            unverified_numeric.append(
                f"Unit mismatch on '{claim.source_metric_id}': reported unit '{claim.unit}' "
                f"vs verified unit '{actual_mv.unit}'."
            )
            continue

        rep_v, act_v, common_unit = normalized
        abs_diff = abs(rep_v - act_v)
        rel_diff = abs_diff / max(abs(act_v), 1e-9)

        if common_unit == "pct":
            ok = abs_diff <= pct_abs_tolerance or rel_diff <= rel_tolerance
        else:
            ok = rel_diff <= rel_tolerance

        if ok:
            numeric_passed += 1
        else:
            unverified_numeric.append(
                f"Numeric mismatch on '{claim.source_metric_id}' ({claim.metric_name}): "
                f"reported {claim.reported_value} {claim.unit} vs verified {actual_mv.value} "
                f"{actual_mv.unit} (rel_err={rel_diff * 100:.2f}%, abs_diff={abs_diff:.4f})."
            )

    valid_chunk_ids = {c.chunk_id for c in retrieved_chunks}
    unverified_citations: list[str] = []
    citation_passed = 0

    for cite in citation_claims:
        if cite.chunk_id in valid_chunk_ids:
            citation_passed += 1
        else:
            unverified_citations.append(
                f"Fabricated or unretrieved citation chunk_id '{cite.chunk_id}' "
                f"for statement '{cite.statement[:80]}'."
            )

    numeric_rate = numeric_passed / len(numeric_claims) if numeric_claims else 1.0
    citation_rate = citation_passed / len(citation_claims) if citation_claims else 1.0

    if not unverified_numeric and not unverified_citations:
        return VerificationResult(
            status="verified",
            numeric_pass_rate=round(numeric_rate, 4),
            citation_pass_rate=round(citation_rate, 4),
            unverified_numeric=[],
            unverified_citations=[],
            revision_feedback="",
        )

    feedback_lines = [
        "Verification failed. Fix ONLY the discrepancies listed below using the exact verified values and chunk_ids:"
    ]
    for err in unverified_numeric:
        feedback_lines.append(f"- [NUMERIC] {err}")
    for err in unverified_citations:
        feedback_lines.append(f"- [CITATION] {err}")
    if unverified_citations and valid_chunk_ids:
        sample_ids = ", ".join(sorted(valid_chunk_ids)[:8])
        feedback_lines.append(f"Valid retrieved chunk_ids include: {sample_ids}")

    status: Literal["needs_revision", "flagged"] = (
        "needs_revision" if revision_count < max_revisions else "flagged"
    )
    return VerificationResult(
        status=status,
        numeric_pass_rate=round(numeric_rate, 4),
        citation_pass_rate=round(citation_rate, 4),
        unverified_numeric=unverified_numeric,
        unverified_citations=unverified_citations,
        revision_feedback="\n".join(feedback_lines),
    )
