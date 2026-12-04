"""Stage 2 send-window enforcement (S-8; P-01 §11 "External emails send only in configured send windows unless
approver overrides"). The hours are the `send_window` policy (OQ-17 ASSUMPTION, Mon-Sat 09:00-19:00 IST); the tests
switch enforcement on through the policy API, as Operations would. Simulator mail only.

Covers: deferral at the execution service (nothing sent), scheduled resend at the window opening, revalidation at
resend, cancellation when the customer replies, approver override (not the requester), and the send-after-approval
SLA moving to the window opening."""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select

from app.core.timeutil import IST, aware
from app.db import SessionLocal
from app.models.platform import Approval, AuditLog, Task
from tests.conftest import at, drain
from tests.fixtures import ENQUIRY_BODY, ENQUIRY_SUBJECT
from tests.test_followup_authorisation import CUSTOMER, _request
from tests.test_followup_authorisation import fup  # noqa: F401 - fixture
from tests.test_supplier_followups import SUPPLIER_EMAIL, _one
from tests.test_supplier_followups import rfq  # noqa: F401 - fixture
from tests.test_xwf01_scenario import PE, SE, SH, decide, send_mail

ADMIN = "admin@company.example"


def _enforce(login, enforce=True):
    ad = login(ADMIN)
    p = ad.get("/api/v1/policies").json()["send_window"]
    r = ad.put("/api/v1/policies/send_window", json={"value": {**p["value"], "enforce": enforce}, "reason": "Operations: enforce P-01 §11"},
               headers={"If-Match": str(p["row_version"])})
    assert r.status_code == 200, r.text


def _sales_out(s):
    return s.get("/api/v1/mail/messages?mailbox=sales&direction=out").json()["items"]


def _pending_quote(login):
    se, sh = login(SE), login(SH)
    send_mail(se, "sales", CUSTOMER, ENQUIRY_SUBJECT, ENQUIRY_BODY)
    enq = se.get("/api/v1/sales/enquiries").json()["items"][0]
    qid = sh.get(f"/api/v1/sales/enquiries/{enq['id']}").json()["quotation"]["id"]
    return sh.get(f"/api/v1/sales/quotations/{qid}").json()


def _send_task(db):
    return db.execute(select(Task).where(Task.capability == "SALES.SEND_QUOTATION")).scalar_one()


def test_quotation_approved_after_hours_is_deferred_and_sent_when_the_window_opens(login):
    q = _pending_quote(login)
    _enforce(login)
    sh = login(SH)
    at(2026, 12, 7, 20, 0)  # Monday 20:00 IST, window closed
    decide(sh, q["approval_id"])
    assert not _sales_out(sh)
    assert sh.get(f"/api/v1/sales/quotations/{q['id']}").json()["status"] != "sent"
    opens = datetime(2026, 12, 8, 9, 0, tzinfo=IST)
    with SessionLocal() as db:
        t = _send_task(db)
        assert t.status == "retry_wait" and aware(t.not_before) == opens and t.attempts == 0
        assert t.error["code"] == "SEND_DEFERRED" and t.error["approval_id"] == q["approval_id"]
        assert aware(t.sla_due_at) == opens + timedelta(minutes=15)  # WF-01 §2.4 "send after approval (inside send window)"
        assert db.get(Approval, q["approval_id"]).execution_status == "deferred"
        assert db.execute(select(AuditLog).where(AuditLog.action == "execution.deferred")).scalars().first()
    at(2026, 12, 8, 8, 59)
    drain()
    assert not _sales_out(sh)
    at(2026, 12, 8, 9, 1)
    drain()
    assert sh.get(f"/api/v1/sales/quotations/{q['id']}").json()["status"] == "sent"
    assert len(_sales_out(sh)) == 1
    with SessionLocal() as db:
        assert db.get(Approval, q["approval_id"]).execution_status == "executed"
        assert _send_task(db).status == "completed"


def test_saturday_evening_waits_for_monday(login):
    q = _pending_quote(login)
    _enforce(login)
    at(2026, 12, 12, 19, 30)  # Saturday 19:30; Sunday is outside Mon-Sat
    decide(login(SH), q["approval_id"])
    with SessionLocal() as db:
        assert aware(_send_task(db).not_before) == datetime(2026, 12, 14, 9, 0, tzinfo=IST)


def test_resend_revalidates_the_approval(login):
    q = _pending_quote(login)
    _enforce(login)
    sh = login(SH)
    at(2026, 12, 7, 20, 0)
    decide(sh, q["approval_id"])
    with SessionLocal() as db:  # the approval lapses overnight
        db.get(Approval, q["approval_id"]).expires_at = datetime(2026, 12, 8, 8, 0, tzinfo=IST)
        db.commit()
    at(2026, 12, 8, 9, 1)
    drain()
    assert not _sales_out(sh)
    with SessionLocal() as db:
        t = _send_task(db)
        assert t.status == "failed" and t.result["error"]["code"] == "APPROVAL_INVALID"


def test_approver_override_releases_the_send_but_the_requester_cannot(login):
    q = _pending_quote(login)
    _enforce(login)
    se, sh = login(SE), login(SH)
    at(2026, 12, 7, 20, 0)
    decide(sh, q["approval_id"])
    r = se.post(f"/api/v1/approvals/{q['approval_id']}/send-window-override", json={"reason": "customer asked tonight"})
    assert r.status_code == 403
    r = sh.post(f"/api/v1/approvals/{q['approval_id']}/send-window-override", json={"reason": "x"})
    assert r.status_code == 422  # a reason is required
    r = sh.post(f"/api/v1/approvals/{q['approval_id']}/send-window-override", json={"reason": "Customer board meets at 07:00"})
    assert r.status_code == 200, r.text
    assert r.json()["related"]["send_window_override"]["by"] == sh.user["id"] and len(r.json()["released_tasks"]) == 1
    drain()
    assert sh.get(f"/api/v1/sales/quotations/{q['id']}").json()["status"] == "sent"
    assert len(_sales_out(sh)) == 1
    r = sh.post(f"/api/v1/approvals/{q['approval_id']}/send-window-override", json={"reason": "again please"})
    assert r.status_code == 409 and r.json()["code"] == "NOT_DEFERRED"
    with SessionLocal() as db:
        assert db.execute(select(AuditLog).where(AuditLog.action == "approval.send_window_override")).scalars().first()


def test_deferred_follow_up_is_cancelled_when_the_customer_replies(fup, login):  # noqa: F811
    se = login(SE)
    apr = _request(se, fup)
    decide(se, apr["approval_id"])
    _enforce(login)
    at(2026, 12, 10, 21, 0)
    r = se.post(f"/api/v1/sales/followups/{fup['id']}/send", json={})
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["deferred"] and datetime.fromisoformat(body["not_before"]) == datetime(2026, 12, 11, 9, 0, tzinfo=IST)
    assert se.get(f"/api/v1/sales/followups/{fup['id']}").json()["status"] == "approved"
    q = se.get(f"/api/v1/sales/quotations/{fup['quotation_id']}").json()
    send_mail(se, "sales", CUSTOMER, f"Re: Quotation {q['id']}", "We are reviewing internally and will revert.",
              in_reply_to=q["sent_message_id"])
    at(2026, 12, 11, 9, 5)
    drain()
    assert not [m for m in _sales_out(se) if m["subject"] == fup["draft_subject"]]
    with SessionLocal() as db:
        t = db.get(Task, body["resend_task_id"])
        assert t.status == "completed" and t.result["data"]["cancelled"] is True
        assert db.get(Approval, apr["approval_id"]).execution_status == "cancelled"


def test_deferred_supplier_follow_up_goes_out_at_the_opening(rfq, login):  # noqa: F811
    pe = login(PE)
    x = _one(pe, rfq, "SUP-019")
    decide(pe, x["approval_id"])
    _enforce(login)
    at(2026, 12, 8, 19, 0)  # end hour is exclusive
    r = pe.post(f"/api/v1/procurement/supplier-followups/{x['id']}/send", json={})
    assert r.status_code == 202 and r.json()["deferred"], r.text
    again = pe.post(f"/api/v1/procurement/supplier-followups/{x['id']}/send", json={})
    assert again.status_code == 202 and again.json()["resend_task_id"] == r.json()["resend_task_id"]  # one resend task
    at(2026, 12, 9, 9, 0)
    drain()
    assert pe.get(f"/api/v1/procurement/supplier-followups/{x['id']}").json()["status"] == "sent"
    out = pe.get("/api/v1/mail/messages?mailbox=purchase&direction=out").json()["items"]
    assert len([m for m in out if m["subject"] == x["subject"] and m["to_addrs"] == [SUPPLIER_EMAIL["SUP-019"]]]) == 1


def test_window_not_enforced_sends_at_any_hour(login):
    """Default (OQ-17 open): enforcement off, so nothing changes for existing deployments until Operations enables it."""
    q = _pending_quote(login)
    at(2026, 12, 7, 23, 0)
    decide(login(SH), q["approval_id"])
    assert login(SH).get(f"/api/v1/sales/quotations/{q['id']}").json()["status"] == "sent"
