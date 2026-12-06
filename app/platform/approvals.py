"""Approval engine (P-04). Agents may request approvals; only authorised humans decide.

* Bound to artifact id + version + SHA-256 of the exact content; any edit changes the hash and
  invalidates the approval (decision returns 409; execution refuses).
* Bands from policy; sequential stages for B3 where configured.
* Self-approval refused; delegation honoured; expiry = min(7 days, artifact validity).
* The administrator (platform_admin) may decide any stage of any approval, whatever roles the matrix names, also on
  its own requests and at several stages in turn (ADR-025, project-owner decision). Each stage is still an explicit,
  separately audited decision recorded as the administrator (basis "admin"); nothing is approved automatically.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import Conflict, Forbidden, Invalid, NotFound
from app.core.logging import current_trace_id
from app.core.money import D
from app.core.security import ADMIN_ROLE, is_admin
from app.core.timeutil import aware, now
from app.models.platform import Approval, ArtifactSnapshot, User
from app.platform import audit, events, notifications, policies
from app.platform.ids import next_id

HashResolver = Callable[[Session, str], tuple[int, str]]
ARTIFACT_HASHERS: dict[str, HashResolver] = {}
SNAPSHOTTERS: dict[str, tuple[Callable[[Session, Any], dict], type]] = {}  # artifact_type -> (payload fn, model)
ON_DECIDED: dict[str, list[Callable[[Session, Approval], None]]] = {}
# Business revalidation at decision time (e.g. SQ-0: the selected supplier quotation still needs no review). A hook raises
# Conflict to refuse an approve decision; it never changes the approval or the artifact.
BEFORE_APPROVE: dict[str, list[Callable[[Session, Approval], None]]] = {}
PACKAGE_SECTIONS = [
    "1_request", "2_artifact", "3_amounts", "4_policy_checks", "5_evidence", "6_gaps_and_risks",
    "7_alternatives", "8_recipients", "9_effect_of_approval", "10_audit",
]


def content_hash(payload: Any) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


def register_snapshot(artifact_type: str, model: type):
    """Register the function that builds an artifact's canonical payload (the dict whose content_hash is approved).
    approvals.create stores that payload as an immutable governance.artifact_snapshots row."""

    def deco(fn):
        SNAPSHOTTERS[artifact_type] = (fn, model)
        return fn

    return deco


def _snapshot(db: Session, artifact_type: str, artifact_id: str, version: int, artifact_hash: str, actor: str):
    """Persist the exact content being approved. Refuses when the hash passed in is not the hash of the artifact's
    current content (the approval would otherwise be bound to something nobody can see)."""
    if artifact_type not in SNAPSHOTTERS:
        return None
    fn, model = SNAPSHOTTERS[artifact_type]
    obj = db.get(model, artifact_id)
    if obj is None:
        raise Invalid(f"{artifact_type} {artifact_id} not found", code="APPROVAL_INVALID")
    payload = json.loads(json.dumps(fn(db, obj), sort_keys=True, default=str))
    if content_hash(payload) != artifact_hash:
        raise Invalid(f"approval hash does not match the current content of {artifact_type} {artifact_id}",
                      code="APPROVAL_STALE")
    snap = db.execute(select(ArtifactSnapshot).where(
        ArtifactSnapshot.artifact_type == artifact_type, ArtifactSnapshot.artifact_id == artifact_id,
        ArtifactSnapshot.content_hash == artifact_hash)).scalar_one_or_none()
    if snap is None:
        snap = ArtifactSnapshot(artifact_type=artifact_type, artifact_id=artifact_id, artifact_version=version,
                                content_hash=artifact_hash, payload=payload, created_by=actor, trace_id=current_trace_id())
        db.add(snap)
        db.flush()
    return snap


def register_hasher(artifact_type: str):
    def deco(fn: HashResolver) -> HashResolver:
        ARTIFACT_HASHERS[artifact_type] = fn
        return fn

    return deco


def before_approve(action: str):
    def deco(fn):
        BEFORE_APPROVE.setdefault(action, []).append(fn)
        return fn

    return deco


def on_decided(action: str):
    def deco(fn):
        ON_DECIDED.setdefault(action, []).append(fn)
        return fn

    return deco


def band_for(db: Session, amount: Decimal | None) -> str:
    b = policies.get(db, "approval_bands")
    if amount is None:
        return "B3"
    a = D(amount)
    if a <= D(b["B1_max"]):
        return "B1"
    if a <= D(b["B2_max"]):
        return "B2"
    return "B3"


def required_roles(db: Session, action: str, band: str | None) -> list[list[str]]:
    rule = policies.communication_rule(db, action)
    if rule is not None:  # communication approval: no amount band (implementation doc §19.11)
        return rule["roles"]
    matrix = policies.get(db, "approval_matrix")
    if action not in matrix or band not in matrix[action]:
        raise Invalid(f"no approver configured for {action} {band}", code="NO_APPROVER_FOR_BAND")
    return matrix[action][band]


def create(
    db: Session,
    *,
    action: str,
    artifact_type: str,
    artifact_id: str,
    artifact_version: int,
    artifact_hash: str,
    amount: Decimal | None,
    package: dict[str, Any],
    requested_by: str,
    requested_for_user: str | None = None,
    workflow_id: str | None = None,
    related: dict[str, Any] | None = None,
    valid_until: date | None = None,
    band_override: str | None = None,
) -> Approval:
    missing = [s for s in PACKAGE_SECTIONS if s not in package]
    if missing:
        raise Invalid(f"approval package incomplete: {missing}", code="APPROVAL_INVALID")
    # Supersede earlier pending approvals for the same artifact/action (edit -> re-approval).
    for old in db.execute(select(Approval).where(Approval.artifact_id == artifact_id, Approval.action == action,
                                                 Approval.status == "pending")).scalars():
        old.status = "cancelled"
        old.decisions = [*old.decisions, {"decision": "cancelled", "by": "system", "reason": "superseded",
                                          "at": now().isoformat()}]
    comm = policies.communication_rule(db, action) is not None
    band = None if comm else (band_override or band_for(db, amount))
    roles = required_roles(db, action, band)
    # S-5: which policy versions this requirement comes from, and how the band was found (amount / fixed by the caller)
    basis = "none" if comm else ("override" if band_override else ("amount" if amount is not None else "fixed"))
    stamp = {**policies.versions_of(db, _requirement_keys(comm, basis)), "band_basis": basis,
             "approval_expiry_days": policies.version_of(db, "approval_expiry_days")}
    days = int(policies.get(db, "approval_expiry_days")["days"])
    expires = now() + timedelta(days=days)
    if valid_until:
        vu = datetime.combine(valid_until, datetime.max.time()).replace(tzinfo=timezone.utc)
        expires = min(expires, vu)
    snap = _snapshot(db, artifact_type, artifact_id, artifact_version, artifact_hash, requested_by)
    apr = Approval(
        snapshot_id=snap.id if snap else None,
        id=next_id(db, "APR"), action=action, status="pending", band=band, amount=amount, artifact_type=artifact_type,
        artifact_id=artifact_id, artifact_version=artifact_version, artifact_hash=artifact_hash, package=package,
        required_roles=roles, stage=0, requested_by=requested_by, requested_for_user=requested_for_user,
        expires_at=expires, workflow_id=workflow_id, related=related or {}, trace_id=current_trace_id(),
        created_by=requested_by, policy_versions=stamp,
    )
    from app.platform import sla

    sla.start_approval(db, apr)  # WF-01 §2.4 approval SLA, for the actions the `sla` policy lists
    db.add(apr)
    db.flush()
    audit.record(db, requested_by, "approval.requested", "approval", apr.id,
                 {"action": action, "artifact": f"{artifact_type}:{artifact_id}@v{artifact_version}",
                  "hash": artifact_hash, "band": band, "amount": str(amount) if amount is not None else None})
    events.publish(db, "approval.pending", requested_by, dedupe_key=apr.id, entity=("approval", apr.id, None),
                   workflow_id=workflow_id, data={"action": action, "artifact_id": artifact_id, "band": band})
    for role in roles[0]:
        notifications.notify(db, role=role, kind="approval_pending", title=f"{action} {artifact_id} ({band or 'communication'}) awaiting approval",
                             link=f"/approvals/{apr.id}", dedupe_key=f"apr|{apr.id}|0|{role}")
    return apr


# ------------------------------------------------------------------ S-5: approvals follow the policy version in force
def _requirement_keys(comm: bool, basis: str) -> list[str]:
    if comm:
        return ["communication_approvals"]
    return ["approval_matrix", "approval_bands"] if basis == "amount" else ["approval_matrix"]


def _requirement(db: Session, apr: Approval) -> tuple[str | None, list[list[str]], dict[str, Any]]:
    """Band, approver roles and policy versions this approval needs under the policies in force now. A band fixed by
    the caller (override, or no amount) is kept; approvals from before versioning keep their band (it may have been
    an override, which was not recorded then)."""
    comm = policies.communication_rule(db, apr.action) is not None
    basis = "none" if comm else (apr.policy_versions or {}).get("band_basis") or "fixed"
    band = None if comm else (band_for(db, apr.amount) if basis == "amount" else apr.band)
    roles = required_roles(db, apr.action, band)
    return band, roles, {**policies.versions_of(db, _requirement_keys(comm, basis)), "band_basis": basis}


def _stale(db: Session, apr: Approval) -> bool:
    stamp = apr.policy_versions or {}
    comm = policies.communication_rule(db, apr.action) is not None
    keys = _requirement_keys(comm, "none" if comm else stamp.get("band_basis") or "fixed")
    return any(stamp.get(k) != policies.version_of(db, k) for k in keys)


def _current_round(decisions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Decisions made under the current requirement (after the last policy change re-derived it)."""
    idx = max((i for i, d in enumerate(decisions) if d.get("decision") == "policy_changed"), default=-1)
    return decisions[idx + 1:]


def rederive(db: Session, apr: Approval, actor: str, why: str) -> bool:
    """Re-check one pending approval against the policies in force. Same requirement: the new versions are stamped
    (revalidated). Different requirement: band/roles are replaced, earlier stage approvals no longer count (stage 0),
    the change is recorded in the decision history and audit, and approvers + requester are told. Never approves.
    Returns True when the requirement changed."""
    if apr.status != "pending":
        return False
    try:
        band, roles, stamp = _requirement(db, apr)
    except Invalid as exc:  # cannot happen with a validated matrix; never leave an approval nobody can decide
        apr.status = "cancelled"
        apr.decisions = [*apr.decisions, {"decision": "cancelled", "by": actor, "at": now().isoformat(),
                                          "reason": f"policy changed: {exc.detail}; request approval again"}]
        apr.row_version += 1
        audit.record(db, actor, "approval.cancelled_by_policy", "approval", apr.id, {"why": why, "error": exc.detail})
        return True
    new_stamp = {**(apr.policy_versions or {}), **stamp}
    if band == apr.band and roles == apr.required_roles:
        if new_stamp != (apr.policy_versions or {}):
            apr.policy_versions = new_stamp
            audit.record(db, actor, "approval.revalidated", "approval", apr.id, {"why": why, "policy_versions": new_stamp})
        return False
    old = {"band": apr.band, "required_roles": apr.required_roles, "stage": apr.stage,
           "policy_versions": apr.policy_versions or {}}
    apr.band, apr.required_roles, apr.stage, apr.policy_versions = band, roles, 0, new_stamp
    apr.decisions = [*apr.decisions, {"decision": "policy_changed", "by": actor, "at": now().isoformat(), "reason": why,
                                      "old": {"band": old["band"], "required_roles": old["required_roles"]},
                                      "new": {"band": band, "required_roles": roles}}]
    apr.row_version += 1
    apr.updated_by = actor
    audit.record(db, actor, "approval.requirement_changed", "approval", apr.id,
                 {"why": why, "old": old, "new": {"band": band, "required_roles": roles, "policy_versions": new_stamp}})
    title = f"{apr.action} {apr.artifact_id}: approval policy changed, decision needed under the new policy"
    for role in roles[0]:
        notifications.notify(db, role=role, kind="approval_pending", title=title, link=f"/approvals/{apr.id}",
                             dedupe_key=f"aprpol|{apr.id}|{apr.row_version}|{role}")
    if apr.requested_for_user:
        notifications.notify(db, user_id=apr.requested_for_user, kind="approval_policy_changed", title=title,
                             link=f"/approvals/{apr.id}", dedupe_key=f"aprpol|{apr.id}|{apr.row_version}|owner")
    return True


def revalidate_pending(db: Session, actor: str, why: str) -> dict[str, int]:
    """Called in the same transaction that applies an approval policy version (put / JOB-14)."""
    out = {"revalidated": 0, "requirement_changed": 0}
    for apr in db.execute(select(Approval).where(Approval.status == "pending").order_by(Approval.id)
                          .with_for_update()).scalars().all():
        out["requirement_changed" if rederive(db, apr, actor, why) else "revalidated"] += 1
    db.flush()
    return out


def _user_can_act(db: Session, user: User, roles: list[str]) -> tuple[bool, str | None]:
    if set(user.roles) & set(roles) or is_admin(user.roles):  # ADR-025: the administrator acts at every stage
        return True, None
    # Delegation: someone holding the role delegated to this user and the delegation is current.
    for u in db.execute(select(User).where(User.delegate_to == user.id)).scalars():
        if set(u.roles) & set(roles) and u.delegate_until and aware(u.delegate_until) > now():
            return True, u.id
    return False, None


def can_decide(db: Session, user: User, apr: Approval) -> bool:
    """Same rule as decide() (without the hash check): used by the inbox to show only actionable approvals."""
    if apr.status != "pending" or apr.stage >= len(apr.required_roles):
        return False
    if is_admin(user.roles):  # ADR-025: every stage, also on the administrator's own requests
        return True
    is_requester = user.id in {apr.requested_by, apr.requested_for_user}
    right = policies.requester_may_approve(db, apr.action)
    if is_requester and not right:
        return False
    if any(d.get("by") == user.id and d.get("decision") == "approve" for d in _current_round(apr.decisions)):
        return False
    ok, _ = _user_can_act(db, user, apr.required_roles[apr.stage])
    return ok or (is_requester and right)


def _acting_roles(db: Session, user: User, delegator: str | None, stage_roles: list[str]) -> list[str]:
    """The band role(s) the decision is made under: the approver's own, or the delegating user's. An administrator
    without a band role decides as platform_admin (ADR-025)."""
    holder = db.get(User, delegator) if delegator else user
    roles = sorted(set(holder.roles if holder else []) & set(stage_roles))
    return roles or ([ADMIN_ROLE] if holder and is_admin(holder.roles) else [])


def current_hash(db: Session, apr: Approval) -> tuple[int, str]:
    resolver = ARTIFACT_HASHERS.get(apr.artifact_type)
    if resolver is None:
        raise Invalid(f"no hasher for {apr.artifact_type}", code="APPROVAL_INVALID")
    return resolver(db, apr.artifact_id)


def expire(db: Session, apr: Approval, reason: str | None = None) -> bool:
    """Expire a pending approval (system decision, audited). Returns False if it was no longer pending."""
    if apr.status != "pending":
        return False
    apr.status = "expired"
    apr.decisions = [*apr.decisions, {"decision": "expired", "by": "system", "at": now().isoformat(),
                                      **({"reason": reason} if reason else {})}]
    audit.record(db, "system", "approval.expired", "approval", apr.id, {"reason": reason} if reason else {})
    return True


def expire_if_due(db: Session, apr: Approval) -> bool:
    if apr.status == "pending" and apr.expires_at and aware(apr.expires_at) < now():
        return expire(db, apr)
    return False


def decide(db: Session, approval_id: str, user: User, decision: str, reason: str | None, artifact_hash: str,
           ip: str | None = None, auth_method: str = "password") -> Approval:
    if decision not in {"approve", "reject", "request_changes"}:
        raise Invalid("decision must be approve|reject|request_changes")
    # Row lock: two approvers deciding at the same moment are serialised; the second sees the first's decision.
    apr = db.execute(
        select(Approval).where(Approval.id == approval_id).with_for_update().execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if apr is None:
        raise NotFound("approval not found")
    if expire_if_due(db, apr):
        db.flush()
        raise Conflict("approval expired", code="APPROVAL_EXPIRED")
    if apr.status != "pending":
        raise Conflict(f"approval is {apr.status}", code="APPROVAL_NOT_PENDING")
    # S-5: never decide under a policy version the requirement was not derived from (§19.12: role at decision time).
    if _stale(db, apr) and rederive(db, apr, "system", "approval policy changed before this decision"):
        db.flush()
        raise Conflict("the approval policy changed; this approval now needs "
                       f"{' then '.join('/'.join(st) for st in apr.required_roles)}. Reload and decide again",
                       code="POLICY_CHANGED")
    if decision != "approve" and not (reason or "").strip():
        raise Invalid("reason is required to reject or request changes", code="REASON_REQUIRED")
    # P-04 §5.2: no self-approval, except where the matrix row explicitly lets the requester approve (requester_may_approve).
    # Then the requester (or the person the request was made for) may approve even without the band role; nobody
    # else gains anything from the flag. The administrator is exempt (ADR-025, project-owner decision 06-Dec-2026): it
    # decides any stage, also of its own requests; every stage is still a separate, explicit, audited decision.
    is_requester = user.id == apr.requested_by or user.id == apr.requested_for_user
    requester_right = policies.requester_may_approve(db, apr.action)
    admin = is_admin(user.roles)
    if is_requester and not requester_right and not admin:
        raise Forbidden("self-approval is not allowed (P-04)", code="SELF_APPROVAL")
    stage_roles = apr.required_roles[apr.stage]
    allowed, delegator = _user_can_act(db, user, stage_roles)
    if allowed:
        acting_roles = _acting_roles(db, user, delegator, stage_roles)
        basis = "delegation" if delegator else ("role" if set(user.roles) & set(stage_roles) else "admin")
    elif is_requester and requester_right:
        allowed, basis, acting_roles = True, "requester", sorted(user.roles)
    if not allowed:
        raise Forbidden(f"requires one of {stage_roles}", code="NOT_APPROVER")
    if not admin and any(d.get("by") == user.id and d.get("decision") == "approve" for d in _current_round(apr.decisions)):
        raise Forbidden("same person cannot approve two stages", code="SELF_APPROVAL")
    # Hash binding: the decision must reference the exact content, and content must be unchanged.
    version, live_hash = current_hash(db, apr)
    if artifact_hash != apr.artifact_hash or live_hash != apr.artifact_hash or version != apr.artifact_version:
        raise Conflict("artifact changed since approval was requested; re-approval required",
                       code="ARTIFACT_CHANGED", extra={"approval_hash": apr.artifact_hash, "current_hash": live_hash})
    if decision == "approve":
        for fn in BEFORE_APPROVE.get(apr.action, []):
            fn(db, apr)
    rec = {"decision": decision, "by": user.id, "on_behalf_of": delegator, "reason": reason, "at": now().isoformat(),
           "stage": apr.stage, "ip": ip, "auth_method": auth_method, "artifact_hash": artifact_hash,
           "roles": acting_roles, "basis": basis, "requester_approval": is_requester,
           "policy_versions": apr.policy_versions or {}}
    apr.decisions = [*apr.decisions, rec]
    if decision == "approve" and apr.stage + 1 < len(apr.required_roles):
        apr.stage += 1
        for role in apr.required_roles[apr.stage]:
            notifications.notify(db, role=role, kind="approval_pending", title=f"{apr.action} {apr.artifact_id} stage {apr.stage + 1}",
                                 link=f"/approvals/{apr.id}", dedupe_key=f"apr|{apr.id}|{apr.stage}|{role}")
    else:
        apr.status = {"approve": "approved", "reject": "rejected", "request_changes": "changes_requested"}[decision]
        apr.decided_at = now()
    apr.row_version += 1
    apr.updated_by = user.id
    audit.record(db, user.id, f"approval.{decision}", "approval", apr.id,
                 {"action": apr.action, "artifact": f"{apr.artifact_type}:{apr.artifact_id}@v{apr.artifact_version}",
                  "hash": apr.artifact_hash, "reason": reason, "on_behalf_of": delegator, "stage": rec["stage"],
                  "roles": acting_roles, "basis": basis, "requester_approval": is_requester,
                  "status": {"from": "pending", "to": apr.status}, "stage_after": apr.stage},
                 ip=ip)
    db.flush()
    if apr.status != "pending":
        for fn in ON_DECIDED.get(apr.action, []):
            fn(db, apr)
        if apr.workflow_id:
            from app.platform import workflow

            workflow.on_approval_decided(db, apr)
    return apr


def verify_for_execution(db: Session, approval_id: str | None, action: str, artifact_id: str) -> Approval:
    from app.core.errors import ToolError

    if not approval_id:
        raise ToolError("no approval on record", code="APPROVAL_INVALID", status=409)
    apr = db.get(Approval, approval_id)
    if apr is None or apr.action != action or apr.artifact_id != artifact_id:
        raise ToolError("approval does not match this action/artifact", code="APPROVAL_INVALID", status=409)
    if apr.status != "approved":
        raise ToolError(f"approval is {apr.status}", code="APPROVAL_INVALID", status=409)
    if apr.expires_at and aware(apr.expires_at) < now():
        raise ToolError("approval expired", code="APPROVAL_INVALID", status=409)
    version, live_hash = current_hash(db, apr)
    if live_hash != apr.artifact_hash or version != apr.artifact_version:
        raise ToolError("artifact changed after approval", code="APPROVAL_INVALID", status=409)
    return apr
