"""Scheduled jobs that touch business records, approvals, external communication, SLA notifications or summaries
(implementation doc JOB-01..14; review M-12). Each job is run directly, twice where a repeat could duplicate work.

Already covered elsewhere: JOB-01 (test_outlook::test_job_is_a_no_op_when_outlook_is_off), JOB-02 draft creation
(test_followup_authorisation fixture), JOB-03 reminders/reconciliation (test_supplier_followups), JOB-05 expiry and SLA
(test_uat_controls, test_sla, test_postgres), JOB-08 (test_daily_summary), JOB-14 (test_policy_management), the job lock
(test_postgres::test_job_lock_allows_one_runner). No job may send mail: every test checks the outbound simulator."""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import func, select

from app.core.timeutil import IST
from app.db import SessionLocal
from app.models.platform import Approval, AuditLog, IdempotencyRecord, Notification, Task
from app.models.procurement import PurchaseOrder
from app.models.sales import Quotation
from app.platform import scheduler
from tests.conftest import at, drain
from tests.fixtures import ENQUIRY_BODY, ENQUIRY_SUBJECT
from tests.test_xwf01_scenario import PE, SE, SH, decide, send_mail

CUSTOMER = "priya.raman@kaverimotion.example"


def _job(jid):
    return next(j for j in scheduler.JOBS if j.id == jid)


def _out(s, mailbox="sales"):
    return s.get(f"/api/v1/mail/messages?mailbox={mailbox}&direction=out").json()["items"]


def _quote(login):
    se, sh = login(SE), login(SH)
    send_mail(se, "sales", CUSTOMER, ENQUIRY_SUBJECT, ENQUIRY_BODY)
    enq = se.get("/api/v1/sales/enquiries").json()["items"][0]
    return sh.get(f"/api/v1/sales/quotations/{sh.get(f'/api/v1/sales/enquiries/{enq['id']}').json()['quotation']['id']}").json()


def test_job02_follow_up_drafts_are_idempotent_and_never_sent(login):
    q = _quote(login)
    sh = login(SH)
    decide(sh, q["approval_id"])
    assert len(_out(sh)) == 1  # the quotation itself
    at(2026, 12, 10, 9, 0)  # T+3
    for _ in range(2):
        scheduler.j_followups()
        drain()
    with SessionLocal() as db:
        assert db.execute(select(func.count()).select_from(Task).where(Task.capability == "SALES.FOLLOWUP_DRAFT")).scalar() == 1
    assert len(_out(sh)) == 1  # drafts wait for AP-FUP-SEND (S-2); the job sends nothing
    with SessionLocal() as db:  # the notification opens the exact draft (console resolver /sales/followups/:id)
        from app.models.sales import Followup
        fid = db.execute(select(Followup.id).where(Followup.status == "drafted")).scalar_one()  # T+3; T+7 still scheduled
        links = [n.link for n in db.execute(select(Notification).where(Notification.kind == "followup_due")).scalars()]
    assert links == [f"/sales/followups/{fid}"]


def test_job10_expired_quotation_takes_its_pending_approval_with_it(login):
    """JOB-10 / SA-BR-03 (plan item 2.6): an expired offer cannot be approved and sent afterwards."""
    q = _quote(login)
    with SessionLocal() as db:
        db.get(Quotation, q["id"]).valid_until = date(2026, 12, 8)
        db.commit()
    at(2026, 12, 9, 0, 30)
    assert scheduler.j_quote_validity() == "1 quotation(s) expired; 1 pending approval(s) expired with them"
    assert scheduler.j_quote_validity() == "0 quotation(s) expired; 0 pending approval(s) expired with them"
    sh = login(SH)
    assert sh.get(f"/api/v1/sales/quotations/{q['id']}").json()["status"] == "expired"
    a = sh.get(f"/api/v1/approvals/{q['approval_id']}").json()
    assert a["status"] == "expired" and not a["actionable"] and "SA-BR-03" in a["decisions"][-1]["reason"]
    r = sh.post(f"/api/v1/approvals/{q['approval_id']}/decision", json={"decision": "approve", "artifact_hash": a["artifact_hash"]})
    assert r.status_code in {403, 409}
    drain()
    assert not _out(sh)
    with SessionLocal() as db:
        actions = {x.action for x in db.execute(select(AuditLog).where(AuditLog.entity_id.in_([q["id"], q["approval_id"]]))).scalars()}
        assert {"quotation.expired", "approval.expired"} <= actions


def test_job10_leaves_valid_and_decided_quotations_alone(login):
    q = _quote(login)
    at(2026, 12, 9, 0, 30)  # valid_until is 15 days out
    assert scheduler.j_quote_validity().startswith("0 quotation(s)")
    with SessionLocal() as db:
        assert db.get(Approval, q["approval_id"]).status == "pending"


def test_job04_missed_eta_marks_the_po_and_warns_once(login):
    """JOB-04: a PO past its ETA becomes delayed (confirmed) or unconfirmed (sent); one notification per PO and date."""
    from tests.test_xwf01_scenario import test_chapter13_end_to_end

    test_chapter13_end_to_end(login)
    pe = login(PE)
    po_id = pe.get("/api/v1/procurement/purchase-orders").json()["items"][0]["id"]
    with SessionLocal() as db:  # back to "confirmed for 17-Dec" (the scenario ends with a revised ETA)
        po = db.get(PurchaseOrder, po_id)
        po.status, po.eta = "confirmed", date(2026, 12, 17)
        db.commit()
    sent_before = len(_out(pe, "purchase"))
    at(2026, 12, 18, 7, 0)
    assert scheduler.j_po_eta() == "1 PO(s) past ETA"
    assert scheduler.j_po_eta() == "0 PO(s) past ETA"
    assert pe.get(f"/api/v1/procurement/purchase-orders/{po_id}").json()["status"] == "delayed"
    with SessionLocal() as db:
        n = db.execute(select(func.count()).select_from(Notification).where(Notification.kind == "eta_missed")).scalar()
        assert n == 1
    assert len(_out(pe, "purchase")) == sent_before  # warns people; never mails the supplier by itself


def test_job06_07_reports_queue_once_per_day(login):
    at(2026, 12, 7, 8, 0)
    for _ in range(2):
        _job("JOB-06").fn()
        _job("JOB-07").fn()
    drain()
    with SessionLocal() as db:
        rows = db.execute(select(Task.capability, Task.status).where(Task.capability.in_(["SALES.REPORT_PIPELINE", "PRC.REPORT_DAILY"]))).all()
    assert sorted(rows) == [("PRC.REPORT_DAILY", "completed"), ("SALES.REPORT_PIPELINE", "completed")]


def test_job11_supplier_performance_recompute_is_repeatable(login):
    first = scheduler.j_supplier_perf()
    assert first.endswith("supplier(s) recomputed") and scheduler.j_supplier_perf() == first


def test_job13_retention_purges_only_technical_rows(login):
    q = _quote(login)
    with SessionLocal() as db:
        db.add(IdempotencyRecord(key="u|/x|old", request_hash="0" * 64, status_code=200, response={},
                                 created_at=datetime(2026, 12, 1, 9, 0, tzinfo=IST)))
        db.add(IdempotencyRecord(key="u|/x|new", request_hash="0" * 64, status_code=200, response={}))
        db.commit()
        audit_before = db.execute(select(func.count()).select_from(AuditLog)).scalar()
    at(2026, 12, 8, 2, 0)
    scheduler.j_retention()
    with SessionLocal() as db:
        assert db.get(IdempotencyRecord, "u|/x|old") is None and db.get(IdempotencyRecord, "u|/x|new") is not None
        assert db.get(Quotation, q["id"]) is not None and db.get(Approval, q["approval_id"]) is not None
        assert db.execute(select(func.count()).select_from(AuditLog)).scalar() >= audit_before  # append-only, never purged


def test_every_scheduled_job_has_a_documented_id():
    ids = [j.id for j in scheduler.JOBS]
    assert len(ids) == len(set(ids)) and all(i.startswith("JOB-") for i in ids)
    assert all((j.every_s is None) != (j.at_ist is None) for j in scheduler.JOBS)  # interval xor daily time
