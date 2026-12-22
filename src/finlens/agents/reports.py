"""Bounded single-process report execution with shared progress and explicit cancellation."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections import OrderedDict
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from finlens.domain.history import RefreshRejectedError, ReportRequest

logger = logging.getLogger(__name__)


class ReportConflictError(RuntimeError):
    """Another request owns this report or retry key."""


class ReportStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_id: str
    tickers: list[str]
    query: str
    refresh: bool
    state: Literal["running", "saving", "completed", "cancelled", "failed"] = "running"
    started_at: datetime | None = Field(default_factory=lambda: datetime.now(UTC))
    finished_at: datetime | None = None
    completed_steps: list[str] = Field(default_factory=list)
    archived: bool | None = None
    error: str | None = None


@dataclass
class ReportJob:
    spec: ReportRequest
    status: ReportStatus
    keys: set[str]
    task: asyncio.Task[None] | None = None
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    traces: list[dict[str, Any]] = field(default_factory=list)
    deadline: asyncio.Timeout | None = None

    @property
    def active(self) -> bool:
        return self.status.state in ("running", "saving")

    def start_saving(self) -> None:
        """Enter publication, which neither a cancel request nor the time limit interrupts.

        A save cut short could still reach the database behind a job that says it failed.
        """
        self.status.state = "saving"
        if self.deadline is not None:
            self.deadline.reschedule(None)

    def record(self, event: dict[str, Any]) -> None:
        self.status.completed_steps.append(event["node"])
        self.traces.append(event)
        self.changed.set()

    async def events(self) -> AsyncIterator[dict[str, Any]]:
        index = 0
        while True:
            while index < len(self.traces):
                yield self.traces[index]
                index += 1
            if not self.active:
                return
            self.changed.clear()
            await self.changed.wait()


class ReportJobs:
    """Keep lightweight progress for active jobs and the last few attempts, never old reports."""

    def __init__(self, capacity: int = 50) -> None:
        self._capacity = capacity
        self.recent: OrderedDict[str, ReportJob] = OrderedDict()

    def start(
        self,
        spec: ReportRequest,
        execute: Callable[[ReportJob], Awaitable[None]],
        *,
        refresh_id: str | None,
        key: str | None,
        time_limit_s: float | None = None,
    ) -> ReportJob:
        # Check all retained keys before coalescing with any active request.
        if key:
            for prior in self.recent.values():
                if key not in prior.keys:
                    continue
                target = prior.status.run_id if prior.status.refresh else None
                if target != refresh_id or prior.spec != spec:
                    raise ReportConflictError("Idempotency-Key used for a different report.")
                return prior
        for prior in self.recent.values():
            same_target = (prior.status.run_id if prior.status.refresh else None) == refresh_id
            if prior.active and same_target and prior.spec == spec:
                if key:
                    prior.keys.add(key)
                return prior
        run_id = refresh_id or str(uuid.uuid4())
        if run_id in self.recent and self.recent[run_id].active:
            raise ReportConflictError("Report already running.")
        info = ReportStatus(
            run_id=run_id, tickers=spec.tickers, query=spec.query, refresh=bool(refresh_id)
        )
        job = ReportJob(spec, info, {key} if key else set())
        self.recent[run_id] = job
        self.recent.move_to_end(run_id)
        job.task = asyncio.create_task(self._run(job, execute, time_limit_s))
        return job

    async def _run(
        self,
        job: ReportJob,
        execute: Callable[[ReportJob], Awaitable[None]],
        time_limit_s: float | None,
    ) -> None:
        status = job.status
        try:
            async with asyncio.timeout(time_limit_s) as deadline:
                job.deadline = deadline
                await execute(job)
            status.state = "completed"
        except asyncio.CancelledError:
            status.state = "cancelled"
        except RefreshRejectedError as exc:
            status.state = "failed"
            status.error = str(exc)
        except Exception as exc:
            logger.exception("Report %s failed", status.run_id)
            status.state = "failed"
            # A provider's own TimeoutError is not this job running out of time
            if job.deadline is not None and job.deadline.expired():
                status.error = (
                    f"Report generation reached its time limit of {time_limit_s:g} seconds "
                    "and was stopped."
                )
            elif isinstance(exc, ValueError) and "LLM_API_KEY" in str(exc):
                status.error = "LLM_API_KEY is required for report generation."
            else:
                status.error = (
                    "Report generation failed. Check the configured providers and archive."
                )
        finally:
            status.finished_at = datetime.now(UTC)
            job.changed.set()
            for rid in list(self.recent):
                if len(self.recent) <= self._capacity:
                    break
                if not self.recent[rid].active:
                    del self.recent[rid]

    async def cancel(self, job: ReportJob) -> None:
        if job.status.state != "running" or job.task is None:
            raise ReportConflictError("Only running reports can be cancelled before saving.")
        job.task.cancel()
        await asyncio.gather(job.task, return_exceptions=True)
        # A task cancelled before its first instruction never enters _run's finally.
        if job.status.state == "running":
            job.status.state = "cancelled"
            job.status.finished_at = datetime.now(UTC)
            job.changed.set()

    async def close(self) -> None:
        active = [j for j in self.recent.values() if j.active and j.task]
        for job in active:
            if job.status.state == "running" and job.task:
                job.task.cancel()
        await asyncio.gather(*(j.task for j in active if j.task), return_exceptions=True)
