"""Structured JSON logging with trace id propagation; secrets are never logged."""
from __future__ import annotations

import contextvars
import json
import logging
import re
import secrets
import sys

trace_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("trace_id", default=None)

_SECRET_RE = re.compile(r"(sk-ant-[A-Za-z0-9_\-]+|password=\S+|Bearer\s+\S+)")


def new_trace_id() -> str:
    return secrets.token_hex(16)


def current_trace_id() -> str:
    t = trace_id_var.get()
    if not t:
        t = new_trace_id()
        trace_id_var.set(t)
    return t


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "logger": record.name,
            "msg": _SECRET_RE.sub("[REDACTED]", record.getMessage()),
            "trace_id": trace_id_var.get(),
        }
        for k in ("task_id", "workflow_id", "agent_id", "capability"):
            if hasattr(record, k):
                payload[k] = getattr(record, k)
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def setup_logging(level: str = "INFO") -> None:
    h = logging.StreamHandler(sys.stdout)
    h.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [h]
    root.setLevel(level)
