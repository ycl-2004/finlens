"""A shared bulk refresh operation and a single-process scheduler for the local API."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from pydantic import BaseModel, ConfigDict

from finlens.domain.screener import CatalogState
from finlens.providers.screening import download_sources, iter_companies, rules_hash
from finlens.providers.sec_edgar import SecEdgarProvider
from finlens.storage.company_repo import CompanyRepository

logger = logging.getLogger(__name__)


def daily_window(now: datetime, hour: int) -> tuple[datetime, datetime]:
    """Most recent and next UTC deadlines, including a missed start while offline."""
    due = now.astimezone(UTC).replace(hour=hour, minute=0, second=0, microsecond=0)
    if due > now:
        due -= timedelta(days=1)
    return due, due + timedelta(days=1)


def retry_delay(failures: int) -> timedelta:
    """The scheduler's wait after this many failed imports in a row: 30 minutes, doubled each time.

    It ends at the daily cadence, so that a lasting fault does not download the bulk files more
    often than a working server does.
    """
    # The exponent is bounded too: a large one overflows `timedelta`
    return min(timedelta(minutes=30) * (1 << min(failures - 1, 6)), timedelta(days=1))


def due_for_refresh(state: CatalogState, due: datetime) -> bool:
    if not state.companies or state.as_of_date is None:
        return True
    if state.checked_at and state.directory_hash:
        rules = state.directory_hash.partition("-")[0]
        return rules != rules_hash() or state.checked_at < due
    # A local/offline import has a collection date but no upstream validation timestamp.
    return state.as_of_date < due.date()


def refresh_catalog(
    repo: CompanyRepository,
    sec: SecEdgarProvider,
    *,
    source_dir: Path | None = None,
    due: datetime | None = None,
    progress: Callable[[str], None] | None = None,
) -> str:
    """Use only temporary downloads. Keep the published catalog readable until commit."""

    def stage(name: str) -> None:
        if progress:
            progress(name)

    with repo.refresh_lock() as acquired:
        if not acquired:
            return "busy"
        previous = repo.state()
        if due and not due_for_refresh(previous, due):
            return "current"
        with TemporaryDirectory(prefix="finlens-screen-") as scratch:
            fingerprint = modified = None
            is_offline = source_dir is not None
            if source_dir is None:
                source_dir = Path(scratch)
                stage("downloading")
                result = download_sources(source_dir, sec.user_agent, previous)
                if result is None:
                    repo.mark_unchanged()
                    return "unchanged"
                fingerprint, modified = result
            as_of = datetime.fromtimestamp((source_dir / "nasdaq.json").stat().st_mtime, UTC).date()
            stage("computing")
            companies = list(iter_companies(source_dir, as_of, None if is_offline else sec))
            stage("publishing")
            repo.replace(companies, directory_hash=fingerprint, facts_modified=modified)
            return "published"


class RefreshStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")
    state: Literal["idle", "running", "completed", "failed"] = "idle"
    stage: str | None = None
    trigger: Literal["manual", "scheduled"] | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    error: str | None = None


class CatalogUpdater:
    """All pulls run off the event loop. The API and scheduler share a single active task."""

    def __init__(self, repo: CompanyRepository, sec: SecEdgarProvider, hour: int) -> None:
        self.repo = repo
        self._sec = sec
        self.hour = hour
        self.status = RefreshStatus()
        self.task: asyncio.Task[None] | None = None
        self.scheduled = False
        self.on_publish: Callable[[], Awaitable[None]] | None = None
        # Both live in this process alone, so a restarted server tries again at once
        self.failures = 0  # failed imports in a row
        self.retry_at: datetime | None = None  # the scheduler starts none before this

    def start(self, due: datetime | None = None) -> RefreshStatus:
        if self.task and not self.task.done():
            return self.status
        self.status = RefreshStatus(
            state="running",
            stage="checking",
            trigger="scheduled" if due else "manual",
            started_at=datetime.now(UTC),
        )
        self.task = asyncio.create_task(self._run(due))
        return self.status

    async def _run(self, due: datetime | None) -> None:
        loop = asyncio.get_running_loop()
        status = self.status

        def progress(stage: str) -> None:
            loop.call_soon_threadsafe(setattr, status, "stage", stage)

        try:
            status.stage = await asyncio.to_thread(
                refresh_catalog, self.repo, self._sec, due=due, progress=progress
            )
            if status.stage == "published" and self.on_publish:
                await self.on_publish()
            status.state = "completed"
            if status.stage != "busy":  # another process's import says nothing about success
                self._forget_failures()
        except Exception as exc:
            logger.exception("Market refresh failed during %s", status.stage)
            status.state = "failed"
            status.error = (
                f"{type(exc).__name__} during {status.stage}. Previous snapshot retained."
            )
            self.failures += 1
            self.retry_at = datetime.now(UTC) + retry_delay(self.failures)
        finally:
            status.finished_at = datetime.now(UTC)

    def _forget_failures(self) -> None:
        self.failures, self.retry_at = 0, None

    async def schedule(self) -> None:
        """Wait longer after each failed import and recheck the clock after system sleep."""
        while True:
            due, upcoming = daily_window(datetime.now(UTC), self.hour)
            try:
                state = await asyncio.to_thread(self.repo.state)
                if not due_for_refresh(state, due):
                    self._forget_failures()  # the check has been made, here or elsewhere
                elif not self.retry_at or datetime.now(UTC) >= self.retry_at:
                    self.start(due)
                    if self.task:
                        await asyncio.shield(self.task)
            except Exception:
                logger.exception("Cannot check market refresh deadline")
            now = datetime.now(UTC)
            wake = upcoming
            if self.retry_at and now < self.retry_at < upcoming:
                wake = self.retry_at
            await asyncio.sleep(max(1, min(1800, (wake - now).total_seconds())))
