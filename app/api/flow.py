"""Agent Flow (PROPOSED, read-only): the agent / skill / tool / workflow relationships and one run's execution path.

* ``GET /api/v1/flow/catalog``: relationships read from the registered code (``platform/flow_catalog``), plus the
  environment, operational availability and run figures. Approval roles only for ``policies.read``.
* ``GET /api/v1/flow/execution``: the persisted record of one workflow run or task (step log, tasks, model and tool
  attribution, approvals, events). Never task input/result payloads, prompts, workflow state, approval amounts or
  packages, or event data.

Both need ``agents.read``, like the agent monitor. Nothing here changes state.
"""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.api.deps import can, require
from app.core.errors import Invalid, NotFound
from app.db import get_db
from app.models.platform import AgentRun, Approval, Event, SkillExecution, Task, ToolCall, User, Workflow
from app.platform import flow_catalog
from app.platform import flow_labels as L

router = APIRouter(prefix="/api/v1/flow", tags=["flow"])

MAX_TRACE_TASKS = 300


def _iso(v: Any) -> str | None:
    return v.isoformat() if v is not None else None


def _error(err: Any) -> dict[str, str] | None:
    """Error code and a short message only (never stack traces or payload fragments)."""
    if not isinstance(err, dict):
        return None
    msg = err.get("message")
    return {"code": str(err.get("code") or "ERROR"), "message": str(msg)[:300] if msg else ""}


def _detail(v: Any) -> Any:
    """Step-log detail: a step name, task / approval ids, a wait key or a code-authored finish note."""
    if isinstance(v, str):
        return v[:300]
    if isinstance(v, list):
        return [str(x)[:80] for x in v[:50]]
    return None


@router.get("/catalog")
def flow_catalog_view(user: User = Depends(require("agents.read")), db: Session = Depends(get_db)):
    out = flow_catalog.catalog(db, include_policy=can(user, "policies.read"))
    out["outcomes"] = L.CAPABILITY_OUTCOMES
    out["cross_agent"] = L.CROSS_AGENT
    return out


def _task_view(t: Task) -> dict[str, Any]:
    return {
        "id": t.id, "agent_id": t.agent_id, "capability": t.capability, "status": t.status,
        "workflow_id": t.workflow_id, "workflow_step": t.workflow_step, "parent_task_id": t.parent_task_id,
        "requested_by": t.requested_by, "attempts": t.attempts, "max_attempts": t.max_attempts,
        "created_at": _iso(t.created_at), "started_at": _iso(t.started_at), "finished_at": _iso(t.finished_at),
        "error": _error(t.error),
    }


def _attribution(db: Session, task_ids: list[str]) -> dict[str, dict[str, Any]]:
    """Per task: model calls (models, aliases, tokens, cost, retries), tool calls and skill executions."""
    out: dict[str, dict[str, Any]] = defaultdict(lambda: {"llm": None, "tool_calls": [], "skills": []})
    if not task_ids:
        return out
    llm: dict[str, dict[str, Any]] = {}
    for r in db.execute(select(AgentRun).where(AgentRun.task_id.in_(task_ids)).order_by(AgentRun.id)).scalars():
        a = llm.setdefault(r.task_id, {"calls": 0, "input_tokens": 0, "output_tokens": 0, "cost_inr": Decimal("0"),
                                       "retries": 0, "failed": 0, "models": [], "aliases": [], "routes": []})
        a["calls"] += 1
        a["input_tokens"] += r.input_tokens or 0
        a["output_tokens"] += r.output_tokens or 0
        a["cost_inr"] += r.cost_inr or Decimal("0")
        a["retries"] += r.retries or 0
        a["failed"] += 0 if r.status == "ok" else 1
        for k, v in (("models", r.model), ("aliases", r.model_alias), ("routes", r.route)):
            if v and v not in a[k]:
                a[k].append(v)
    for tid, a in llm.items():
        out[tid]["llm"] = {**a, "cost_inr": format(a["cost_inr"], "f")}
    for c in db.execute(select(ToolCall).where(ToolCall.task_id.in_(task_ids)).order_by(ToolCall.id)).scalars():
        out[c.task_id]["tool_calls"].append({"tool_id": c.tool_id, "tool_name": c.tool_name, "status": c.status,
                                             "error_code": c.error_code, "attempts": c.attempts,
                                             "latency_ms": c.latency_ms, "at": _iso(c.created_at)})
    for s in db.execute(select(SkillExecution).where(SkillExecution.task_id.in_(task_ids)).order_by(SkillExecution.id)).scalars():
        out[s.task_id]["skills"].append({"skill_id": s.skill_id, "version": s.skill_version, "status": s.status,
                                         "error_code": s.error_code, "model": s.model, "llm_calls": s.llm_calls,
                                         "tools_invoked": s.tools_invoked or [], "tools_denied": s.tools_denied or [],
                                         "duration_ms": s.duration_ms, "at": _iso(s.created_at)})
    return out


def _workflow_view(wf: Workflow) -> dict[str, Any]:
    return {
        "id": wf.id, "definition": wf.definition, "status": wf.status, "current_step": wf.current_step,
        "wait_kind": wf.wait_kind, "wait_key": wf.wait_key, "parent_workflow_id": wf.parent_workflow_id,
        "entity_type": wf.entity_type, "entity_id": wf.entity_id, "trace_id": wf.trace_id,
        "created_at": _iso(getattr(wf, "created_at", None)), "updated_at": _iso(getattr(wf, "updated_at", None)),
    }


@router.get("/execution")
def flow_execution(task_id: str | None = None, workflow_id: str | None = None,
                   user: User = Depends(require("agents.read")), db: Session = Depends(get_db)):
    if bool(task_id) == bool(workflow_id):
        raise Invalid("give exactly one of task_id or workflow_id")
    focus_task = None
    if task_id:
        focus_task = db.get(Task, task_id)
        if focus_task is None:
            raise NotFound("task not found")
        wf = db.get(Workflow, focus_task.workflow_id) if focus_task.workflow_id else None
    else:
        wf = db.get(Workflow, workflow_id)
        if wf is None:
            raise NotFound("workflow not found")
    trace_id = (wf.trace_id if wf is not None else None) or (focus_task.trace_id if focus_task is not None else None)

    own: list[Task] = []
    if wf is not None:
        own = list(db.execute(select(Task).where(Task.workflow_id == wf.id).order_by(Task.created_at)).scalars())
    elif focus_task is not None:
        own = [focus_task]
    own_ids = {t.id for t in own}

    related_tasks: list[Task] = []
    related_wfs: list[Workflow] = []
    if trace_id:
        related_tasks = [t for t in db.execute(select(Task).where(Task.trace_id == trace_id).order_by(Task.created_at)
                                               .limit(MAX_TRACE_TASKS)).scalars() if t.id not in own_ids]
        related_wfs = [w for w in db.execute(select(Workflow).where(Workflow.trace_id == trace_id)
                                             .order_by(Workflow.created_at)).scalars() if wf is None or w.id != wf.id]
    if wf is not None:  # parent / child runs that carry another trace
        seen = {w.id for w in related_wfs}
        q = select(Workflow).where(or_(Workflow.parent_workflow_id == wf.id,
                                       Workflow.id == (wf.parent_workflow_id or "")))
        related_wfs += [w for w in db.execute(q).scalars() if w.id not in seen and w.id != wf.id]

    attr = _attribution(db, [t.id for t in own])
    tasks = [{**_task_view(t), **attr[t.id]} for t in own]

    conds = []
    if wf is not None:
        conds.append(Approval.workflow_id == wf.id)
    if trace_id:
        conds.append(Approval.trace_id == trace_id)
    approvals = []
    if conds:
        for a in db.execute(select(Approval).where(or_(*conds)).order_by(Approval.created_at)).scalars():
            approvals.append({"id": a.id, "action": a.action, "label": L.APPROVALS.get(a.action, a.action),
                              "status": a.status, "band": a.band, "stage": a.stage, "stages": len(a.required_roles or []),
                              "artifact_type": a.artifact_type, "artifact_id": a.artifact_id,
                              "artifact_version": a.artifact_version, "workflow_id": a.workflow_id,
                              "execution_status": a.execution_status, "created_at": _iso(a.created_at),
                              "decided_at": _iso(a.decided_at)})
    events = []
    econds = []
    if wf is not None:
        econds.append(Event.workflow_id == wf.id)
    if trace_id:
        econds.append(Event.trace_id == trace_id)
    if econds:
        for e in db.execute(select(Event).where(or_(*econds)).order_by(Event.occurred_at).limit(500)).scalars():
            events.append({"id": e.id, "type": e.event_type, "label": L.event_label(e.event_type), "producer": e.producer,
                           "occurred_at": _iso(e.occurred_at), "workflow_id": e.workflow_id,
                           "entity_type": e.entity_type, "entity_id": e.entity_id, "data_mode": e.data_mode,
                           "dispatched": e.dispatched, "dead_letter": e.dead_letter})

    workflow = None
    if wf is not None:
        workflow = {**_workflow_view(wf),
                    "log": [{"step": s.get("step"), "outcome": s.get("outcome"), "detail": _detail(s.get("detail")),
                             "at": s.get("at")} for s in (wf.steps or []) if isinstance(s, dict)]}
    return {
        "focus": {"kind": "task" if focus_task is not None else "workflow", "id": task_id or workflow_id,
                  "task": _task_view(focus_task) if focus_task is not None else None},
        "trace_id": trace_id,
        "workflow": workflow,
        "tasks": tasks,
        "related_workflows": [_workflow_view(w) for w in related_wfs],
        "related_tasks": [_task_view(t) for t in related_tasks],
        "approvals": approvals,
        "events": events,
    }
