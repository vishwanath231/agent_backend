"""S-5 policy management (review finding F-03; implementation doc §16.3.33, JR-SEC-05, UI-PL-06, P-04 §5.1, §19.12).

Approval and financial policies are versioned, validated, audited with old and new value, need If-Match, a reason and
a recorded sign-off, and can be changed only by policies.financial_write holders (Finance, Management: ASSUMPTION
A-S5-1), never by a platform administrator, an agent or the system. A policy change re-derives pending approvals;
nothing is approved under a version it was not checked against."""
from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.core.errors import Forbidden
from app.core.timeutil import now
from app.db import SessionLocal
from app.models.platform import Approval, AuditLog, PolicyVersion
from app.platform import policies, scheduler
from tests.conftest import at, drain
from tests.fixtures import ENQUIRY_BODY, ENQUIRY_SUBJECT
from tests.test_xwf01_scenario import SE, SH, decide, send_mail

FIN = "finance@company.example"
MD = "md@company.example"
ADMIN = "admin@company.example"
OP = "operator@company.example"
AUDITOR = "auditor@company.example"
BANDS = {"B1_max": "25000", "B2_max": "1000000"}


def _policy(s, key):
    return s.get("/api/v1/policies").json()[key]


def _put(s, key, value, reason="Finance review Q4", sign_off="FIN-SO-2026-014", if_match=None, effective_from=None):
    body = {"value": value, "reason": reason, "sign_off_ref": sign_off}
    if effective_from:
        body["effective_from"] = effective_from
    rv = if_match if if_match is not None else _policy(s, key)["row_version"]
    return s.put(f"/api/v1/policies/{key}", json=body, headers={"If-Match": str(rv)})


def test_platform_admin_edits_financial_and_operational_policies(login):
    """ADR-025: the administrator holds policies.financial_write as well as policies.write."""
    ad = login(ADMIN)
    ps = ad.get("/api/v1/policies").json()
    for key in ("approval_bands", "approval_matrix", "communication_approvals", "quotation", "scoring_weights",
                "approval_expiry_days"):
        assert ps[key]["financial"] is True and ps[key]["can_edit"] is True, key
    r = _put(ad, "approval_bands", BANDS)
    assert r.status_code == 200, r.text
    assert r.json()["value"]["B1_max"] == BANDS["B1_max"]
    assert ps["send_window"]["can_edit"] is True and ps["send_window"]["financial"] is False
    sw = {**ps["send_window"]["value"], "end": 18}
    r = ad.put("/api/v1/policies/send_window", json={"value": sw, "reason": "operations hours"},
               headers={"If-Match": str(ps["send_window"]["row_version"])})
    assert r.status_code == 200, r.text
    assert r.json()["version"] == 2 and r.json()["value"]["end"] == 18


@pytest.mark.parametrize("email", [SE, SH, "purchase.manager@company.example", OP, AUDITOR])
def test_other_roles_cannot_change_financial_policies(login, email):
    s = login(email)
    r = s.put("/api/v1/policies/approval_bands", json={"value": BANDS, "reason": "x", "sign_off_ref": "y"},
              headers={"If-Match": "1"})
    assert r.status_code == 403


def test_finance_changes_bands_as_a_new_audited_version(login):
    fin = login(FIN)
    before = _policy(fin, "approval_bands")
    assert before["can_edit"] is True and before["version"] == 1
    r = _put(fin, "approval_bands", {"B1_max": "50000", "B2_max": "1000000"})
    assert r.status_code == 200, r.text
    after = r.json()
    assert after["version"] == 2 and after["applied"] is True and after["value"]["B1_max"] == "50000"
    hist = fin.get("/api/v1/policies/approval_bands/versions").json()["items"]
    assert [(h["version"], h["state"]) for h in hist] == [(2, "active"), (1, "superseded")]
    assert hist[0]["previous_value"] == before["value"] and hist[0]["reason"] == "Finance review Q4"
    assert hist[0]["sign_off_ref"] == "FIN-SO-2026-014" and hist[0]["created_by"] == fin.user["id"]
    with SessionLocal() as db:
        a = db.execute(select(AuditLog).where(AuditLog.entity_id == "approval_bands", AuditLog.action == "policy.update")
                       .order_by(AuditLog.id.desc())).scalars().first()
        assert a.actor == fin.user["id"] and a.details["old"] == before["value"]
        assert a.details["new"]["B1_max"] == "50000" and a.details["version"] == 2 and a.details["old_version"] == 1
    md = login(MD)
    assert _put(md, "approval_bands", {"B1_max": "60000", "B2_max": "1000000"}, sign_off="SPONSOR-77").status_code == 200


def test_reason_sign_off_and_if_match_are_required(login):
    fin = login(FIN)
    p = _policy(fin, "approval_bands")
    r = fin.put("/api/v1/policies/approval_bands", json={"value": BANDS, "reason": "x", "sign_off_ref": "y"})
    assert r.status_code == 428
    r = _put(fin, "approval_bands", BANDS, if_match=p["row_version"] + 5)
    assert r.status_code == 412 and r.json()["code"] == "VERSION_CONFLICT"
    r = _put(fin, "approval_bands", BANDS, reason="  ")
    assert r.status_code == 422 and r.json()["code"] == "REASON_REQUIRED"
    r = _put(fin, "approval_bands", BANDS, sign_off="")
    assert r.status_code == 422 and r.json()["code"] == "SIGN_OFF_REQUIRED"
    assert _policy(fin, "approval_bands")["version"] == 1


def test_concurrent_edits_second_writer_gets_a_conflict(login):
    fin, md = login(FIN), login(MD)
    rv = _policy(fin, "quotation")["row_version"]
    q = _policy(fin, "quotation")["value"]
    assert _put(fin, "quotation", {**q, "validity_days": 20}, if_match=rv).status_code == 200
    r = _put(md, "quotation", {**q, "validity_days": 25}, if_match=rv)
    assert r.status_code == 412
    assert _policy(fin, "quotation")["value"]["validity_days"] == 20


@pytest.mark.parametrize("key,value,fragment", [
    ("approval_bands", {"B1_max": "1000000", "B2_max": "25000"}, "below B2_max"),
    ("approval_bands", {"B1_max": "0", "B2_max": "25000"}, "greater than zero"),
    ("approval_bands", {"B1_max": "abc", "B2_max": "25000"}, "must be a number"),
    ("approval_bands", {"B1_max": "1", "B2_max": "2", "B4_max": "3"}, "fields must be exactly"),
    ("quotation", "margin150", "min_margin_pct"),
    ("quotation", "no_followup_approval", "cannot be false"),
    ("scoring_weights", {"price": 50, "delivery": 20, "quality": 20, "spec": 15, "reliability": 10, "payment": 5}, "sum to 100"),
    ("approval_expiry_days", {"days": 0}, "from 1 to 30"),
    ("approval_matrix", "unknown_role", "unknown role"),
    ("approval_matrix", "missing_action", "missing"),
    ("approval_matrix", "operator_approves", "technical and audit roles"),
    ("communication_approvals", "empty_stage", "at least one role"),
])
def test_invalid_values_are_refused(login, key, value, fragment):
    fin = login(FIN)
    cur = _policy(fin, key)["value"]
    if value == "margin150":
        value = {**cur, "min_margin_pct": "150"}
    elif value == "no_followup_approval":
        value = {**cur, "followups_need_approval": False}
    elif value == "unknown_role":
        value = {**cur, "AP-DISC": {**cur["AP-DISC"], "B1": [["sales_superstar"]]}}
    elif value == "missing_action":
        value = {k: v for k, v in cur.items() if k != "AP-PO-ISSUE"}
    elif value == "operator_approves":
        value = {**cur, "AP-PO-ISSUE": {**cur["AP-PO-ISSUE"], "B3": [["agent_operator"]]}}
    elif value == "empty_stage":
        value = {**cur, "AP-FUP-SEND": {"roles": [[]], "requester_may_approve": True}}
    r = _put(fin, key, value)
    assert r.status_code == 422, r.text
    assert r.json()["code"] in {"POLICY_INVALID", "WEIGHTS_INVALID"} and fragment in r.json()["detail"], r.json()
    assert _policy(fin, key)["version"] == 1


def test_agents_and_the_system_can_never_change_financial_policies(fresh_db):
    with SessionLocal() as db:
        for actor in ("AG-02", "AG-04", "system"):
            with pytest.raises(Forbidden) as e:
                policies.put(db, "approval_bands", BANDS, actor, reason="agent wants a bigger band", sign_off_ref="none")
            assert e.value.code == "POLICY_AUTHORITY"
        db.rollback()
        assert policies.version_of(db, "approval_bands") == 1


def test_scheduled_version_applies_at_its_effective_time(login):
    fin = login(FIN)
    eff = (now() + timedelta(days=2)).isoformat()
    r = _put(fin, "approval_bands", {"B1_max": "40000", "B2_max": "1000000"}, effective_from=eff)
    assert r.status_code == 200, r.text
    assert r.json()["applied"] is False and r.json()["value"]["B1_max"] == "25000"
    assert r.json()["scheduled"]["version"] == 2
    assert fin.get("/api/v1/policies/approval_bands/versions").json()["items"][0]["state"] == "scheduled"
    scheduler.j_policy_activation()
    assert _policy(fin, "approval_bands")["version"] == 1  # not yet due
    at(2026, 12, 9, 10, 0)
    assert scheduler.j_policy_activation().startswith("1 policy version(s) activated")
    p = _policy(fin, "approval_bands")
    assert p["version"] == 2 and p["value"]["B1_max"] == "40000" and p["scheduled"] is None
    assert scheduler.j_policy_activation().startswith("0 ")  # idempotent
    past = (now() - timedelta(days=1)).isoformat()
    r = _put(fin, "approval_bands", BANDS, effective_from=past)
    assert r.status_code == 422 and r.json()["code"] == "EFFECTIVE_IN_PAST"


def _pending_quote_approval(login):
    se, sh = login(SE), login(SH)
    send_mail(se, "sales", "priya.raman@kaverimotion.example", ENQUIRY_SUBJECT, ENQUIRY_BODY)
    enq = se.get("/api/v1/sales/enquiries").json()["items"][0]
    qid = sh.get(f"/api/v1/sales/enquiries/{enq['id']}").json()["quotation"]["id"]
    return sh.get(f"/api/v1/sales/quotations/{qid}").json()["approval_id"]


def test_pending_approvals_are_rederived_when_the_bands_change(login):
    apr_id = _pending_quote_approval(login)
    sh, fin = login(SH), login(FIN)
    a = sh.get(f"/api/v1/approvals/{apr_id}").json()
    assert a["band"] == "B2" and a["required_roles"] == [["sales_head"]]
    with SessionLocal() as db:
        assert db.get(Approval, apr_id).policy_versions["approval_bands"] == 1
    # Finance raises B1 above the quotation total: the pending approval now needs the B1 approvers.
    assert _put(fin, "approval_bands", {"B1_max": "400000", "B2_max": "1000000"}).status_code == 200
    a = sh.get(f"/api/v1/approvals/{apr_id}").json()
    assert a["status"] == "pending" and a["band"] == "B1"
    assert a["required_roles"] == [["sales_exec", "sales_head"]] and a["stage"] == 0
    change = [d for d in a["decisions"] if d["decision"] == "policy_changed"][-1]
    assert change["old"] == {"band": "B2", "required_roles": [["sales_head"]]}
    assert "approval_bands v1 -> v2" in change["reason"]
    with SessionLocal() as db:
        stamp = db.get(Approval, apr_id).policy_versions
        assert stamp["approval_bands"] == 2 and stamp["band_basis"] == "amount"
        assert db.execute(select(AuditLog).where(AuditLog.entity_id == apr_id,
                                                 AuditLog.action == "approval.requirement_changed")).first()
    # The decision is made under the new version and records it.
    d = decide(sh, apr_id)
    assert d["status"] == "approved"
    assert d["decisions"][-1]["policy_versions"]["approval_bands"] == 2


def test_unrelated_policy_change_revalidates_without_changing_the_requirement(login):
    apr_id = _pending_quote_approval(login)
    fin = login(FIN)
    m = _policy(fin, "approval_matrix")["value"]
    m["AP-PO-ISSUE"]["B1"] = [["purchase_manager"]]  # not the action of the pending approval
    assert _put(fin, "approval_matrix", m).status_code == 200
    with SessionLocal() as db:
        apr = db.get(Approval, apr_id)
        assert apr.required_roles == [["sales_head"]] and apr.policy_versions["approval_matrix"] == 2
        assert not [d for d in apr.decisions if d.get("decision") == "policy_changed"]
        assert db.execute(select(AuditLog).where(AuditLog.entity_id == apr_id, AuditLog.action == "approval.revalidated")).first()


def test_decision_against_a_stale_requirement_is_refused_then_rederived(login):
    """An approval whose stamp no longer matches (e.g. created before versioning, with an older matrix) is never decided
    as is: the first attempt re-derives it and answers 409 POLICY_CHANGED; the decision is then made under the policy
    in force."""
    apr_id = _pending_quote_approval(login)
    with SessionLocal() as db:
        apr = db.get(Approval, apr_id)
        apr.policy_versions, apr.required_roles = {}, [["management"]]
        db.commit()
    sh = login(SH)
    a = sh.get(f"/api/v1/approvals/{apr_id}").json()
    r = sh.post(f"/api/v1/approvals/{apr_id}/decision", json={"decision": "approve", "artifact_hash": a["artifact_hash"]})
    assert r.status_code == 409 and r.json()["code"] == "POLICY_CHANGED", r.text
    a = sh.get(f"/api/v1/approvals/{apr_id}").json()
    assert a["status"] == "pending" and a["required_roles"] == [["sales_head"]]
    assert decide(sh, apr_id)["status"] == "approved"


def test_margin_floor_is_masked_for_roles_without_cost_visibility(login):
    op, fin, aud = login(OP), login(FIN), login(AUDITOR)
    q = _policy(op, "quotation")
    assert q["masked"] is True and q["value"]["min_margin_pct"] is None and q["can_edit"] is False
    assert all(h["value"]["min_margin_pct"] is None for h in op.get("/api/v1/policies/quotation/versions").json()["items"])
    assert _policy(fin, "quotation")["value"]["min_margin_pct"] == "18"
    assert _policy(aud, "quotation")["value"]["min_margin_pct"] == "18"


def test_history_is_append_only_and_seed_is_idempotent(fresh_db):
    with SessionLocal() as db:
        n = db.execute(select(PolicyVersion)).scalars().all()
        assert {pv.key for pv in n} >= {"approval_bands", "approval_matrix", "quotation"}
        assert all(pv.version == 1 for pv in n)
        policies.seed_defaults(db)
        db.commit()
        assert len(db.execute(select(PolicyVersion)).scalars().all()) == len(n)
    with SessionLocal() as db:
        with pytest.raises(DBAPIError) as e:
            db.execute(text("UPDATE governance.policy_versions SET reason = 'rewritten' WHERE key = 'approval_bands'"))
            db.flush()
        assert "append-only" in str(e.value)
        db.rollback()
    with SessionLocal() as db:
        with pytest.raises(DBAPIError, match="append-only"):
            db.execute(text("DELETE FROM governance.policy_versions WHERE key = 'approval_bands'"))
        db.rollback()


def test_fault_injection_stays_unversioned_development_tooling(login):
    ad = login(ADMIN)
    r = ad.put("/api/v1/policies/fault_injection", json={"value": {"mail_send_fail": 0, "peer_unavailable": []}})
    assert r.status_code == 200 and r.json()["versioned"] is False
    drain()
