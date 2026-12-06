"""API-50..53 approvals. The dashboard uses the same engine as the API (P-05 §10 #3)."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import can, require, row
from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.core.security import is_admin
from app.core.timeutil import now
from app.db import get_db
from app.models.platform import Approval, ArtifactSnapshot, User
from app.schemas import SnapshotRead
from app.platform import approvals, audit, execution, sla

router = APIRouter(prefix="/api/v1/approvals", tags=["approvals"])

SALES_ACTIONS = {"AP-QUO-SEND", "AP-DISC", "AP-DEL-COMMIT", "AP-FUP-SEND"}


def _actionable(db: Session, user: User, a: Approval) -> bool:
    return approvals.can_decide(db, user, a)


def _view(db: Session, user: User, a: Approval, full: bool = False) -> dict:
    out = row(a, None if full else {"package"})
    out["actionable"] = _actionable(db, user, a)
    out["current_stage_roles"] = a.required_roles[a.stage] if a.stage < len(a.required_roles) else []
    out["sla"] = sla.approval_view(db, a)  # P-05 §6 SLA clock / escalation banner
    if a.execution_status == "deferred":  # P-01 §11: when the deferred send will run (window opening)
        nb = [t.not_before for t in execution.deferred_tasks(db, a.id) if t.not_before]
        out["send_deferred_until"] = max(nb).isoformat() if nb else None
    if full:
        pkg = dict(a.package)
        if a.action in SALES_ACTIONS and not can(user, "sales.cost_view"):
            amounts = dict(pkg.get("3_amounts", {}))
            for k in ("cost_total", "margin_pct", "min_margin_pct"):
                amounts.pop(k, None)
            pkg["3_amounts"] = amounts
        out["package"] = pkg
        try:
            v, h = approvals.current_hash(db, a)
            out["current_artifact_hash"], out["artifact_changed"] = h, (h != a.artifact_hash or v != a.artifact_version)
        except Exception:  # noqa: BLE001
            out["artifact_changed"] = None
    return out


@router.get("")
def list_approvals(status: str | None = "pending", mine: bool = False, user: User = Depends(require("approvals.read")),
                   db: Session = Depends(get_db)):
    out = []
    for a in db.execute(select(Approval).order_by(Approval.created_at.desc())).scalars():
        approvals.expire_if_due(db, a)
        if status and status != "all" and a.status != status:
            continue
        if mine and not _actionable(db, user, a):
            continue
        out.append(_view(db, user, a))
    db.commit()
    return {"items": out, "total": len(out)}


@router.get("/{aid}")
def get_approval(aid: str, user: User = Depends(require("approvals.read")), db: Session = Depends(get_db)):
    a = db.get(Approval, aid)
    if a is None:
        raise NotFound("approval not found")
    return _view(db, user, a, full=True)


@router.get("/{aid}/snapshot")
def get_approval_snapshot(aid: str, user: User = Depends(require("approvals.read")), db: Session = Depends(get_db)):
    """The immutable content the approval was requested for (governance.artifact_snapshots). The quotation's internal
    price basis is removed on the server unless the caller may see cost (OQ-29)."""
    a = db.get(Approval, aid)
    if a is None:
        raise NotFound("approval not found")
    snap = db.get(ArtifactSnapshot, a.snapshot_id) if a.snapshot_id else None
    if snap is None:
        raise NotFound("no snapshot recorded for this approval")
    return SnapshotRead.for_user(snap, can_view_cost=can(user, "sales.cost_view")).model_dump(mode="json")


class DecisionIn(BaseModel):
    decision: str
    reason: str | None = None
    artifact_hash: str


@router.post("/{aid}/decision")
def decide(aid: str, body: DecisionIn, request: Request, user: User = Depends(require("approvals.decide")), db: Session = Depends(get_db)):
    try:
        a = approvals.decide(db, aid, user, body.decision, body.reason, body.artifact_hash,
                             ip=request.client.host if request.client else None, auth_method="password+session")
    except Conflict as exc:
        if exc.code in {"POLICY_CHANGED", "APPROVAL_EXPIRED"}:
            db.commit()  # keep the re-derived requirement / expiry the refusal is based on
        raise
    db.commit()
    return _view(db, user, a, full=True)


class SendWindowOverrideIn(BaseModel):
    reason: str = Field(min_length=5, max_length=1000)


@router.post("/{aid}/send-window-override")
def send_window_override(aid: str, body: SendWindowOverrideIn, user: User = Depends(require("approvals.decide")),
                         db: Session = Depends(get_db)):
    """P-01 §11 "External emails send only in configured send windows unless approver overrides": an approver of this
    approval (a role in its matrix, or someone who decided it) releases a deferred send now. The requester cannot.
    The send still goes through the execution service and re-validates the approval and the content."""
    a = db.execute(select(Approval).where(Approval.id == aid).with_for_update()).scalar_one_or_none()
    if a is None:
        raise NotFound("approval not found")
    if a.status != "approved" or a.execution_status != "deferred":
        raise Conflict(f"nothing to release: approval is {a.status}, execution {a.execution_status or 'not started'}",
                       code="NOT_DEFERRED")
    if user.id in {a.requested_by, a.requested_for_user} and not is_admin(user.roles):  # ADR-025
        raise Forbidden("the requester cannot override the send window for their own request", code="SELF_APPROVAL")
    approver_roles = {r for stage in a.required_roles for r in stage}
    decided = any(d.get("by") == user.id and d.get("decision") == "approve" for d in a.decisions)
    if not (decided or approver_roles & set(user.roles or []) or is_admin(user.roles)):  # ADR-025
        raise Forbidden("only an approver of this request can override the send window", code="NOT_APPROVER")
    ov = {"by": user.id, "at": now().isoformat(), "reason": body.reason.strip()}
    a.related = {**(a.related or {}), "send_window_override": ov}
    released = execution.deferred_tasks(db, a.id)
    for t in released:
        t.not_before = now()
    audit.record(db, user.id, "approval.send_window_override", "approval", a.id, {**ov, "tasks": [t.id for t in released]})
    db.commit()
    return {**_view(db, user, a, full=True), "released_tasks": [t.id for t in released]}


class DelegateIn(BaseModel):
    delegate_to: str | None
    until: datetime | None = None


@router.post("/delegate")
def delegate(body: DelegateIn, user: User = Depends(require("approvals.decide")), db: Session = Depends(get_db)):
    if body.delegate_to:
        d = db.get(User, body.delegate_to)
        if d is None or d.id == user.id:
            raise Invalid("invalid delegate")
        if body.until is None:
            raise Invalid("delegation needs an end date")
    user.delegate_to, user.delegate_until = body.delegate_to, body.until
    audit.record(db, user.id, "approval.delegation", "user", user.id, {"to": body.delegate_to, "until": str(body.until)})
    db.commit()
    return {"delegate_to": user.delegate_to, "delegate_until": str(user.delegate_until) if user.delegate_until else None}
