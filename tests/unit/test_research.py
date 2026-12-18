"""Offline regressions for verification, typed chart payloads and forecasting."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from finlens.agents.reports import ReportConflictError, ReportJob, ReportJobs
from finlens.domain.history import ReportRequest

pytestmark = pytest.mark.unit
DATA = Path(__file__).resolve().parents[2] / "evals" / "dataset"


async def test_all_retry_keys_of_a_joined_job_are_retained() -> None:
    jobs = ReportJobs()
    spec = ReportRequest(
        tickers=["NVDA"], query="forecast", mode="single_stock", enable_verifier=True
    )
    runs = []

    async def execute(job: ReportJob) -> None:
        runs.append(job.status.run_id)

    first = jobs.start(spec, execute, refresh_id=None, key="first")
    joined = jobs.start(spec, execute, refresh_id=None, key="joined")
    assert first is joined and first.task
    await first.task
    assert jobs.start(spec, execute, refresh_id=None, key="joined") is first
    alt = spec.model_copy(update={"query": "different"})
    jobs.start(alt, execute, refresh_id=None, key="new")
    with pytest.raises(ReportConflictError):
        jobs.start(alt, execute, refresh_id=None, key="joined")
    await asyncio.sleep(0)
    await jobs.close()
    assert len(runs) == 2
