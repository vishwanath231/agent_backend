"""SLA clocks, breach detection and escalation (Stage 2, review M-01). Deterministic; no LLM.

Sources: P-01 §5.1 (task ``sla_due_at``), §9 ("SLA breach -> Supervisor"), §11 (business SLAs use the plant calendar);
P-02 §5 ("Notify owner when sla_due_at is missed", "After N failures or SLA miss -> supervisor"); P-07 §2 (workflow
``sla_due_at``) and WF-01 §2.4 (segment defaults, clock pauses on customer-owned missing fields); P-05 §6 (approvals:
"SLA clock visible. Escalation banner if overdue").

Segments (policy ``sla``):
  enquiry_structured   task SALES.EXTRACT_ENQUIRY, from mail receipt
  quote_pack           workflow WF-01, from structured enquiry to the quotation draft (paused while the enquiry waits
                       for missing information)
  approval             approvals of the configured actions, from request to decision
  send_after_approval  task SALES.SEND_QUOTATION, from approval to sent

Storage is UTC; IST is a display concern. A deadline is set once; JOB-05 stamps ``sla_breached_at`` once and notifies
the owner and the supervisor role once (notification dedupe keys), so re-running the watcher changes nothing.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.timeutil import add_working_seconds, aware, now, working_seconds_between
from app.models.platform import Approval, Task, Workflow
from app.platform import audit, notifications, policies

OPEN_TASK = {"created", "assigned", "in_progress", "retry_wait", "waiting_peer"}
DONE_TASK = {"completed", "completed_with_gaps", "waiting_approval"}
TASK_SEGMENTS = {"SALES.EXTRACT_ENQUIRY": "enquiry_structured", "SALES.SEND_QUOTATION": "send_after_approval"}


def _policy(db: Session) -> dict[str, Any]:
    return policies.get(db, "sla")


def _calendar(p: dict[str, Any], segment: str) -> dict | None:
    return p["business_calendar"] if p["segments"][segment]["business_hours"] else None


def basis(p: dict[str, Any], segment: str) -> str:
    """How the clock counts: 'elapsed', or 'business' when a working-hours calendar is configured for the segment."""
    return "business" if _calendar(p, segment) else "elapsed"


def due_at(db: Session, segment: str, start: datetime, p: dict[str, Any] | None = None) -> datetime:
    p = p or _policy(db)
    return add_working_seconds(start, p["segments"][segment]["minutes"] * 60, _calendar(p, segment))


# ------------------------------------------------------------------ starting clocks
def start_task(db: Session, task: Task, start: datetime | None = None) -> None:
    """Set the deadline of a task whose capability has a documented SLA segment (no-op otherwise or if already set)."""
    segment = TASK_SEGMENTS.get(task.capability)
    if segment and task.sla_due_at is None:
        task.sla_due_at = due_at(db, segment, min(aware(start), now()) if start else now())


def start_approval(db: Session, apr: Approval) -> None:
    p = _policy(db)
    if apr.action in p["approval_actions"] and apr.sla_due_at is None:
        apr.sla_due_at = due_at(db, "approval", now(), p)


def start_workflow(db: Session, wf: Workflow, segment: str, state: dict[str, Any]) -> None:
    """Open a workflow segment clock (idempotent). `state` is the dict the engine writes back to wf.state after the
    step (WfCtx.state); it is changed in place."""
    if (state.get("sla") or {}).get("segment") == segment:
        return
    p = _policy(db)
    t = now()
    state["sla"] = {"segment": segment, "started_at": t.isoformat(), "basis": basis(p, segment), "paused_at": None,
                    "remaining_s": None, "met_at": None, "stopped": None}
    wf.sla_due_at = due_at(db, segment, t, p)
    wf.sla_breached_at = None


def pause_workflow(db: Session, wf: Workflow, why: str, state: dict[str, Any]) -> None:
    """WF-01 §2.4: the clock pauses while missing fields owned by the customer (or Sales engineering) block the pack."""
    s = dict(state.get("sla") or {})
    if not s or s.get("met_at") or s.get("stopped") or s.get("paused_at") or wf.sla_due_at is None:
        return
    p = _policy(db)
    t = now()
    s["paused_at"], s["pause_reason"] = t.isoformat(), why
    s["remaining_s"] = working_seconds_between(t, wf.sla_due_at, _calendar(p, s["segment"]))
    state["sla"] = s
    wf.sla_due_at = None


def resume_workflow(db: Session, wf: Workflow, state: dict[str, Any]) -> None:
    s = dict(state.get("sla") or {})
    if not s.get("paused_at"):
        return
    p = _policy(db)
    t = now()
    s["paused_s"] = s.get("paused_s", 0) + (t - datetime.fromisoformat(s["paused_at"])).total_seconds()
    wf.sla_due_at = add_working_seconds(t, s["remaining_s"] or 0, _calendar(p, s["segment"]))
    s["paused_at"] = s["remaining_s"] = None
    state["sla"] = s


def complete_workflow(db: Session, wf: Workflow, state: dict[str, Any], outcome: str = "met") -> None:
    """Close the open segment: 'met' (target reached, on time or late) or a stop reason (workflow ended without it)."""
    s = dict(state.get("sla") or {})
    if not s or s.get("met_at") or s.get("stopped"):
        return
    t = now()
    if outcome == "met":
        s["met_at"] = t.isoformat()
        s["due_at"] = wf.sla_due_at.isoformat() if wf.sla_due_at else None
        s["late"] = bool(wf.sla_breached_at) or (wf.sla_due_at is not None and t > aware(wf.sla_due_at))
    else:
        s["stopped"] = outcome
    s["paused_at"] = None
    state["sla"] = s
    wf.sla_due_at = None


# ------------------------------------------------------------------ watcher (JOB-05)
def _supervisor(p: dict[str, Any], agent_id: str | None) -> str | None:
    return p["supervisor_roles"].get(agent_id or "")


def _notify_breach(db: Session, *, ref: str, title: str, link: str, owner_user: str | None, owner_roles: list[str],
                   supervisor: str | None, due: datetime) -> None:
    key = f"sla|{ref}|{aware(due).isoformat()}"
    body = f"SLA due {aware(due).isoformat()} (UTC) was missed."
    if owner_user:
        notifications.notify(db, user_id=owner_user, kind="sla_breach", title=title, body=body, link=link, dedupe_key=f"{key}|owner")
    for r in owner_roles:
        notifications.notify(db, role=r, kind="sla_breach", title=title, body=body, link=link, dedupe_key=f"{key}|role|{r}")
    if supervisor and supervisor not in owner_roles:
        notifications.notify(db, role=supervisor, kind="sla_escalation", title=f"Escalation: {title}", body=body, link=link,
                             dedupe_key=f"{key}|supervisor")


def _task_owner(db: Session, t: Task) -> tuple[str | None, str]:
    from app.models.sales import Enquiry, Quotation

    inp = t.input or {}
    if inp.get("enquiry_id"):
        e = db.get(Enquiry, inp["enquiry_id"])
        return (e.owner_user_id if e else None), f"/sales/enquiries/{inp['enquiry_id']}"
    if inp.get("quotation_id"):
        q = db.get(Quotation, inp["quotation_id"])
        return (q.salesperson_id if q else None), f"/sales/quotations/{inp['quotation_id']}"
    return None, f"/platform/tasks/{t.id}"


def check(db: Session) -> int:
    """Stamp and notify every open SLA past its deadline. Rows are locked (SKIP LOCKED) so two runners never double up."""
    p = _policy(db)
    t = now()
    n = 0
    tasks = db.execute(select(Task).where(Task.sla_due_at < t, Task.sla_breached_at.is_(None), Task.status.in_(OPEN_TASK))
                       .with_for_update(skip_locked=True)).scalars().all()
    for task in tasks:
        task.sla_breached_at = t
        owner, link = _task_owner(db, task)
        seg = TASK_SEGMENTS.get(task.capability, task.capability)
        _notify_breach(db, ref=f"task|{task.id}", title=f"SLA missed: {seg} ({task.id})", link=link, owner_user=owner,
                       owner_roles=[] if owner else ["sales_exec" if task.agent_id == "AG-02" else "purchase_exec"],
                       supervisor=_supervisor(p, task.agent_id), due=task.sla_due_at)
        audit.record(db, "system", "sla.breached", "task", task.id, {"segment": seg, "due_at": aware(task.sla_due_at).isoformat()})
        n += 1
    apprs = db.execute(select(Approval).where(Approval.status == "pending", Approval.sla_due_at < t,
                                              Approval.sla_breached_at.is_(None)).with_for_update(skip_locked=True)).scalars().all()
    for a in apprs:
        a.sla_breached_at = t
        roles = list(a.required_roles[a.stage]) if a.stage < len(a.required_roles) else []
        agent = "AG-04" if a.action in {"AP-RFQ-SEND", "AP-SUP-SELECT", "AP-PO-ISSUE", "AP-SUP-FUP-SEND"} else "AG-02"
        _notify_breach(db, ref=f"approval|{a.id}", title=f"Approval {a.id} ({a.action}) overdue", link=f"/approvals/{a.id}",
                       owner_user=None, owner_roles=roles, supervisor=_supervisor(p, agent), due=a.sla_due_at)
        audit.record(db, "system", "sla.breached", "approval", a.id, {"segment": "approval", "due_at": aware(a.sla_due_at).isoformat(),
                                                                      "stage_roles": roles})
        n += 1
    wfs = db.execute(select(Workflow).where(Workflow.sla_due_at < t, Workflow.sla_breached_at.is_(None),
                                            Workflow.status.in_(["running", "waiting"])).with_for_update(skip_locked=True)).scalars().all()
    for wf in wfs:
        wf.sla_breached_at = t
        seg = (wf.state.get("sla") or {}).get("segment", "workflow")
        owner, link = None, f"/platform/workflows/{wf.id}"
        if wf.entity_type == "enquiry" and wf.entity_id:
            from app.models.sales import Enquiry

            e = db.get(Enquiry, wf.entity_id)
            owner, link = (e.owner_user_id if e else None), f"/sales/enquiries/{wf.entity_id}"
        _notify_breach(db, ref=f"workflow|{wf.id}|{seg}", title=f"SLA missed: {seg} for {wf.entity_id or wf.id}", link=link,
                       owner_user=owner, owner_roles=[] if owner else ["sales_exec"], supervisor=_supervisor(p, "AG-02"),
                       due=wf.sla_due_at)
        audit.record(db, "system", "sla.breached", "workflow", wf.id, {"segment": seg, "due_at": aware(wf.sla_due_at).isoformat()})
        n += 1
    return n


# ------------------------------------------------------------------ views (API)
def _clock(state: str, segment: str, due: datetime | None, started: datetime | None, closed: datetime | None,
           breached: datetime | None, basis_: str, **extra: Any) -> dict[str, Any]:
    t = now()
    end = closed or t
    return {"segment": segment, "state": state, "due_at": aware(due).isoformat() if due else None,
            "breached_at": aware(breached).isoformat() if breached else None, "basis": basis_,
            "age_s": int((aware(end) - aware(started)).total_seconds()) if started else None,
            "overdue_s": int((aware(end) - aware(due)).total_seconds()) if due and aware(end) > aware(due) else 0, **extra}


def task_view(db: Session, t: Task, p: dict[str, Any] | None = None) -> dict[str, Any] | None:
    if t.sla_due_at is None:
        return None
    p = p or _policy(db)
    seg = TASK_SEGMENTS.get(t.capability, t.capability)
    if t.status in OPEN_TASK:
        state, closed = ("overdue" if aware(t.sla_due_at) < now() else "open"), None
    elif t.status in DONE_TASK:
        closed = t.finished_at or t.updated_at
        state = "missed" if (t.sla_breached_at or aware(closed) > aware(t.sla_due_at)) else "met"
    else:
        state, closed = "stopped", t.finished_at or t.updated_at
    return _clock(state, seg, t.sla_due_at, t.created_at, closed, t.sla_breached_at, basis(p, seg) if seg in p["segments"] else "elapsed")


def approval_view(db: Session, a: Approval, p: dict[str, Any] | None = None) -> dict[str, Any] | None:
    if a.sla_due_at is None:
        return None
    p = p or _policy(db)
    if a.status == "pending":
        state, closed = ("overdue" if aware(a.sla_due_at) < now() else "open"), None
    elif a.status in {"approved", "rejected", "changes_requested"}:
        closed = a.decided_at or a.updated_at
        state = "missed" if (a.sla_breached_at or aware(closed) > aware(a.sla_due_at)) else "met"
    else:
        state, closed = "stopped", a.decided_at or a.updated_at
    return _clock(state, "approval", a.sla_due_at, a.created_at, closed, a.sla_breached_at, basis(p, "approval"))


def workflow_view(db: Session, wf: Workflow | None, p: dict[str, Any] | None = None) -> dict[str, Any] | None:
    s = (wf.state or {}).get("sla") if wf else None
    if not s:
        return None
    started = datetime.fromisoformat(s["started_at"])
    if s.get("met_at"):
        due = datetime.fromisoformat(s["due_at"]) if s.get("due_at") else None
        return _clock("missed" if s.get("late") else "met", s["segment"], due, started, datetime.fromisoformat(s["met_at"]),
                      wf.sla_breached_at, s["basis"])
    if s.get("stopped"):
        return _clock("stopped", s["segment"], None, started, wf.updated_at, wf.sla_breached_at, s["basis"])
    if s.get("paused_at"):
        return _clock("paused", s["segment"], None, started, None, wf.sla_breached_at, s["basis"], remaining_s=int(s["remaining_s"] or 0),
                      pause_reason=s.get("pause_reason"))
    return _clock("overdue" if wf.sla_due_at and aware(wf.sla_due_at) < now() else "open", s["segment"], wf.sla_due_at, started,
                  None, wf.sla_breached_at, s["basis"])
