"""Deterministic scoring, tolerance matching, and Markdown report generation for FinLens evals."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence

import numpy as np

from finlens.domain.attribution import issuer_passages
from finlens.domain.schemas import CitationClaim, FilingChunk, MetricUnit, NumericClaim
from finlens.evals.schemas import (
    AblationReport,
    EvalMode,
    EvalQuestion,
    ExpectedMetricTarget,
    ModeAggregateSummary,
    QuestionEvalOutcome,
)

_USD_SCALE: dict[MetricUnit, float] = {
    "USD": 1.0,
    "USD_M": 1_000_000.0,
    "USD_B": 1_000_000_000.0,
}

# Extracts signed numbers with optional $, B/M/K/x/% suffixes from prose for baseline evaluation
_PROSE_NUM_RE = re.compile(
    r"(?P<sign>-?)\s*(?P<dollar>\$?)\s*(?P<num>\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*(?P<suffix>billion|million|trillion|thousand|[bm]n|[BMKx%])?",
    re.IGNORECASE,
)


def values_match_within_tolerance(
    *,
    reported: float,
    reported_unit: MetricUnit,
    expected: float,
    expected_unit: MetricUnit,
    rel_tolerance: float = 0.005,
    pct_abs_tolerance: float = 0.05,
) -> bool:
    """Return True if reported matches expected within <=0.5% relative or <=0.05pp (for pct)."""
    if reported_unit == expected_unit:
        rep_v, exp_v, common_unit = reported, expected, expected_unit
    elif reported_unit in _USD_SCALE and expected_unit in _USD_SCALE:
        rep_v = reported * _USD_SCALE[reported_unit]
        exp_v = expected * _USD_SCALE[expected_unit]
        common_unit = "USD"
    elif {reported_unit, expected_unit} == {"ratio", "multiple"}:
        # Both are plain numbers: a beta of 1.98 is also written "1.98x"
        rep_v, exp_v, common_unit = reported, expected, expected_unit
    else:
        return False

    abs_diff = abs(rep_v - exp_v)
    rel_diff = abs_diff / max(abs(exp_v), 1e-9)
    if common_unit == "pct":
        return abs_diff <= pct_abs_tolerance or rel_diff <= rel_tolerance
    return rel_diff <= rel_tolerance


def extract_prose_candidates(text: str) -> list[tuple[float, str]]:
    """Parse candidate numeric values and rough units from free-form markdown prose."""
    candidates: list[tuple[float, str]] = []
    for m in _PROSE_NUM_RE.finditer(text):
        raw_num = m.group("num").replace(",", "")
        try:
            val = float(raw_num)
        except ValueError:
            continue
        if m.group("sign") == "-":
            val = -val
        suffix = (m.group("suffix") or "").lower()
        has_dollar = bool(m.group("dollar"))

        if suffix == "%":
            candidates.append((val, "pct"))
        elif suffix in {"b", "bn", "billion"}:
            candidates.append((val * 1_000_000_000.0, "USD"))
        elif suffix in {"k", "thousand"}:
            candidates.append((val * 1_000.0, "USD"))
        elif suffix in {"m", "mn", "million"}:
            candidates.append((val * 1_000_000.0, "USD"))
        elif suffix in {"trillion"}:
            candidates.append((val * 1_000_000_000_000.0, "USD"))
        elif suffix == "x":
            candidates.append((val, "multiple"))
        elif has_dollar:
            candidates.append((val, "USD"))
        else:
            candidates.append((val, "raw"))
    return candidates


def score_expected_metrics(
    *,
    expected_targets: Sequence[ExpectedMetricTarget],
    numeric_claims: Sequence[NumericClaim],
    report_markdown: str,
    rel_tolerance: float = 0.005,
    pct_abs_tolerance: float = 0.05,
) -> tuple[int, int]:
    """Score how many ground-truth ExpectedMetricTargets were accurately reported.

    A comparison must state the answer under the right ticker in the visible text.
    A correct sidecar cannot rescue a report that attributes figures to the wrong company.
    """
    if not expected_targets:
        return 0, 0

    tickers = sorted({t.metric_key.partition(":")[0] for t in expected_targets})
    by_issuer: dict[str, list[tuple[float, str]]] = {tk: [] for tk in tickers}
    for passage in issuer_passages(report_markdown, tickers):
        candidates = extract_prose_candidates(passage.text)
        for issuer in {passage.owner, passage.alternative}:
            if issuer:
                by_issuer[issuer].extend(candidates)
    matched = 0

    for target in expected_targets:
        found = False
        # 1. Check structured numeric claims
        for claim in numeric_claims if len(tickers) == 1 else ():
            key_matches = (
                claim.source_metric_id == target.metric_key
                or claim.source_metric_id == target.provenance_id
            )
            if key_matches and values_match_within_tolerance(
                reported=claim.reported_value,
                reported_unit=claim.unit,
                expected=target.expected_value,
                expected_unit=target.unit,
                rel_tolerance=rel_tolerance,
                pct_abs_tolerance=pct_abs_tolerance,
            ):
                found = True
                break

        # 2. Fair fallback against parsed report prose numbers
        if not found:
            for val, kind in by_issuer[target.metric_key.partition(":")[0]]:
                candidate_unit: MetricUnit | None = None
                if kind == "pct" and target.unit == "pct":
                    candidate_unit = "pct"
                elif kind == "USD" and target.unit in _USD_SCALE:
                    candidate_unit = "USD"
                elif kind == "multiple" and target.unit in {"multiple", "ratio"}:
                    candidate_unit = "multiple"
                elif kind == "raw" and target.unit in {"ratio", "multiple", "pct", "USD"}:
                    candidate_unit = target.unit

                if candidate_unit is not None and values_match_within_tolerance(
                    reported=val,
                    reported_unit=candidate_unit,
                    expected=target.expected_value,
                    expected_unit=target.unit,
                    rel_tolerance=rel_tolerance,
                    pct_abs_tolerance=pct_abs_tolerance,
                ):
                    found = True
                    break

        if found:
            matched += 1

    return matched, len(expected_targets)


_PHRASE_SEPARATORS = re.compile(r"[\s\-\u2010\u2011\u2013\u2014]+")


def _normalize_phrase(text: str) -> str:
    """Lowercase with hyphens, dashes and runs of whitespace read as one space, so a report that
    writes "supply-chain" or splits it across lines matches the keyword "supply chain".
    Word forms are not stemmed: "competitive" does not count for "competition"."""
    return _PHRASE_SEPARATORS.sub(" ", text.lower())


def score_citations_and_keywords(
    *,
    question: EvalQuestion,
    citation_claims: Sequence[CitationClaim],
    retrieved_chunks: Sequence[FilingChunk],
    report_markdown: str,
) -> tuple[int, int, float]:
    """Score valid retrieved SEC citations and filing keyword coverage."""
    valid_ids = {c.chunk_id for c in retrieved_chunks}
    valid_cites = sum(1 for c in citation_claims if c.chunk_id in valid_ids)
    total_cites = len(citation_claims)

    if not question.expected_keywords:
        kw_recall = 1.0
    else:
        haystack = _normalize_phrase(report_markdown)
        hits = sum(1 for kw in question.expected_keywords if _normalize_phrase(kw) in haystack)
        kw_recall = round(hits / len(question.expected_keywords), 4)

    return valid_cites, total_cites, kw_recall


def aggregate_mode_outcomes(
    mode: EvalMode,
    outcomes: Sequence[QuestionEvalOutcome],
) -> ModeAggregateSummary:
    """Compute exact aggregate benchmark metrics for one ablation mode."""
    n = len(outcomes)
    if n == 0:
        return ModeAggregateSummary(
            ablation_mode=mode,
            total_questions=0,
            tool_success_rate_pct=0.0,
            numerical_accuracy_pct=0.0,
            numeric_hallucination_rate_pct=0.0,
            citation_faithfulness_pct=0.0,
            filing_keyword_recall_pct=0.0,
            p50_latency_ms=0.0,
            p95_latency_ms=0.0,
            avg_cost_usd=0.0,
            total_cost_usd=0.0,
        )

    success_rate = (sum(1 for o in outcomes if o.success) / n) * 100.0
    num_matched = sum(o.numerical_matched for o in outcomes)
    num_total = sum(o.numerical_total for o in outcomes)
    num_acc = (num_matched / num_total * 100.0) if num_total > 0 else 100.0

    hallucinated = sum(o.hallucinated_claims for o in outcomes)
    contradicted = sum(o.contradicted_claims for o in outcomes)
    total_claims = sum(o.total_numeric_claims for o in outcomes)
    hallucination_rate = (hallucinated / total_claims * 100.0) if total_claims > 0 else 0.0

    valid_cites = sum(o.valid_citations for o in outcomes)
    total_cites = sum(o.total_citations for o in outcomes)
    cite_faith = (valid_cites / total_cites * 100.0) if total_cites > 0 else 0.0

    filing_outcomes = [o for o in outcomes if o.category == "filing_rag"]
    kw_recall = (
        float(np.mean([o.keyword_recall for o in filing_outcomes])) * 100.0
        if filing_outcomes
        else float(np.mean([o.keyword_recall for o in outcomes])) * 100.0
    )

    latencies = [o.latency_ms for o in outcomes]
    p50 = float(np.percentile(latencies, 50))
    p95 = float(np.percentile(latencies, 95))
    total_cost = sum(o.cost_usd for o in outcomes)

    by_cat: dict[str, float] = {}
    for cat in ("fundamentals_ttm", "quant_risk", "peer_compare", "filing_rag"):
        cat_rows = [o for o in outcomes if o.category == cat]
        if not cat_rows:
            continue
        if cat == "filing_rag":
            by_cat[cat] = round(float(np.mean([o.keyword_recall for o in cat_rows])) * 100.0, 2)
        else:
            cm = sum(o.numerical_matched for o in cat_rows)
            ct = sum(o.numerical_total for o in cat_rows)
            by_cat[cat] = round((cm / ct * 100.0) if ct > 0 else 0.0, 2)

    return ModeAggregateSummary(
        ablation_mode=mode,
        total_questions=n,
        tool_success_rate_pct=round(success_rate, 2),
        numerical_accuracy_pct=round(num_acc, 2),
        numeric_hallucination_rate_pct=round(hallucination_rate, 2),
        numeric_claims=total_claims,
        filing_backed_claims=sum(o.filing_backed_claims for o in outcomes),
        contradicted_claims=contradicted,
        unsupported_claims=hallucinated - contradicted,
        citation_faithfulness_pct=round(cite_faith, 2),
        filing_keyword_recall_pct=round(kw_recall, 2),
        verifier_repair_count=sum(1 for o in outcomes if o.verifier_repaired),
        flagged_count=sum(1 for o in outcomes if o.verification_status == "flagged"),
        p50_latency_ms=round(p50, 1),
        p95_latency_ms=round(p95, 1),
        avg_cost_usd=round(total_cost / n, 6),
        total_cost_usd=round(total_cost, 4),
        by_category_accuracy_pct=by_cat,
    )


def render_ablation_markdown(report: AblationReport) -> str:
    """Render a README-ready Markdown ablation benchmark summary table."""
    lines = [
        f"# FinLens 3-Way Ablation Benchmark ({report.question_count} S&P 500 Questions)",
        "",
        f"- **Generated**: `{report.generated_at}`",
        f"- **Dataset**: `{report.dataset_name}` (`{report.question_count}` ground-truth questions across {report.issuer_count} S&P 500 issuers)",
        f"- **Models**: Fast=`{report.model_fast}`, Strong=`{report.model_strong}`",
        (
            f"- **Worker fan-out on the in-memory snapshot (no network waits)**: "
            f"one after another P95 `{report.serial_worker_p95_ms:.1f} ms` "
            f"vs together P95 `{report.parallel_worker_p95_ms:.1f} ms` "
            f"(`{report.parallel_speedup_x:.2f}x`)"
        ),
        "",
        "## Core 3-Way Ablation Results",
        "",
        "| Ablation Mode | Numerical Accuracy | Numeric Hallucination | Citation ID Validity | Filing Keyword Recall | Run Success | P50 / P95 Latency | Avg Cost / Query | Verifier Repairs |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]

    for s in report.summaries:
        lines.append(
            f"| `{s.ablation_mode}` | **{s.numerical_accuracy_pct:.2f}%** | "
            f"{s.numeric_hallucination_rate_pct:.2f}% | {s.citation_faithfulness_pct:.2f}% | "
            f"{s.filing_keyword_recall_pct:.2f}% | {s.tool_success_rate_pct:.2f}% | "
            f"{s.p50_latency_ms:.0f} / {s.p95_latency_ms:.0f} ms | `${s.avg_cost_usd:.5f}` | {s.verifier_repair_count} |"
        )

    lines.extend(
        [
            "",
            "## Structured Numeric Claims by Evidence",
            "",
            "Numeric Hallucination is the last two columns over the first: claims that neither "
            "the computed figures nor the retrieved filing text stand behind.",
            "",
            "| Ablation Mode | Distinct Claims | Equal the Computed Figure | Printed in the Retrieved Filings | Contradict the Computed Figure | In Neither Source |",
            "| :--- | :---: | :---: | :---: | :---: | :---: |",
        ]
    )
    for s in report.summaries:
        untraceable = s.contradicted_claims + s.unsupported_claims
        lines.append(
            f"| `{s.ablation_mode}` | {s.numeric_claims} | "
            f"{s.numeric_claims - s.filing_backed_claims - untraceable} | "
            f"{s.filing_backed_claims} | {s.contradicted_claims} | {s.unsupported_claims} |"
        )

    asked = (
        Counter(
            o.category
            for o in report.outcomes
            if o.ablation_mode == report.outcomes[0].ablation_mode
        )
        if report.outcomes
        else Counter()
    )
    lines.extend(
        [
            "",
            "## Accuracy Breakdown by Question Category",
            "",
            f"| Ablation Mode | Fundamentals & TTM ({asked['fundamentals_ttm']}Q) | "
            f"Quant Risk ({asked['quant_risk']}Q) | Peer Compare ({asked['peer_compare']}Q) | "
            f"Filing RAG Recall ({asked['filing_rag']}Q) |",
            "| :--- | :---: | :---: | :---: | :---: |",
        ]
    )
    for s in report.summaries:
        c = s.by_category_accuracy_pct
        lines.append(
            f"| `{s.ablation_mode}` | {c.get('fundamentals_ttm', 0.0):.2f}% | "
            f"{c.get('quant_risk', 0.0):.2f}% | {c.get('peer_compare', 0.0):.2f}% | "
            f"{c.get('filing_rag', 0.0):.2f}% |"
        )

    # Baseline has no tools, so its misses are expected; graph-mode misses are worth reading
    issues = [
        (o.ablation_mode, o.question_id, f"run failed: {o.error}")
        for o in report.outcomes
        if o.ablation_mode != "baseline" and not o.success
    ] + [
        (o.ablation_mode, o.question_id, f"{o.verification_status}: {reason}")
        for o in report.outcomes
        if o.ablation_mode != "baseline"
        for reason in o.unverified_claims
    ]
    if issues:
        lines.extend(["", "## Failed Runs & Verifier Findings (graph modes)", ""])
        lines.extend(f"- `{mode}` `{qid}`: {detail}" for mode, qid, detail in issues)

    lines.append("")
    return "\n".join(lines)
