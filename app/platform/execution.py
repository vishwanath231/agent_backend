"""Execution service (SVC-07): the ONLY component that performs external writes (sends).

Guards, in order: emergency stop / pause -> idempotency key -> approval valid & hash-bound -> send window.
One email per approved version: a second attempt with the same execution_key returns the
existing execution without sending again (TC-SA-23, UAT-SA-06).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import SendDeferred, ToolError
from app.core.logging import current_trace_id
from app.core.timeutil import add_working_seconds, now
from app.models.platform import Approval, Execution, MailMessage, Task
from app.platform import approvals, audit, controls, events, mail, policies
from app.platform.ids import next_id


@dataclass
class SendResult:
    execution: Execution
    message: MailMessage | None
    duplicate: bool


def execute_send(
    db: Session,
    *,
    action_type: str,
    approval_action: str | None,
    approval_id: str | None,
    artifact_id: str,
    artifact_version: int,
    execution_key: str,
    out: mail.OutboundMail,
    agent_id: str,
    capability: str,
    actor: str = "execution-service",
) -> SendResult:
    reason = controls.is_paused(db, agent_id, capability)
    if reason:
        raise ToolError(f"execution blocked: {reason}", code="EXECUTION_BLOCKED", status=423)
    # Row lock (PostgreSQL): a concurrent retry of the same key waits here and then sees "sent", so it never sends twice.
    # A first attempt is protected by the unique execution_key: the second insert blocks on flush, before sending.
    existing = db.execute(
        select(Execution).where(Execution.execution_key == execution_key).with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if existing and existing.status == "sent":
        audit.record(db, actor, "execution.duplicate_suppressed", "execution", existing.id, {"key": execution_key})
        return SendResult(existing, None, True)
    if approval_action:
        approvals.verify_for_execution(db, approval_id, approval_action, artifact_id)
    nxt = next_window_open(db)
    if nxt is not None and not override_of(db, approval_id):
        raise SendDeferred(f"outside the send window: deferred to {nxt.isoformat()}", not_before=nxt,
                           execution_key=execution_key, approval_id=approval_id)
    exe = existing or Execution(id=next_id(db, "EXE"), execution_key=execution_key, action_type=action_type,
                                approval_id=approval_id, artifact_id=artifact_id, artifact_version=artifact_version,
                                recipient=out.to, status="pending", trace_id=current_trace_id(), created_by=actor)
    if existing is None:
        db.add(exe)
    exe.attempts += 1
    db.flush()
    sp = db.begin_nested()
    try:
        msg, mode = mail.send(db, out)
        sp.commit()
    except ToolError as exc:
        sp.rollback()
        exe.status = "failed"
        exe.error = exc.detail
        audit.record(db, actor, "execution.failed", "execution", exe.id, {"key": execution_key, "error": exc.detail})
        events.publish(db, "agent.exception", agent_id, dedupe_key=f"{exe.id}|{exe.attempts}", severity="high",
                       entity=("execution", exe.id, None), data={"error": exc.detail, "action": action_type})
        raise
    exe.status = "sent"
    exe.provider_message_id = msg.provider_message_id
    exe.target_mode = mode
    exe.error = None
    audit.record(db, actor, "execution.sent", "execution", exe.id,
                 {"key": execution_key, "action": action_type, "to": out.to, "mode": mode, "approval_id": approval_id,
                  "artifact": f"{artifact_id}@v{artifact_version}"})
    if approval_id:
        from app.models.platform import Approval

        apr = db.get(Approval, approval_id)
        if apr:
            apr.execution_status = "executed"
    db.flush()
    return SendResult(exe, msg, False)


# ------------------------------------------------------------------ send window (P-01 §11, OQ-17)
def next_window_open(db: Session, at: datetime | None = None) -> datetime | None:
    """None when sending is allowed now (window open, or enforcement off); else when the next window opens.
    Hours and days are the `send_window` policy (OQ-17); nothing here defines business hours."""
    w = policies.get(db, "send_window")
    if not w["enforce"]:
        return None
    t = at or now()
    nxt = add_working_seconds(t, 0, {"days": w["days"], "start": w["start"], "end": w["end"]})
    return nxt if nxt > t else None


def override_of(db: Session, approval_id: str | None) -> dict | None:
    """An approver's recorded override of the send window for this approval ("unless approver overrides")."""
    apr = db.get(Approval, approval_id) if approval_id else None
    return (apr.related or {}).get("send_window_override") if apr else None


def record_deferral(db: Session, exc: SendDeferred, *, task: Task | None, actor: str = "execution-service") -> None:
    """Persist a deferral after the caller's rollback: approval shows execution_status 'deferred', an audit entry
    records when the send will be retried, and a send-after-approval SLA moves to the window opening (WF-01 §2.4
    "inside send window")."""
    apr = db.get(Approval, exc.approval_id) if exc.approval_id else None
    if apr is not None:
        apr.execution_status = "deferred"
    if task is not None:
        task.error = {"code": "SEND_DEFERRED", "message": exc.detail, "retryable": True, "not_before": exc.not_before.isoformat(),
                      "approval_id": exc.approval_id, "execution_key": exc.execution_key}
        if task.sla_due_at is not None and task.sla_breached_at is None:
            from app.platform import sla

            seg = sla.TASK_SEGMENTS.get(task.capability)
            if seg:
                task.sla_due_at = max(task.sla_due_at, sla.due_at(db, seg, exc.not_before))
    audit.record(db, actor, "execution.deferred", "approval" if apr else "execution", exc.approval_id or exc.execution_key,
                 {"key": exc.execution_key, "not_before": exc.not_before.isoformat(), "task_id": task.id if task else None})


def deferred_tasks(db: Session, approval_id: str) -> list[Task]:
    return [t for t in db.execute(select(Task).where(Task.status.in_(["created", "retry_wait"]))).scalars()
            if (t.error or {}).get("code") == "SEND_DEFERRED" and (t.error or {}).get("approval_id") == approval_id]


def queue_resend(db: Session, exc: SendDeferred, capability: str, payload: dict, actor: str) -> Task:
    """A user-triggered send was deferred: queue the scheduled resend (a task that runs at the window opening and
    calls the same send path, which re-validates everything). Idempotent per execution key."""
    from app.platform.runtime import PRIORITY, enqueue

    t = enqueue(db, capability, payload, priority=PRIORITY["execution"], not_before=exc.not_before, requested_by=actor,
                idempotency_key=f"deferred|{exc.execution_key}|{exc.not_before.isoformat()}")
    record_deferral(db, exc, task=t, actor=actor)
    return t


def deferred_response(exc: SendDeferred, task: Task, **ids: str | None) -> dict:
    return {**ids, "deferred": True, "not_before": exc.not_before.isoformat(), "resend_task_id": task.id,
            "detail": exc.detail}
