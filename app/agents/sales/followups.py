"""Customer follow-up authorisation (S-2, review finding F-01; AG-02 §7.4, P-04 §1, §5.2, §8).

Every customer follow-up email has an approval record (AP-FUP-SEND) bound to the exact message: recipient, subject,
body, attachments, thread, and the content version. Flow:

    agent draft (L2) -> salesperson edits (each edit = new content version, earlier approval superseded/stale)
    -> request approval (snapshot of the exact message) -> explicit decision by an authorised approver
       (the owning salesperson may approve their own follow-up: AG-02 §7.4 + matrix flag, P-04 §5.2)
    -> send through the execution service, which re-verifies the approval and hash (one email per follow-up).

The recipient is never taken from the request: it is the quotation's contact address, and it is inside the hash.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import Conflict, Invalid, ToolError
from app.core.logging import current_trace_id
from app.models.platform import Approval, User
from app.models.sales import Enquiry, Followup, Quotation
from app.platform import approvals, audit, execution, mail, notifications, send_authorisation

AG = "AG-02"
ACTION = "AP-FUP-SEND"
EDITABLE = {"drafted", "pending_approval", "approved", "changes_requested", "rejected", "failed"}
SENDABLE = {"approved", "failed", "sent"}  # "sent": a repeat returns the earlier execution, never a second email
MAX_SUBJECT, MAX_BODY = 500, 20000


def _context(db: Session, f: Followup) -> tuple[Quotation, Enquiry | None]:
    q = db.get(Quotation, f.quotation_id)
    return q, (db.get(Enquiry, q.enquiry_id) if q and q.enquiry_id else None)


@approvals.register_snapshot("followup", Followup)
def followup_payload(db: Session, f: Followup) -> dict[str, Any]:
    """Exactly what AP-FUP-SEND approves and what the execution service sends."""
    q, enq = _context(db, f)
    return {"followup_id": f.id, "kind": f.kind, "content_version": f.content_version,
            "quotation_id": f.quotation_id, "quotation_version": f.quotation_version,
            "to": q.contact_email if q else None, "cc": [], "subject": f.draft_subject, "body": f.draft_body,
            "attachments": [], "thread_id": enq.thread_id if enq else None, "in_reply_to": q.sent_message_id if q else None}


def followup_hash(db: Session, f: Followup) -> str:
    return approvals.content_hash(followup_payload(db, f))


@approvals.register_hasher("followup")
def _followup_hasher(db: Session, fid: str) -> tuple[int, str]:
    f = db.get(Followup, fid)
    if f is None:
        return 0, ""
    return f.content_version, followup_hash(db, f)


def _supersede_pending(db: Session, f: Followup, actor: str, reason: str) -> None:
    send_authorisation.supersede_pending(db, f.approval_id, actor, reason, f.id)


UNSENT = ("scheduled", "drafted", "pending_approval", "approved", "changes_requested", "rejected", "failed")


def close_unsent(db: Session, quotation_id: str, status: str, actor: str, reason: str) -> int:
    """Customer replied / quotation closed: no follow-up of it may go out any more, whatever stage it reached.
    Pending approvals are cancelled; approved ones can no longer be used (send() refuses closed follow-ups)."""
    n = 0
    for f in db.execute(select(Followup).where(Followup.quotation_id == quotation_id, Followup.status.in_(UNSENT))).scalars():
        _supersede_pending(db, f, actor, reason)
        f.status = status
        f.row_version += 1
        n += 1
    return n


def edit(db: Session, f: Followup, subject: str, body: str, user: User) -> Followup:
    """Salesperson edits the draft. A real change is a new content version: any approval of the old text is
    cancelled (if pending) or no longer matches (if approved) and the follow-up goes back to 'drafted'."""
    if f.status not in EDITABLE:
        raise Conflict(f"follow-up is {f.status}; it can no longer be edited", code="ILLEGAL_TRANSITION")
    subject, body = (subject or "").strip(), body or ""
    if not subject or not body.strip():
        raise Invalid("subject and body are required", code="VALIDATION_FAILED")
    if len(subject) > MAX_SUBJECT or len(body) > MAX_BODY:
        raise Invalid(f"subject max {MAX_SUBJECT} and body max {MAX_BODY} characters", code="VALIDATION_FAILED")
    if subject == f.draft_subject and body == f.draft_body:
        return f
    old_hash = followup_hash(db, f)
    _supersede_pending(db, f, user.id, "message edited")
    f.draft_subject, f.draft_body = subject, body
    f.content_version += 1
    f.status, f.approval_id = "drafted", None
    f.row_version += 1
    f.updated_by = user.id
    audit.record(db, user.id, "followup.edited", "followup", f.id,
                 {"content_version": f.content_version, "old_hash": old_hash, "new_hash": followup_hash(db, f)})
    return f


def _package(db: Session, f: Followup, q: Quotation, payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "1_request": f"Authorise sending follow-up {f.kind} for {q.id} v{f.quotation_version} to the customer",
        "2_artifact": {"followup_id": f.id, "content_version": f.content_version, "subject": payload["subject"],
                       "body": payload["body"], "attachments": payload["attachments"]},
        "3_amounts": {"note": "no commercial change: reminder about an already approved and sent quotation",
                      "quotation_grand_total": str(q.grand_total)},
        "4_policy_checks": [{"code": "QUOTATION_SENT", "detail": f"{q.id} status {q.status}"},
                            {"code": "SAME_THREAD", "detail": f"reply in thread {payload['thread_id']}"}],
        "5_evidence": {"quotation_id": q.id, "quotation_version": f.quotation_version, "sent_at": str(q.sent_at),
                       "valid_until": str(q.valid_until)},
        "6_gaps_and_risks": [] if payload["in_reply_to"] else ["original quotation message id unknown: sent as a new message"],
        "7_alternatives": [{"option": "edit the message", "effect": "new content version; re-approval"},
                           {"option": "call the customer instead", "effect": "no email"}],
        "8_recipients": [{"to": payload["to"], "cc": payload["cc"]}],
        "9_effect_of_approval": "The execution service sends this exact message once (key FUP_SEND|followup_id)",
        "10_audit": {"followup_id": f.id, "quotation_id": q.id},
    }


def request_approval(db: Session, f: Followup, user: User) -> Approval:
    if f.status not in {"drafted", "changes_requested", "rejected"}:
        raise Conflict(f"follow-up is {f.status}", code="ILLEGAL_TRANSITION")
    if not f.draft_subject or not f.draft_body:
        raise Invalid("follow-up has no message yet", code="VALIDATION_FAILED")
    q, _ = _context(db, f)
    if q is None or q.status != "sent":
        raise Conflict(f"quotation is {q.status if q else 'missing'}; follow-up not needed", code="FOLLOWUP_NOT_NEEDED")
    if not q.contact_email:
        raise Invalid("quotation has no customer contact address", code="VALIDATION_FAILED")
    payload = followup_payload(db, f)
    apr = approvals.create(db, action=ACTION, artifact_type="followup", artifact_id=f.id, artifact_version=f.content_version,
                           artifact_hash=approvals.content_hash(payload), amount=None,
                           package=_package(db, f, q, payload), requested_by=user.id, requested_for_user=f.owner_user_id,
                           valid_until=q.valid_until, related={"quotation_id": q.id, "enquiry_id": q.enquiry_id})
    f.status, f.approval_id = "pending_approval", apr.id
    f.row_version += 1
    f.updated_by = user.id
    return apr


@approvals.on_decided(ACTION)
def _decided(db: Session, apr: Approval) -> None:
    f = db.get(Followup, apr.artifact_id)
    if f is None or f.approval_id != apr.id or f.content_version != apr.artifact_version:
        return  # a later edit already superseded this approval
    f.status = {"approved": "approved", "rejected": "rejected", "changes_requested": "changes_requested"}.get(apr.status, f.status)
    f.row_version += 1


def send(db: Session, f: Followup, user: User, expected_hash: str | None = None) -> execution.SendResult:
    """Send the approved message. Content comes from the stored, approved draft only, never from the request.
    `expected_hash` (optional) lets the client prove which text it showed the user: a mismatch is refused."""
    if f.status not in SENDABLE:
        code = "APPROVAL_REQUIRED" if f.status in {"drafted", "pending_approval", "changes_requested", "rejected"} else "ILLEGAL_TRANSITION"
        raise Conflict(f"follow-up is {f.status}: an approved AP-FUP-SEND is required before sending", code=code)
    q, enq = _context(db, f)
    if f.status != "sent" and (q is None or q.status != "sent"):
        raise Conflict(f"quotation is {q.status if q else 'missing'}; follow-up not needed", code="FOLLOWUP_NOT_NEEDED")
    payload = followup_payload(db, f)
    if expected_hash is not None and expected_hash != approvals.content_hash(payload):
        raise Conflict("the message changed since it was shown; reload and re-approve", code="ARTIFACT_CHANGED")
    out = mail.OutboundMail(mailbox="sales", to=payload["to"] or "", subject=f.draft_subject or "", body=f.draft_body or "",
                            thread_id=payload["thread_id"], in_reply_to=payload["in_reply_to"])
    try:
        res = execution.execute_send(db, action_type="FUP_SEND", approval_action=ACTION, approval_id=f.approval_id,
                                     artifact_id=f.id, artifact_version=f.content_version, execution_key=f"FUP_SEND|{f.id}",
                                     out=out, agent_id=AG, capability="SALES.FOLLOWUP_DRAFT", actor=user.id)
    except ToolError as exc:
        if exc.code not in {"APPROVAL_INVALID", "EXECUTION_BLOCKED"}:
            f.status = "failed"  # approval still valid: retry with the same key sends at most once
            f.row_version += 1
            notifications.notify(db, user_id=f.owner_user_id, role=None if f.owner_user_id else "sales_head",
                                 kind="send_failed", title=f"Follow-up {f.id} for {f.quotation_id} was not sent",
                                 body=exc.detail, link=f"/sales/quotations/{f.quotation_id}",
                                 dedupe_key=f"fupfail|{f.id}|{f.content_version}")
        raise
    if res.duplicate:
        return res
    f.status = "sent"
    f.row_version += 1
    f.updated_by = user.id
    audit.record(db, user.id, "followup.sent", "followup", f.id,
                 send_authorisation.sent_details(db, db.get(Approval, f.approval_id), payload, f.content_version,
                                                 res.execution, current_trace_id()))
    return res


def authorisation_record(db: Session, f: Followup) -> dict[str, Any]:
    """Who authorised what, when, under which role, and what happened (P-04 §8): read-only, from the immutable
    snapshot, the approval decisions, the executions and the audit log."""
    return {"followup_id": f.id, "status": f.status, "content_version": f.content_version,
            "current_hash": followup_hash(db, f), "approval_id": f.approval_id,
            **send_authorisation.record(db, "followup", f.id, "FUP_SEND")}
