"""Tool registry (Ch 15): every tool declares id, schema, timeout, retry, effect and an agent allowlist.

* kind=LLM tools may be exposed to a model; kind=CODE tools are called by deterministic code;
  kind=EXEC tools perform external writes and can only be called by the execution service.
* There is deliberately no generic SQL / shell / HTTP tool.
* Inside a runtime skill execution (platform/skills.py) only the skill's allowed_tools may be called.
"""
from __future__ import annotations

import enum
import hashlib
import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from app.core.errors import ToolError
from app.core.logging import trace_id_var
from app.models.platform import ToolCall


class ToolKind(str, enum.Enum):
    LLM = "llm"
    CODE = "code"
    EXEC = "exec"


class Effect(str, enum.Enum):
    READ = "read"
    WRITE_INTERNAL = "write_internal"
    WRITE_EXTERNAL = "write_external"


@dataclass
class Retry:
    attempts: int = 1
    base_s: float = 0.2


@dataclass
class ToolSpec:
    id: str
    name: str
    kind: ToolKind
    effect: Effect
    agents: set[str]
    fn: Callable[..., Any]
    timeout_s: int = 10
    retry: Retry = field(default_factory=Retry)
    description: str = ""


TOOLS: dict[str, ToolSpec] = {}


def tool(id: str, name: str, kind: ToolKind, effect: Effect, agents: set[str], timeout_s: int = 10,
         retry: Retry | None = None, description: str = ""):
    def deco(fn):
        if kind is ToolKind.EXEC and effect is not Effect.WRITE_EXTERNAL:
            raise ValueError("EXEC tools must be WRITE_EXTERNAL")
        TOOLS[id] = ToolSpec(id, name, kind, effect, agents, fn, timeout_s, retry or Retry(), description or (fn.__doc__ or "").strip())
        return fn

    return deco


def call(db: Session, agent_id: str, tool_id: str, *, task_id: str | None = None, caller: str = "agent", **kwargs) -> Any:
    spec = TOOLS.get(tool_id)
    if spec is None:
        raise ToolError(f"unknown tool {tool_id}", code="UNKNOWN_TOOL", status=400)
    if agent_id not in spec.agents and "*" not in spec.agents:
        _log(db, spec, agent_id, task_id, "denied", "TOOL_NOT_ALLOWED", 0, 0, kwargs)
        raise ToolError(f"{agent_id} is not allowed to call {tool_id}", code="TOOL_NOT_ALLOWED", status=403)
    if spec.kind is ToolKind.EXEC and caller != "execution-service":
        _log(db, spec, agent_id, task_id, "denied", "EXEC_REQUIRES_EXECUTION_SERVICE", 0, 0, kwargs)
        raise ToolError(f"{tool_id} may only be invoked by the execution service", code="TOOL_NOT_ALLOWED", status=403)
    from app.platform import skills  # a running skill may only narrow the agent allowlist, never widen it

    why = skills.check_tool(tool_id)
    if why:
        _log(db, spec, agent_id, task_id, "denied", "SKILL_TOOL_NOT_ALLOWED", 0, 0, kwargs)
        raise ToolError(why, code="SKILL_TOOL_NOT_ALLOWED", status=403, extra={"retryable": False})
    last: ToolError | None = None
    t0 = time.monotonic()
    for attempt in range(1, spec.retry.attempts + 1):
        try:
            out = spec.fn(db, **kwargs)
            _log(db, spec, agent_id, task_id, "ok", None, attempt, int((time.monotonic() - t0) * 1000), kwargs)
            return out
        except ToolError as exc:
            last = exc
            if not exc.extra.get("retryable") or attempt == spec.retry.attempts:
                break
            time.sleep(min(spec.retry.base_s * 2 ** (attempt - 1), 2))
    _log(db, spec, agent_id, task_id, "error", last.code if last else "ERROR", spec.retry.attempts,
         int((time.monotonic() - t0) * 1000), kwargs)
    raise last  # type: ignore[misc]


def _log(db, spec, agent_id, task_id, status, code, attempts, ms, kwargs) -> None:
    digest = hashlib.sha256(json.dumps(kwargs, sort_keys=True, default=str).encode()).hexdigest()
    db.add(ToolCall(task_id=task_id, agent_id=agent_id, tool_id=spec.id, tool_name=spec.name, status=status,
                    error_code=code, attempts=attempts, latency_ms=ms, input_digest=digest, trace_id=trace_id_var.get()))


def llm_allowlist(agent_id: str) -> list[str]:
    return sorted(t.id for t in TOOLS.values() if t.kind is ToolKind.LLM and agent_id in t.agents)
