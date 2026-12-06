"""ADR-025 (project-owner decision 06-Dec-2026): the administrator (platform_admin) holds every permission in every
module and may decide every approval type, at every stage, also on its own requests. Each stage stays an explicit,
separately audited decision recorded as the administrator. Business safeguards (SQ-0, evidence-based review, hash
binding, validation) stay in force, and every other role keeps its limits."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.errors import Forbidden
from app.db import SessionLocal
from app.models.platform import Approval, AuditLog, User
from app.platform import approvals, policies
from tests.conftest import drain
from tests.test_followup_authorisation import _edit, _outbound, _request, fup  # noqa: F401  (fup is a fixture)
from tests.test_master_data import GSTIN_NEW, ORDER, _purge_fixture_master_data, commit, preview, standalone
from tests.test_sq0_guard import (NILGIRI, PALAR, XLSX, _codes, _comparison, _confirm_demand, _evidence, _legacy_accept, _open_rfq,
                                  _quote, _with)
from tests.test_sq0_resolution import CLARIFICATION, DISCOUNT_LINE, NET, _fp, _patch
from tests.test_supplier_followups import _one, rfq  # noqa: F401  (rfq is a fixture)
from tests.fixtures import xlsx_quote_sup019

ADMIN, ADMIN_ID = "admin@company.example", "USR-AD-01"
SE, SH, FN, OP, AU = ("sales.exec@company.example", "sales.head@company.example", "finance@company.example",
                      "operator@company.example", "auditor@company.example")
H = "a" * 64
ROLE_HOLDER = {"sales_exec": "USR-SE-03", "sales_head": "USR-SH-01", "management": "USR-MD-01", "finance": "USR-FN-01",
               "purchase_exec": "USR-PE-01", "purchase_manager": "USR-PM-01"}


def _types() -> list[tuple[str, str | None]]:
    """Every approval type and band configured by default: the banded matrix and the communication approvals."""
    out = [(action, band) for action, bands in policies.DEFAULTS["approval_matrix"]["value"].items() for band in bands]
    return out + [(action, None) for action in policies.DEFAULTS["communication_approvals"]["value"]]


@pytest.fixture()
def synthetic(monkeypatch, fresh_db):
    """A synthetic artifact for authorisation-only checks. The business hooks of the real artifacts are exercised by the
    API tests below (and test_xwf01_scenario / test_sq0_guard)."""
    monkeypatch.setitem(approvals.ARTIFACT_HASHERS, "admin_test", lambda db, aid: (1, H))
    monkeypatch.setattr(approvals, "BEFORE_APPROVE", {})
    monkeypatch.setattr(approvals, "ON_DECIDED", {})


def _new(action: str, band: str | None, requested_by: str) -> tuple[str, list[list[str]]]:
    with SessionLocal() as db:
        apr = approvals.create(db, action=action, artifact_type="admin_test", artifact_id=f"T-{action}-{band}", artifact_version=1,
                               artifact_hash=H, amount=None, package={s: {} for s in approvals.PACKAGE_SECTIONS},
                               requested_by=requested_by, band_override=band)
        db.commit()
        return apr.id, apr.required_roles


def _decide(aid: str, user_id: str, decision: str = "approve", reason: str | None = None) -> Approval:
    with SessionLocal() as db:
        a = approvals.decide(db, aid, db.get(User, user_id), decision, reason, H)
        db.commit()
        return a


# ------------------------------------------------------------------ every approval type, every stage, own requests
@pytest.mark.parametrize(("action", "band"), _types())
def test_admin_approves_every_approval_type_at_every_stage_including_its_own_request(synthetic, action, band):
    aid, stages = _new(action, band, requested_by=ADMIN_ID)  # the administrator's own request
    assert all("platform_admin" not in st for st in stages)  # the matrix names business roles only
    for i in range(len(stages)):
        with SessionLocal() as db:
            assert approvals.can_decide(db, db.get(User, ADMIN_ID), db.get(Approval, aid)), (action, band, i)
        _decide(aid, ADMIN_ID)
    with SessionLocal() as db:
        a = db.get(Approval, aid)
        assert a.status == "approved" and a.decided_at is not None
        assert [d["stage"] for d in a.decisions] == list(range(len(stages)))  # one explicit decision per stage
        assert all(d["by"] == ADMIN_ID and d["basis"] == "admin" and d["roles"] == ["platform_admin"] and d["requester_approval"]
                   for d in a.decisions)  # recorded as the administrator, never as the band role
        logs = db.execute(select(AuditLog).where(AuditLog.entity_id == aid, AuditLog.action == "approval.approve")
                          .order_by(AuditLog.id)).scalars().all()
        assert [x.actor for x in logs] == [ADMIN_ID] * len(stages)  # a separate audit event for each stage
        assert [x.details["stage"] for x in logs] == list(range(len(stages)))
        assert logs[-1].details["status"] == {"from": "pending", "to": "approved"} and logs[-1].details["basis"] == "admin"


def test_admin_rejects_at_a_later_stage_with_a_reason(synthetic):
    aid, stages = _new("AP-PO-ISSUE", "B3", requested_by="USR-PE-01")
    assert stages == [["purchase_manager"], ["finance"]]
    _decide(aid, ADMIN_ID)  # stage 1 (Purchase Manager's stage)
    with pytest.raises(Exception, match="reason is required"):
        _decide(aid, ADMIN_ID, "reject")
    a = _decide(aid, ADMIN_ID, "reject", "landed cost above the agreed budget")  # stage 2 (Finance's stage)
    assert a.status == "rejected" and [d["decision"] for d in a.decisions] == ["approve", "reject"]


def test_nothing_is_approved_just_because_the_admin_exists(synthetic):
    aid, _ = _new("AP-SUP-SELECT", "B3", requested_by=ADMIN_ID)
    with SessionLocal() as db:
        a = db.get(Approval, aid)
        assert a.status == "pending" and a.decisions == [] and a.stage == 0


# ------------------------------------------------------------------ other roles keep their limits
@pytest.mark.parametrize(("action", "band"), _types())
def test_other_roles_keep_the_matrix_and_the_no_self_approval_rule(synthetic, action, band):
    first = _stages_of(action, band)[0]
    requester = ROLE_HOLDER[next(r for r in first if r in ROLE_HOLDER)]  # a holder of the stage role asks
    aid, stages = _new(action, band, requested_by=requester)
    outsider = next(u for u in ("USR-FN-01", "USR-SE-03", "USR-PE-01") if not set(_roles(u)) & set(stages[0]))
    with pytest.raises(Forbidden) as e:
        _decide(aid, outsider)
    assert e.value.code == "NOT_APPROVER"
    for uid in ("USR-OP-01", "USR-AU-01"):  # operator and auditor: never approvers
        with pytest.raises(Forbidden):
            _decide(aid, uid)
    with SessionLocal() as db:
        requester_right = policies.requester_may_approve(db, action)
    if not requester_right:
        with pytest.raises(Forbidden) as e:
            _decide(aid, requester)
        assert e.value.code == "SELF_APPROVAL"
    with SessionLocal() as db:
        assert db.get(Approval, aid).status == "pending" or requester_right


def _stages_of(action: str, band: str | None) -> list[list[str]]:
    if band is None:
        return policies.DEFAULTS["communication_approvals"]["value"][action]["roles"]
    return policies.DEFAULTS["approval_matrix"]["value"][action][band]


def _roles(uid: str) -> list[str]:
    with SessionLocal() as db:
        return list(db.get(User, uid).roles)


def test_a_non_admin_holding_both_roles_still_cannot_approve_two_stages(synthetic):
    from app.core.security import hash_password

    with SessionLocal() as db:
        db.add(User(id="USR-PMF-01", email="pm.fin@company.example", name="PM and Finance", roles=["purchase_manager", "finance"],
                    password_hash=hash_password("Long-enough-passphrase-1"), active=True))
        db.commit()
    aid, _ = _new("AP-SUP-SELECT", "B3", requested_by="USR-PE-01")
    _decide(aid, "USR-PMF-01")
    with pytest.raises(Forbidden) as e:
        _decide(aid, "USR-PMF-01")
    assert e.value.code == "SELF_APPROVAL"


# ------------------------------------------------------------------ real artifacts through the API
def test_admin_edits_requests_approves_and_sends_its_own_customer_followup(fup, login):  # noqa: F811
    adm = login(ADMIN)
    f = adm.get(f"/api/v1/sales/followups/{fup['id']}").json()
    f = _edit(adm, f, f["draft_subject"], "Dear Ms Raman,\n\nFollowing up on our quotation. Edited by the administrator.\n\nSales team")
    apr = _request(adm, f)  # the administrator is the requester (and the editor)
    pkg = adm.get(f"/api/v1/approvals/{apr['approval_id']}").json()
    assert pkg["requested_by"] == ADMIN_ID and pkg["actionable"] is True
    r = adm.post(f"/api/v1/approvals/{apr['approval_id']}/decision", json={"decision": "approve", "artifact_hash": pkg["artifact_hash"]})
    assert r.status_code == 200, r.text
    r = adm.post(f"/api/v1/sales/followups/{fup['id']}/send", json={})
    assert r.status_code == 200 and r.json()["status"] == "sent", r.text
    rec = adm.get(f"/api/v1/sales/followups/{fup['id']}/authorisation").json()
    d = rec["approvals"][-1]["decisions"][-1]
    assert d["by"] == ADMIN_ID and d["basis"] == "admin" and len(rec["executions"]) == 1
    adm.post(f"/api/v1/sales/followups/{fup['id']}/send", json={})  # a second click never sends twice
    assert len(adm.get(f"/api/v1/sales/followups/{fup['id']}/authorisation").json()["executions"]) == 1
    assert len([m for m in _outbound(adm) if m["subject"] == f["draft_subject"]]) == 1


def test_admin_approves_and_sends_a_supplier_reminder(rfq, login):  # noqa: F811
    adm = login(ADMIN)
    x = _one(adm, rfq, "SUP-011")
    a = adm.get(f"/api/v1/approvals/{x['approval_id']}").json()
    assert a["actionable"] is True and "platform_admin" not in a["current_stage_roles"]
    r = adm.post(f"/api/v1/approvals/{a['id']}/decision", json={"decision": "approve", "artifact_hash": a["artifact_hash"]})
    assert r.status_code == 200, r.text
    r = adm.post(f"/api/v1/procurement/supplier-followups/{x['id']}/send", json={})
    assert r.status_code == 200 and r.json()["status"] == "sent", r.text


def test_admin_sends_an_rfq_for_approval_and_approves_it(login):
    from tests.test_failure_paths import _enquiry

    _enquiry(login(SE))
    adm = login(ADMIN)
    rfq_ = adm.get("/api/v1/procurement/rfqs").json()["items"][0]
    r = adm.post(f"/api/v1/procurement/rfqs/{rfq_['id']}/submit-send")
    assert r.status_code == 200, r.text
    a = adm.get(f"/api/v1/approvals/{r.json()['approval_id']}").json()
    assert a["action"] == "AP-RFQ-SEND" and a["actionable"] is True  # requested by the agent (AG-04)
    r = adm.post(f"/api/v1/approvals/{a['id']}/decision", json={"decision": "approve", "artifact_hash": a["artifact_hash"]})
    assert r.status_code == 200, r.text
    drain()
    assert adm.get(f"/api/v1/procurement/rfqs/{rfq_['id']}").json()["status"] == "open"


def test_sq0_still_refuses_the_admins_approval_of_a_quotation_that_needs_review(login, monkeypatch):
    from app.agents.procurement import quote_guard

    pe, pm, rfq_ = _open_rfq(login)
    q = _quote(pe, NILGIRI, rfq_["id"], _with((None, "Special discount: 2% on unit price")))
    _quote(pe, PALAR, rfq_["id"], attachment=("q.xlsx", XLSX, xlsx_quote_sup019()))
    _legacy_accept(q["id"])
    _confirm_demand(rfq_["id"])
    c = _comparison(pe, pm, rfq_["id"])
    with monkeypatch.context() as m:  # a selection recorded before SQ-0 existed
        m.setattr(quote_guard, "check", lambda db, sq: [])
        m.setattr(quote_guard, "apply", lambda *a, **k: [])
        assert pm.post(f"/api/v1/procurement/comparisons/{c['id']}/recompute").status_code == 200
        r = pe.post(f"/api/v1/procurement/comparisons/{c['id']}/selection", json={"supplier_quotation_id": q["id"], "reason": "cheapest"})
        assert r.status_code == 200, r.text
    adm = login(ADMIN)
    apr = adm.get(f"/api/v1/approvals/{r.json()['approval_id']}").json()
    assert apr["actionable"] is True
    r = adm.post(f"/api/v1/approvals/{apr['id']}/decision", json={"decision": "approve", "artifact_hash": apr["artifact_hash"]})
    assert r.status_code == 409 and r.json()["code"] == "QUOTE_NEEDS_REVIEW", r.text
    assert adm.get(f"/api/v1/approvals/{apr['id']}").json()["status"] == "pending"


def test_admin_resolves_a_supplier_review_only_with_evidence(login):
    pe, pm, rfq_ = _open_rfq(login)
    adm = login(ADMIN)
    q = _quote(pe, NILGIRI, rfq_["id"], _with((None, DISCOUNT_LINE)))
    q = adm.get(f"/api/v1/procurement/supplier-quotations/{q['id']}").json()
    fp = _fp(q, "DISCOUNT_UNSUPPORTED")
    r = _patch(adm, q, {**NET, "resolve": [fp], "note": "confirmed by phone"})  # no evidence: refused for the admin too
    assert r.status_code == 422 and r.json()["code"] == "EVIDENCE_REQUIRED", r.text
    r = _patch(adm, q, {**NET, "resolve": [fp], "evidence": _evidence(CLARIFICATION), "note": "net rate confirmed in writing"})
    assert r.status_code == 200 and r.json()["status"] == "accepted_for_comparison" and not _codes(r.json()), r.text
    with SessionLocal() as db:
        actors = {x.actor for x in db.execute(select(AuditLog).where(AuditLog.entity_id == q["id"])).scalars()}
    assert ADMIN_ID in actors


# ------------------------------------------------------------------ master data: all 12 types
def test_admin_exports_imports_and_maintains_all_twelve_master_data_types(client, login, monkeypatch):
    adm = login(ADMIN)
    types = {t["name"]: t for t in adm.get("/api/v1/master-data/types").json()["types"]}
    assert len(ORDER) == 12 and {t for t, _, _ in ORDER} <= set(types) and all(types[t]["can_write"] for t, _, _ in ORDER)
    exports = {t: adm.get(f"/api/v1/master-data/{t}/export?format=csv") for t, _, _ in ORDER}
    assert all(r.status_code == 200 for r in exports.values())
    assert adm.get("/api/v1/master-data/items/export?format=xlsx").status_code == 200
    _purge_fixture_master_data()
    standalone(monkeypatch)
    for t, _, update in ORDER:  # every type re-imported by the administrator alone (Finance-only types included)
        data = exports[t].content
        p = preview(adm, t, data, name=f"{t}.csv", update=update)
        assert p.status_code == 200 and p.json()["can_commit"], (t, p.text[:300])
        r = commit(adm, t, data, p.json()["sha256"], name=f"{t}.csv", update=update)
        assert r.status_code == 200, (t, r.text)
    # create, edit, deactivate with history; validation still applies to the administrator
    assert adm.post("/api/v1/master-data/customers", json={"values": {"name": "Bad GSTIN Co", "gstin": "BAD"}}).status_code == 422
    r = adm.post("/api/v1/master-data/customers", json={"values": {"name": "Lakshmi Precision Works", "gstin": GSTIN_NEW}})
    assert r.status_code == 201, r.text
    c = r.json()["record"]
    url = f"/api/v1/master-data/customers/{c['id']}"
    r = adm.patch(url, json={"values": {"city": "Tiruppur"}}, headers={"If-Match": str(c["_row_version"])})
    assert r.status_code == 200, r.text
    r = adm.post(f"{url}/status", json={"active": False, "reason": "test: merged"}, headers={"If-Match": str(r.json()["record"]["_row_version"])})
    assert r.status_code == 200 and r.json()["record"]["active"] is False
    hist = adm.get(url).json()["history"]
    assert [h["action"] for h in hist] == ["masterdata.deactivated", "masterdata.updated", "masterdata.created"]
    assert all(h["actor"] == ADMIN_ID for h in hist)
    # Finance-restricted values (credit, prices, costs) are visible to the administrator, unmasked in the audit log
    credit = adm.get("/api/v1/master-data/customer_credit").json()["items"]
    assert credit and "outstanding_ar" in credit[0] and "credit_hold" in credit[0]
    md = [i for i in adm.get("/api/v1/audit?limit=1000").json()["items"] if (i.get("entity_type") or "").startswith("md:")]
    assert md and not any(i.get("masked") for i in md)


# ------------------------------------------------------------------ finance fields, modules, auth, other roles
def test_admin_sees_finance_restricted_fields_and_other_roles_do_not(login):
    adm, se = login(ADMIN), login(SE)
    assert any("outstanding_ar" in c for c in adm.get("/api/v1/sales/customers").json()["items"])
    assert not any("outstanding_ar" in c for c in se.get("/api/v1/sales/customers").json()["items"])
    me = adm.get("/api/v1/auth/me").json()["user"]
    from app.core.security import PERMISSIONS

    assert sorted(me["permissions"]) == sorted(PERMISSIONS)  # existing admin accounts get every permission at once


def test_unauthenticated_and_unauthorised_callers_are_still_refused(client, login):
    anon = TestClient(client.app)
    for url in ("/api/v1/approvals", "/api/v1/master-data/types", "/api/v1/policies", "/api/v1/audit", "/api/v1/auth/me"):
        assert anon.get(url).status_code == 401, url
    body = {"values": {"name": "Lakshmi Precision Works", "gstin": GSTIN_NEW}}
    for email in (SE, OP, AU):
        assert login(email).post("/api/v1/master-data/customers", json=body).status_code == 403, email
    for email in (OP, AU):
        assert login(email).post("/api/v1/approvals/APR-X/decision", json={"decision": "approve", "artifact_hash": H}).status_code == 403
    r = login(SE).put("/api/v1/policies/approval_bands", json={"value": {"B1_max": "1", "B2_max": "2"}, "reason": "x", "sign_off_ref": "y"},
                      headers={"If-Match": "1"})
    assert r.status_code == 403
    assert login(FN).post("/api/v1/master-data/customers", json=body).status_code == 403  # Finance does not own customers
