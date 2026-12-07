"""Cloud Run request-based CPU (production, PROPOSED 07-Dec-2026, owner request).

- JOB-01 (Outlook poll) runs only while a console is connected (MAIL_POLL_REQUIRES_PRESENCE): an open notification
  stream counts as a connected console.
- Every other job and the workers keep running while nobody is connected: Cloud Scheduler calls
  POST /api/v1/internal/tick every minute, which wakes the scheduler and holds the request (= CPU) until a full pass
  has run and the workers are idle.
"""
from __future__ import annotations

import asyncio
import time

import pytest
from pydantic import SecretStr
from starlette.requests import Request

from app.core.config import get_settings
from app.platform import presence, scheduler
from tests.test_xwf01_scenario import SE


@pytest.fixture()
def no_consoles():
    """Presence is process-wide: start every test from zero and leave it at zero."""
    while presence.count():
        presence.closed()
    yield
    while presence.count():
        presence.closed()


def _job(job_id: str) -> scheduler.Job:
    return next(j for j in scheduler.JOBS if j.id == job_id)


# ------------------------------------------------------------------ presence gate
def test_outlook_poll_is_never_gated_when_the_setting_is_off(monkeypatch, no_consoles):
    monkeypatch.setattr(get_settings(), "mail_poll_requires_presence", False)
    assert not scheduler._gated(_job("JOB-01"))


def test_outlook_poll_waits_for_a_connected_console(monkeypatch, no_consoles):
    monkeypatch.setattr(get_settings(), "mail_poll_requires_presence", True)
    assert scheduler._gated(_job("JOB-01")), "nobody connected: no poll"
    presence.opened()
    assert not scheduler._gated(_job("JOB-01")), "a console is open: poll as usual"
    presence.opened()
    presence.closed()
    assert not scheduler._gated(_job("JOB-01")), "one of two consoles closed: still polling"
    presence.closed()
    assert scheduler._gated(_job("JOB-01")), "last console closed: polling stops"


def test_no_other_job_is_ever_gated(monkeypatch, no_consoles):
    monkeypatch.setattr(get_settings(), "mail_poll_requires_presence", True)
    assert [j.id for j in scheduler.JOBS if j.id != "JOB-01" and scheduler._gated(j)] == []


def test_presence_never_goes_negative(no_consoles):
    presence.closed()
    assert presence.count() == 0


# ------------------------------------------------------------------ scheduler: gate in the loop, poke, pass marks
def test_scheduler_pass_skips_the_gated_poll_and_runs_the_rest(monkeypatch, fresh_db, no_consoles):
    from app.core import timeutil

    timeutil.freeze(None)  # interval jobs need a moving clock to fall due again
    ran: list[str] = []
    fake = [scheduler.Job("JOB-01", "poll", 1, None, lambda: ran.append("JOB-01") or "ok"),
            scheduler.Job("JOB-12", "leases", 1, None, lambda: ran.append("JOB-12") or "ok")]
    monkeypatch.setattr(scheduler, "JOBS", fake)
    monkeypatch.setattr(get_settings(), "mail_poll_requires_presence", True)

    sched = scheduler.Scheduler(tick_s=3600)  # only a poke starts a second pass
    first = time.monotonic()
    assert not sched.pass_done_since(first), "no pass has completed before start()"
    sched.start()
    try:
        deadline = time.monotonic() + 10
        while not sched.pass_done_since(first) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert ran == ["JOB-12"], "nobody connected: JOB-01 skipped, JOB-12 ran"

        presence.opened()
        time.sleep(1.1)  # every_s = 1: both due again
        mark = sched.poke()
        assert not sched.pass_done_since(mark)
        deadline = time.monotonic() + 10
        while not sched.pass_done_since(mark) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert sched.pass_done_since(mark), "a poke starts a pass at once instead of waiting for the tick"
        assert sorted(ran) == ["JOB-01", "JOB-12", "JOB-12"]
    finally:
        sched.stop()
    assert not sched.alive(), "stop() also wakes a scheduler waiting for its next tick"


# ------------------------------------------------------------------ the notification stream counts as presence
def test_an_open_notification_stream_counts_as_a_connected_console(login, no_consoles):
    from app.api.deps import current_user
    from app.api.platform import stream
    from app.db import SessionLocal

    s = login(SE)
    sid = s.tc.cookies.get("sid")
    request = Request({"type": "http", "method": "GET", "path": "/api/v1/stream", "query_string": b"",
                       "headers": [(b"cookie", f"sid={sid}".encode())]},
                      receive=lambda: asyncio.sleep(3600))  # never disconnects on its own

    async def run():
        db = SessionLocal()
        try:
            resp = await stream(request, current_user(request, db), db)
        finally:
            db.close()
        gen = resp.body_iterator
        assert presence.count() == 0, "counted only once streaming starts"
        await gen.__anext__()  # first heartbeat
        assert presence.count() == 1
        await gen.aclose()  # the server closes the generator when the client goes away
        assert presence.count() == 0

    asyncio.run(run())


# ------------------------------------------------------------------ tick endpoint
TICK = "/api/v1/internal/tick"


class FakeSched:
    def __init__(self, passes_needed: int):
        self.calls, self.passes_needed = 0, passes_needed

    def poke(self) -> float:
        return 1.0

    def pass_done_since(self, mark: float) -> bool:
        self.calls += 1
        return self.calls > self.passes_needed


class FakePool:
    def __init__(self, busy_for: int):
        self.left = busy_for

    def busy(self) -> int:
        self.left -= 1
        return 1 if self.left >= 0 else 0


def test_tick_is_off_without_a_token(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "tick_token", SecretStr(""))
    assert client.post(TICK, headers={"X-Tick-Token": "anything"}).status_code == 404


def test_tick_refuses_a_wrong_or_missing_token(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "tick_token", SecretStr("right-token"))
    assert client.post(TICK).status_code == 401
    assert client.post(TICK, headers={"X-Tick-Token": "wrong-token"}).status_code == 401


def test_tick_holds_until_the_pass_ran_and_the_workers_are_idle(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "tick_token", SecretStr("right-token"))
    monkeypatch.setattr(client.app.state, "scheduler", FakeSched(passes_needed=2))
    monkeypatch.setattr(client.app.state, "worker_pool", FakePool(busy_for=1))
    r = client.post(TICK, headers={"X-Tick-Token": "right-token"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["timed_out"] is False and body["scheduler_pass_done"] is True and body["workers_busy"] == 0
    # 2 s waiting for the pass, 1 s for the busy worker, then 3 idle seconds
    assert 5.5 <= body["held_s"] < 10


def test_tick_gives_up_at_tick_max_s(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "tick_token", SecretStr("right-token"))
    monkeypatch.setattr(get_settings(), "tick_max_s", 2.0)
    monkeypatch.setattr(client.app.state, "scheduler", FakeSched(passes_needed=10**6))
    monkeypatch.setattr(client.app.state, "worker_pool", None)
    body = client.post(TICK, headers={"X-Tick-Token": "right-token"}).json()
    assert body["timed_out"] is True and body["scheduler_pass_done"] is False and body["held_s"] < 4


# ------------------------------------------------------------------ configuration check
def test_config_check_warns_about_settings_that_would_stop_the_poll_or_the_jobs(monkeypatch):
    from app.core.config import validate_profile

    s = get_settings()
    monkeypatch.setattr(s, "app_env", "production")  # operational warnings belong to the live profiles
    monkeypatch.setattr(s, "mail_poll_requires_presence", True)
    monkeypatch.setattr(s, "tick_token", SecretStr(""))
    monkeypatch.setattr(s, "run_scheduler", False)
    keys = {f[1] for f in validate_profile(s)}
    assert {"MAIL_POLL_REQUIRES_PRESENCE", "TICK_TOKEN"} <= keys
