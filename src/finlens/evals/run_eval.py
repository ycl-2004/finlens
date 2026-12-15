"""Reproducible 3-way ablation runner (baseline vs tools_parallel vs full_verified)."""

from __future__ import annotations

import asyncio
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, get_args

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from finlens.agents.graph import FinLensOrchestrator
from finlens.agents.llm_client import LLMClient, OpenAICompatLLMClient
from finlens.agents.state import data_tool_errors
from finlens.config import Settings, get_settings
from finlens.domain.schemas import (
    AnnualFinancialStatement,
    CitationClaim,
    CompanyIdentity,
    FilingChunk,
    MarketSnapshot,
    MetricValue,
    NumericClaim,
    PriceBar,
    QuarterlyFinancialStatement,
    RiskFreeRateQuote,
)
from finlens.domain.verifier import audit_numeric_claims, verify_report_claims
from finlens.evals.build_dataset import compute_snapshot_metrics
from finlens.evals.metrics import (
    aggregate_mode_outcomes,
    render_ablation_markdown,
    score_citations_and_keywords,
    score_expected_metrics,
)
from finlens.evals.schemas import (
    AblationReport,
    EvalMode,
    EvalQuestion,
    QuestionEvalOutcome,
)
from finlens.rag.embeddings import EmbeddingProvider, create_embedding_provider
from finlens.rag.retriever import HybridFilingRetriever


class _BaselineDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    executive_summary: str = Field(min_length=1)
    report_markdown: str = Field(min_length=1)
    numeric_claims: list[NumericClaim] = Field(default_factory=list)
    citation_claims: list[CitationClaim] = Field(default_factory=list)


BASELINE_SYSTEM_PROMPT = """You are a financial research assistant answering US equity questions using ONLY the retrieved SEC 10-K/10-Q text excerpts below (you do NOT have structured XBRL calculator tools or live market risk calculators).
Answer the user's question concisely in Markdown, emit `numeric_claims` for every financial or risk number you report (using source_metric_id like "NVDA:revenue_usd"), and emit `citation_claims` referencing the retrieved chunk_ids."""


class FrozenSnapshotProviders:
    """Point-in-time frozen provider bundle ensuring all 3 ablation modes test identical market data."""

    def __init__(self, snapshot_payload: dict[str, Any]) -> None:
        self._rf = RiskFreeRateQuote.model_validate(snapshot_payload["risk_free_rate"])
        self._spy = [PriceBar.model_validate(b) for b in snapshot_payload["spy_bars"]]
        self._identities = {
            k: CompanyIdentity.model_validate(v) for k, v in snapshot_payload["identities"].items()
        }
        self._annuals = {
            k: [AnnualFinancialStatement.model_validate(s) for s in v]
            for k, v in snapshot_payload["annuals"].items()
        }
        self._quarters = {
            k: [QuarterlyFinancialStatement.model_validate(s) for s in v]
            for k, v in snapshot_payload["quarters"].items()
        }
        self._markets = {
            k: MarketSnapshot.model_validate(v)
            for k, v in snapshot_payload["market_snapshots"].items()
        }
        self._chunks = {
            k: [FilingChunk.model_validate(c) for c in v]
            for k, v in snapshot_payload["filing_chunks"].items()
        }

    @property
    def all_chunks(self) -> list[FilingChunk]:
        out: list[FilingChunk] = []
        for cs in self._chunks.values():
            out.extend(cs)
        return out

    async def resolve_company(self, ticker: str) -> CompanyIdentity:
        return self._identities[ticker.upper()]

    async def fetch_all_statements(
        self, ticker: str, *, years: int = 5, quarters: int = 8
    ) -> tuple[
        CompanyIdentity,
        list[AnnualFinancialStatement],
        list[QuarterlyFinancialStatement],
    ]:
        tk = ticker.upper()
        return (
            self._identities[tk],
            self._annuals.get(tk, [])[-years:],
            self._quarters.get(tk, [])[-quarters:],
        )

    async def fetch_market_snapshot(self, ticker: str, *, period: str = "1y") -> MarketSnapshot:
        return self._markets[ticker.upper()]

    async def fetch_price_bars(self, ticker: str, *, period: str = "1y") -> list[PriceBar]:
        tk = ticker.upper()
        if tk == "SPY":
            return self._spy
        return self._markets[tk].bars

    async def fetch_risk_free_rate(self) -> RiskFreeRateQuote:
        return self._rf


def load_eval_questions(dataset_path: Path, *, limit: int | None = None) -> list[EvalQuestion]:
    """Load validated EvalQuestion rows from JSONL."""
    questions: list[EvalQuestion] = []
    with dataset_path.open("r", encoding="utf-8") as f:
        for line in f:
            raw = line.strip()
            if not raw:
                continue
            questions.append(EvalQuestion.model_validate_json(raw))
    return questions[:limit] if limit is not None and limit > 0 else questions


async def _measure_serial_vs_parallel_speedup(
    *,
    tickers: list[str],
    providers: FrozenSnapshotProviders,
    retriever: HybridFilingRetriever,
) -> tuple[float, float, float]:
    """Time the three workers run one after another vs together, on the frozen snapshot.

    The snapshot is in memory, so this times the local computation and retrieval only; live runs
    also wait on SEC, market data and FRED, where running together saves more.
    """
    from finlens.domain.ratios import compute_financial_ratios, compute_ttm_and_quarterly_metrics
    from finlens.domain.risk import compute_risk_metrics

    sample = tickers[:6]
    serial_times: list[float] = []
    parallel_times: list[float] = []

    async def work_fund(tk: str) -> None:
        _, anns, qs = await providers.fetch_all_statements(tk)
        if anns:
            await asyncio.to_thread(compute_financial_ratios, anns)
        if qs:
            await asyncio.to_thread(compute_ttm_and_quarterly_metrics, qs)

    async def work_rag(tk: str, tag: str) -> None:
        await asyncio.to_thread(
            retriever.retrieve, f"revenue margin supply chain risk {tag}", ticker=tk, top_k=4
        )

    async def work_risk(tk: str) -> None:
        bars = await providers.fetch_price_bars(tk)
        spy = await providers.fetch_price_bars("SPY")
        rf = await providers.fetch_risk_free_rate()
        if len(bars) >= 3:
            await asyncio.to_thread(
                compute_risk_metrics,
                ticker=tk,
                bars=bars,
                benchmark_bars=spy,
                risk_free_rate=rf.rate,
            )

    for idx, tk in enumerate(sample):
        if idx % 2 == 0:
            ts0 = time.perf_counter()
            await work_fund(tk)
            await work_rag(tk, f"s{idx}")
            await work_risk(tk)
            serial_times.append((time.perf_counter() - ts0) * 1000.0)

            tp0 = time.perf_counter()
            await asyncio.gather(work_fund(tk), work_rag(tk, f"p{idx}"), work_risk(tk))
            parallel_times.append((time.perf_counter() - tp0) * 1000.0)
        else:
            tp0 = time.perf_counter()
            await asyncio.gather(work_fund(tk), work_rag(tk, f"p{idx}"), work_risk(tk))
            parallel_times.append((time.perf_counter() - tp0) * 1000.0)

            ts0 = time.perf_counter()
            await work_fund(tk)
            await work_rag(tk, f"s{idx}")
            await work_risk(tk)
            serial_times.append((time.perf_counter() - ts0) * 1000.0)

    s_p95 = float(np.percentile(serial_times, 95)) if serial_times else 0.0
    p_p95 = float(np.percentile(parallel_times, 95)) if parallel_times else 0.0
    speedup = round(s_p95 / max(p_p95, 1e-6), 2) if p_p95 > 0 else 1.0
    return round(s_p95, 1), round(p_p95, 1), speedup


def _run_cost(llm_client: LLMClient, run_id: str) -> float:
    """Estimated spend of every model call the run made, whether or not it finished."""
    return round(
        sum(r.estimated_cost_usd for r in llm_client.call_records if r.run_id == run_id), 6
    )


async def _eval_one_baseline(
    q: EvalQuestion,
    *,
    llm_client: LLMClient,
    retriever: HybridFilingRetriever,
    snapshot_metrics: dict[str, MetricValue],
) -> QuestionEvalOutcome:
    """Mode 1 (Baseline): Naive LLM + SEC RAG only (no deterministic XBRL/risk tools, no Verifier)."""
    t0 = time.perf_counter()
    run_id = f"eval-baseline-{q.question_id}"
    try:
        hits = []
        for tk in q.tickers:
            hits.extend(await asyncio.to_thread(retriever.retrieve, q.question, ticker=tk, top_k=3))
        excerpts = "\n\n".join(
            f"[{h.chunk.chunk_id}] ({h.chunk.ticker} {h.chunk.filing_type} {h.chunk.section}): {h.chunk.content}"
            for h in hits[:6]
        )
        user_prompt = (
            f"Tickers: {', '.join(q.tickers)}\n"
            f"Question: {q.question}\n\n"
            f"Retrieved SEC Filing Excerpts:\n{excerpts or '(None)'}"
        )
        draft = await llm_client.complete_json(
            run_id=run_id,
            node_name="baseline_synthesizer",
            tier="fast",
            system_prompt=BASELINE_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            response_model=_BaselineDraft,
        )
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        num_matched, num_total = score_expected_metrics(
            expected_targets=q.expected_metrics,
            numeric_claims=draft.numeric_claims,
            report_markdown=draft.report_markdown,
        )

        # Same audit as in the graph modes. The baseline never saw the computed figures: a claim
        # about one is compared with it, any other claim with the excerpts the baseline was shown.
        claims = audit_numeric_claims(
            numeric_claims=draft.numeric_claims,
            ground_truth_metrics={
                k: v for k, v in snapshot_metrics.items() if k.split(":", 1)[0] in q.tickers
            },
            retrieved_chunks=[h.chunk for h in hits],
        )
        valid_c, total_c, kw_rec = score_citations_and_keywords(
            question=q,
            citation_claims=draft.citation_claims,
            retrieved_chunks=[h.chunk for h in hits],
            report_markdown=draft.report_markdown,
        )
        return QuestionEvalOutcome(
            question_id=q.question_id,
            category=q.category,
            ablation_mode="baseline",
            success=True,
            numerical_matched=num_matched,
            numerical_total=num_total,
            hallucinated_claims=claims.untraceable,
            contradicted_claims=claims.contradicted,
            filing_backed_claims=claims.filing_backed,
            total_numeric_claims=claims.total,
            valid_citations=valid_c,
            total_citations=total_c,
            keyword_recall=kw_rec,
            verification_status="disabled",
            revision_count=0,
            verifier_repaired=False,
            latency_ms=latency_ms,
            cost_usd=_run_cost(llm_client, run_id),
        )
    except Exception as exc:
        return QuestionEvalOutcome(
            question_id=q.question_id,
            category=q.category,
            ablation_mode="baseline",
            success=False,
            numerical_matched=0,
            numerical_total=len(q.expected_metrics),
            hallucinated_claims=0,
            total_numeric_claims=0,
            valid_citations=0,
            total_citations=0,
            keyword_recall=0.0,
            verification_status="disabled",
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            cost_usd=_run_cost(llm_client, run_id),
            error=str(exc)[:200],
        )


async def _eval_one_orchestrator(
    q: EvalQuestion,
    *,
    mode: Literal["tools_parallel", "full_verified"],
    orchestrator: FinLensOrchestrator,
    llm_client: LLMClient,
) -> QuestionEvalOutcome:
    """Mode 2 (`tools_parallel`) or Mode 3 (`full_verified`) using full FinLensOrchestrator."""
    t0 = time.perf_counter()
    run_id = f"eval-{mode}-{q.question_id}"
    enable_verifier = mode == "full_verified"

    try:
        state = await orchestrator.run(
            query=q.question,
            tickers=q.tickers,
            mode=q.mode,
            enable_verifier=enable_verifier,
            run_id=run_id,
        )
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        report = state["final_report"]
        # A report written around a failed data tool is not a successful run
        tool_errors = data_tool_errors(state)
        retrieved = [h.chunk for h in (state.get("retrieved_chunks") or [])]
        gt_metrics = state.get("ground_truth_metrics") or {}

        num_matched, num_total = score_expected_metrics(
            expected_targets=q.expected_metrics,
            numeric_claims=report.numeric_claims,
            report_markdown=report.report_markdown,
        )

        # The verifier's findings on the finished report, whether or not it ran inside the graph
        audit = verify_report_claims(
            numeric_claims=report.numeric_claims,
            citation_claims=report.citation_claims,
            ground_truth_metrics=gt_metrics,
            retrieved_chunks=retrieved,
            report_markdown=report.report_markdown,
            executive_summary=report.executive_summary,
            revision_count=report.revision_count,
            max_revisions=2,
        )
        claims = audit_numeric_claims(
            numeric_claims=report.numeric_claims,
            ground_truth_metrics=gt_metrics,
            retrieved_chunks=retrieved,
        )
        valid_c, total_c, kw_rec = score_citations_and_keywords(
            question=q,
            citation_claims=report.citation_claims,
            retrieved_chunks=retrieved,
            report_markdown=report.report_markdown,
        )

        ver_status: Literal["verified", "needs_revision", "flagged", "disabled"] = (
            "disabled"
            if not enable_verifier or report.verification.status == "skipped"
            else report.verification.status
        )
        repaired = (
            enable_verifier
            and report.revision_count > 0
            and report.verification.status == "verified"
        )

        return QuestionEvalOutcome(
            question_id=q.question_id,
            category=q.category,
            ablation_mode=mode,
            success=not tool_errors,
            numerical_matched=num_matched,
            numerical_total=num_total,
            hallucinated_claims=claims.untraceable,
            contradicted_claims=claims.contradicted,
            filing_backed_claims=claims.filing_backed,
            total_numeric_claims=claims.total,
            unverified_claims=[
                *audit.unverified_numeric,
                *audit.unverified_prose_numeric,
                *audit.unverified_citations,
            ],
            valid_citations=valid_c,
            total_citations=total_c,
            keyword_recall=kw_rec,
            verification_status=ver_status,
            revision_count=report.revision_count,
            verifier_repaired=repaired,
            latency_ms=latency_ms,
            cost_usd=_run_cost(llm_client, run_id),
            error="; ".join(tool_errors)[:200] or None,
        )
    except Exception as exc:
        return QuestionEvalOutcome(
            question_id=q.question_id,
            category=q.category,
            ablation_mode=mode,
            success=False,
            numerical_matched=0,
            numerical_total=len(q.expected_metrics),
            hallucinated_claims=0,
            total_numeric_claims=0,
            valid_citations=0,
            total_citations=0,
            keyword_recall=0.0,
            verification_status="flagged" if enable_verifier else "disabled",
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            cost_usd=_run_cost(llm_client, run_id),
            error=str(exc)[:200],
        )


async def run_ablation_suite(
    *,
    dataset_path: Path,
    snapshot_path: Path,
    output_dir: Path,
    modes: tuple[EvalMode, ...] = ("baseline", "tools_parallel", "full_verified"),
    limit: int | None = None,
    concurrency: int = 8,
    settings: Settings | None = None,
    llm_client: LLMClient | None = None,
    embedder: EmbeddingProvider | None = None,
) -> AblationReport:
    """Execute the ablation benchmark and persist JSON + Markdown results.

    Only a run of every mode over the whole dataset replaces `latest_ablation.*`, the published
    result; a subset is written to `partial_ablation.*` next to it.
    """
    cfg = settings or get_settings()
    questions = load_eval_questions(dataset_path, limit=limit)
    complete = set(modes) == set(get_args(EvalMode)) and len(questions) == len(
        load_eval_questions(dataset_path)
    )
    snapshot_payload = json.loads(snapshot_path.read_text(encoding="utf-8"))
    providers = FrozenSnapshotProviders(snapshot_payload)
    snapshot_metrics = compute_snapshot_metrics(snapshot_payload)

    emb = embedder or create_embedding_provider(cfg)
    retriever = HybridFilingRetriever(embedder=emb, filing_repo=None)
    retriever.index_chunks(providers.all_chunks)

    serial_p95, parallel_p95, speedup = await _measure_serial_vs_parallel_speedup(
        tickers=list({tk for q in questions for tk in q.tickers}),
        providers=providers,
        retriever=retriever,
    )

    all_outcomes: list[QuestionEvalOutcome] = []
    summaries = []
    sem = asyncio.Semaphore(max(concurrency, 1))

    for mode in modes:
        client = llm_client or OpenAICompatLLMClient(settings=cfg, llmops_repo=None)
        orch = FinLensOrchestrator(
            llm_client=client,
            sec_provider=providers,
            market_provider=providers,
            macro_provider=providers,
            retriever=retriever,
            filing_provider=None,
            max_revisions=2,
        )

        async def _run_one(
            q: EvalQuestion,
            m: EvalMode = mode,
            c: LLMClient = client,
            o: FinLensOrchestrator = orch,
        ) -> QuestionEvalOutcome:
            async with sem:
                if m == "baseline":
                    return await _eval_one_baseline(
                        q, llm_client=c, retriever=retriever, snapshot_metrics=snapshot_metrics
                    )
                return await _eval_one_orchestrator(
                    q,
                    mode=m,
                    orchestrator=o,
                    llm_client=c,
                )

        mode_outcomes = list(await asyncio.gather(*[_run_one(q) for q in questions]))
        all_outcomes.extend(mode_outcomes)
        summary = aggregate_mode_outcomes(mode, mode_outcomes)
        summaries.append(summary)
        print(
            f"[EVAL] mode={mode:15s} | acc={summary.numerical_accuracy_pct:6.2f}% | "
            f"halluc={summary.numeric_hallucination_rate_pct:5.2f}% | "
            f"cite={summary.citation_faithfulness_pct:6.2f}% | "
            f"repairs={summary.verifier_repair_count} | cost=${summary.total_cost_usd:.4f}",
            flush=True,
        )

    report = AblationReport(
        generated_at=datetime.now(UTC).isoformat(),
        dataset_name=dataset_path.name,
        question_count=len(questions),
        model_fast=cfg.llm_fast_model,
        model_strong=cfg.llm_strong_model,
        issuer_count=len({tk for q in questions for tk in q.tickers}),
        serial_worker_p95_ms=serial_p95,
        parallel_worker_p95_ms=parallel_p95,
        parallel_speedup_x=speedup,
        summaries=summaries,
        outcomes=all_outcomes,
    )

    output_dir.mkdir(parents=True, exist_ok=True)
    stem = "latest_ablation" if complete else "partial_ablation"
    (output_dir / f"{stem}.json").write_text(report.model_dump_json(indent=2), encoding="utf-8")
    (output_dir / f"{stem}.md").write_text(render_ablation_markdown(report), encoding="utf-8")
    print(f"[EVAL] saved {output_dir / f'{stem}.md'}", flush=True)
    return report
