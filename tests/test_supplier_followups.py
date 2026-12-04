"""S-3 / review findings F-02, M-02, M-03: supplier RFQ reminders (PR-BR-07) are drafted automatically, but sent only
after an explicit AP-SUP-FUP-SEND approval, once, in the same RFQ thread, through the execution service.
(Delay follow-ups, WF-04 step 5, are covered end to end in test_xwf01_scenario.)"""
from __future__ import annotations

import pytest

from app.db import SessionLocal
from app.models.procurement import Supplier
from app.platform import scheduler
from tests.conftest import at, drain
from tests.fixtures import ENQUIRY_BODY, ENQUIRY_SUBJECT
from tests.test_xwf01_scenario import PE, PM, SE, SH, decide, send_mail

ADMIN = "admin@company.example"
SUPPLIER_EMAIL = {"SUP-011": "sales@nilgirialloys.example", "SUP-019": "quotes@palarmetals.example",
                  "SUP-044": "sales@konkannf.example"}


def _outbound(s):
    items = s.get("/api/v1/mail/messages?mailbox=purchase&direction=out").json()["items"]
    return [s.get(f"/api/v1/mail/messages/{m['id']}").json() for m in items]


@pytest.fixture()
def rfq(login):
    """RFQ-2026-0121 sent to SUP-011, SUP-019 and SUP-044 (Chapter 13), then JOB-03 drafts reminders next day."""
    se, sh, pe, pm = login(SE), login(SH), login(PE), login(PM)
    send_mail(se, "sales", "priya.raman@kaverimotion.example", ENQUIRY_SUBJECT, ENQUIRY_BODY)
    enq = se.get("/api/v1/sales/enquiries").json()["items"][0]
    qid = sh.get(f"/api/v1/sales/enquiries/{enq['id']}").json()["quotation"]["id"]
    decide(sh, sh.get(f"/api/v1/sales/quotations/{qid}").json()["approval_id"])
    r = pe.get("/api/v1/procurement/rfqs").json()["items"][0]
    pe.post(f"/api/v1/procurement/rfqs/{r['id']}/suppliers",
            json={"supplier_id": "SUP-044", "exception_reason": "price discovery; supplier under qualification"})
    decide(pm, pe.post(f"/api/v1/procurement/rfqs/{r['id']}/submit-send").json()["approval_id"])
    r = pe.get(f"/api/v1/procurement/rfqs/{r['id']}").json()
    assert r["status"] == "open" and len(r["suppliers"]) == 3
    at(2026, 12, 8, 9, 0)
    scheduler.j_rfq_due()
    drain()
    return r


def _reminders(s, rfq_id, **params):
    q = "&".join(f"{k}={v}" for k, v in {"rfq_id": rfq_id, **params}.items())
    return s.get(f"/api/v1/procurement/supplier-followups?{q}").json()["items"]


def _one(s, rfq, supplier_id):
    return [x for x in _reminders(s, rfq["id"]) if x["supplier_id"] == supplier_id][0]


def test_reminders_are_drafted_with_an_approval_request_and_nothing_is_sent(rfq, login):
    pe = login(PE)
    sent_before = len(_outbound(pe))
    rems = _reminders(pe, rfq["id"])
    assert {x["supplier_id"] for x in rems} == set(SUPPLIER_EMAIL)
    for x in rems:
        assert x["kind"] == "rfq_reminder" and x["status"] == "pending_approval" and x["sequence"] == 1
        assert x["to"] == SUPPLIER_EMAIL[x["supplier_id"]] and x["subject"].startswith("Re: ")
        a = pe.get(f"/api/v1/approvals/{x['approval_id']}").json()
        assert a["action"] == "AP-SUP-FUP-SEND" and a["requested_by"] == "AG-04" and a["artifact_hash"] == x["content_hash"]
        assert a["required_roles"] == [["purchase_exec", "purchase_manager"]] and a["actionable"] and a["band"] is None
    # next day's job does not stack a second draft on an unsent one
    at(2026, 12, 9, 9, 0)
    scheduler.j_rfq_due()
    drain()
    assert len(_reminders(pe, rfq["id"])) == 3
    assert len(_outbound(pe)) == sent_before


def test_send_needs_approval_then_goes_once_in_the_rfq_thread(rfq, login):
    pe = login(PE)
    x = _one(pe, rfq, "SUP-019")
    r = pe.post(f"/api/v1/procurement/supplier-followups/{x['id']}/send", json={})
    assert r.status_code == 409 and r.json()["code"] == "APPROVAL_REQUIRED"
    decide(pe, x["approval_id"])  # agent requested it, so the purchase executive may approve it
    r = pe.post(f"/api/v1/procurement/supplier-followups/{x['id']}/send", json={"artifact_hash": x["content_hash"]})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "sent" and not r.json()["duplicate"]
    again = pe.post(f"/api/v1/procurement/supplier-followups/{x['id']}/send", json={})
    assert again.status_code == 200 and again.json()["duplicate"] and again.json()["execution_id"] == r.json()["execution_id"]
    mails = [m for m in _outbound(pe) if m["subject"] == x["subject"] and m["to_addrs"] == [SUPPLIER_EMAIL["SUP-019"]]
             and m["body_text"] == x["body"]]
    assert len(mails) == 1
    rs = [s for s in pe.get(f"/api/v1/procurement/rfqs/{rfq['id']}").json()["suppliers"] if s["supplier_id"] == "SUP-019"][0]
    assert mails[0]["thread_id"] == rs["thread_id"] and mails[0]["in_reply_to"] == rs["sent_message_id"]  # PR-BR-07
    assert rs["reminders_sent"] == 1
    rec = pe.get(f"/api/v1/procurement/supplier-followups/{x['id']}/authorisation").json()
    d = [d for d in rec["approvals"][0]["decisions"] if d["decision"] == "approve"][0]
    assert d["by"] == "USR-PE-01" and d["roles"] == ["purchase_exec"] and d["basis"] == "role"
    assert rec["approvals"][0]["message"]["to"] == SUPPLIER_EMAIL["SUP-019"]
    assert rec["executions"][0]["status"] == "sent" and rec["executions"][0]["trace_id"]
    sent = [h for h in rec["history"] if h["action"] == "supplier_followup.sent"][0]["details"]
    assert sent["approved_by"] == "USR-PE-01" and sent["result"] == "sent" and sent["execution_id"] == rec["executions"][0]["execution_id"]


def test_edited_reminder_needs_a_second_person(rfq, login):
    pe, pm = login(PE), login(PM)
    x = _one(pe, rfq, "SUP-011")
    r = pe.put(f"/api/v1/procurement/supplier-followups/{x['id']}/draft",
               json={"subject": x["subject"], "body": x["body"] + "\nPlease reply by Thursday."},
               headers={"If-Match": str(x["row_version"])})
    assert r.status_code == 200 and r.json()["status"] == "drafted" and r.json()["content_version"] == 2
    assert pe.get(f"/api/v1/approvals/{x['approval_id']}").json()["status"] == "cancelled"
    req = pe.post(f"/api/v1/procurement/supplier-followups/{x['id']}/request-approval")
    assert req.status_code == 201, req.text
    a = pe.get(f"/api/v1/approvals/{req.json()['approval_id']}").json()
    r = pe.post(f"/api/v1/approvals/{a['id']}/decision", json={"decision": "approve", "artifact_hash": a["artifact_hash"]})
    assert r.status_code == 403 and r.json()["code"] == "SELF_APPROVAL"
    decide(pm, a["id"])
    assert pe.post(f"/api/v1/procurement/supplier-followups/{x['id']}/send", json={}).status_code == 200
    assert [m for m in _outbound(pe) if "Please reply by Thursday." in m["body_text"]]


def test_editor_cannot_approve_even_when_someone_else_requested(rfq, login):
    """Separation of duties (ADR-017, A-S3-1): the person who wrote the current text is a requester for SoD purposes,
    so PE editing and PM requesting leaves neither of them able to approve; the inbox does not offer it either."""
    pe, pm = login(PE), login(PM)
    x = _one(pe, rfq, "SUP-019")
    r = pe.put(f"/api/v1/procurement/supplier-followups/{x['id']}/draft",
               json={"subject": x["subject"], "body": x["body"] + "\nEdited by the purchase executive."},
               headers={"If-Match": str(x["row_version"])})
    assert r.status_code == 200
    req = pm.post(f"/api/v1/procurement/supplier-followups/{x['id']}/request-approval")
    assert req.status_code == 201, req.text
    a = pm.get(f"/api/v1/approvals/{req.json()['approval_id']}").json()
    assert a["requested_by"] == pm.user["id"] and a["requested_for_user"] == pe.user["id"]
    for s in (pe, pm):
        assert s.get(f"/api/v1/approvals/{a['id']}").json()["actionable"] is False
        d = s.post(f"/api/v1/approvals/{a['id']}/decision", json={"decision": "approve", "artifact_hash": a["artifact_hash"]})
        assert d.status_code == 403 and d.json()["code"] == "SELF_APPROVAL"
    # An unedited agent draft has no editor: any purchase executive or manager may approve it.
    y = _one(pe, rfq, "SUP-011")
    assert pe.get(f"/api/v1/approvals/{y['approval_id']}").json()["requested_for_user"] is None


def test_roles_without_authority_cannot_approve_or_send(rfq, login):
    pe = login(PE)
    x = _one(pe, rfq, "SUP-011")
    a = pe.get(f"/api/v1/approvals/{x['approval_id']}").json()
    for email in (SE, SH, "finance@company.example"):
        r = login(email).post(f"/api/v1/approvals/{a['id']}/decision", json={"decision": "approve", "artifact_hash": a["artifact_hash"]})
        assert r.status_code == 403
    for email in ("stores@company.example", SE, ADMIN):
        assert login(email).post(f"/api/v1/procurement/supplier-followups/{x['id']}/send", json={}).status_code == 403


def test_reply_after_approval_stops_the_reminder_and_reconciliation_cancels_the_rest(rfq, login):
    pe = login(PE)
    x = _one(pe, rfq, "SUP-044")
    decide(pe, x["approval_id"])
    send_mail(pe, "purchase", SUPPLIER_EMAIL["SUP-044"], f"Re: RFQ {rfq['id']}", "We regret, we cannot quote this time.")
    r = pe.post(f"/api/v1/procurement/supplier-followups/{x['id']}/send", json={})
    assert r.status_code == 409 and r.json()["code"] == "FOLLOWUP_NOT_NEEDED"
    pending = _one(pe, rfq, "SUP-011")
    send_mail(pe, "purchase", SUPPLIER_EMAIL["SUP-011"], f"Re: RFQ {rfq['id']}", "We regret, we cannot quote this time.")
    at(2026, 12, 8, 10, 0)
    scheduler.j_rfq_due()
    drain()
    assert _one(pe, rfq, "SUP-044")["status"] == "cancelled"
    assert _one(pe, rfq, "SUP-011")["status"] == "cancelled"
    assert pe.get(f"/api/v1/approvals/{pending['approval_id']}").json()["status"] == "cancelled"
    assert not [m for m in _outbound(pe) if m["subject"] == x["subject"] and m["to_addrs"] == [SUPPLIER_EMAIL["SUP-044"]]]


def test_supplier_address_changed_after_approval_is_refused(rfq, login):
    pe = login(PE)
    x = _one(pe, rfq, "SUP-019")
    decide(pe, x["approval_id"])
    with SessionLocal() as db:
        db.get(Supplier, "SUP-019").email = "other@palarmetals.example"
        db.commit()
    r = pe.post(f"/api/v1/procurement/supplier-followups/{x['id']}/send", json={})
    assert r.status_code == 409 and r.json()["code"] == "APPROVAL_INVALID"
    assert not [m for m in _outbound(pe) if "other@palarmetals.example" in m["to_addrs"]]


def test_send_failure_is_recorded_and_retry_sends_once(rfq, login):
    pe, ad = login(PE), login(ADMIN)
    x = _one(pe, rfq, "SUP-011")
    decide(pe, x["approval_id"])
    ad.put("/api/v1/policies/fault_injection", json={"value": {"mail_send_fail": 1, "peer_unavailable": []}})
    r = pe.post(f"/api/v1/procurement/supplier-followups/{x['id']}/send", json={})
    assert r.status_code == 502 and r.json()["code"] == "SEND_FAILED"
    assert pe.get(f"/api/v1/procurement/supplier-followups/{x['id']}").json()["status"] == "failed"
    assert any(n["kind"] == "send_failed" for n in pe.get("/api/v1/notifications").json()["items"])
    ad.put("/api/v1/policies/fault_injection", json={"value": {"mail_send_fail": 0, "peer_unavailable": []}})
    r = pe.post(f"/api/v1/procurement/supplier-followups/{x['id']}/send", json={})
    assert r.status_code == 200 and r.json()["status"] == "sent"
    rec = pe.get(f"/api/v1/procurement/supplier-followups/{x['id']}/authorisation").json()
    assert len(rec["executions"]) == 1 and rec["executions"][0]["attempts"] == 2
    assert len([m for m in _outbound(pe) if m["subject"] == x["subject"] and m["to_addrs"] == [SUPPLIER_EMAIL["SUP-011"]]]) == 1


def test_uniqueness_is_per_transaction_not_per_supplier(rfq, login):
    """2.3: SUP-011 on a second RFQ gets its own reminder; a second active reminder for the same RFQ is impossible."""
    from sqlalchemy.exc import IntegrityError

    from app.agents.procurement import supplier_followups as sfu
    from app.models.procurement import Rfq, RfqSupplier, SupplierFollowup

    pe = login(PE)
    first = _one(pe, rfq, "SUP-011")
    with SessionLocal() as db:
        db.add(Rfq(id="RFQ-T-0002", pr_id=rfq["pr_id"], status="open", item_id=rfq["item_id"]))
        db.flush()
        rs = RfqSupplier(rfq_id="RFQ-T-0002", supplier_id="SUP-011", status="sent", email_subject="RFQ RFQ-T-0002")
        db.add(rs)
        db.flush()
        second = sfu.draft_reminder(db, db.get(Rfq, "RFQ-T-0002"), rs, "Re: RFQ RFQ-T-0002", "Reminder text")
        assert second is not None and second.id != first["id"]
        assert sfu.draft_reminder(db, db.get(Rfq, "RFQ-T-0002"), rs, "Re: again", "again") is None  # no stacking
        db.commit()
    with SessionLocal() as db:  # the database itself refuses a second active reminder for the same RFQ + supplier
        dup = SupplierFollowup(id="SFU-T-DUP", kind="rfq_reminder", supplier_id="SUP-011", rfq_id=rfq["id"], sequence=9,
                               subject="x", body="y", dedupe_key="test|dup", status="drafted")
        db.add(dup)
        with pytest.raises(IntegrityError):
            db.flush()
