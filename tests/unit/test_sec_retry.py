"""Offline tests of the retries both SEC clients share, with recorded waits instead of real ones."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx
import pytest

from finlens.providers.sec_edgar import SecEdgarProvider
from finlens.providers.sec_filings import SecFilingTextProvider

pytestmark = pytest.mark.unit

Answer = httpx.Response | type[httpx.TransportError]


class _Sec:
    """Gives the planned answers in turn and records requests, throttle slots and waits."""

    def __init__(self, *answers: Answer) -> None:
        self._answers = list(answers)
        self.requests = 0
        self.slots = 0
        self.waits: list[float] = []
        self.client = httpx.AsyncClient(transport=httpx.MockTransport(self._handle))
        self.provider = SecEdgarProvider(
            user_agent="FinLens test", client=self.client, retry_sleep=self._sleep
        )
        self.provider.throttle = self._throttle  # type: ignore[method-assign]

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests += 1
        answer = self._answers.pop(0)
        if isinstance(answer, httpx.Response):
            return answer
        raise answer("no answer", request=request)

    async def _throttle(self) -> None:
        self.slots += 1

    async def _sleep(self, seconds: float) -> None:
        self.waits.append(seconds)


def _ok() -> httpx.Response:
    return httpx.Response(200, json={"facts": {}})


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
async def test_a_passing_status_is_tried_again_in_a_new_slot(status: int) -> None:
    sec = _Sec(httpx.Response(status), _ok())
    assert await sec.provider.fetch_companyfacts_raw("1") == {"facts": {}}
    assert (sec.requests, sec.slots, sec.waits) == (2, 2, [1.0])


@pytest.mark.parametrize(
    "error",
    [httpx.ConnectTimeout, httpx.ReadTimeout, httpx.ConnectError, httpx.RemoteProtocolError],
)
async def test_a_request_without_an_answer_is_tried_again(
    error: type[httpx.TransportError],
) -> None:
    sec = _Sec(error, _ok())
    assert await sec.provider.fetch_companyfacts_raw("1") == {"facts": {}}
    assert (sec.requests, sec.waits) == (2, [1.0])


async def test_it_gives_up_after_three_attempts_with_growing_waits() -> None:
    sec = _Sec(*(httpx.Response(503) for _ in range(3)))
    with pytest.raises(httpx.HTTPStatusError, match="503"):
        await sec.provider.fetch_companyfacts_raw("1")
    assert (sec.requests, sec.slots, sec.waits) == (3, 3, [1.0, 2.0])


async def test_the_last_error_of_an_unreachable_sec_reaches_the_caller() -> None:
    sec = _Sec(httpx.ConnectError, httpx.ConnectError, httpx.ReadTimeout)
    with pytest.raises(httpx.ReadTimeout):
        await sec.provider.fetch_companyfacts_raw("1")
    assert sec.requests == 3


@pytest.mark.parametrize("status", [400, 403, 404, 501])
async def test_other_errors_fail_at_once(status: int) -> None:
    sec = _Sec(httpx.Response(status))
    with pytest.raises(httpx.HTTPStatusError):
        await sec.provider.fetch_companyfacts_raw("1")
    assert (sec.requests, sec.waits) == (1, [])


@pytest.mark.parametrize(
    ("header", "wait"),
    [
        ("7", 7.0),
        ("0", 0.0),
        ("600", 30.0),
        ("Wed, 21 Oct 2015 07:28:00 GMT", 0.0),
        ("soon", 1.0),
    ],
)
async def test_retry_after_sets_the_wait_up_to_half_a_minute(header: str, wait: float) -> None:
    sec = _Sec(httpx.Response(429, headers={"Retry-After": header}), _ok())
    await sec.provider.fetch_companyfacts_raw("1")
    assert sec.waits == [wait]


async def test_retry_after_can_name_a_time() -> None:
    later = format_datetime(datetime.now(UTC) + timedelta(seconds=20), usegmt=True)
    sec = _Sec(httpx.Response(503, headers={"Retry-After": later}), _ok())
    await sec.provider.fetch_companyfacts_raw("1")
    assert 15.0 < sec.waits[0] <= 20.0


async def test_filing_text_is_tried_again_under_the_same_policy_and_rate_limit() -> None:
    directory = httpx.Response(200, json={"0": {"cik_str": 1, "ticker": "TEST", "title": "T"}})
    submissions = httpx.Response(200, json={"filings": {"recent": {}}})
    sec = _Sec(directory, httpx.Response(503), submissions)
    filings = SecFilingTextProvider(
        user_agent="FinLens test", sec_provider=sec.provider, client=sec.client
    )
    identity, metadata = await filings.fetch_recent_filing_metadata("TEST")
    assert identity.ticker == "TEST" and metadata == []
    assert (sec.requests, sec.slots, sec.waits) == (3, 3, [1.0])
