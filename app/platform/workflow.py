"""Deterministic workflow engine (no LLM). Replaces Master routing for WF-01/WF-02/WF-04/XWF-01.

A definition is an ordered map of step name -> function(WfCtx) -> StepResult. State is
checkpointed in workflows.state after every step, so the engine resumes after a restart.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging import current_trace_id, trace_id_var
from app.core.timeutil import aware, now
from app.models.platform import Approval, Task, Workflow
from app.platform import audit, events, sla
from app.platform.ids import next_id
from app.platform.runtime import TERMINAL

log = logging.getLogger(__name__)


@dataclass
class Goto:
    step: str


@dataclass
class WaitTasks:
    task_ids: list[str]
    next: str
    timeout_s: int | None = None


@dataclass
class WaitApproval:
    approval_id: str
    on_approved: str
    on_rejected: str


@dataclass
class WaitEvent:
    key: str  # e.g. "order.confirmed:ENQ-2026-000001"
    next: str
    timeout_s: int | None = None


@dataclass
class WaitHuman:
    key: str
    next: str


@dataclass
class Finish:
    status: str = "completed"
    note: str | None = None


StepResult = Goto | WaitTasks | WaitApproval | WaitEvent | WaitHuman | Finish


@dataclass
class WfCtx:
    db: Session
    wf: Workflow
    state: dict[str, Any]
    resume: dict[str, Any] = field(default_factory=dict)  # info about what woke us (tasks results, approval, timeout)


@dataclass
class Definition:
    name: str
    first: str
    steps: dict[str, Callable[[WfCtx], StepResult]]


DEFINITIONS: dict[str, Definition] = {}


def define(name: str, first: str, steps: dict[str, Callable[[WfCtx], StepResult]]) -> Definition:
    d = Definition(name, first, steps)
    DEFINITIONS[name] = d
    return d


def start(db: Session, definition: str, state: dict[str, Any], *, entity: tuple[str, str] | None = None,
          parent_workflow_id: str | None = None, actor: str = "system", trace_id: str | None = None) -> Workflow:
    d = DEFINITIONS[definition]
    if trace_id:
        trace_id_var.set(trace_id)
    wf = Workflow(id=next_id(db, "WF"), definition=definition, status="running", current_step=d.first, state=state,
                  steps=[], trace_id=trace_id or current_trace_id(), parent_workflow_id=parent_workflow_id,
                  entity_type=entity[0] if entity else None, entity_id=entity[1] if entity else None, created_by=actor)
    db.add(wf)
    db.flush()
    audit.record(db, actor, "workflow.started", "workflow", wf.id, {"definition": definition, "entity": entity})
    advance(db, wf.id)
    return wf


def _log_step(wf: Workflow, step: str, outcome: str, detail: Any = None) -> None:
    wf.steps = [*wf.steps, {"step": step, "outcome": outcome, "detail": detail, "at": now().isoformat()}]


def advance(db: Session, wf_id: str, resume: dict[str, Any] | None = None, max_steps: int = 50) -> Workflow:
    wf = db.get(Workflow, wf_id)
    if wf is None or wf.status not in {"running", "waiting"}:
        return wf
    d = DEFINITIONS[wf.definition]
    resume = resume or {}
    for _ in range(max_steps):
        step = wf.current_step
        fn = d.steps[step]
        state = dict(wf.state)
        ctx = WfCtx(db, wf, state, resume)
        res = fn(ctx)
        wf.state = ctx.state
        resume = {}
        wf.wait_kind = wf.wait_key = None
        wf.wake_at = None
        if isinstance(res, Goto):
            _log_step(wf, step, "done", res.step)
            wf.current_step = res.step
            wf.status = "running"
            continue
        if isinstance(res, Finish):
            st = dict(wf.state)
            sla.complete_workflow(db, wf, st, f"workflow {res.status}")  # an open SLA segment ends with the workflow
            wf.state = st
            _log_step(wf, step, res.status, res.note)
            wf.status = res.status
            wf.current_step = step
            audit.record(db, "system", "workflow.finished", "workflow", wf.id, {"status": res.status, "note": res.note})
            events.publish(db, "workflow.finished", "platform", dedupe_key=wf.id, entity=("workflow", wf.id, None),
                           workflow_id=wf.id, data={"definition": wf.definition, "status": res.status})
            break
        wf.status = "waiting"
        if isinstance(res, WaitTasks):
            pending = [t for t in res.task_ids if (_fresh_task(db, t) or Task(status="failed")).status not in TERMINAL]
            st = dict(wf.state)
            st["_wait_tasks"] = res.task_ids
            st["_wait_next"] = res.next
            wf.state = st
            _log_step(wf, step, "waiting_tasks", res.task_ids)
            wf.wait_kind, wf.wait_key = "task", ",".join(res.task_ids)
            if res.timeout_s:
                wf.wake_at = now() + timedelta(seconds=res.timeout_s)
            if not pending:  # already done (inline execution)
                wf.current_step = res.next
                wf.status = "running"
                resume = {"tasks": _task_results(db, res.task_ids)}
                continue
            wf.current_step = step
            st = dict(wf.state)
            st["_wait_next"] = res.next
            wf.state = st
            break
        if isinstance(res, WaitApproval):
            st = dict(wf.state)
            st["_wait_approval"] = {"id": res.approval_id, "ok": res.on_approved, "no": res.on_rejected}
            wf.state = st
            wf.wait_kind, wf.wait_key = "approval", res.approval_id
            _log_step(wf, step, "waiting_approval", res.approval_id)
            break
        if isinstance(res, (WaitEvent, WaitHuman)):
            st = dict(wf.state)
            st["_wait_next"] = res.next
            wf.state = st
            wf.wait_kind = "event" if isinstance(res, WaitEvent) else "human"
            wf.wait_key = res.key
            if isinstance(res, WaitEvent) and res.timeout_s:
                wf.wake_at = now() + timedelta(seconds=res.timeout_s)
            _log_step(wf, step, f"waiting_{wf.wait_kind}", res.key)
            break
    wf.row_version += 1
    db.flush()
    return wf


def _lock(db: Session, wf_id: str | None) -> Workflow | None:
    """Fresh, row-locked workflow (SELECT ... FOR UPDATE on PostgreSQL). Every resume path takes this lock first,
    so two workers finishing the parallel tasks of one workflow cannot both miss, or both take, the wake-up."""
    if wf_id is None:
        return None
    q = select(Workflow).where(Workflow.id == wf_id).with_for_update().execution_options(populate_existing=True)
    return db.execute(q).scalar_one_or_none()


def _fresh_task(db: Session, tid: str) -> Task | None:
    """Latest committed task row (another worker may have finished it since this session loaded it)."""
    return db.execute(select(Task).where(Task.id == tid).execution_options(populate_existing=True)).scalar_one_or_none()


def _task_results(db: Session, ids: list[str]) -> dict[str, Any]:
    out = {}
    for tid in ids:
        t = _fresh_task(db, tid)
        out[tid] = {"status": t.status, "capability": t.capability, "result": t.result, "input": t.input} if t else None
    return out


def on_task_done(db: Session, task: Task) -> None:
    db.flush()  # this task's own terminal status is visible to the checks below
    wf = _lock(db, task.workflow_id)
    if wf is None or wf.wait_kind != "task":
        return
    ids = wf.state.get("_wait_tasks", [])
    if task.id not in ids:
        return
    if all(((_fresh_task(db, t) or Task(status="failed")).status in TERMINAL) for t in ids):
        nxt = wf.state.get("_wait_next")
        wf.current_step = nxt
        wf.status = "running"
        advance(db, wf.id, {"tasks": _task_results(db, ids)})


def on_approval_decided(db: Session, apr: Approval) -> None:
    wf = _lock(db, apr.workflow_id)
    if wf is None or wf.wait_kind != "approval" or wf.wait_key != apr.id:
        return
    w = wf.state.get("_wait_approval", {})
    wf.current_step = w["ok"] if apr.status == "approved" else w["no"]
    wf.status = "running"
    advance(db, wf.id, {"approval": {"id": apr.id, "status": apr.status}})


def signal(db: Session, key: str, payload: dict[str, Any] | None = None) -> list[str]:
    """Wake workflows waiting on an event/human key (e.g. 'order.confirmed:ENQ-..', 'rfq.supplier_list:RFQ-..')."""
    woke = []
    ids = list(db.execute(select(Workflow.id).where(Workflow.status == "waiting", Workflow.wait_key == key)).scalars())
    for wf_id in ids:
        wf = _lock(db, wf_id)
        if wf is None or wf.status != "waiting" or wf.wait_key != key:
            continue  # another worker resumed it first
        wf.current_step = wf.state.get("_wait_next")
        wf.status = "running"
        advance(db, wf.id, {"signal": key, "payload": payload or {}})
        woke.append(wf.id)
    return woke


def wake_timeouts(db: Session) -> int:
    """Peer timeouts: workflows past wake_at resume with resume['timeout']=True (completed_with_gaps path)."""
    n = 0
    ids = list(db.execute(select(Workflow.id).where(Workflow.status == "waiting", Workflow.wake_at.is_not(None))).scalars())
    for wf_id in ids:
        wf = _lock(db, wf_id)
        if wf is None or wf.status != "waiting" or wf.wake_at is None:
            continue
        if aware(wf.wake_at) <= now():
            ids = wf.state.get("_wait_tasks", [])
            wf.current_step = wf.state.get("_wait_next")
            wf.status = "running"
            advance(db, wf.id, {"timeout": True, "tasks": _task_results(db, ids) if ids else {}})
            n += 1
    return n
