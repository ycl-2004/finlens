"""Dual-Layer Verifier node wrapping pure deterministic domain/verifier.py."""

from __future__ import annotations

import time
from datetime import date

from finlens.agents.state import FinLensState
from finlens.domain.schemas import EquityResearchReport, NodeTraceEvent, VerificationResult
from finlens.domain.verifier import verify_report_claims


async def run_verifier_node(
    state: FinLensState,
    *,
    max_revisions: int = 2,
) -> dict[str, object]:
    """Audit Synthesizer numeric claims and SEC citations deterministically ($0 LLM cost)."""
    t0 = time.perf_counter()
    plan = state["plan"]
    revision_count = state.get("revision_count", 0)
    enable_verifier = state.get("enable_verifier", True)
    # After a failed revision the kept draft is final: verify it as the last attempt (verified or flagged)
    verify_attempt = max_revisions if state.get("synthesis_failed") else revision_count

    numeric_claims = state.get("numeric_claims") or []
    citation_claims = state.get("citation_claims") or []
    ground_truth = state.get("ground_truth_metrics") or {}
    retrieved_chunks = [hit.chunk for hit in (state.get("retrieved_chunks") or [])]

    if enable_verifier:
        verification = verify_report_claims(
            numeric_claims=numeric_claims,
            citation_claims=citation_claims,
            ground_truth_metrics=ground_truth,
            retrieved_chunks=retrieved_chunks,
            report_markdown=state.get("report_markdown", ""),
            executive_summary=state.get("executive_summary", ""),
            revision_count=verify_attempt,
            max_revisions=max_revisions,
            require_claims_when_evidence_present=True,
            required_tickers=[t.upper() for t in plan.tickers],
        )
    else:
        verification = VerificationResult(
            status="skipped",
            numeric_pass_rate=0.0,
            citation_pass_rate=0.0,
        )

    next_revision = (
        revision_count + 1 if verification.status == "needs_revision" else revision_count
    )

    final_report = EquityResearchReport(
        run_id=state["run_id"],
        mode=plan.mode,
        tickers=plan.tickers,
        as_of_date=date.today(),
        executive_summary=state.get("executive_summary", ""),
        report_markdown=state.get("report_markdown", ""),
        numeric_claims=list(numeric_claims),
        citation_claims=list(citation_claims),
        verification=verification,
        revision_count=revision_count,
    )

    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        "verification": verification,
        "revision_count": next_revision,
        "final_report": final_report,
        "trace_events": [
            NodeTraceEvent(
                node="verifier",
                status="completed",
                latency_ms=latency_ms,
                summary=(
                    f"status={verification.status} | numeric={verification.numeric_pass_rate * 100:.0f}% "
                    f"| citations={verification.citation_pass_rate * 100:.0f}%"
                ),
                details=verification.model_dump(),
            )
        ],
    }
