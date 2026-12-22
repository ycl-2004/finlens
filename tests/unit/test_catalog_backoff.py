"""Offline tests of the scheduler's waits after failed imports, on a clock that only sleeps move."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta, tzinfo
from typing import cast

import pytest

from finlens.agents import catalog
from finlens.agents.catalog import CatalogUpdater, retry_delay
from finlens.domain.screener import CatalogState
from finlens.providers.screening import rules_hash
from finlens.providers.sec_edgar import SecEdgarProvider
from finlens.storage.company_repo import CompanyRepository

pytestmark = pytest.mark.unit

START = datetime(2026, 12, 22, 10, tzinfo=UTC)  # a deadline of the schedule below


class _ClockRanOutError(Exception):
    """Ends the endless scheduler."""


class _Repo:
    def __init__(self) -> None:
        self.snapshot = CatalogState()

    def state(self) -> CatalogState:
        return self.snapshot


class _Imports:
    """Stands in for `refresh_catalog`: each call takes the next outcome at the fake time."""

    def __init__(self, repo: _Repo, *outcomes: str) -> None:
        self.now = START
        self.times: list[float] = []  # hours since START
        self._repo = repo
        self._outcomes = list(outcomes)

    def __call__(self, *_: object, **__: object) -> str:
        self.times.append((self.now - START) / timedelta(hours=1))
        outcome = self._outcomes.pop(0) if self._outcomes else "failed"
        if outcome == "failed":
            raise ConnectionError("SEC is down")
        if outcome == "published":
            self._repo.snapshot = CatalogState(
                companies=1,
                as_of_date=self.now.date(),
                checked_at=self.now,
                directory_hash=f"{rules_hash()}-directories",
            )
        return outcome


def _updater(monkeypatch: pytest.MonkeyPatch, *outcomes: str) -> tuple[CatalogUpdater, _Imports]:
    repo = _Repo()
    imports = _Imports(repo, *outcomes)

    class Clock(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> Clock:
            return cast(Clock, imports.now)

    monkeypatch.setattr(catalog, "datetime", Clock)
    monkeypatch.setattr(catalog, "refresh_catalog", imports)
    updater = CatalogUpdater(cast(CompanyRepository, repo), cast(SecEdgarProvider, None), hour=10)
    return updater, imports


async def _run_schedule(
    updater: CatalogUpdater, imports: _Imports, monkeypatch: pytest.MonkeyPatch, hours: float
) -> None:
    async def sleep(seconds: float) -> None:
        imports.now += timedelta(seconds=seconds)
        if imports.now > START + timedelta(hours=hours):
            raise _ClockRanOutError

    with monkeypatch.context() as patch:
        patch.setattr(asyncio, "sleep", sleep)
        with pytest.raises(_ClockRanOutError):
            await updater.schedule()


def test_the_wait_doubles_from_half_an_hour_to_a_day() -> None:
    hours = [retry_delay(failures) / timedelta(hours=1) for failures in range(1, 9)]
    assert hours == [0.5, 1, 2, 4, 8, 16, 24, 24]
    assert retry_delay(10_000) == timedelta(days=1)


async def test_lasting_failures_are_retried_ever_later_and_at_last_daily(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    updater, imports = _updater(monkeypatch)
    await _run_schedule(updater, imports, monkeypatch, hours=80)
    assert imports.times == [0, 0.5, 1.5, 3.5, 7.5, 15.5, 31.5, 55.5, 79.5]


async def test_a_success_brings_back_the_daily_schedule_and_the_short_first_wait(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    updater, imports = _updater(monkeypatch, "failed", "failed", "published", "failed", "published")
    await _run_schedule(updater, imports, monkeypatch, hours=47)
    assert imports.times == [0, 0.5, 1.5, 24, 24.5]
    assert updater.failures == 0 and updater.retry_at is None


async def test_a_manual_refresh_runs_at_once_during_the_wait(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    updater, imports = _updater(monkeypatch, "failed", "failed", "busy", "unchanged")

    async def refresh() -> None:
        updater.start()
        assert updater.task
        await asyncio.shield(updater.task)

    await refresh()
    assert updater.retry_at == START + timedelta(minutes=30)
    await refresh()
    assert imports.times == [0, 0]
    assert updater.failures == 2 and updater.retry_at == START + timedelta(hours=1)
    await refresh()  # another process holds the import, so nothing is known yet
    assert updater.status.stage == "busy" and updater.failures == 2
    await refresh()
    assert updater.failures == 0 and updater.retry_at is None
