"""Supplier RFQ reminders and WF-04 delay follow-ups (S-3, review findings F-02, M-02, M-03).

No source authorises automatic sending (AG-04 §5: PRC.REMIND_SUPPLIER L2/L3, PRC.DELAY_MANAGE L1/L2; P-04 §3: an
auto-send is "a written policy change and a new matrix row -- not an agent decision"). So:

    agent drafts (L2) and requests AP-SUP-FUP-SEND for the exact message (snapshot + SHA-256)
    -> a purchase executive / manager decides (an edited message is re-requested by the editor, who then cannot
       approve it: no requester right on this matrix row)
    -> send through the execution service in the same RFQ / PO thread (PR-BR-07), once per follow-up.

A follow-up that is no longer needed (supplier replied, RFQ closed, delay closed, PO received) is cancelled by the
reconciliation in JOB-03 and refused at send time.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import Conflict, Invalid, ToolError
from app.core.logging import current_trace_id
from app.core.timeutil import now
from app.models.platform import Approval, AuditLog, MailMessage, User
from app.models.procurement import DelayRecord, PurchaseOrder, Rfq, RfqSupplier, Supplier, SupplierFollowup
from app.platform import approvals, audit, execution, mail, notifications, send_authorisation
from app.platform.ids import next_id

AG = "AG-04"
ACTION = "AP-SUP-FUP-SEND"
OPEN = ("drafted", "pending_approval", "approved", "changes_requested", "rejected", "failed")
SENDABLE = {"approved", "failed", "sent"}
MAX_SUBJECT, MAX_BODY = 500, 20000


@approvals.register_snapshot("supplier_followup", SupplierFollowup)
def payload(db: Session, sf: SupplierFollowup) -> dict[str, Any]:
    """Exactly what AP-SUP-FUP-SEND approves and what the execution service sends. The recipient is the supplier's
    address from the supplier master, never a value typed into a request."""
    s = db.get(Supplier, sf.supplier_id)
    return {"supplier_followup_id": sf.id, "kind": sf.kind, "content_version": sf.content_version,
            "supplier_id": sf.supplier_id, "rfq_id": sf.rfq_id, "po_id": sf.po_id, "delay_id": sf.delay_id,
            "sequence": sf.sequence, "to": s.email if s else None, "cc": [], "subject": sf.subject, "body": sf.body,
            "attachments": sf.attachments or [], "thread_id": sf.thread_id, "in_reply_to": sf.in_reply_to}


def content_hash(db: Session, sf: SupplierFollowup) -> str:
    return approvals.content_hash(payload(db, sf))


@approvals.register_hasher("supplier_followup")
def _hasher(db: Session, sid: str) -> tuple[int, str]:
    sf = db.get(SupplierFollowup, sid)
    if sf is None:
        return 0, ""
    return sf.content_version, content_hash(db, sf)


def _package(db: Session, sf: SupplierFollowup) -> dict[str, Any]:
    p = payload(db, sf)
    what = f"reminder {sf.sequence} for {sf.rfq_id}" if sf.kind == "rfq_reminder" else f"delay follow-up for {sf.po_id} ({sf.delay_id})"
    return {
        "1_request": f"Authorise sending supplier {what} to {sf.supplier_id}",
        "2_artifact": {"supplier_followup_id": sf.id, "content_version": sf.content_version, "subject": sf.subject,
                       "body": sf.body, "attachments": p["attachments"]},
        "3_amounts": {"note": "no commercial commitment: reminder / delivery follow-up only"},
        "4_policy_checks": [{"code": "SAME_THREAD", "detail": f"PR-BR-07: reply in thread {sf.thread_id or 'new'}"}],
        "5_evidence": {"rfq_id": sf.rfq_id, "po_id": sf.po_id, "delay_id": sf.delay_id},
        "6_gaps_and_risks": [] if sf.in_reply_to else ["original message id unknown: sent as a new message"],
        "7_alternatives": [{"option": "edit the message", "effect": "new content version; re-approval by someone else"},
                           {"option": "call the supplier", "effect": "no email"}],
        "8_recipients": [{"to": p["to"], "cc": p["cc"]}],
        "9_effect_of_approval": "The execution service sends this exact message once (key SUP_FUP_SEND|id)",
        "10_audit": {"supplier_followup_id": sf.id},
    }


def _editor(db: Session, sf: SupplierFollowup) -> str | None:
    """The person whose edit produced the current content version (None for an unedited agent draft)."""
    for r in db.execute(select(AuditLog).where(AuditLog.entity_id == sf.id, AuditLog.action == "supplier_followup.edited")
                        .order_by(AuditLog.id.desc())).scalars():
        if (r.details or {}).get("content_version") == sf.content_version:
            return r.actor
    return None


def _request(db: Session, sf: SupplierFollowup, requested_by: str) -> Approval:
    if not payload(db, sf)["to"]:
        raise Invalid(f"supplier {sf.supplier_id} has no email address", code="VALIDATION_FAILED")
    # Separation of duties (ADR-017, A-S3-1): the editor of this exact text counts as a requester, so neither the
    # person who wrote it nor the person who asked for approval can approve it (requester_may_approve is false).
    editor = _editor(db, sf)
    apr = approvals.create(db, action=ACTION, artifact_type="supplier_followup", artifact_id=sf.id,
                           artifact_version=sf.content_version, artifact_hash=content_hash(db, sf), amount=None,
                           package=_package(db, sf), requested_by=requested_by,
                           requested_for_user=editor if editor and editor != requested_by else None,
                           related={"rfq_id": sf.rfq_id, "po_id": sf.po_id, "delay_id": sf.delay_id,
                                    "supplier_id": sf.supplier_id})
    sf.status, sf.approval_id = "pending_approval", apr.id
    return apr


def _new(db: Session, *, kind: str, supplier_id: str, subject: str, body: str, key_base: str, thread_id: str | None,
         in_reply_to: str | None, rfq_id: str | None = None, po_id: str | None = None,
         delay_id: str | None = None) -> SupplierFollowup | None:
    seq = (db.execute(select(func.count()).select_from(SupplierFollowup).where(
        SupplierFollowup.dedupe_key.like(f"{key_base}|%"))).scalar_one() or 0) + 1
    sf = SupplierFollowup(id=next_id(db, "SFU"), kind=kind, supplier_id=supplier_id, rfq_id=rfq_id, po_id=po_id,
                          delay_id=delay_id, sequence=seq, subject=subject[:MAX_SUBJECT], body=body, attachments=[],
                          thread_id=thread_id, in_reply_to=in_reply_to, dedupe_key=f"{key_base}|{seq}",
                          trace_id=current_trace_id(), created_by=AG)
    sp = db.begin_nested()
    try:
        db.add(sf)
        db.flush()
        sp.commit()
    except IntegrityError:  # a concurrent run created the open follow-up for this reference first
        sp.rollback()
        return None
    _request(db, sf, AG)
    audit.record(db, AG, "supplier_followup.drafted", "supplier_followup", sf.id,
                 {"kind": kind, "supplier_id": supplier_id, "rfq_id": rfq_id, "po_id": po_id, "delay_id": delay_id,
                  "sequence": seq, "content_hash": content_hash(db, sf), "approval_id": sf.approval_id})
    return sf


def _open_for(db: Session, **where: Any) -> SupplierFollowup | None:
    q = select(SupplierFollowup).where(SupplierFollowup.status.in_(OPEN))
    for k, v in where.items():
        q = q.where(getattr(SupplierFollowup, k) == v)
    return db.execute(q).scalars().first()


def draft_reminder(db: Session, rfq: Rfq, rs: RfqSupplier, subject: str, body: str) -> SupplierFollowup | None:
    """One active reminder per RFQ and supplier (not per supplier: other RFQs of the same supplier get their own).
    A daily JOB-03 run does not stack a new draft on an unsent one; the partial unique index enforces it."""
    if _open_for(db, kind="rfq_reminder", rfq_id=rfq.id, supplier_id=rs.supplier_id):
        return None
    return _new(db, kind="rfq_reminder", supplier_id=rs.supplier_id, subject=subject, body=body,
                key_base=f"rem|{rfq.id}|{rs.supplier_id}", thread_id=rs.thread_id, in_reply_to=rs.sent_message_id,
                rfq_id=rfq.id)


def draft_delay_followup(db: Session, dr: DelayRecord, po: PurchaseOrder, body: str) -> SupplierFollowup | None:
    if _open_for(db, kind="delay_followup", delay_id=dr.id):
        return None
    sent = db.execute(select(MailMessage).where(MailMessage.provider_message_id == po.sent_message_id)).scalars().first() \
        if po.sent_message_id else None
    subject = f"Re: {sent.subject}" if sent and sent.subject else f"Purchase order {po.id}: delivery date"
    return _new(db, kind="delay_followup", supplier_id=po.supplier_id, subject=subject, body=body,
                key_base=f"dly|{dr.id}", thread_id=po.thread_id, in_reply_to=po.sent_message_id, po_id=po.id,
                delay_id=dr.id)


def no_longer_needed(db: Session, sf: SupplierFollowup) -> str | None:
    if sf.kind == "rfq_reminder":
        rfq = db.get(Rfq, sf.rfq_id)
        rs = db.execute(select(RfqSupplier).where(RfqSupplier.rfq_id == sf.rfq_id,
                                                  RfqSupplier.supplier_id == sf.supplier_id)).scalar_one_or_none()
        if rfq is None or rfq.status != "open":
            return f"RFQ is {rfq.status if rfq else 'missing'}"
        if rs is None or rs.status != "sent":
            return f"supplier status is {rs.status if rs else 'missing'} (replied or closed)"
        return None
    dr = db.get(DelayRecord, sf.delay_id)
    po = db.get(PurchaseOrder, sf.po_id)
    if dr is None or dr.status != "open":
        return f"delay record is {dr.status if dr else 'missing'}"
    if po is None or po.status in {"received", "closed", "cancelled"}:
        return f"purchase order is {po.status if po else 'missing'}"
    return None


def reconcile(db: Session) -> int:
    """JOB-03: cancel open follow-ups that are no longer needed (pending approvals are cancelled with them)."""
    n = 0
    for sf in db.execute(select(SupplierFollowup).where(SupplierFollowup.status.in_(OPEN))).scalars().all():
        reason = no_longer_needed(db, sf)
        if reason:
            send_authorisation.supersede_pending(db, sf.approval_id, "system", reason, sf.id)
            sf.status = "cancelled"
            sf.row_version += 1
            audit.record(db, "system", "supplier_followup.cancelled", "supplier_followup", sf.id, {"reason": reason})
            n += 1
    return n


def edit(db: Session, sf: SupplierFollowup, subject: str, body: str, user: User) -> SupplierFollowup:
    if sf.status not in OPEN:
        raise Conflict(f"supplier follow-up is {sf.status}; it can no longer be edited", code="ILLEGAL_TRANSITION")
    subject, body = (subject or "").strip(), body or ""
    if not subject or not body.strip():
        raise Invalid("subject and body are required", code="VALIDATION_FAILED")
    if len(subject) > MAX_SUBJECT or len(body) > MAX_BODY:
        raise Invalid(f"subject max {MAX_SUBJECT} and body max {MAX_BODY} characters", code="VALIDATION_FAILED")
    if subject == sf.subject and body == sf.body:
        return sf
    old = content_hash(db, sf)
    send_authorisation.supersede_pending(db, sf.approval_id, user.id, "message edited", sf.id)
    sf.subject, sf.body = subject, body
    sf.content_version += 1
    sf.status, sf.approval_id = "drafted", None
    sf.row_version += 1
    sf.updated_by = user.id
    audit.record(db, user.id, "supplier_followup.edited", "supplier_followup", sf.id,
                 {"content_version": sf.content_version, "old_hash": old, "new_hash": content_hash(db, sf)})
    return sf


def request_approval(db: Session, sf: SupplierFollowup, user: User) -> Approval:
    if sf.status not in {"drafted", "changes_requested", "rejected"}:
        raise Conflict(f"supplier follow-up is {sf.status}", code="ILLEGAL_TRANSITION")
    reason = no_longer_needed(db, sf)
    if reason:
        raise Conflict(f"follow-up not needed: {reason}", code="FOLLOWUP_NOT_NEEDED")
    apr = _request(db, sf, user.id)
    sf.row_version += 1
    sf.updated_by = user.id
    return apr


@approvals.on_decided(ACTION)
def _decided(db: Session, apr: Approval) -> None:
    sf = db.get(SupplierFollowup, apr.artifact_id)
    if sf is None or sf.approval_id != apr.id or sf.content_version != apr.artifact_version:
        return
    sf.status = {"approved": "approved", "rejected": "rejected", "changes_requested": "changes_requested"}.get(apr.status, sf.status)
    sf.row_version += 1


def send(db: Session, sf: SupplierFollowup, user: User, expected_hash: str | None = None) -> execution.SendResult:
    """Send the approved, stored message (never text or a recipient from the request) in the RFQ / PO thread."""
    if sf.status not in SENDABLE:
        code = "APPROVAL_REQUIRED" if sf.status in {"drafted", "pending_approval", "changes_requested", "rejected"} \
            else "ILLEGAL_TRANSITION"
        raise Conflict(f"supplier follow-up is {sf.status}: an approved {ACTION} is required before sending", code=code)
    if sf.status != "sent":
        reason = no_longer_needed(db, sf)
        if reason:
            raise Conflict(f"follow-up not needed: {reason}", code="FOLLOWUP_NOT_NEEDED")
    p = payload(db, sf)
    if expected_hash is not None and expected_hash != approvals.content_hash(p):
        raise Conflict("the message changed since it was shown; reload and re-approve", code="ARTIFACT_CHANGED")
    out = mail.OutboundMail(mailbox="purchase", to=p["to"] or "", subject=sf.subject, body=sf.body,
                            thread_id=sf.thread_id, in_reply_to=sf.in_reply_to)
    cap = "PRC.REMIND_SUPPLIER" if sf.kind == "rfq_reminder" else "PRC.DELAY_MANAGE"
    try:
        res = execution.execute_send(db, action_type="SUP_FUP_SEND", approval_action=ACTION, approval_id=sf.approval_id,
                                     artifact_id=sf.id, artifact_version=sf.content_version,
                                     execution_key=f"SUP_FUP_SEND|{sf.id}", out=out, agent_id=AG, capability=cap,
                                     actor=user.id)
    except ToolError as exc:
        if exc.code not in {"APPROVAL_INVALID", "EXECUTION_BLOCKED"}:
            sf.status = "failed"  # the approval stays valid; a retry with the same key sends at most once
            sf.row_version += 1
            notifications.notify(db, role="purchase_exec", kind="send_failed",
                                 title=f"Supplier follow-up {sf.id} to {sf.supplier_id} was not sent", body=exc.detail,
                                 link=_link(sf), dedupe_key=f"sfufail|{sf.id}|{sf.content_version}")
        raise
    if res.duplicate:
        return res
    sf.status, sf.execution_id, sf.sent_at = "sent", res.execution.id, now()
    sf.row_version += 1
    sf.updated_by = user.id
    if sf.kind == "rfq_reminder":
        rs = db.execute(select(RfqSupplier).where(RfqSupplier.rfq_id == sf.rfq_id,
                                                  RfqSupplier.supplier_id == sf.supplier_id)).scalar_one_or_none()
        if rs is not None:
            rs.reminders_sent += 1
    audit.record(db, user.id, "supplier_followup.sent", "supplier_followup", sf.id,
                 send_authorisation.sent_details(db, db.get(Approval, sf.approval_id), p, sf.content_version,
                                                 res.execution, current_trace_id()))
    return res


def _link(sf: SupplierFollowup) -> str:
    return f"/procurement/rfqs/{sf.rfq_id}" if sf.kind == "rfq_reminder" else f"/procurement/delays/{sf.delay_id}"


def view(db: Session, sf: SupplierFollowup) -> dict[str, Any]:
    from app.api.deps import row

    return {**row(sf), "to": payload(db, sf)["to"], "content_hash": content_hash(db, sf), "link": _link(sf)}


def authorisation_record(db: Session, sf: SupplierFollowup) -> dict[str, Any]:
    return {"supplier_followup_id": sf.id, "status": sf.status, "content_version": sf.content_version,
            "current_hash": content_hash(db, sf), "approval_id": sf.approval_id,
            **send_authorisation.record(db, "supplier_followup", sf.id, "SUP_FUP_SEND")}
