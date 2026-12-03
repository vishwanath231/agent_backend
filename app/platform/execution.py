"""Execution service (SVC-07): the ONLY component that performs external writes (sends).

Guards, in order: emergency stop / pause -> approval valid & hash-bound -> idempotency key.
One email per approved version: a second attempt with the same execution_key returns the
existing execution without sending again (TC-SA-23, UAT-SA-06).
"""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ToolError
from app.core.logging import current_trace_id
from app.models.platform import Execution, MailMessage
from app.platform import approvals, audit, controls, events, mail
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
