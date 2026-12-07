"""The SSE stream must not hold a pooled database connection while it is open (production 07-Dec-2026).

FastAPI closes a `get_db` dependency only after a StreamingResponse ends, so the stream's request session (used by
current_user) stayed 'idle in transaction' for the life of every open console tab. With production's pool (4 + 2) a few
tabs plus the workers exhausted the pool: requests waited 30 s and pages stayed empty after sign-in. TestClient cannot
keep a stream open (it reports the client disconnected at once), so the endpoint is called directly.
"""
from __future__ import annotations

import asyncio
import time

from fastapi import Depends, FastAPI
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient
from starlette.requests import Request

from tests.test_xwf01_scenario import SE


def test_stream_releases_the_request_session_before_streaming(login):
    from app.api.deps import current_user
    from app.api.platform import stream
    from app.db import SessionLocal

    s = login(SE)
    sid = s.tc.cookies.get("sid")
    request = Request({"type": "http", "method": "GET", "path": "/api/v1/stream", "query_string": b"",
                       "headers": [(b"cookie", f"sid={sid}".encode())]})
    db = SessionLocal()
    try:
        user = current_user(request, db)  # what FastAPI does first, on the same request session
        assert db.in_transaction(), "precondition: authentication leaves the session holding a connection"
        resp = asyncio.run(stream(request, user, db))
        assert isinstance(resp, StreamingResponse)
        assert not db.in_transaction(), "the open stream would hold a pooled connection ('idle in transaction')"
    finally:
        db.close()


def test_fastapi_closes_yield_dependencies_only_after_a_stream_ends():
    """Why the release matters: if FastAPI ever closes them before streaming, this fails (then the release is moot)."""
    log = []

    def dep():
        try:
            yield 1
        finally:
            log.append("closed")

    mini = FastAPI()

    @mini.get("/s")
    async def s(_=Depends(dep)):
        async def gen():
            for i in range(2):
                log.append(f"chunk{i}")
                yield f"data: {i}\n\n"
                await asyncio.sleep(0.05)
        return StreamingResponse(gen(), media_type="text/event-stream")

    t = time.monotonic()
    with TestClient(mini) as c:
        c.get("/s").read()
    assert log == ["chunk0", "chunk1", "closed"] and time.monotonic() - t < 5


def test_stream_still_requires_a_session(client):
    assert client.get("/api/v1/stream").status_code == 401


def test_stream_sends_events_to_a_signed_in_user(login):
    s = login(SE)
    with s.tc.stream("GET", "/api/v1/stream") as r:
        assert r.status_code == 200
        assert next(r.iter_lines()).startswith("event:")
