"""Stage 2 SLA tracking (review M-01): WF-01 §2.4 deadlines, JOB-05 breach detection, owner + supervisor
notification (P-02 §5, P-01 §9), pause on customer-owned missing fields, completion/cancellation, idempotency.

The fixture clock starts Monday 07-Dec-2026 09:30 IST. No working-hours calendar is documented (A-S2-SLA-1), so by
default the "business hour" segments run on elapsed time and say so (basis "elapsed")."""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select

from app.core.timeutil import IST, add_working_seconds, aware, now, working_seconds_between
from app.db import SessionLocal
from app.models.platform import Approval, AuditLog, Notification, Task, Workflow
from app.platform import scheduler, sla
from tests.conftest import at, drain
from tests.fixtures import ENQUIRY_BODY, ENQUIRY_SUBJECT, NO_QTY_BODY
from tests.test_xwf01_scenario import SE, SH, decide, send_mail

ADMIN = "admin@company.example"
CUSTOMER = "priya.raman@kaverimotion.example"


def _enquiry(s, body=ENQUIRY_BODY, subject=ENQUIRY_SUBJECT):
    send_mail(s, "sales", CUSTOMER, subject, body)
    e = s.get("/api/v1/sales/enquiries").json()["items"][0]
    return s.get(f"/api/v1/sales/enquiries/{e['id']}").json()


def _sla_notes(ref_like: str) -> list[Notification]:
    with SessionLocal() as db:
        return list(db.execute(select(Notification).where(Notification.dedupe_key.like(f"sla|{ref_like}%"))).scalars())


def _iso(d):
    return aware(d).isoformat()


def test_enquiry_path_gets_the_documented_deadlines(login):
    se, sh = login(SE), login(SH)
    enq = _enquiry(se)
    t0 = now()
    with SessionLocal() as db:
        ext = db.execute(select(Task).where(Task.capability == "SALES.EXTRACT_ENQUIRY")).scalar_one()
        assert aware(ext.sla_due_at) == t0 + timedelta(minutes=15)  # WF-01 §2.4 email -> structured enquiry
        assert db.execute(select(Task).where(Task.capability == "SALES.IDENTIFY_CUSTOMER")).scalar_one().sla_due_at is None
        apr = db.execute(select(Approval)).scalar_one()
        assert aware(apr.sla_due_at) == t0 + timedelta(hours=4)  # WF-01 §2.4 approval 4 business hours (elapsed basis)
    # The pack was drafted at once: quote_pack segment met, not late.
    assert enq["sla"]["segment"] == "quote_pack" and enq["sla"]["state"] == "met" and enq["sla"]["basis"] == "elapsed"
    listed = se.get("/api/v1/sales/enquiries").json()["items"][0]["sla"]
    assert listed["state"] == "met"
    a = sh.get(f"/api/v1/approvals/{apr.id}").json()
    assert a["sla"]["state"] == "open" and a["sla"]["due_at"] == _iso(t0 + timedelta(hours=4)) and a["sla"]["overdue_s"] == 0
    tasks = login("operator@company.example").get("/api/v1/tasks?capability=SALES.EXTRACT_ENQUIRY").json()["items"]
    assert tasks[0]["sla"]["segment"] == "enquiry_structured" and tasks[0]["sla"]["state"] == "met"


def test_overdue_approval_notifies_approvers_and_supervisor_once(login):
    se, sh = login(SE), login(SH)
    _enquiry(se)
    with SessionLocal() as db:
        apr = db.execute(select(Approval)).scalar_one()
        due = aware(apr.sla_due_at)
    at(2026, 12, 7, 13, 29)
    scheduler.j_approvals()
    assert not _sla_notes(f"approval|{apr.id}")  # not yet due
    at(2026, 12, 7, 13, 31)
    assert "1 SLA breach" in scheduler.j_approvals()
    notes = _sla_notes(f"approval|{apr.id}")
    # Current stage approver role (sales_head) is notified; sales_head is also the AG-02 supervisor, so no duplicate.
    assert [(n.kind, n.role) for n in notes] == [("sla_breach", "sales_head")]
    a = sh.get(f"/api/v1/approvals/{apr.id}").json()
    assert a["sla"]["state"] == "overdue" and a["sla"]["breached_at"] and a["sla"]["overdue_s"] == 60
    # Idempotent: the watcher running again (or a second replica) adds nothing.
    assert "0 SLA breach" in scheduler.j_approvals()
    assert len(_sla_notes(f"approval|{apr.id}")) == 1
    with SessionLocal() as db:
        logs = db.execute(select(AuditLog).where(AuditLog.action == "sla.breached", AuditLog.entity_id == apr.id)).scalars().all()
        assert len(logs) == 1 and logs[0].details["due_at"] == due.isoformat()
    # Deciding late closes the clock as missed; the send task then gets its own 15-minute deadline.
    decide(sh, apr.id)
    a = sh.get(f"/api/v1/approvals/{apr.id}").json()
    assert a["sla"]["state"] == "missed"
    with SessionLocal() as db:
        send = db.execute(select(Task).where(Task.capability == "SALES.SEND_QUOTATION")).scalar_one()
        assert aware(send.sla_due_at) == now() + timedelta(minutes=15)
        assert sla.task_view(db, send)["state"] == "met"


def test_approval_decided_in_time_is_met_and_never_notified(login):
    se, sh = login(SE), login(SH)
    _enquiry(se)
    with SessionLocal() as db:
        apr_id = db.execute(select(Approval.id)).scalar_one()
    at(2026, 12, 7, 12, 0)
    decide(sh, apr_id)
    at(2026, 12, 8, 12, 0)
    scheduler.j_approvals()
    assert sh.get(f"/api/v1/approvals/{apr_id}").json()["sla"]["state"] == "met"
    assert not _sla_notes("")


def test_superseded_approval_stops_its_clock(login):
    se, sh = login(SE), login(SH)
    enq = _enquiry(se)
    q = sh.get(f"/api/v1/sales/quotations/{enq['quotation']['id']}").json()
    old = q["approval_id"]
    at(2026, 12, 7, 10, 30)
    r = se.patch(f"/api/v1/sales/quotations/{q['id']}", json={"lines": [{"line_no": 1, "unit_price": "540.00"}]},
                 headers={"If-Match": str(q["row_version"])})
    assert r.status_code == 200, r.text
    drain()
    new = sh.get(f"/api/v1/sales/quotations/{q['id']}").json()["approval_id"]
    assert new != old
    assert sh.get(f"/api/v1/approvals/{old}").json()["sla"]["state"] == "stopped"
    at(2026, 12, 7, 14, 31)  # old one would have been due 13:30, new one at 14:30
    scheduler.j_approvals()
    assert not _sla_notes(f"approval|{old}")
    assert len(_sla_notes(f"approval|{new}")) == 1


def test_quote_pack_clock_pauses_while_customer_information_is_missing(login):
    se = login(SE)
    enq = _enquiry(se, NO_QTY_BODY, "Enquiry - motor housing 120 mm")
    assert enq["status"] == "needs_info"
    assert enq["sla"]["segment"] == "quote_pack" and enq["sla"]["state"] == "paused"
    assert enq["sla"]["remaining_s"] == 4 * 3600 and enq["sla"]["due_at"] is None
    at(2026, 12, 8, 11, 0)  # a day later: no breach while paused
    scheduler.j_approvals()
    assert not _sla_notes("workflow|")
    r = se.patch(f"/api/v1/sales/enquiries/{enq['id']}", json={"lines": [{"line_no": 1, "qty": "500", "uom": "pcs"}]},
                 headers={"If-Match": str(enq["row_version"])})
    assert r.status_code == 200, r.text
    drain()
    enq = se.get(f"/api/v1/sales/enquiries/{enq['id']}").json()
    assert enq["sla"]["state"] == "met"  # resumed with the full 4 h left, pack drafted at once
    with SessionLocal() as db:
        wf = db.get(Workflow, enq["workflow"]["id"])
        assert wf.state["sla"]["paused_s"] == (now() - datetime(2026, 12, 7, 9, 30, tzinfo=IST)).total_seconds()
        assert wf.state["sla"]["late"] is False and wf.sla_due_at is None


def test_overdue_quote_pack_notifies_owner_and_supervisor_once(login):
    se = login(SE)
    enq = _enquiry(se, NO_QTY_BODY, "Enquiry - motor housing 120 mm")
    wf_id = enq["workflow"]["id"]
    with SessionLocal() as db:  # resume the clock with 10 minutes left (as if info arrived but the pack stalled)
        wf = db.get(Workflow, wf_id)
        st = dict(wf.state)
        st["sla"] = {**st["sla"], "remaining_s": 600}
        sla.resume_workflow(db, wf, st)
        wf.state = st
        db.commit()
    at(2026, 12, 7, 9, 41)
    scheduler.j_approvals()
    notes = _sla_notes(f"workflow|{wf_id}|quote_pack")
    assert sorted((n.kind, n.user_id, n.role) for n in notes) == [
        ("sla_breach", enq["owner_user_id"], None), ("sla_escalation", None, "sales_head")]
    assert se.get(f"/api/v1/sales/enquiries/{enq['id']}").json()["sla"]["state"] == "overdue"
    scheduler.j_approvals()
    assert len(_sla_notes(f"workflow|{wf_id}")) == 2


def test_working_time_helpers_follow_a_configured_calendar():
    cal = {"days": "Mon-Sat", "start": 9, "end": 19}
    sat_6pm = datetime(2026, 12, 12, 18, 0, tzinfo=IST)
    # 1 h on Saturday, Sunday skipped, 3 h on Monday from 09:00
    assert add_working_seconds(sat_6pm, 4 * 3600, cal) == datetime(2026, 12, 14, 12, 0, tzinfo=IST)
    assert working_seconds_between(sat_6pm, datetime(2026, 12, 14, 12, 0, tzinfo=IST), cal) == 4 * 3600
    night = datetime(2026, 12, 7, 22, 0, tzinfo=IST)
    assert add_working_seconds(night, 15 * 60, cal) == datetime(2026, 12, 8, 9, 15, tzinfo=IST)
    assert add_working_seconds(night, 15 * 60, None) == night + timedelta(minutes=15)  # no calendar: elapsed


def test_sla_policy_is_versioned_operational_and_validated(login):
    ad, sh = login(ADMIN), login(SH)
    p = ad.get("/api/v1/policies").json()["sla"]
    assert p["financial"] is False and p["can_edit"] is True and p["value"]["business_calendar"] is None
    assert p["value"]["segments"]["approval"] == {"minutes": 240, "business_hours": True}
    rv = str(p["row_version"])
    bad = [
        {**p["value"], "segments": {**p["value"]["segments"], "approval": {"minutes": 0, "business_hours": True}}},
        {**p["value"], "approval_actions": ["AP-NOPE"]},
        {**p["value"], "business_calendar": {"days": "Mon-Sat", "start": 19, "end": 9}},
        {**p["value"], "supervisor_roles": {"AG-02": "platform_admin", "AG-04": "purchase_manager"}},
        {k: v for k, v in p["value"].items() if k != "segments"},
    ]
    for v in bad:
        r = ad.put("/api/v1/policies/sla", json={"value": v, "reason": "test change"}, headers={"If-Match": rv})
        assert r.status_code == 422, (v, r.text)
    assert sh.put("/api/v1/policies/sla", json={"value": p["value"], "reason": "x"}, headers={"If-Match": rv}).status_code == 403
    # Operations records a calendar: approvals requested after that count business hours.
    cal = {**p["value"], "business_calendar": {"days": "Mon-Sat", "start": 9, "end": 19}}
    r = ad.put("/api/v1/policies/sla", json={"value": cal, "reason": "Plant calendar confirmed by Operations"},
               headers={"If-Match": rv})
    assert r.status_code == 200, r.text
    at(2026, 12, 7, 17, 0)
    _enquiry(login(SE))
    with SessionLocal() as db:
        apr = db.execute(select(Approval)).scalar_one()
        assert aware(apr.sla_due_at) == datetime(2026, 12, 8, 11, 0, tzinfo=IST)  # 2 h Mon + 2 h Tue
        assert sla.approval_view(db, apr)["basis"] == "business"
        ext = db.execute(select(Task).where(Task.capability == "SALES.EXTRACT_ENQUIRY")).scalar_one()
        assert aware(ext.sla_due_at) == now() + timedelta(minutes=15)  # elapsed segment unchanged


def test_approval_actions_outside_the_policy_get_no_clock(fresh_db):
    """Procurement approvals have no documented SLA (the implementation doc's PO figure is an ASSUMPTION): none set."""
    with SessionLocal() as db:
        a = Approval(id="APR-T-1", action="AP-PO-ISSUE", artifact_type="purchase_order", artifact_id="PO-X",
                     artifact_hash="0" * 64, requested_by="AG-04", required_roles=[["purchase_manager"]])
        sla.start_approval(db, a)
        assert a.sla_due_at is None
