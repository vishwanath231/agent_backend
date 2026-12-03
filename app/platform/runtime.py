"""Capability registry + durable task queue with leases (no broker; Ch 14.4/18).

Agents never call each other directly: a capability is invoked only by enqueuing a task
(peer request) that a worker executes; results flow back via the workflow engine and events.
"""
from __future__ import annotations

import logging
import random
import socket
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.errors import ToolError
from app.core.logging import current_trace_id, trace_id_var
from app.core.timeutil import aware, now
from app.db import SessionLocal
from app.models.platform import Task
from app.platform import audit, controls, events
from app.platform.envelope import Envelope, fail
from app.platform.ids import next_id

log = logging.getLogger(__name__)

# A task is finished once its envelope is final; "waiting_approval"/"blocked" mean the TASK is done and the
# workflow (not the task) now waits for a human.
TERMINAL = {"completed", "completed_with_gaps", "failed", "cancelled", "rejected", "waiting_approval", "blocked"}
PRIORITY = {"execution": 100, "interactive": 80, "inbound_mail": 60, "event": 40, "scheduled": 20}


@dataclass
class Ctx:
    db: Session
    task: Task
    agent_id: str
    capability: str
    input: dict[str, Any]
    trace_id: str
    extra: dict[str, Any] = field(default_factory=dict)


Handler = Callable[[Ctx], Envelope]


@dataclass
class CapabilitySpec:
    name: str
    agent_id: str
    level: str
    handler: Handler
    timeout_s: int = 120
    description: str = ""


CAPABILITIES: dict[str, CapabilitySpec] = {}


def capability(name: str, agent_id: str, level: str, timeout_s: int = 120, description: str = ""):
    def deco(fn: Handler) -> Handler:
        CAPABILITIES[name] = CapabilitySpec(name, agent_id, level, fn, timeout_s, description or (fn.__doc__ or "").strip())
        return fn

    return deco


def enqueue(
    db: Session,
    capability_name: str,
    input: dict[str, Any] | None = None,
    *,
    priority: int = PRIORITY["event"],
    workflow_id: str | None = None,
    workflow_step: str | None = None,
    idempotency_key: str | None = None,
    requested_by: str | None = None,
    parent_task_id: str | None = None,
    not_before=None,
    deadline_s: int | None = None,
) -> Task:
    spec = CAPABILITIES.get(capability_name)
    if spec is None:
        raise ToolError(f"unknown capability {capability_name}", code="UNKNOWN_CAPABILITY", status=400)
    if idempotency_key:
        existing = db.execute(select(Task).where(Task.idempotency_key == idempotency_key)).scalar_one_or_none()
        if existing:
            return existing
    t = Task(
        id=next_id(db, "TSK"), agent_id=spec.agent_id, capability=capability_name, status="created",
        priority=priority, input=input or {}, workflow_id=workflow_id, workflow_step=workflow_step,
        idempotency_key=idempotency_key, requested_by=requested_by, parent_task_id=parent_task_id,
        trace_id=current_trace_id(), timeout_s=spec.timeout_s, not_before=not_before,
        deadline_at=(now() + timedelta(seconds=deadline_s)) if deadline_s else None,
    )
    db.add(t)
    db.flush()
    return t


def _claim(worker_id: str) -> str | None:
    with SessionLocal() as db:
        q = (
            select(Task)
            .where(Task.status.in_(["created", "retry_wait"]), or_(Task.not_before.is_(None), Task.not_before <= now()))
            .order_by(Task.priority.desc(), Task.created_at)
            .limit(10)
            .with_for_update(skip_locked=True)  # several workers/replicas never claim the same task
        )
        for t in db.execute(q).scalars():
            if controls.is_paused(db, t.agent_id, t.capability):
                continue
            t.status = "in_progress"
            t.lease_owner = worker_id
            t.lease_expires_at = now() + timedelta(seconds=2 * t.timeout_s)
            t.attempts += 1
            t.started_at = now()
            db.commit()
            return t.id
        db.rollback()
    return None


def _status_from_envelope(env: Envelope) -> str:
    return {
        "completed": "completed", "completed_with_gaps": "completed_with_gaps", "needs_info": "completed_with_gaps",
        "waiting_peer": "waiting_peer", "waiting_approval": "waiting_approval", "blocked": "blocked",
        "failed": "failed", "rejected": "rejected",
    }[env.status]


def run_task(task_id: str, worker_id: str = "inline") -> Task | None:
    db = SessionLocal()
    try:
        task = db.get(Task, task_id)
        if task is None or task.status not in {"in_progress"}:
            return task
        trace_id_var.set(task.trace_id)
        spec = CAPABILITIES[task.capability]
        ctx = Ctx(db=db, task=task, agent_id=spec.agent_id, capability=task.capability, input=task.input or {},
                  trace_id=task.trace_id or current_trace_id())
        try:
            env = spec.handler(ctx)
            env.task_id = task.id
            env = Envelope.model_validate(env.model_dump())  # contract re-validation (CK-PL-01)
        except ToolError as exc:
            db.rollback()
            task = db.get(Task, task_id)
            retryable = exc.extra.get("retryable", exc.code in {"MAIL_UNAVAILABLE", "ERP_UNAVAILABLE", "PEER_TIMEOUT", "LLM_UNAVAILABLE"})
            env = fail(spec.agent_id, task.capability, exc.code, exc.detail, retryable=retryable)
            env.task_id = task.id
        except Exception as exc:  # noqa: BLE001
            log.exception("capability crashed %s", task.capability)
            db.rollback()
            task = db.get(Task, task_id)
            env = fail(spec.agent_id, task.capability, "INTERNAL_ERROR", f"{type(exc).__name__}: {exc}", retryable=True)
            env.task_id = task.id

        from app.platform import skills

        skills.persist_unsaved(db)  # traces of skill executions that failed before a rollback
        if env.status == "failed" and env.error and env.error.retryable and task.attempts < task.max_attempts:
            backoff = min(60, 2 ** task.attempts) + random.uniform(0, 1)
            task.status = "retry_wait"
            task.not_before = now() + timedelta(seconds=backoff)
            task.error = env.error.model_dump()
            task.lease_owner = None
            db.commit()
            return task

        task.result = env.dump()
        task.status = _status_from_envelope(env)
        task.error = env.error.model_dump() if env.error else None
        task.finished_at = now()
        task.lease_owner = None
        audit.record(db, spec.agent_id, f"task.{task.status}", "task", task.id,
                     {"capability": task.capability, "summary": env.summary[:300]})
        if task.status == "failed":
            events.publish(db, "agent.exception", spec.agent_id, dedupe_key=task.id, entity=("task", task.id, None),
                           severity="high", workflow_id=task.workflow_id,
                           data={"capability": task.capability, "error": task.error})
            from app.platform import notifications

            notifications.notify(db, role="agent_operator", kind="agent_exception",
                                 title=f"{spec.agent_id} {task.capability} failed",
                                 body=env.summary, link=f"/agents/tasks/{task.id}", dedupe_key=f"exc|{task.id}")
        if task.workflow_id:
            from app.platform import workflow

            workflow.on_task_done(db, task)
        db.commit()
        return task
    finally:
        db.close()


def recover_leases() -> int:
    """JOB-12: tasks whose lease expired (worker died) go back to the queue - no lost tasks."""
    n = 0
    with SessionLocal() as db:
        for t in db.execute(select(Task).where(Task.status == "in_progress", Task.lease_expires_at < now())).scalars():
            if aware(t.lease_expires_at) < now():
                t.status = "retry_wait" if t.attempts < t.max_attempts else "failed"
                if t.status == "failed":
                    t.error = {"code": "LEASE_EXPIRED", "message": "worker lease expired too many times"}
                t.lease_owner = None
                n += 1
        db.commit()
    return n


def drain(max_rounds: int = 500) -> int:
    """Run queued tasks and dispatch events inline until idle (tests, demo seeding, CLI)."""
    ran = 0
    for _ in range(max_rounds):
        progressed = events.dispatch_pending(SessionLocal) > 0
        tid = _claim("inline")
        if tid:
            run_task(tid, "inline")
            ran += 1
            progressed = True
        if not progressed:
            break
    return ran


class WorkerPool:
    def __init__(self, count: int, poll_s: float):
        self.count, self.poll_s = count, poll_s
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []

    def start(self) -> None:
        host = socket.gethostname()
        for i in range(self.count):
            th = threading.Thread(target=self._loop, args=(f"{host}-w{i}",), daemon=True, name=f"worker-{i}")
            th.start()
            self._threads.append(th)

    def stop(self) -> None:
        self._stop.set()
        for th in self._threads:
            th.join(timeout=5)

    def _loop(self, wid: str) -> None:
        while not self._stop.is_set():
            try:
                busy = events.dispatch_pending(SessionLocal) > 0
                tid = _claim(wid)
                if tid:
                    run_task(tid, wid)
                    busy = True
                if not busy:
                    time.sleep(self.poll_s)
            except Exception:  # noqa: BLE001
                log.exception("worker loop error")
                time.sleep(self.poll_s)
