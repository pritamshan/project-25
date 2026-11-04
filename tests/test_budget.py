"""The request budget, pacing and the HTTP client's error handling."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import httpx
import pytest

from backend.budget import Pacer, RequestRefused, live_attempts_today, reserve, usage
from backend.config import OPENROUTER_KEY_URL
from backend.db import new_session
from backend.mock import MockOpenRouter
from backend.models import ApiRequest, Run, utcnow
from backend.openrouter import ProviderError, free_requests_left, make_client, query_model
from backend.tournament import RunRefused, create_run, resume_run
from conftest import MODEL, TASK, rows


def request_for(run, **fields):
    return ApiRequest(run_id=run.id, phase="spawn", model=MODEL, attempt=1, live=run.live,
                      **fields)


def add_requests(engine, run, count, **fields):
    with new_session(engine) as session:
        session.add_all([request_for(run, **fields) for _ in range(count)])
        session.commit()


def set_status(engine, run, status):
    with new_session(engine) as session:
        session.get(Run, run.id).status = status
        session.commit()


def test_forty_fifth_attempt_is_the_last(engine):
    run = create_run(engine, TASK, 1, MODEL)
    add_requests(engine, run, 44, status="succeeded")
    reserve(engine, request_for(run))
    with pytest.raises(RequestRefused, match="45"):
        reserve(engine, request_for(run))
    assert len(rows(engine, ApiRequest)) == 45


@pytest.mark.parametrize("status", ["failed", "unknown"])
def test_a_ninth_lost_attempt_stops_the_run(engine, status):
    run = create_run(engine, TASK, 1, MODEL)
    add_requests(engine, run, 8, status=status)
    reserve(engine, request_for(run))  # 8 lost: the run can still finish
    add_requests(engine, run, 1, status=status)
    with pytest.raises(RequestRefused, match="no longer fit"):
        reserve(engine, request_for(run))


def test_nothing_is_reserved_for_a_run_that_is_not_running(engine):
    run = create_run(engine, TASK, 1, MODEL)
    set_status(engine, run, "interrupted")
    with pytest.raises(RequestRefused, match="interrupted"):
        reserve(engine, request_for(run))
    assert rows(engine, ApiRequest) == []


def test_concurrent_reservations_never_pass_the_cap(engine):
    run = create_run(engine, TASK, 1, MODEL)

    def attempt(_):
        try:
            reserve(engine, request_for(run))
            return True
        except RequestRefused:
            return False

    with ThreadPoolExecutor(max_workers=16) as pool:
        granted = sum(pool.map(attempt, range(80)))
    assert granted == 45
    with new_session(engine) as session:
        assert usage(session, run.id)["attempts"] == 45


def test_daily_cap_applies_to_live_runs_only(engine):
    earlier = create_run(engine, TASK, 1, MODEL, live=True)
    add_requests(engine, earlier, 9, status="succeeded")
    set_status(engine, earlier, "completed")

    with new_session(engine) as session:
        assert live_attempts_today(session) == 9
    with pytest.raises(RunRefused, match="allowance"):
        create_run(engine, TASK, 2, MODEL, live=True)  # 9 + 37 > 45

    mock_run = create_run(engine, TASK, 2, MODEL)  # mock runs are not counted against the day
    reserve(engine, request_for(mock_run))


def test_yesterdays_live_attempts_do_not_count(engine):
    earlier = create_run(engine, TASK, 1, MODEL, live=True)
    add_requests(engine, earlier, 40, status="succeeded",
                 created_at=utcnow() - timedelta(days=1, hours=1))
    set_status(engine, earlier, "completed")
    create_run(engine, TASK, 2, MODEL, live=True)


def test_live_reservation_is_refused_when_the_day_cannot_cover_the_run(engine):
    run = create_run(engine, TASK, 1, MODEL, live=True)
    set_status(engine, run, "completed")
    other = create_run(engine, TASK, 2, MODEL, live=True)
    add_requests(engine, run, 9, status="succeeded")  # now 9 + 37 > 45
    with pytest.raises(RequestRefused, match="today"):
        reserve(engine, request_for(other))


def test_resume_is_refused_when_too_few_attempts_remain(engine):
    run = create_run(engine, TASK, 1, MODEL)
    add_requests(engine, run, 9, status="failed")
    set_status(engine, run, "failed")
    with pytest.raises(RunRefused, match="too few"):
        resume_run(engine, run.id)


def test_pacer_makes_the_seventeenth_start_wait_for_the_window():
    now = [0.0]
    slept = []

    async def sleep(seconds):
        slept.append(seconds)
        now[0] += seconds

    async def main():
        pacer = Pacer(16, window=60, clock=lambda: now[0], sleep=sleep)
        for _ in range(16):
            await pacer.wait()
        assert slept == []
        now[0] = 10.0
        await pacer.wait()
        assert slept == [50.0] and now[0] == 60.0

    asyncio.run(main())


# ---------------------------------------------------------------------------
# HTTP client
# ---------------------------------------------------------------------------


def ask(handler):
    async def main():
        async with make_client(httpx.MockTransport(handler)) as client:
            return await query_model(client, MODEL, "ARENA SPAWN\nhello")

    return asyncio.run(main())


@pytest.mark.parametrize("status, retryable", [
    (400, False), (401, False), (402, False), (403, False), (404, False),
    (408, True), (429, True), (500, True), (503, True),
])
def test_http_errors(status, retryable):
    reply = ask(lambda request: httpx.Response(status, text="nope"))
    assert reply.error.startswith(f"HTTP {status}")
    assert reply.retryable is retryable


def test_daily_limit_is_not_retried():
    reply = ask(lambda r: httpx.Response(429, text="Rate limit exceeded: free-models-per-day"))
    assert not reply.retryable


@pytest.mark.parametrize("header, expected", [("7", 7), ("900", 60), (None, 20), ("soon", 20)])
def test_retry_after(header, expected):
    headers = {"retry-after": header} if header else {}
    assert ask(lambda r: httpx.Response(429, headers=headers)).retry_after == expected


@pytest.mark.parametrize("body, message", [
    ({"choices": [{"message": {"content": ""}, "finish_reason": "stop"}]}, "empty"),
    ({"choices": [{"message": {"content": None}}]}, "empty"),
    ({"choices": [{"message": {"content": "half"}, "finish_reason": "length"}]}, "cut off"),
    ({"error": {"message": "upstream down"}}, "provider error"),
    ({"choices": [{"message": {"content": "half"}, "finish_reason": "error",
                   "error": {"code": 502, "message": "upstream died"}}]}, "provider error"),
    ({"choices": []}, "unreadable"),
    ({"unexpected": True}, "unreadable"),
])
def test_bad_success_responses(body, message):
    reply = ask(lambda r: httpx.Response(200, json=body))
    assert message in reply.error and reply.retryable


@pytest.mark.parametrize("failure", [httpx.ReadTimeout, httpx.ConnectError])
def test_transport_failures(failure):
    def handler(request):
        raise failure("boom", request=request)

    reply = ask(handler)
    assert reply.error and reply.retryable


def test_no_key_is_sent_even_if_one_is_in_the_environment(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "must-not-be-used")
    mock = MockOpenRouter()
    reply = ask(mock.handle)
    assert reply.error is None
    assert "authorization" not in mock.headers[0]
    assert "must-not-be-used" not in str(dict(mock.headers[0]))


def test_a_live_client_sends_its_key():
    mock = MockOpenRouter()

    async def main():
        async with make_client(mock.transport, "sk-or-test") as client:
            return await query_model(client, MODEL, "ARENA SPAWN\nhello")

    assert asyncio.run(main()).error is None
    assert mock.headers[0]["authorization"] == "Bearer sk-or-test"


def allowance(handler):
    async def main():
        async with make_client(httpx.MockTransport(handler), "sk-or-test") as client:
            return await free_requests_left(client)

    return asyncio.run(main())


def test_the_allowance_comes_from_the_key_check():
    mock = MockOpenRouter(free_left=12)
    seen = []

    async def handler(request):
        seen.append(request)
        return await mock.handle(request)

    assert allowance(handler) == 12
    assert [(r.method, str(r.url)) for r in seen] == [("GET", OPENROUTER_KEY_URL)]
    assert mock.calls == []


def offline(request):
    raise httpx.ConnectError("offline", request=request)


@pytest.mark.parametrize("handler", [
    lambda r: httpx.Response(401, json={"error": {"code": 401, "message": "bad key"}}),
    lambda r: httpx.Response(200, json={"data": {"usage": 0}}),
    lambda r: httpx.Response(200, json={"data": {"free_model_daily_requests": {"remaining": None}}}),
    lambda r: httpx.Response(200, text="not json"),
    offline,
])
def test_an_unconfirmed_allowance_is_an_error(handler):
    with pytest.raises(ProviderError):
        allowance(handler)
