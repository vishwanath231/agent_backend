"""API-50..53 approvals. The dashboard uses the same engine as the API (P-05 §10 #3)."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import can, require, row
from app.core.errors import Invalid, NotFound
from app.db import get_db
from app.models.platform import Approval, ArtifactSnapshot, User
from app.schemas import SnapshotRead
from app.platform import approvals, audit

router = APIRouter(prefix="/api/v1/approvals", tags=["approvals"])

SALES_ACTIONS = {"AP-QUO-SEND", "AP-DISC", "AP-DEL-COMMIT"}


def _actionable(db: Session, user: User, a: Approval) -> bool:
    if a.status != "pending" or user.id in {a.requested_by, a.requested_for_user}:
        return False
    ok, _ = approvals._user_can_act(db, user, a.required_roles[a.stage])
    return ok


def _view(db: Session, user: User, a: Approval, full: bool = False) -> dict:
    out = row(a, None if full else {"package"})
    out["actionable"] = _actionable(db, user, a)
    out["current_stage_roles"] = a.required_roles[a.stage] if a.stage < len(a.required_roles) else []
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
    a = approvals.decide(db, aid, user, body.decision, body.reason, body.artifact_hash,
                         ip=request.client.host if request.client else None, auth_method="password+session")
    db.commit()
    return _view(db, user, a, full=True)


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
