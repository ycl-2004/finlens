"""LLMOps telemetry and evaluation metrics API routes."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict

from finlens.agents.llm_client import deepseek_price_factor
from finlens.api.deps import AppRuntime
from finlens.domain.schemas import LLMCallRecord

router = APIRouter(prefix="/api/llmops", tags=["llmops"])

# The repository the package runs from, then the working directory
_ABLATION_PATHS = tuple(
    root / "evals" / "results" / "latest_ablation.json"
    for root in (Path(__file__).resolve().parents[4], Path.cwd())
)


@router.get("/metrics")
async def get_llmops_metrics(
    request: Request,
    days: int = Query(default=7, ge=1, le=90),
) -> dict[str, Any]:
    """Return aggregate LLM call count, tokens, P95 latency, estimated cost, and recent calls."""
    runtime: AppRuntime = request.app.state.runtime

    db_summary: dict[str, Any] = {}
    db_calls: list[LLMCallRecord] = []
    if runtime.llmops_repo is not None:
        try:
            db_summary = await asyncio.to_thread(runtime.llmops_repo.get_summary, days=days)
            db_calls = await asyncio.to_thread(
                runtime.llmops_repo.list_recent_calls, days=days, limit=30
            )
        except Exception:
            db_summary, db_calls = {}, []

    # Summary and recent calls come from the same source and window: the database when it has
    # calls (CLI and API runs alike), else this process's in-memory records
    if db_summary and int(db_summary.get("total_calls", 0)) > 0:
        summary = db_summary
        recent = db_calls
    else:
        cutoff = datetime.now(UTC) - timedelta(days=days)
        mem_records = [r for r in runtime.llm_client.call_records if r.created_at >= cutoff]
        recent = list(reversed(mem_records[-30:]))
        latencies = [r.latency_ms for r in mem_records]
        p95 = float(np.percentile(latencies, 95)) if latencies else 0.0
        summary = {
            "total_calls": len(mem_records),
            "total_prompt_tokens": sum(r.prompt_tokens for r in mem_records),
            "total_completion_tokens": sum(r.completion_tokens for r in mem_records),
            "total_cost_usd": round(sum(r.estimated_cost_usd for r in mem_records), 6),
            "p95_latency_ms": round(p95, 2),
        }

    return {
        "window_days": days,
        "summary": summary,
        "recent_calls": [r.model_dump(mode="json") for r in recent],
    }


def _latest_ablation() -> dict[str, Any]:
    path = next((p for p in _ABLATION_PATHS if p.exists()), None)
    if path is None:
        raise HTTPException(404, "No ablation report found yet. Run `uv run finlens eval` first.")
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


@router.get("/evals")
async def get_latest_ablation_eval() -> dict[str, Any]:
    """Return the latest 3-way ablation benchmark JSON summary."""
    return _latest_ablation()


class ReportEstimate(BaseModel):
    """What a report cost and how long it took in the latest benchmark, to show before one starts."""

    model_config = ConfigDict(extra="forbid")
    avg_cost_usd: float  # at the price of this moment
    is_peak_price: bool  # DeepSeek charges double right now
    typical_seconds: int  # half of the reports finished within this
    slow_seconds: int  # 95% of them did
    measured_on: date


@router.get("/report-estimate")
async def report_estimate() -> ReportEstimate:
    """Average cost and duration of the benchmark's verified reports. Indexing filings is extra."""
    report = _latest_ablation()
    full = next(s for s in report["summaries"] if s["ablation_mode"] == "full_verified")
    measured_at = datetime.fromisoformat(report["generated_at"])
    then, now = deepseek_price_factor(measured_at), deepseek_price_factor(datetime.now(UTC))
    return ReportEstimate(
        avg_cost_usd=round(full["avg_cost_usd"] / then * now, 6),
        is_peak_price=now > 1,
        typical_seconds=round(full["p50_latency_ms"] / 1000),
        slow_seconds=round(full["p95_latency_ms"] / 1000),
        measured_on=measured_at.date(),
    )
