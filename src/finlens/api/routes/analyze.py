"""REST, live SSE streaming, run history, and interactive DCF endpoints."""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from finlens.api.deps import AppRuntime, serialize_run_state
from finlens.domain.schemas import DCFInputs
from finlens.domain.valuation import compute_dcf_valuation

router = APIRouter(prefix="/api", tags=["analysis"])

_SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


class AnalyzeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ticker: str = Field(min_length=1, max_length=12)
    query: str = Field(default="")
    mode: Literal["single_stock", "filing_diff"] = "single_stock"
    enable_verifier: bool = True

    @field_validator("ticker")
    @classmethod
    def _clean_ticker(cls, v: str) -> str:
        cleaned = v.strip().upper()
        if not cleaned:
            raise ValueError("ticker must be non-empty.")
        return cleaned


class CompareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tickers: list[str] = Field(min_length=2, max_length=4)
    query: str = Field(default="")
    enable_verifier: bool = True

    @field_validator("tickers")
    @classmethod
    def _clean_tickers(cls, vals: list[str]) -> list[str]:
        cleaned = list(dict.fromkeys(v.strip().upper() for v in vals if v.strip()))
        if len(cleaned) < 2:
            raise ValueError("Provide at least 2 distinct non-empty tickers.")
        return cleaned


def _get_runtime(request: Request) -> AppRuntime:
    runtime: AppRuntime = request.app.state.runtime
    return runtime


@router.post("/analyze")
async def analyze_stock(body: AnalyzeRequest, request: Request) -> dict[str, Any]:
    """Run the full parallel Multi-Agent + Verifier pipeline for a single US stock."""
    runtime = _get_runtime(request)
    query = (
        body.query.strip()
        or f"Provide a comprehensive verified financial analysis of {body.ticker}."
    )
    try:
        state = await runtime.orchestrator.run(
            query=query,
            tickers=[body.ticker],
            mode=body.mode,
            enable_verifier=body.enable_verifier,
        )
    except ValueError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    payload = serialize_run_state(state)
    await runtime.save_run(payload)
    return payload


@router.post("/analyze/stream")
async def analyze_stock_live_stream(body: AnalyzeRequest, request: Request) -> StreamingResponse:
    """Live SSE stream emitting each LangGraph node's trace event in real time during execution."""
    runtime = _get_runtime(request)
    run_id = str(uuid.uuid4())
    query = (
        body.query.strip()
        or f"Provide a comprehensive verified financial analysis of {body.ticker}."
    )

    async def event_generator() -> AsyncIterator[str]:
        yield f"event: started\ndata: {json.dumps({'run_id': run_id, 'tickers': [body.ticker]})}\n\n"
        last_state = None
        try:
            async for _node, node_out, acc_state in runtime.orchestrator.stream_run(
                query=query,
                tickers=[body.ticker],
                mode=body.mode,
                enable_verifier=body.enable_verifier,
                run_id=run_id,
            ):
                last_state = acc_state
                for ev in node_out.get("trace_events", []):
                    ev_json = ev.model_dump(mode="json") if hasattr(ev, "model_dump") else ev
                    yield f"event: trace\ndata: {json.dumps(ev_json, ensure_ascii=False)}\n\n"
            if last_state is not None:
                payload = serialize_run_state(last_state)
                await runtime.save_run(payload)
                yield f"event: result\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
            yield "event: done\ndata: {}\n\n"
        except Exception as exc:
            yield f"event: error\ndata: {json.dumps({'error': str(exc)})}\n\n"

    return StreamingResponse(
        event_generator(), media_type="text/event-stream", headers=_SSE_HEADERS
    )


@router.post("/compare")
async def compare_stocks(body: CompareRequest, request: Request) -> dict[str, Any]:
    """Run a verified side-by-side peer comparison across 2 to 4 US equities."""
    runtime = _get_runtime(request)
    query = (
        body.query.strip()
        or f"Compare {' vs '.join(body.tickers)} across fundamentals, valuation, and risk."
    )
    try:
        state = await runtime.orchestrator.run(
            query=query,
            tickers=body.tickers,
            mode="peer_compare",
            enable_verifier=body.enable_verifier,
        )
    except ValueError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    payload = serialize_run_state(state)
    await runtime.save_run(payload)
    return payload


@router.post("/compare/stream")
async def compare_stocks_live_stream(body: CompareRequest, request: Request) -> StreamingResponse:
    """Live SSE stream for peer comparison across 2-4 tickers."""
    runtime = _get_runtime(request)
    run_id = str(uuid.uuid4())
    query = (
        body.query.strip()
        or f"Compare {' vs '.join(body.tickers)} across fundamentals, valuation, and risk."
    )

    async def event_generator() -> AsyncIterator[str]:
        yield f"event: started\ndata: {json.dumps({'run_id': run_id, 'tickers': body.tickers})}\n\n"
        last_state = None
        try:
            async for _node, node_out, acc_state in runtime.orchestrator.stream_run(
                query=query,
                tickers=body.tickers,
                mode="peer_compare",
                enable_verifier=body.enable_verifier,
                run_id=run_id,
            ):
                last_state = acc_state
                for ev in node_out.get("trace_events", []):
                    ev_json = ev.model_dump(mode="json") if hasattr(ev, "model_dump") else ev
                    yield f"event: trace\ndata: {json.dumps(ev_json, ensure_ascii=False)}\n\n"
            if last_state is not None:
                payload = serialize_run_state(last_state)
                await runtime.save_run(payload)
                yield f"event: result\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
            yield "event: done\ndata: {}\n\n"
        except Exception as exc:
            yield f"event: error\ndata: {json.dumps({'error': str(exc)})}\n\n"

    return StreamingResponse(
        event_generator(), media_type="text/event-stream", headers=_SSE_HEADERS
    )


@router.post("/valuation/dcf")
async def recompute_dcf(inputs: DCFInputs) -> dict[str, Any]:
    """Instant (<2ms) deterministic DCF + 25-cell sensitivity grid recalculation for UI sliders."""
    try:
        result = compute_dcf_valuation(inputs)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return result.model_dump(mode="json")


@router.get("/runs")
async def list_runs(
    request: Request, limit: int = Query(default=50, ge=1, le=500)
) -> list[dict[str, Any]]:
    """List archived analysis runs (API and CLI) in reverse chronological order."""
    return await _get_runtime(request).list_runs(limit=limit)


@router.get("/runs/{run_id}")
async def get_run(run_id: str, request: Request) -> dict[str, Any]:
    """Fetch a previously executed analysis run including report, DCF grid, charts, citations, and trace."""
    payload = await _get_runtime(request).get_run(run_id)
    if payload is None:
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found.")
    return payload


@router.get("/runs/{run_id}/stream")
async def stream_run_trace(run_id: str, request: Request) -> StreamingResponse:
    """Replay trace events and full result for a completed run as Server-Sent Events (SSE)."""
    payload = await _get_runtime(request).get_run(run_id)
    if payload is None:
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found.")

    async def event_generator() -> AsyncIterator[str]:
        for event in payload.get("trace_events", []):
            yield f"event: trace\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
        yield f"event: report\ndata: {json.dumps(payload.get('report'), ensure_ascii=False)}\n\n"
        yield f"event: result\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
        yield "event: done\ndata: {}\n\n"

    return StreamingResponse(
        event_generator(), media_type="text/event-stream", headers=_SSE_HEADERS
    )
