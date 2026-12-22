"""Report generation, live progress, refresh, replay and interactive DCF endpoints."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Annotated, Any, Literal

import httpx
import psycopg
from fastapi import APIRouter, Header, HTTPException, Path, Query, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from finlens.agents.drafts import MAX_DRAFT_CHARS, MAX_DRAFT_TICKERS
from finlens.agents.reports import ReportConflictError, ReportJob, ReportStatus
from finlens.api.archive import ReportRun, RunSummary
from finlens.api.deps import AppRuntime, Catalog
from finlens.domain.history import (
    CompanyFreshness,
    ReportFreshness,
    ReportPeriods,
    ReportRequest,
    RunQuery,
)
from finlens.domain.schemas import (
    DCFInputs,
    DCFResult,
    DCFScenarioResults,
    DCFScenarios,
    DraftCheck,
    ReverseDCFInputs,
    ReverseDCFResult,
)
from finlens.domain.tickers import Ticker
from finlens.domain.valuation import compute_dcf_valuation, compute_scenarios, reverse_dcf

router = APIRouter(prefix="/api", tags=["analysis"])
RetryKey = Annotated[str | None, Header(alias="Idempotency-Key", min_length=1, max_length=128)]
# The question goes into a paid LLM prompt: keep it to a question
Question = Annotated[str, Field(max_length=2000)]
# Rejects ids no stored run can have (control bytes, path fragments) before they reach storage
RunId = Annotated[str, Path(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.:-]+$")]
_SSE_RESPONSES: dict[int | str, dict[str, Any]] = {200: {"content": {"text/event-stream": {}}}}
# A caller that waits gets the report, one that asks for background work its status
_JOB_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {"model": ReportRun},
    202: {"model": ReportStatus},
}
_SSE_HEADERS = {"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"}


class AnalyzeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticker: Ticker
    query: Question = ""
    mode: Literal["single_stock", "filing_diff"] = "single_stock"
    enable_verifier: bool = True

    def spec(self) -> ReportRequest:
        return ReportRequest(
            query=self.query.strip()
            or f"Provide a comprehensive verified financial analysis of {self.ticker}.",
            tickers=[self.ticker],
            mode=self.mode,
            enable_verifier=self.enable_verifier,
        )


class CompareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tickers: list[Ticker] = Field(min_length=2, max_length=4)
    query: Question = ""
    enable_verifier: bool = True

    @field_validator("tickers")
    @classmethod
    def _distinct(cls, vals: list[str]) -> list[str]:
        cleaned = list(dict.fromkeys(vals))
        if len(cleaned) < 2:
            raise ValueError("Provide at least two distinct tickers.")
        return cleaned

    def spec(self) -> ReportRequest:
        return ReportRequest(
            query=self.query.strip()
            or f"Compare {' vs '.join(self.tickers)} across fundamentals, valuation, and risk.",
            tickers=self.tickers,
            mode="peer_compare",
            enable_verifier=self.enable_verifier,
        )


def _runtime(request: Request) -> AppRuntime:
    runtime: AppRuntime = request.app.state.runtime
    return runtime


async def _required(runtime: AppRuntime, run_id: str) -> dict[str, Any]:
    payload = await runtime.get_run(run_id, strict=True)
    if payload is None:
        raise HTTPException(404, "Report not found.")
    return payload


def _report_spec(payload: dict[str, Any]) -> ReportRequest:
    try:
        return ReportRequest.from_archive(payload)
    except ValueError as exc:
        raise HTTPException(409, "Archived report has incomplete or invalid inputs.") from exc


def _event(name: str, data: object) -> str:
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _stream(runtime: AppRuntime, job: ReportJob) -> StreamingResponse:
    async def events() -> AsyncIterator[str]:
        status = job.status
        yield _event("started", {"run_id": status.run_id, "tickers": status.tickers})
        async for trace in job.events():
            yield _event("trace", trace)
        if status.state == "completed":
            payload = await runtime.get_run(status.run_id)
            if payload is not None:
                yield _event("result", payload)
                yield _event("done", {})
                return
        yield _event("error", {"error": status.error or status.state})

    return StreamingResponse(events(), media_type="text/event-stream", headers=_SSE_HEADERS)


async def _submit(
    runtime: AppRuntime,
    spec: ReportRequest,
    key: str | None,
    *,
    background: bool = False,
    stream: bool = False,
    prior: dict[str, Any] | None = None,
) -> Response:
    await runtime.check_paid_request(spec.tickers)
    try:
        job = runtime.launch_report(spec, prior=prior, key=key, stream=stream or background)
    except ReportConflictError as exc:
        raise HTTPException(409, str(exc)) from exc
    status = job.status
    if stream:
        return _stream(runtime, job)
    if background:
        return JSONResponse(
            status.model_dump(mode="json"),
            status_code=202,
            headers={"Location": f"/api/runs/{status.run_id}/status"},
        )
    if job.task:
        await asyncio.shield(job.task)
    if status.state != "completed":
        raise HTTPException(
            409 if status.state == "cancelled" else 503, status.error or status.state
        )
    return JSONResponse(await _required(runtime, status.run_id))


@router.post("/analyze", responses=_JOB_RESPONSES)
async def analyze_stock(
    body: AnalyzeRequest, request: Request, key: RetryKey = None, background: bool = False
) -> Response:
    """Generate a report or request a background run with a pollable status."""
    return await _submit(_runtime(request), body.spec(), key, background=background)


@router.post("/analyze/stream", response_class=StreamingResponse, responses=_SSE_RESPONSES)
async def analyze_stock_live_stream(
    body: AnalyzeRequest, request: Request, key: RetryKey = None
) -> Response:
    """Stream the initial ID, agent traces and final single-company report."""
    return await _submit(_runtime(request), body.spec(), key, stream=True)


@router.post("/compare", responses=_JOB_RESPONSES)
async def compare_stocks(
    body: CompareRequest, request: Request, key: RetryKey = None, background: bool = False
) -> Response:
    """Compare two to four stocks in the supplied order."""
    return await _submit(_runtime(request), body.spec(), key, background=background)


@router.post("/compare/stream", response_class=StreamingResponse, responses=_SSE_RESPONSES)
async def compare_stocks_live_stream(
    body: CompareRequest, request: Request, key: RetryKey = None
) -> Response:
    """Stream a peer comparison."""
    return await _submit(_runtime(request), body.spec(), key, stream=True)


@router.post("/valuation/dcf")
async def recompute_dcf(inputs: DCFInputs) -> DCFResult:
    """Recalculate a sensitivity grid using the DCF inputs included with new reports."""
    try:
        return compute_dcf_valuation(inputs)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/valuation/dcf/scenarios")
async def dcf_scenarios(body: DCFScenarios) -> DCFScenarioResults:
    """Compare three assumption sets with identical starting financials."""
    try:
        return compute_scenarios(body)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/valuation/dcf/reverse")
async def implied_growth(body: ReverseDCFInputs) -> ReverseDCFResult:
    """Infer a constant FCF growth rate from spot with all other inputs held fixed."""
    try:
        return reverse_dcf(body)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


class DraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    draft: str = Field(min_length=1, max_length=MAX_DRAFT_CHARS)
    tickers: list[Ticker] = Field(min_length=1, max_length=MAX_DRAFT_TICKERS)


@router.post("/drafts/check")
async def check_draft(body: DraftRequest, request: Request) -> DraftCheck:
    """Check the figures and citations of a text written elsewhere. Never calls a model.

    Each figure is compared with the figures last fetched for the named companies, at most an
    hour old, and with the stored filing excerpts the text cites as [chunk_id].
    """
    try:
        return await _runtime(request).check_draft(body.draft, body.tickers)
    except KeyError as exc:
        raise HTTPException(404, "Unknown SEC ticker.") from exc
    except psycopg.Error as exc:
        raise HTTPException(503, "Filing index unavailable: citations cannot be checked.") from exc
    except (httpx.HTTPError, ConnectionError, TimeoutError) as exc:
        raise HTTPException(503, "A data source did not answer.") from exc


@router.get("/runs")
async def list_runs(
    request: Request, response: Response, query: Annotated[RunQuery, Query()]
) -> list[RunSummary]:
    """Newest first. X-Total-Count is the filtered count and X-Run-Source identifies the archive."""
    page = await _runtime(request).run_page(query)
    response.headers["X-Total-Count"] = str(page.total)
    response.headers["X-Run-Source"] = page.source
    return [RunSummary.model_validate(row) for row in page.items]


@router.get("/runs/active")
async def active_runs(request: Request) -> list[ReportStatus]:
    """Recover active report IDs after a page reload."""
    return [job.status for job in _runtime(request).jobs.recent.values() if job.active]


@router.get("/runs/{run_id}")
async def get_run(run_id: RunId, request: Request) -> ReportRun:
    """Read the latest successfully saved report. Never starts a model call."""
    return ReportRun.read(await _required(_runtime(request), run_id))


@router.get("/runs/{run_id}/status")
async def get_run_status(run_id: RunId, request: Request) -> ReportStatus:
    """Return the latest attempt, including failures that left an earlier report intact."""
    runtime = _runtime(request)
    job = runtime.jobs.recent.get(run_id)
    if job:
        return job.status
    payload = await _required(runtime, run_id)
    return ReportStatus.model_validate(
        {
            "run_id": run_id,
            "tickers": (payload.get("report") or payload.get("plan") or {}).get("tickers", []),
            "query": payload.get("query", ""),
            "refresh": bool(payload.get("refresh_count")),
            "state": "completed",
            "started_at": payload.get("started_at"),
            "finished_at": payload.get("created_at"),
            "completed_steps": [event["node"] for event in payload.get("trace_events", [])],
            "archived": runtime.run_repo is not None and run_id not in runtime._unarchived,
        }
    )


@router.get("/runs/{run_id}/freshness")
async def report_freshness(run_id: RunId, request: Request, catalog: Catalog) -> ReportFreshness:
    """Compare annual periods using the local market index. No provider calls or analysis."""
    payload = await _required(_runtime(request), run_id)
    tickers = _report_spec(payload).tickers
    as_of, periods = await asyncio.to_thread(catalog.annual_periods, tickers)
    return ReportFreshness(
        run_id=run_id,
        report_updated_at=payload.get("created_at"),
        catalog_as_of_date=as_of,
        companies=[
            CompanyFreshness(
                ticker=ticker,
                catalog_fy_end=periods.get(ticker),
                **ReportPeriods.read(payload, ticker).model_dump(),
            )
            for ticker in tickers
        ],
    )


@router.post("/runs/{run_id}/refresh", responses=_JOB_RESPONSES)
async def refresh_report(
    run_id: RunId, request: Request, key: RetryKey = None, background: bool = True
) -> Response:
    """Re-run this report on demand. Keep its URL and replace only after a successful refresh."""
    runtime = _runtime(request)
    prior = await runtime.refresh_base(run_id)
    if prior is None:
        raise HTTPException(404, "Report not found.")
    spec = _report_spec(prior)
    return await _submit(runtime, spec, key, background=background, prior=prior)


@router.post("/runs/{run_id}/cancel")
async def cancel_run(run_id: RunId, request: Request) -> ReportStatus:
    """Request cancellation before publication. Previously submitted provider calls may be billed."""
    runtime = _runtime(request)
    job = runtime.jobs.recent.get(run_id)
    if not job:
        await _required(runtime, run_id)
        raise HTTPException(409, "Report has already finished.")
    try:
        await runtime.jobs.cancel(job)
    except ReportConflictError as exc:
        raise HTTPException(409, str(exc)) from exc
    return job.status


@router.get(
    "/runs/{run_id}/export",
    response_class=Response,
    responses={200: {"content": {"text/markdown": {}}}},
)
async def export_report(run_id: RunId, request: Request) -> Response:
    """Download the latest archived text with its verification status, dates and disclaimer."""
    payload = await _required(_runtime(request), run_id)
    report = payload.get("report") or {}
    if not report.get("report_markdown"):
        raise HTTPException(409, "No report text available.")
    status = (report.get("verification") or {}).get("status", "unknown")
    content = "\n\n".join(
        filter(
            None,
            [
                f"# FinLens · {', '.join(report.get('tickers', []))}",
                f"Generated {payload.get('created_at')} · Verification **{status}**",
                payload.get("query"),
                report.get("executive_summary"),
                report["report_markdown"],
                report.get("disclaimer"),
            ],
        )
    )
    return Response(
        content,
        media_type="text/markdown",
        headers={"Content-Disposition": 'attachment; filename="finlens-report.md"'},
    )


@router.get("/runs/{run_id}/stream", response_class=StreamingResponse, responses=_SSE_RESPONSES)
async def stream_run_trace(run_id: RunId, request: Request) -> StreamingResponse:
    """Reconnect to active work, or replay the most recent saved result without a new analysis."""
    runtime = _runtime(request)
    job = runtime.jobs.recent.get(run_id)
    if job and job.active:
        return _stream(runtime, job)
    payload = await _required(runtime, run_id)

    async def events() -> AsyncIterator[str]:
        for event in payload.get("trace_events", []):
            yield _event("trace", event)
        yield _event("report", payload.get("report"))
        yield _event("result", payload)
        yield _event("done", {})

    return StreamingResponse(events(), media_type="text/event-stream", headers=_SSE_HEADERS)
