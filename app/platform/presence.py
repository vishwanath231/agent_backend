"""Console presence: how many signed-in consoles have their notification stream (SSE) open in THIS process.

Every signed-in console tab keeps /api/v1/notifications/stream open, so a count above zero means someone is using the
application. With MAIL_POLL_REQUIRES_PRESENCE=true the scheduler runs JOB-01 (Outlook poll) only while the count is
above zero. In-process only: it is exact with one API process (production: min = max = 1 instance, one uvicorn worker).
"""
from __future__ import annotations

import threading

_lock = threading.Lock()
_open = 0


def opened() -> None:
    global _open
    with _lock:
        _open += 1


def closed() -> None:
    global _open
    with _lock:
        _open = max(0, _open - 1)


def count() -> int:
    with _lock:
        return _open
