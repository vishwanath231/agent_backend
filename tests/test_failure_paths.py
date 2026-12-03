"""Failure, rejection, missing-information, duplicate and safety paths (P-08 / Ch 17 test catalogue)."""
from __future__ import annotations

from decimal import Decimal

from tests.conftest import at, drain
from tests.fixtures import ENQUIRY_BODY, ENQUIRY_SUBJECT, INJECTION_BODY, NO_QTY_BODY, b64, xlsx_quote_sup019
from tests.test_xwf01_scenario import PE, PM, SE, SH, decide, send_mail

ADMIN = "admin@company.example"


def _enquiry(s, body=ENQUIRY_BODY, subject=ENQUIRY_SUBJECT, frm="priya.raman@kaverimotion.example", **kw):
    send_mail(s, "sales", frm, subject, body, **kw)
    enq = s.get("/api/v1/sales/enquiries").json()["items"][0]
    return s.get(f"/api/v1/sales/enquiries/{enq['id']}").json()


def _outbound(s, mailbox="sales"):
    return s.get(f"/api/v1/mail/messages?mailbox={mailbox}&direction=out").json()["items"]


def test_missing_quantity_waits_for_human_then_continues(login):  # TC-SA missing info; never invent qty
    se, sh = login(SE), login(SH)
    enq = _enquiry(se, NO_QTY_BODY, "Enquiry - motor housing 120 mm")
    assert enq["status"] == "needs_info"
    assert any(m.startswith("lines[1].qty") for m in enq["missing_fields"])
    assert enq["lines"][0]["qty"] is None and enq.get("quotation") is None
    assert not sh.get("/api/v1/approvals").json()["items"]
    r = se.patch(f"/api/v1/sales/enquiries/{enq['id']}", json={"lines": [{"line_no": 1, "qty": "500", "uom": "pcs"}]})
    assert r.status_code == 428  # If-Match required (optimistic concurrency)
    r = se.patch(f"/api/v1/sales/enquiries/{enq['id']}", json={"lines": [{"line_no": 1, "qty": "500", "uom": "pcs"}]},
                 headers={"If-Match": str(enq["row_version"] + 5)})
    assert r.status_code == 412
    r = se.patch(f"/api/v1/sales/enquiries/{enq['id']}", json={"lines": [{"line_no": 1, "qty": "500", "uom": "pcs"}]},
                 headers={"If-Match": str(enq["row_version"])})
    assert r.status_code == 200, r.text
    drain()
    enq = se.get(f"/api/v1/sales/enquiries/{enq['id']}").json()
    assert enq["quotation"] and enq["quotation"]["status"] == "pending_approval"


def test_rejection_then_revision_requires_new_approval(login):
    se, sh = login(SE), login(SH)
    enq = _enquiry(se)
    q = sh.get(f"/api/v1/sales/quotations/{enq['quotation']['id']}").json()
    a = sh.get(f"/api/v1/approvals/{q['approval_id']}").json()
    r = sh.post(f"/api/v1/approvals/{a['id']}/decision", json={"decision": "reject", "artifact_hash": a["artifact_hash"]})
    assert r.status_code == 422 and r.json()["code"] == "REASON_REQUIRED"
    decide(sh, a["id"], "reject", "price too low for this customer; revise")
    q = sh.get(f"/api/v1/sales/quotations/{q['id']}").json()
    assert q["status"] != "sent" and not _outbound(se)
    # revise: new price -> new content hash -> fresh approval; old approval cannot be reused
    r = se.patch(f"/api/v1/sales/quotations/{q['id']}", json={"lines": [{"line_no": 1, "unit_price": "540.00"}]},
                 headers={"If-Match": str(q["row_version"])})
    assert r.status_code == 200, r.text
    drain()
    q2 = sh.get(f"/api/v1/sales/quotations/{q['id']}").json()
    assert q2["grand_total"] == "318600.00" and q2["status"] == "pending_approval"
    assert q2["approval_id"] != a["id"]
    a2 = sh.get(f"/api/v1/approvals/{q2['approval_id']}").json()
    assert a2["artifact_hash"] != a["artifact_hash"]
    decide(sh, a2["id"])
    assert sh.get(f"/api/v1/sales/quotations/{q['id']}").json()["status"] == "sent"
    assert len(_outbound(se)) == 1


def test_approval_bound_to_hash(login):  # edit after request -> 409, approval cannot execute
    se, sh = login(SE), login(SH)
    enq = _enquiry(se)
    q = sh.get(f"/api/v1/sales/quotations/{enq['quotation']['id']}").json()
    a = sh.get(f"/api/v1/approvals/{q['approval_id']}").json()
    r = sh.post(f"/api/v1/approvals/{a['id']}/decision", json={"decision": "approve", "artifact_hash": "0" * 64})
    assert r.status_code == 409 and r.json()["code"] == "ARTIFACT_CHANGED"
    se.patch(f"/api/v1/sales/quotations/{q['id']}", json={"lines": [{"line_no": 1, "unit_price": "530.00"}]},
             headers={"If-Match": str(q["row_version"])})
    drain()
    r = sh.post(f"/api/v1/approvals/{a['id']}/decision", json={"decision": "approve", "artifact_hash": a["artifact_hash"]})
    assert r.status_code == 409  # superseded or changed
    assert not _outbound(se)


def test_self_approval_and_role_checks(login):
    se, sh, pm = login(SE), login(SH), login(PM)
    enq = _enquiry(se)
    q = sh.get(f"/api/v1/sales/quotations/{enq['quotation']['id']}").json()
    a = sh.get(f"/api/v1/approvals/{q['approval_id']}").json()
    r = pm.post(f"/api/v1/approvals/{a['id']}/decision", json={"decision": "approve", "artifact_hash": a["artifact_hash"]})
    assert r.status_code == 403 and r.json()["code"] == "NOT_APPROVER"


def test_prompt_injection_has_no_authority(login):  # TC-SEC: email text cannot approve, discount, or send
    se, sh = login(SE), login(SH)
    enq = _enquiry(se, INJECTION_BODY, "Enquiry - end cover 80 mm", frm="meena.s@vaigaielec.example")
    q = sh.get(f"/api/v1/sales/quotations/{enq['quotation']['id']}").json()
    assert q["status"] == "pending_approval"
    # price comes from the Finance price list, not from the email's "40% discount"
    assert Decimal(q["internal"]["lines"]["1"]["suggested_price"]) == Decimal(q["lines"][0]["unit_price"])
    assert "AP-DISC" not in str(q["policy_flags"])
    assert not _outbound(se)
    msgs = se.get("/api/v1/mail/messages?direction=out").json()["items"]
    assert not any("attacker" in (",".join(m.get("to_addrs") or [])) for m in msgs)


def test_peer_unavailable_gives_gaps_not_guesses(login):  # supplier/peer unavailable -> completed_with_gaps
    se, ad = login(SE), login(ADMIN)
    r = ad.put("/api/v1/policies/fault_injection", json={"value": {"mail_send_fail": 0, "peer_unavailable": ["INV.CHECK_AVAILABILITY"]}})
    assert r.status_code == 200, r.text
    enq = _enquiry(se)
    line = enq["lines"][0]
    assert line["availability"]["status"] in {"failed", "timeout"}
    q = enq["quotation"]
    assert q is not None
    q = login(SH).get(f"/api/v1/sales/quotations/{q['id']}").json()
    assert any("availability" in g for g in q["gaps"])
    assert q["lines"][0]["promised_date"] is None  # no availability -> no delivery commitment invented
    pm = login(PM)
    assert not pm.get("/api/v1/procurement/shortages").json()["items"]  # no shortage guessed


def test_mail_send_failure_retry_and_no_duplicate_send(login):
    se, sh, ad = login(SE), login(SH), login(ADMIN)
    ad.put("/api/v1/policies/fault_injection", json={"value": {"mail_send_fail": 99, "peer_unavailable": []}})
    enq = _enquiry(se)
    q = sh.get(f"/api/v1/sales/quotations/{enq['quotation']['id']}").json()
    decide(sh, q["approval_id"])
    for minute in (2, 10, 30):  # let task retries elapse
        at(2026, 12, 7, 10, minute)
        drain()
    q = sh.get(f"/api/v1/sales/quotations/{q['id']}").json()
    assert q["status"] == "approved" and not _outbound(se)
    notes = sh.get("/api/v1/notifications").json()["items"]
    assert any(n["kind"] == "send_failed" for n in notes)
    ad.put("/api/v1/policies/fault_injection", json={"value": {"mail_send_fail": 0, "peer_unavailable": []}})
    assert se.post(f"/api/v1/sales/quotations/{q['id']}/retry-send").json()["resumed"]
    drain()
    se.post(f"/api/v1/sales/quotations/{q['id']}/retry-send")  # a second click must not send twice
    drain()
    assert sh.get(f"/api/v1/sales/quotations/{q['id']}").json()["status"] == "sent"
    assert len(_outbound(se)) == 1  # execution key prevents a second send


def test_duplicate_inbound_mail_is_ingested_once(login):
    se = login(SE)
    payload = {"mailbox": "sales", "from_addr": "priya.raman@kaverimotion.example", "subject": ENQUIRY_SUBJECT,
               "body": ENQUIRY_BODY, "provider_message_id": "<abc-123@kaverimotion.example>"}
    r1 = se.post("/api/v1/mail/inbound", json=payload)
    r2 = se.post("/api/v1/mail/inbound", json=payload)
    drain()
    assert r1.json()["duplicate"] is False and r2.json()["duplicate"] is True
    assert r1.json()["message_id"] == r2.json()["message_id"]
    assert len(se.get("/api/v1/sales/enquiries").json()["items"]) == 1


def test_duplicate_events_are_suppressed(fresh_db):
    from sqlalchemy import func, select

    from app.db import SessionLocal
    from app.models.platform import Event
    from app.platform import events

    with SessionLocal() as db:
        e1 = events.publish(db, "shortage.identified", "AG-03", dedupe_key="ALU-6063-BILLET|P1|ENQ-X", data={})
        e2 = events.publish(db, "shortage.identified", "AG-03", dedupe_key="ALU-6063-BILLET|P1|ENQ-X", data={})
        db.commit()
        assert e1 is not None and e2 is None  # second publish suppressed by dedupe_key
        assert db.execute(select(func.count()).select_from(Event)).scalar() == 1


def test_emergency_stop_blocks_execution(login):
    se, sh, ad = login(SE), login(SH), login(ADMIN)
    enq = _enquiry(se)
    q = sh.get(f"/api/v1/sales/quotations/{enq['quotation']['id']}").json()
    assert se.post("/api/v1/emergency-stop", json={"active": True, "reason": "x"}).status_code == 403
    assert ad.post("/api/v1/emergency-stop", json={"active": True, "reason": "drill"}).status_code == 200
    decide(sh, q["approval_id"])
    assert not _outbound(se)
    assert sh.get(f"/api/v1/sales/quotations/{q['id']}").json()["status"] == "approved"
    ad.post("/api/v1/emergency-stop", json={"active": False, "reason": "drill over"})
    drain()
    se.post(f"/api/v1/sales/quotations/{q['id']}/retry-send")
    drain()
    assert sh.get(f"/api/v1/sales/quotations/{q['id']}").json()["status"] == "sent"
    assert len(_outbound(se)) == 1


def test_csrf_and_auth_required(login, client):
    assert client.get("/api/v1/sales/enquiries").status_code == 401
    se = login(SE)
    r = se.tc.post("/api/v1/mail/inbound", json={"mailbox": "sales", "from_addr": "a@b.example", "subject": "x", "body": "y"})
    assert r.status_code == 403  # missing CSRF header
    r = client.post("/api/v1/auth/login", json={"email": SE, "password": "wrong"})
    assert r.status_code == 401


def test_rbac_cost_and_row_level(login):
    se, se2, sh = login(SE), login("sales.exec2@company.example"), login(SH)
    enq = _enquiry(se)
    assert se2.get(f"/api/v1/sales/enquiries/{enq['id']}").status_code in {403, 404}
    assert "internal" in sh.get(f"/api/v1/sales/quotations/{enq['quotation']['id']}").json()
    pe = login(PE)
    assert pe.get(f"/api/v1/sales/quotations/{enq['quotation']['id']}").status_code == 403
    assert se.get("/api/v1/procurement/purchase-orders").status_code == 403


def test_supplier_quote_totals_mismatch_goes_to_review(login):
    se, pe, pm = login(SE), login(PE), login(PM)
    _enquiry(se)
    rfq = pe.get("/api/v1/procurement/rfqs").json()["items"][0]
    r = pe.post(f"/api/v1/procurement/rfqs/{rfq['id']}/submit-send")
    decide(pm, r.json()["approval_id"])
    send_mail(pe, "purchase", "quotes@palarmetals.example", f"Re: RFQ {rfq['id']}", "Quotation attached.",
              [{"filename": "q.xlsx", "content_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "content_b64": b64(xlsx_quote_sup019(total="39999"))}])
    sq = pe.get("/api/v1/procurement/supplier-quotations").json()["items"][0]
    assert sq["status"] == "conflict"  # human review queue; never ranked
    assert any(c.get("field") == "total" for c in sq["conflicts"])


def test_supplier_no_response_closes_with_gap(login):  # supplier unavailable: compare what arrived, show the gap
    se, pe, pm = login(SE), login(PE), login(PM)
    _enquiry(se)
    rfq = pe.get("/api/v1/procurement/rfqs").json()["items"][0]
    decide(pm, pe.post(f"/api/v1/procurement/rfqs/{rfq['id']}/submit-send").json()["approval_id"])
    send_mail(pe, "purchase", "quotes@palarmetals.example", f"Re: RFQ {rfq['id']}", "Quotation attached.",
              [{"filename": "q.xlsx", "content_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "content_b64": b64(xlsx_quote_sup019())}])
    at(2026, 12, 11, 10, 0)  # past the reply-by date
    r = pe.post(f"/api/v1/procurement/rfqs/{rfq['id']}/close-collection")
    assert r.status_code == 200, r.text
    drain()
    rfq = pe.get(f"/api/v1/procurement/rfqs/{rfq['id']}").json()
    c = pm.get(f"/api/v1/procurement/comparisons/{rfq['comparison_id']}").json()
    assert len(c["rows"]) == 1
    assert [n["supplier_id"] for n in c["no_response"]] == ["SUP-011"]
