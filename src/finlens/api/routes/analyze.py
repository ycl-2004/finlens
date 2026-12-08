"""REST and SSE endpoints for single-stock analysis, peer comparison, and run trace streaming."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from finlens.api.deps import AppRuntime, serialize_run_state

router = APIRouter(prefix="/api", tags=["analysis"])


class AnalyzeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ticker: str = Field(min_length=1, max_length=12)
    query: str = Field(default="")
    mode: Literal["single_stock", "filing_diff"] = "single_stock"
    enable_verifier: bool = True


class CompareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tickers: list[str] = Field(min_length=2, max_length=4)
    query: str = Field(default="")
    enable_verifier: bool = True


def _get_runtime(request: Request) -> AppRuntime:
    runtime: AppRuntime = request.app.state.runtime
    return runtime


@router.post("/analyze")
async def analyze_stock(body: AnalyzeRequest, request: Request) -> dict[str, Any]:
    """Run the full parallel Multi-Agent + Verifier pipeline for a single US stock."""
    runtime = _get_runtime(request)
    ticker = body.ticker.strip().upper()
    query = (
        body.query.strip() or f"Provide a comprehensive verified financial analysis of {ticker}."
    )

    state = await runtime.orchestrator.run(
        query=query,
        tickers=[ticker],
        mode=body.mode,
        enable_verifier=body.enable_verifier,
    )
    payload = serialize_run_state(state)
    runtime.runs[payload["run_id"]] = payload
    return payload


@router.post("/compare")
async def compare_stocks(body: CompareRequest, request: Request) -> dict[str, Any]:
    """Run a verified side-by-side peer comparison across 2 to 4 US equities."""
    runtime = _get_runtime(request)
    tickers = [t.strip().upper() for t in body.tickers if t.strip()]
    query = (
        body.query.strip()
        or f"Compare {' vs '.join(tickers)} across fundamentals, valuation, and risk."
    )

    state = await runtime.orchestrator.run(
        query=query,
        tickers=tickers,
        mode="peer_compare",
        enable_verifier=body.enable_verifier,
    )
    payload = serialize_run_state(state)
    runtime.runs[payload["run_id"]] = payload
    return payload


@router.get("/runs/{run_id}")
async def get_run(run_id: str, request: Request) -> dict[str, Any]:
    """Fetch a previously executed analysis run including report, DCF grid, citations, and trace."""
    runtime = _get_runtime(request)
    payload = runtime.runs.get(run_id)
    if payload is None:
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found.")
    return payload


@router.get("/runs/{run_id}/stream")
async def stream_run_trace(run_id: str, request: Request) -> StreamingResponse:
    """Stream node-by-node execution trace events and final report as Server-Sent Events (SSE)."""
    runtime = _get_runtime(request)
    payload = runtime.runs.get(run_id)
    if payload is None:
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found.")

    async def event_generator() -> AsyncIterator[str]:
        for event in payload.get("trace_events", []):
            yield f"event: trace\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
        yield f"event: report\ndata: {json.dumps(payload.get('report'), ensure_ascii=False)}\n\n"
        yield "event: done\ndata: {}\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")
