"""Policy store with documented defaults (AS-03 bands, AS-04 validity, AS-06 weights, OQ defaults).

Values are configuration, edited through API-72. Every change is an append-only version with a reason and an effective
time (S-5). Approval and financial keys (FINANCIAL) need policies.financial_write and a sign-off reference; the rest
need policies.write. Defaults are DEMO values (see docs/implementation/open-questions.md) and must be signed off before
production (CK-BA-01).
"""
from __future__ import annotations

import copy
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import Forbidden, Invalid
from app.core.timeutil import aware, now
from app.models.platform import Policy, PolicyVersion, User
from app.platform import audit

DEFAULTS: dict[str, dict[str, Any]] = {
    "approval_bands": {
        "value": {"B1_max": "25000", "B2_max": "1000000"},
        "description": "AS-03 demo bands in INR (grand total incl. GST)",
    },
    "approval_matrix": {
        "value": {
            "AP-QUO-SEND": {"B1": [["sales_exec", "sales_head"]], "B2": [["sales_head"]], "B3": [["management"]]},
            "AP-DISC": {"B1": [["sales_head"]], "B2": [["sales_head"]], "B3": [["management"]]},
            "AP-DEL-COMMIT": {"B1": [["sales_head"]], "B2": [["sales_head"]], "B3": [["management"]]},
            "AP-RFQ-SEND": {"B1": [["purchase_exec", "purchase_manager"]], "B2": [["purchase_manager"]], "B3": [["purchase_manager"]]},
            "AP-SUP-SELECT": {"B1": [["purchase_manager"]], "B2": [["purchase_manager"]], "B3": [["purchase_manager"], ["finance"]]},
            "AP-PO-ISSUE": {"B1": [["purchase_exec", "purchase_manager"]], "B2": [["purchase_manager"]], "B3": [["purchase_manager"], ["finance"]]},
        },
        "description": "P-04 §5.1 roles per band; inner list = any of these roles; outer list = sequential stages; "
                       "requester_may_approve (P-04 §5.2) only where set to true",
    },
    # Implementation doc §19.11: "Customer follow-ups, clarifications, supplier reminders: L2 draft -> L3 send unless a
    # written L4 policy row allows; approver per matrix". These are communications, not commitments: no amount, so no
    # financial band (B1-B3) applies. Each row: roles (stages, like the matrix) and requester_may_approve (P-04 §5.2).
    "communication_approvals": {
        "value": {
            # S-2: AG-02 §7.4 "Salesperson approves send" -> the owning salesperson (requester right) or the Sales Head
            "AP-FUP-SEND": {"roles": [["sales_head"]], "requester_may_approve": True},
            # S-3: purchase executive or manager; whoever edits a message may not approve it (ASSUMPTION A-S3-1)
            "AP-SUP-FUP-SEND": {"roles": [["purchase_exec", "purchase_manager"]], "requester_may_approve": False},
        },
        "description": "Approval of outbound communications (S-2, S-3, ADR-017). Not tied to amount bands; "
                       "an automatic send would need a written L4 row here (P-04 §3)",
    },
    "approval_expiry_days": {"value": {"days": 7}, "description": "Approval expiry (shorter of this and quote validity)"},
    "quotation": {
        "value": {"validity_days": 15, "min_margin_pct": "18", "gst_pct": "18",
                  "payment_terms": "30 days from invoice", "delivery_terms": "DAP customer site",
                  "followup_offsets_bd": [3, 7], "followups_need_approval": True},
        "description": "SA-BR-03 validity (AS-04), margin policy floor. Follow-up sends always need AP-FUP-SEND (S-2); "
                       "followups_need_approval is kept for compatibility and cannot turn that off",
    },
    "procurement": {
        "value": {"rfq_send_requires_approval": True, "rfq_response_days": 3, "price_stale_days": 60,
                  "footing_tolerance_inr": "1", "otd_alert_pct": "85", "auto_include_unapproved": False,
                  "po_requires_confirmed_demand": True},
        "description": "OQ-10 RFQ approval always; OQ-12 PO only after order.confirmed; PR-BR-09 tolerance",
    },
    "scoring_weights": {
        "value": {"price": 30, "delivery": 20, "quality": 20, "spec": 15, "reliability": 10, "payment": 5},
        "description": "AS-06 weighted model; must sum to 100 and price < 100 (PR-BR-02)",
    },
    "send_window": {"value": {"enforce": False, "days": "Mon-Sat", "start": 9, "end": 19},
                    "description": "OQ-17 customer/supplier send window (IST); enforcement off in demo"},
    # Stage 2 SLA (review M-01). Segment values are the WF-01 §2.4 defaults (DOCUMENTED). "4 business hours" needs a
    # working-hours calendar, which no source defines (P-01 §11 "plant calendar (shifts, holidays)"; AS-16 gives the
    # days only): business_calendar stays null (= measured in elapsed time, labelled so) until Operations records one
    # (A-S2-SLA-1). Approval SLA applies to the WF-01 approval actions only (A-S2-SLA-2). Supervisor = agent business
    # owner per P-01 §10 (A-S2-SLA-3).
    "sla": {"value": {
        "segments": {
            "enquiry_structured": {"minutes": 15, "business_hours": False},
            "quote_pack": {"minutes": 240, "business_hours": True},
            "approval": {"minutes": 240, "business_hours": True},
            "send_after_approval": {"minutes": 15, "business_hours": False},
        },
        "approval_actions": ["AP-QUO-SEND", "AP-DISC", "AP-DEL-COMMIT"],
        "business_calendar": None,
        "supervisor_roles": {"AG-02": "sales_head", "AG-04": "purchase_manager"},
    }, "description": "WF-01 §2.4 SLA defaults; working-hours calendar not documented (A-S2-SLA-1), so business-hour "
                      "SLAs run on elapsed time until one is set"},
    "llm_budget": {"value": {"daily_inr": "2000"}, "description": "Daily LLM spend cap"},
    # Standalone master data (owner authorisation 05-Dec-2026, no ERP). In standalone mode (pilot/production) business data
    # older than these limits is treated as unavailable: stock not counted within N days gives no availability, an FX
    # rate older than N days is not used, credit information not verified by Finance within N days blocks the send
    # approval. PROPOSED defaults; Finance/Management set the values (financial policy, signed off).
    "master_data": {"value": {"stock_max_age_days": 7, "fx_max_age_days": 7, "credit_max_age_days": 30},
                    "description": "Standalone master data: maximum age of stock counts, FX rates and verified customer credit "
                                   "before they count as unavailable (PROPOSED defaults; owner to confirm)"},
    "fault_injection": {"value": {"mail_send_fail": 0, "peer_unavailable": []},
                        "description": "DEV ONLY: simulate adapter failures; ignored in production"},
}


# S-5 (review finding F-03; P-04 §5.1 "to be signed by Finance", "controlled configuration table"; UI-PL-06 "matrix
# changes require sponsor sign-off recorded"): approval authority and commercial rules. A technical administrator does
# not get these by holding policies.write; they need policies.financial_write (ASSUMPTION A-S5-1: Finance, Management)
# and a recorded sign-off reference. Agents and system actors can never change them through put().
FINANCIAL = frozenset({"approval_bands", "approval_matrix", "communication_approvals", "approval_expiry_days", "quotation",
                       "scoring_weights", "master_data"})
# Policies an approval requirement (band, approver roles) is derived from: a change re-derives pending approvals.
# (approval_expiry_days is stamped on each approval for evidence but does not move an existing expiry.)
APPROVAL_KEYS = ("approval_bands", "approval_matrix", "communication_approvals")
# Development tooling, not business policy: unversioned, no reason needed, refused outside development (API).
UNVERSIONED = frozenset({"fault_injection"})
MAX_REASON = 2000
BACKDATE_TOLERANCE = timedelta(minutes=2)


def get(db: Session, key: str) -> dict[str, Any]:
    row = db.get(Policy, key)
    if row is not None:
        return copy.deepcopy(row.value)
    return copy.deepcopy(DEFAULTS[key]["value"])


def version_of(db: Session, key: str) -> int:
    """The effective version number of a policy (0 if it was never stored: the code default applies)."""
    row = db.get(Policy, key)
    return row.version if row is not None else 0


def versions_of(db: Session, keys: tuple[str, ...] | list[str]) -> dict[str, int]:
    return {k: version_of(db, k) for k in keys}


def is_financial(key: str) -> bool:
    return key in FINANCIAL


def put(db: Session, key: str, value: dict[str, Any], actor: str, *, reason: str | None = None,
        sign_off_ref: str | None = None, effective_from: datetime | None = None) -> PolicyVersion | Policy:
    """Write a new policy version (validated, append-only, audited) and apply it if it is effective now.

    A future `effective_from` schedules it; JOB-14 activates it. The newest version that is due always wins, so a
    scheduled change is withdrawn by writing a newer version. Financial keys need a human user (never an agent or
    the system) plus a sign-off reference; the API also checks policies.financial_write."""
    validate(key, value)
    if key in UNVERSIONED:
        return _put_unversioned(db, key, value, actor)
    reason = (reason or "").strip()
    if not reason:
        raise Invalid("a reason is required for every policy change (UI-PL-06)", code="REASON_REQUIRED")
    if len(reason) > MAX_REASON:
        raise Invalid(f"reason max {MAX_REASON} characters", code="VALIDATION_FAILED")
    if key in FINANCIAL:
        if db.get(User, actor) is None:
            raise Forbidden("approval and financial policies can only be changed by an authorised person, never by an "
                            "agent or the system", code="POLICY_AUTHORITY")
        if not (sign_off_ref or "").strip():
            raise Invalid("record the sponsor / Finance sign-off reference for this change (P-04 §5.1, P-08 §10)",
                          code="SIGN_OFF_REQUIRED")
    eff = effective_from or now()
    if eff.tzinfo is None:
        raise Invalid("effective_from must include a time zone", code="VALIDATION_FAILED")
    if eff < now() - BACKDATE_TOLERANCE:
        raise Invalid("effective_from cannot be in the past (history is not rewritten)", code="EFFECTIVE_IN_PAST")
    return _write_version(db, key, value, actor, reason, (sign_off_ref or "").strip() or None, eff)


def _put_unversioned(db: Session, key: str, value: dict[str, Any], actor: str) -> Policy:
    row = db.get(Policy, key)
    old = row.value if row else None
    if row is None:
        row = Policy(key=key, value=value, description=DEFAULTS.get(key, {}).get("description"), created_by=actor,
                     effective_from=now())
        db.add(row)
    else:
        row.value = value
        row.row_version += 1
        row.updated_by = actor
    audit.record(db, actor, "policy.update", "policy", key, {"old": old, "new": value})
    db.flush()
    return row


def _locked_row(db: Session, key: str) -> Policy:
    row = db.execute(select(Policy).where(Policy.key == key).with_for_update()
                     .execution_options(populate_existing=True)).scalar_one_or_none()
    if row is None:  # never seeded: store the code default as version 1 first, so history starts from a known value
        row = Policy(key=key, value=copy.deepcopy(DEFAULTS[key]["value"]), description=DEFAULTS[key]["description"],
                     version=1, effective_from=now(), created_by="system")
        db.add(row)
        db.add(PolicyVersion(key=key, version=1, value=row.value, effective_from=row.effective_from,
                             reason="system default (seed)", created_by="system"))
        db.flush()
    return row


def _write_version(db: Session, key: str, value: dict[str, Any], actor: str, reason: str, sign_off_ref: str | None,
                   eff: datetime) -> PolicyVersion:
    row = _locked_row(db, key)  # serialises concurrent writers of the same key
    last = db.execute(select(func.max(PolicyVersion.version)).where(PolicyVersion.key == key)).scalar_one() or 0
    pv = PolicyVersion(key=key, version=last + 1, value=copy.deepcopy(value), effective_from=eff, reason=reason,
                       sign_off_ref=sign_off_ref, created_by=actor)
    db.add(pv)
    db.flush()
    if eff <= now():
        _apply(db, row, pv, actor, "policy.update")
    else:
        audit.record(db, actor, "policy.scheduled", "policy", key,
                     {"version": pv.version, "effective_from": eff.isoformat(), "current_version": row.version,
                      "old": row.value, "new": pv.value, "reason": reason, "sign_off_ref": sign_off_ref})
    return pv


def _apply(db: Session, row: Policy, pv: PolicyVersion, actor: str, action: str) -> None:
    old_value, old_version = row.value, row.version
    row.value, row.version, row.effective_from = copy.deepcopy(pv.value), pv.version, pv.effective_from
    row.row_version += 1
    row.updated_by = actor
    audit.record(db, actor, action, "policy", row.key,
                 {"old": old_value, "new": pv.value, "old_version": old_version, "version": pv.version,
                  "effective_from": pv.effective_from.isoformat(), "reason": pv.reason,
                  "sign_off_ref": pv.sign_off_ref, "changed_by": pv.created_by})
    db.flush()
    if row.key in APPROVAL_KEYS:
        from app.platform import approvals

        approvals.revalidate_pending(db, actor, f"{row.key} v{old_version} -> v{pv.version}")


def activate_due(db: Session) -> list[str]:
    """JOB-14: apply scheduled versions whose time has come (the newest due version per key). Idempotent."""
    done = []
    for row in db.execute(select(Policy).order_by(Policy.key)).scalars().all():
        pv = db.execute(select(PolicyVersion).where(PolicyVersion.key == row.key, PolicyVersion.version > row.version,
                                                    PolicyVersion.effective_from <= now())
                        .order_by(PolicyVersion.version.desc()).limit(1)).scalar_one_or_none()
        if pv is not None:
            locked = _locked_row(db, row.key)
            if pv.version > locked.version:
                _apply(db, locked, pv, "system", "policy.activated")
                done.append(f"{row.key} v{pv.version}")
    return done


def history(db: Session, key: str) -> list[dict[str, Any]]:
    """Every version, newest first, with the value it replaced and its state (active / superseded / scheduled)."""
    row = db.get(Policy, key)
    current = row.version if row else 0
    pvs = db.execute(select(PolicyVersion).where(PolicyVersion.key == key).order_by(PolicyVersion.version)).scalars().all()
    out, prev = [], None
    for pv in pvs:
        if pv.version == current:
            state = "active"
        elif pv.version > current and aware(pv.effective_from) > now():
            state = "scheduled"
        elif pv.version > current:
            state = "due"  # waiting for JOB-14 (or superseded before it ran)
        else:
            state = "superseded"
        out.append({"key": key, "version": pv.version, "value": pv.value, "previous_value": prev,
                    "effective_from": pv.effective_from, "reason": pv.reason, "sign_off_ref": pv.sign_off_ref,
                    "created_by": pv.created_by, "created_at": pv.created_at, "state": state})
        prev = pv.value
    return list(reversed(out))


# ------------------------------------------------------------------------------------------------ validation
def _err(key: str, msg: str) -> Invalid:
    return Invalid(f"{key}: {msg}", code="POLICY_INVALID")


def _dec(key: str, v: Any, name: str) -> Decimal:
    try:
        d = Decimal(str(v))
    except (InvalidOperation, ValueError):
        raise _err(key, f"{name} must be a number") from None
    if not d.is_finite():
        raise _err(key, f"{name} must be a finite number")
    return d


def _int(key: str, v: Any, name: str, lo: int, hi: int) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise _err(key, f"{name} must be a whole number from {lo} to {hi}")
    return v


def _bool(key: str, v: Any, name: str) -> bool:
    if not isinstance(v, bool):
        raise _err(key, f"{name} must be true or false")
    return v


def _same_keys(key: str, value: dict[str, Any]) -> None:
    expected = set(DEFAULTS[key]["value"])
    if set(value) != expected:
        missing, extra = sorted(expected - set(value)), sorted(set(value) - expected)
        raise _err(key, f"fields must be exactly {sorted(expected)} (missing {missing}, unknown {extra})")


def _stages(key: str, where: str, stages: Any) -> None:
    from app.core.security import ROLES

    if not isinstance(stages, list) or not stages:
        raise _err(key, f"{where}: needs at least one approval stage")
    for st in stages:
        if not isinstance(st, list) or not st:
            raise _err(key, f"{where}: every stage needs at least one role")
        unknown = [r for r in st if r not in ROLES]
        if unknown:
            raise _err(key, f"{where}: unknown role(s) {unknown}")
        # platform_admin may decide every stage anyway (ADR-025), so naming it here is allowed but not needed.
        if "agent_operator" in st or "auditor" in st:
            raise _err(key, f"{where}: technical and audit roles cannot approve business actions")


def validate(key: str, value: dict[str, Any]) -> None:
    """Deterministic shape and range checks per policy. Unknown keys and fields are refused."""
    if key not in DEFAULTS:
        raise Invalid("unknown policy", code="NOT_FOUND")
    if not isinstance(value, dict):
        raise _err(key, "value must be an object")
    if key == "approval_bands":
        _same_keys(key, value)
        b1, b2 = _dec(key, value["B1_max"], "B1_max"), _dec(key, value["B2_max"], "B2_max")
        if b1 <= 0 or b2 <= 0:
            raise _err(key, "band limits must be greater than zero")
        if b1 >= b2:
            raise _err(key, "B1_max must be below B2_max (bands may not overlap)")
    elif key == "approval_matrix":
        missing = sorted(set(DEFAULTS[key]["value"]) - set(value))
        if missing:
            raise _err(key, f"every financial approval action needs a row; missing {missing}")
        extra = sorted(set(value) - set(DEFAULTS[key]["value"]))
        if extra:
            raise _err(key, f"unknown or non-financial action(s) {extra} (communications live in communication_approvals)")
        for action, row in value.items():
            if not isinstance(row, dict) or not {"B1", "B2", "B3"} <= set(row) or set(row) - {"B1", "B2", "B3", "requester_may_approve"}:
                raise _err(key, f"{action}: needs B1, B2 and B3 (and optionally requester_may_approve)")
            for band in ("B1", "B2", "B3"):
                _stages(key, f"{action} {band}", row[band])
            if "requester_may_approve" in row:
                _bool(key, row["requester_may_approve"], f"{action} requester_may_approve")
    elif key == "communication_approvals":
        _same_keys(key, value)
        for action, row in value.items():
            if not isinstance(row, dict) or set(row) != {"roles", "requester_may_approve"}:
                raise _err(key, f"{action}: needs exactly roles and requester_may_approve")
            _stages(key, action, row["roles"])
            _bool(key, row["requester_may_approve"], f"{action} requester_may_approve")
    elif key == "approval_expiry_days":
        _same_keys(key, value)
        _int(key, value["days"], "days", 1, 30)
    elif key == "quotation":
        _same_keys(key, value)
        _int(key, value["validity_days"], "validity_days", 1, 365)
        m = _dec(key, value["min_margin_pct"], "min_margin_pct")
        if not Decimal("0") <= m < Decimal("100"):
            raise _err(key, "min_margin_pct must be from 0 to below 100")
        g = _dec(key, value["gst_pct"], "gst_pct")
        if not Decimal("0") <= g <= Decimal("100"):
            raise _err(key, "gst_pct must be from 0 to 100")
        for f in ("payment_terms", "delivery_terms"):
            if not isinstance(value[f], str) or not value[f].strip():
                raise _err(key, f"{f} is required")
        offs = value["followup_offsets_bd"]
        if not isinstance(offs, list) or not offs or any(isinstance(o, bool) or not isinstance(o, int) or o < 1 for o in offs) \
                or offs != sorted(set(offs)):
            raise _err(key, "followup_offsets_bd must be increasing whole business days, at least 1")
        if value["followups_need_approval"] is not True:
            raise _err(key, "follow-up sends always need approval (S-2); followups_need_approval cannot be false")
    elif key == "procurement":
        _same_keys(key, value)
        if value["rfq_send_requires_approval"] is not True:
            raise _err(key, "RFQ sends always need approval (OQ-10); rfq_send_requires_approval cannot be false")
        for f in ("auto_include_unapproved", "po_requires_confirmed_demand"):
            _bool(key, value[f], f)
        _int(key, value["rfq_response_days"], "rfq_response_days", 1, 60)
        _int(key, value["price_stale_days"], "price_stale_days", 1, 3650)
        if _dec(key, value["footing_tolerance_inr"], "footing_tolerance_inr") < 0:
            raise _err(key, "footing_tolerance_inr cannot be negative")
        if not Decimal("0") <= _dec(key, value["otd_alert_pct"], "otd_alert_pct") <= Decimal("100"):
            raise _err(key, "otd_alert_pct must be from 0 to 100")
    elif key == "scoring_weights":
        validate_weights(value)
    elif key == "send_window":
        _same_keys(key, value)
        _bool(key, value["enforce"], "enforce")
        if value["days"] not in {"Mon-Fri", "Mon-Sat", "Mon-Sun"}:
            raise _err(key, "days must be Mon-Fri, Mon-Sat or Mon-Sun")
        start, end = _int(key, value["start"], "start", 0, 23), _int(key, value["end"], "end", 1, 24)
        if start >= end:
            raise _err(key, "start must be before end")
    elif key == "sla":
        _validate_sla(key, value)
    elif key == "llm_budget":
        _same_keys(key, value)
        if _dec(key, value["daily_inr"], "daily_inr") < 0:
            raise _err(key, "daily_inr cannot be negative")
    elif key == "master_data":
        _same_keys(key, value)
        for name in ("stock_max_age_days", "fx_max_age_days", "credit_max_age_days"):
            _int(key, value[name], name, 1, 366)
    elif key == "fault_injection":
        _same_keys(key, value)
        _int(key, value["mail_send_fail"], "mail_send_fail", 0, 1000)
        if not isinstance(value["peer_unavailable"], list) or not all(isinstance(x, str) for x in value["peer_unavailable"]):
            raise _err(key, "peer_unavailable must be a list of capability names")


SLA_SEGMENTS = ("enquiry_structured", "quote_pack", "approval", "send_after_approval")


def _validate_sla(key: str, value: dict[str, Any]) -> None:
    _same_keys(key, value)
    seg = value["segments"]
    if not isinstance(seg, dict) or set(seg) != set(SLA_SEGMENTS):
        raise _err(key, f"segments must be exactly {', '.join(SLA_SEGMENTS)}")
    for name, v in seg.items():
        if not isinstance(v, dict) or set(v) != {"minutes", "business_hours"}:
            raise _err(key, f"segments.{name} needs minutes and business_hours")
        _int(key, v["minutes"], f"segments.{name}.minutes", 1, 30 * 24 * 60)
        _bool(key, v["business_hours"], f"segments.{name}.business_hours")
    acts = value["approval_actions"]
    known = set(DEFAULTS["approval_matrix"]["value"])
    if not isinstance(acts, list) or not all(isinstance(a, str) and a in known for a in acts) or len(set(acts)) != len(acts):
        raise _err(key, f"approval_actions must be distinct approval actions from: {', '.join(sorted(known))}")
    cal = value["business_calendar"]
    if cal is not None:
        if not isinstance(cal, dict) or set(cal) != {"days", "start", "end"}:
            raise _err(key, "business_calendar must be null or {days, start, end}")
        if cal["days"] not in {"Mon-Fri", "Mon-Sat", "Mon-Sun"}:
            raise _err(key, "business_calendar.days must be Mon-Fri, Mon-Sat or Mon-Sun")
        start, end = _int(key, cal["start"], "business_calendar.start", 0, 23), _int(key, cal["end"], "business_calendar.end", 1, 24)
        if start >= end:
            raise _err(key, "business_calendar.start must be before end")
    sup = value["supervisor_roles"]
    from app.core.security import ROLES

    non_business = {"agent_operator", "platform_admin", "auditor"}
    if not isinstance(sup, dict) or set(sup) != {"AG-02", "AG-04"} or not all(r in ROLES and r not in non_business for r in sup.values()):
        raise _err(key, "supervisor_roles needs AG-02 and AG-04, each a business role")


def validate_weights(w: dict[str, Any]) -> None:
    keys = {"price", "delivery", "quality", "spec", "reliability", "payment"}
    if set(w) != keys:
        raise Invalid(f"weights must have exactly {sorted(keys)}", code="WEIGHTS_INVALID")
    if any(isinstance(v, bool) or not isinstance(v, int) for v in w.values()):
        raise Invalid("weights must be whole numbers", code="WEIGHTS_INVALID")
    if any(int(v) < 0 for v in w.values()) or sum(int(v) for v in w.values()) != 100:
        raise Invalid("weights must be non-negative and sum to 100", code="WEIGHTS_INVALID")
    if int(w["price"]) >= 100:
        raise Invalid("price weight must be < 100 (PR-BR-02: not price only)", code="WEIGHTS_INVALID")


def communication_rule(db: Session, action: str) -> dict[str, Any] | None:
    """The communication_approvals row for this action, or None for a financial (banded) approval action."""
    return get(db, "communication_approvals").get(action)


def requester_may_approve(db: Session, action: str) -> bool:
    """P-04 §5.2: the requester may approve their own request only where the policy row says so explicitly."""
    row = communication_rule(db, action) or get(db, "approval_matrix").get(action) or {}
    return row.get("requester_may_approve") is True


def seed_defaults(db: Session) -> None:
    for k, d in DEFAULTS.items():
        if db.get(Policy, k) is None:
            t = now()
            db.add(Policy(key=k, value=copy.deepcopy(d["value"]), description=d["description"], version=1, effective_from=t))
            if k not in UNVERSIONED and db.execute(select(PolicyVersion.id).where(PolicyVersion.key == k)).first() is None:
                db.add(PolicyVersion(key=k, version=1, value=copy.deepcopy(d["value"]), effective_from=t,
                                     reason="system default (seed)", created_by="system"))
    db.flush()
    _add_missing_matrix_actions(db)


def _add_missing_matrix_actions(db: Session) -> None:
    """New approval actions reach databases seeded earlier. Only actions absent from the stored matrix are added;
    rows an authorised user has edited are never touched. Each addition is audited."""
    row = db.get(Policy, "approval_matrix")
    if row is None:
        return
    value = dict(row.value or {})
    # Stage 1 put the two communication actions into the financial matrix as band B1 rows; they now live in
    # communication_approvals. Remove them only if they are exactly as the system added them (never an edited row).
    moved = {a: value.pop(a) for a, v in _STAGE1_MATRIX_ROWS.items() if value.get(a) == v}
    missing = {a: v for a, v in DEFAULTS["approval_matrix"]["value"].items() if a not in value}
    if not missing and not moved:
        return
    # Deploy-time seed (code shipped with the release), not an agent: written as a new version like any other change.
    _write_version(db, "approval_matrix", {**value, **copy.deepcopy(missing)}, "system",
                   "seed: approval actions added/moved by the release", None, now())
    if missing:
        audit.record(db, "system", "policy.matrix_actions_added", "policy", "approval_matrix", {"added": missing})
    if moved:
        audit.record(db, "system", "policy.matrix_actions_moved", "policy", "approval_matrix",
                     {"moved_to": "communication_approvals", "removed": moved})


_STAGE1_MATRIX_ROWS = {"AP-FUP-SEND": {"B1": [["sales_head"]], "requester_may_approve": True},
                       "AP-SUP-FUP-SEND": {"B1": [["purchase_exec", "purchase_manager"]]}}
