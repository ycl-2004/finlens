"""Synthesizer node: drafts a verifiable Equity Research Memo grounded in metrics & SEC chunks."""

from __future__ import annotations

import json
import time

from pydantic import BaseModel, ConfigDict, Field

from finlens.agents.llm_client import LLMClient
from finlens.agents.state import FinLensState, data_tool_errors
from finlens.domain.schemas import CitationClaim, NodeTraceEvent, NumericClaim
from finlens.domain.verifier import relabel_raw_dollar_claims


class _DraftMemoPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    executive_summary: str = Field(min_length=1)
    report_markdown: str = Field(min_length=1)
    numeric_claims: list[NumericClaim] = Field(default_factory=list)
    citation_claims: list[CitationClaim] = Field(default_factory=list)


SYNTHESIZER_SYSTEM_PROMPT = """You are a senior institutional US Equity Research Analyst for FinLens.
Write a concise, objective, verifiable Equity Research Memo based STRICTLY on the verified numeric ledger and SEC filing excerpts provided.

HARD INTEGRITY RULES:
1. NEVER invent, estimate, or mentally recompute financial figures. Every number you cite MUST match a key in the Verified Metrics Ledger. This covers worked examples and rules of thumb too: no hypothetical position sizes, no thresholds, no differences or sums of ledger values.
2. For every key financial/risk number mentioned in your memo, include a matching entry in `numeric_claims` using the EXACT `source_metric_id` key from the ledger (e.g. "NVDA:revenue_usd") and its exact value & unit.
3. For every qualitative risk factor, management commentary, or SEC filing statement, include a matching entry in `citation_claims` using the EXACT `chunk_id` from the Retrieved SEC Filing Excerpts, and cite `[chunk_id]` inline in `report_markdown`.
4. In comparisons, name each company by its exact uppercase ticker ("V", never "Visa") in every sentence or list item that carries its figures, or label each table row or column with its ticker. Use separate sentences for different companies. Describe cross-company spreads qualitatively.
5. Never give personalized buy/sell investment advice; present balanced upside drivers and downside risks.
6. Write in English, whatever language the User Query is in.

NUMBER STYLE IN `report_markdown` (`numeric_claims` keep the exact ledger values):
- Write each figure the way a research note would, rounded from its ledger value but keeping at least three significant digits: USD in $B or $M ($215.94B, $13,377M), percentages with two decimals (65.47%), multiples with two decimals (25.25x), small ratios as given (0.054). Never paste a raw ledger value such as 215938000000.0 or 65.473536%.
- State a negative implied return or a fall as a magnitude with a direction word ("24.4% downside", "47.5% below its 52-week high"), never as negative upside."""


def _format_metrics_ledger(state: FinLensState) -> str:
    metrics = state.get("ground_truth_metrics") or {}
    lines: list[str] = []
    for key in sorted(metrics.keys()):
        mv = metrics[key]
        lines.append(
            f"- {key} | value={mv.value} | unit={mv.unit} | period={mv.period} | provenance={mv.provenance.identifier}"
        )
    return "\n".join(lines) if lines else "(No metrics available)"


def _format_filing_excerpts(state: FinLensState) -> str:
    # filing_rag already caps and balances these across tickers; the verifier checks the same set.
    # Each chunk goes in whole (about 2,100 characters at the median): retrieval matched the full
    # text, and a cut at 900 characters hid the matched passage in 8 of 11 missed risk themes.
    chunks = state.get("retrieved_chunks") or []
    blocks: list[str] = []
    for hit in chunks:
        c = hit.chunk
        text = c.content.replace("\n", " ")
        blocks.append(
            f"[{c.chunk_id}] ({c.ticker} {c.filing_type} filed {c.filing_date}, {c.section}): {text}"
        )
    return "\n\n".join(blocks) if blocks else "(No SEC filing excerpts retrieved)"


async def run_synthesizer_node(
    state: FinLensState,
    *,
    llm_client: LLMClient,
) -> dict[str, object]:
    """Generate or revise the structured Equity Research Memo using the strong-tier LLM."""
    t0 = time.perf_counter()
    plan = state["plan"]
    revision_count = state.get("revision_count", 0)
    prev_verification = state.get("verification")
    notes = state.get("worker_notes") or []

    prompt_parts = [
        f"Mode: {plan.mode}",
        f"Tickers: {', '.join(plan.tickers)}",
        f"User Query: {state.get('query', '')}",
        f"Worker Notes:\n{json.dumps(notes, ensure_ascii=False)}",
        f"\n### Verified Metrics Ledger (Use EXACT source_metric_id keys):\n{_format_metrics_ledger(state)}",
        f"\n### Retrieved SEC Filing Excerpts (Use EXACT chunk_id values):\n{_format_filing_excerpts(state)}",
    ]

    # Failed data tools reach the writer, so a gap is stated in the memo instead of filled in
    tool_errors = data_tool_errors(state)
    if tool_errors:
        prompt_parts.append(
            "\n### Data Gaps (these tools failed; say plainly what is unavailable and give no "
            "figures for it):\n" + "\n".join(f"- {e}" for e in tool_errors)
        )

    if prev_verification is not None and prev_verification.revision_feedback:
        prompt_parts.append(
            f"\n### VERIFIER REVISION FEEDBACK (Attempt #{revision_count + 1} — MUST FIX ALL ITEMS):\n"
            f"{prev_verification.revision_feedback}"
        )

    try:
        draft = await llm_client.complete_json(
            run_id=state["run_id"],
            node_name="synthesizer",
            tier="strong",
            system_prompt=SYNTHESIZER_SYSTEM_PROMPT,
            user_prompt="\n".join(prompt_parts),
            response_model=_DraftMemoPayload,
        )
    except Exception as exc:
        if revision_count == 0:
            raise
        # A failed revision must not discard the existing draft: keep it for the verifier to finalize
        return {
            "synthesis_failed": True,
            "errors": [f"synthesizer(attempt {revision_count + 1}): {exc}"],
            "trace_events": [
                NodeTraceEvent(
                    node="synthesizer",
                    status="error",
                    latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                    summary=f"Revision attempt {revision_count + 1} failed; keeping previous draft",
                    details={"attempt": revision_count + 1, "error": str(exc)},
                )
            ],
        }

    numeric_claims, relabelled = relabel_raw_dollar_claims(
        draft.numeric_claims, state.get("ground_truth_metrics") or {}
    )
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        "executive_summary": draft.executive_summary,
        "report_markdown": draft.report_markdown,
        "numeric_claims": numeric_claims,
        "citation_claims": draft.citation_claims,
        "trace_events": [
            NodeTraceEvent(
                node="synthesizer",
                status="completed",
                latency_ms=latency_ms,
                summary=(
                    f"Drafted memo (attempt {revision_count + 1}): "
                    f"{len(draft.numeric_claims)} numeric claims, {len(draft.citation_claims)} citations"
                ),
                details={
                    "attempt": revision_count + 1,
                    "numeric_claims": len(draft.numeric_claims),
                    "citation_claims": len(draft.citation_claims),
                    # Raw ledger dollars the draft had labelled as millions or billions
                    "claims_relabelled_usd": relabelled,
                },
            )
        ],
    }
