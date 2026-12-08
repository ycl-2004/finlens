"""Pure deterministic Dual-Layer Verifier auditing structured claims, prose numbers, and SEC citations."""

from __future__ import annotations

import re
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

# Inline SEC chunk_id tokens inside prose, e.g. [NVDA:10-K:2026-02-25:Item1A:000]
_INLINE_CHUNK_RE = re.compile(r"\[([A-Z0-9.\-]+:(?:10-K|10-Q|8-K|FAKE):[^\]]+)\]")

# Financial figures in prose: dollar amounts ($215.94B, $120.0M, $68.85), percentages (71.07%), multiples (26.32x)
_PROSE_FIN_NUM_RE = re.compile(
    r"(?P<sign>-?)(?P<dollar>\$)(?P<dnum>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s*(?P<dsuf>trillion|billion|million|[TBMK])?\b"
    r"|(?P<psign>-?)(?P<pnum>\d+(?:\.\d+)?)%"
    r"|(?P<xnum>\d+(?:\.\d+)?)x\b",
    re.IGNORECASE,
)

# Standard domain constants in prose that are NOT company metrics (e.g. 95% VaR, 100%, 50%, 0%)
_BENIGN_PCT_CONSTANTS = {0.0, 5.0, 50.0, 95.0, 99.0, 100.0}


def normalize_and_compare_metric(
    *,
    reported_val: float,
    reported_unit: MetricUnit,
    actual_val: float,
    actual_unit: MetricUnit,
    rel_tolerance: float = 0.005,
    pct_abs_tolerance: float = 0.05,
) -> tuple[bool, float, float, str] | None:
    """Compare reported vs actual with unit scaling, sign agreement, and anti-100x-scale guards.

    Returns (passed, rel_diff, abs_diff, common_unit) or None if units are incompatible.
    """
    if reported_unit == actual_unit:
        rep_v, act_v, common_unit = reported_val, actual_val, actual_unit
    elif reported_unit in _USD_SCALE and actual_unit in _USD_SCALE:
        rep_v = reported_val * _USD_SCALE[reported_unit]
        act_v = actual_val * _USD_SCALE[actual_unit]
        common_unit = "USD"
    else:
        return None

    # Enforce sign agreement when actual is non-trivial (blocks +0.02% vs -0.02% sign-flip bypass)
    if act_v != 0.0 and rep_v != 0.0 and (act_v > 0.0) != (rep_v > 0.0):
        abs_diff = abs(rep_v - act_v)
        rel_diff = abs_diff / max(abs(act_v), 1e-9)
        return False, rel_diff, abs_diff, common_unit

    abs_diff = abs(rep_v - act_v)
    if abs(act_v) < 1e-9:
        # Handle true zero metrics (e.g. 0.0 debt_to_equity) without blowing up rel_diff
        return abs_diff <= 1e-3, abs_diff, abs_diff, common_unit

    rel_diff = abs_diff / abs(act_v)
    if common_unit == "pct":
        # Guard against 100x decimal-vs-pct mistakes on tiny percentages (e.g. 0.04% vs 0.0004%)
        if abs(act_v) < 1.0 and rel_diff > 0.25:
            return False, rel_diff, abs_diff, common_unit
        ok = abs_diff <= pct_abs_tolerance or rel_diff <= rel_tolerance
    else:
        ok = rel_diff <= rel_tolerance
    return ok, rel_diff, abs_diff, common_unit


def _extract_prose_financial_figures(text: str) -> list[tuple[str, float, MetricUnit]]:
    found: list[tuple[str, float, MetricUnit]] = []
    for m in _PROSE_FIN_NUM_RE.finditer(text):
        snippet = m.group(0).strip()
        if m.group("dnum"):
            val = float(m.group("dnum").replace(",", ""))
            if m.group("sign") == "-":
                val = -val
            suf = (m.group("dsuf") or "").lower()
            if suf in {"t", "trillion"}:
                val *= 1_000_000_000_000.0
            elif suf in {"b", "billion"}:
                val *= 1_000_000_000.0
            elif suf in {"m", "million"}:
                val *= 1_000_000.0
            elif suf == "k":
                val *= 1_000.0
            found.append((snippet, val, "USD"))
        elif m.group("pnum"):
            val = float(m.group("pnum"))
            if m.group("psign") == "-":
                val = -val
            if abs(val) in _BENIGN_PCT_CONSTANTS:
                continue
            found.append((snippet, val, "pct"))
        elif m.group("xnum"):
            val = float(m.group("xnum"))
            found.append((snippet, val, "multiple"))
    return found


def _figure_matches_ledger_or_chunks(
    *,
    snippet: str,
    val: float,
    unit: MetricUnit,
    ledger_values: Sequence[MetricValue],
    chunks_corpus: str,
    rel_tolerance: float,
    pct_abs_tolerance: float,
) -> bool:
    # 1. Check against any verified MetricValue in ground-truth ledger
    for mv in ledger_values:
        # Allow prose "2.47x" to match ratio metrics too (e.g. OCF/NI or interest coverage)
        target_unit: MetricUnit = unit
        if unit == "multiple" and mv.unit == "ratio":
            target_unit = "ratio"
        cmp = normalize_and_compare_metric(
            reported_val=val,
            reported_unit=target_unit,
            actual_val=mv.value,
            actual_unit=mv.unit,
            rel_tolerance=max(
                rel_tolerance, 0.01
            ),  # allow 1% display rounding in prose (e.g. $215.9B)
            pct_abs_tolerance=max(pct_abs_tolerance, 0.10),
        )
        if cmp is not None and cmp[0]:
            return True

    # 2. Check if the exact figure appears verbatim in retrieved SEC filing chunks
    norm_snip = snippet.lstrip("-").strip()
    return bool(norm_snip and norm_snip in chunks_corpus)


def verify_report_claims(
    *,
    numeric_claims: Sequence[NumericClaim],
    citation_claims: Sequence[CitationClaim],
    ground_truth_metrics: Mapping[str, MetricValue],
    retrieved_chunks: Sequence[FilingChunk],
    report_markdown: str = "",
    executive_summary: str = "",
    revision_count: int = 0,
    max_revisions: int = 2,
    rel_tolerance: float = 0.005,
    pct_abs_tolerance: float = 0.05,
    require_claims_when_evidence_present: bool = False,
) -> VerificationResult:
    """Deterministically verify structured claims, prose financial figures, and SEC citations ($0 LLM)."""
    lookup: dict[str, MetricValue] = dict(ground_truth_metrics)
    for mv in ground_truth_metrics.values():
        lookup[mv.provenance.identifier] = mv

    unverified_numeric: list[str] = []
    seen_claims: set[tuple[str, float, str]] = set()
    unique_claims: list[NumericClaim] = []
    for claim in numeric_claims:
        sig = (claim.source_metric_id, round(claim.reported_value, 6), claim.unit)
        if sig not in seen_claims:
            seen_claims.add(sig)
            unique_claims.append(claim)

    numeric_passed = 0
    for claim in unique_claims:
        actual_mv = lookup.get(claim.source_metric_id)
        if actual_mv is None:
            unverified_numeric.append(
                f"Unknown source_metric_id '{claim.source_metric_id}' for claim '{claim.claim_text}'."
            )
            continue

        cmp = normalize_and_compare_metric(
            reported_val=claim.reported_value,
            reported_unit=claim.unit,
            actual_val=actual_mv.value,
            actual_unit=actual_mv.unit,
            rel_tolerance=rel_tolerance,
            pct_abs_tolerance=pct_abs_tolerance,
        )
        if cmp is None:
            unverified_numeric.append(
                f"Unit mismatch on '{claim.source_metric_id}': reported unit '{claim.unit}' "
                f"vs verified unit '{actual_mv.unit}'."
            )
            continue

        ok, rel_diff, abs_diff, _ = cmp
        if ok:
            numeric_passed += 1
        else:
            unverified_numeric.append(
                f"Numeric mismatch on '{claim.source_metric_id}' ({claim.metric_name}): "
                f"reported {claim.reported_value} {claim.unit} vs verified {actual_mv.value} "
                f"{actual_mv.unit} (rel_err={rel_diff * 100:.2f}%, abs_diff={abs_diff:.4f})."
            )

    if require_claims_when_evidence_present and ground_truth_metrics and not unique_claims:
        unverified_numeric.append(
            "Report omitted structured `numeric_claims` despite non-empty verified metrics ledger."
        )

    # Layer 1B: Prose-level numeric audit (blocks smuggling hallucinated numbers outside JSON sidecar)
    unverified_prose_numeric: list[str] = []
    full_prose = f"{executive_summary}\n{report_markdown}".strip()
    if full_prose and ground_truth_metrics:
        ledger_vals = list(ground_truth_metrics.values())
        chunks_corpus = "\n".join(c.content for c in retrieved_chunks)
        seen_prose: set[str] = set()
        for snippet, val, unit in _extract_prose_financial_figures(full_prose):
            if snippet in seen_prose:
                continue
            seen_prose.add(snippet)
            if not _figure_matches_ledger_or_chunks(
                snippet=snippet,
                val=val,
                unit=unit,
                ledger_values=ledger_vals,
                chunks_corpus=chunks_corpus,
                rel_tolerance=rel_tolerance,
                pct_abs_tolerance=pct_abs_tolerance,
            ):
                unverified_prose_numeric.append(
                    f"Unbacked prose figure '{snippet}' not matched to verified ledger or retrieved SEC filings."
                )

    # Layer 2: Structured + inline prose citation audit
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

    if full_prose:
        for m in _INLINE_CHUNK_RE.finditer(full_prose):
            inline_id = m.group(1)
            if inline_id not in valid_chunk_ids:
                msg = f"Fabricated inline prose citation '[{inline_id}]' not in retrieved chunks."
                if msg not in unverified_citations:
                    unverified_citations.append(msg)

    if require_claims_when_evidence_present and retrieved_chunks and not citation_claims:
        unverified_citations.append(
            "Report omitted structured `citation_claims` despite retrieved SEC filing chunks."
        )

    total_numeric_checks = len(unique_claims) + len(unverified_prose_numeric)
    if total_numeric_checks > 0:
        numeric_rate = numeric_passed / total_numeric_checks
    elif require_claims_when_evidence_present and ground_truth_metrics:
        numeric_rate = 0.0
    else:
        numeric_rate = 1.0

    total_cite_checks = len(citation_claims) + sum(
        1 for err in unverified_citations if err.startswith("Fabricated inline")
    )
    if total_cite_checks > 0:
        citation_rate = citation_passed / total_cite_checks
    elif require_claims_when_evidence_present and retrieved_chunks:
        citation_rate = 0.0
    else:
        citation_rate = 1.0

    if not unverified_numeric and not unverified_prose_numeric and not unverified_citations:
        return VerificationResult(
            status="verified",
            numeric_pass_rate=round(numeric_rate, 4),
            citation_pass_rate=round(citation_rate, 4),
            unverified_numeric=[],
            unverified_prose_numeric=[],
            unverified_citations=[],
            revision_feedback="",
        )

    feedback_lines = [
        "Verification failed. Fix ONLY the discrepancies listed below using the exact verified values and chunk_ids:"
    ]
    for err in unverified_numeric:
        feedback_lines.append(f"- [NUMERIC] {err}")
    for err in unverified_prose_numeric:
        feedback_lines.append(f"- [PROSE_NUMERIC] {err}")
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
        unverified_prose_numeric=unverified_prose_numeric,
        unverified_citations=unverified_citations,
        revision_feedback="\n".join(feedback_lines),
    )
