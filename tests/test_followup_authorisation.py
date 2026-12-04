"""S-2 / review finding F-01: every customer follow-up email has an explicit, auditable authorisation record
(AP-FUP-SEND) bound to the exact message; nothing is sent without it (AG-02 §7.4, P-04 §1, §5.2, §8)."""
from __future__ import annotations

import pytest

from app.db import SessionLocal
from app.models.sales import Followup, Quotation
from app.platform import scheduler
from tests.conftest import at, drain
from tests.fixtures import ENQUIRY_BODY, ENQUIRY_SUBJECT
from tests.test_xwf01_scenario import PE, SE, SH, decide, send_mail

ADMIN = "admin@company.example"
SE2 = "sales.exec2@company.example"
CUSTOMER = "priya.raman@kaverimotion.example"


def _outbound(s):
    """Sent sales mail with full bodies (the list endpoint returns only a snippet)."""
    items = s.get("/api/v1/mail/messages?mailbox=sales&direction=out").json()["items"]
    return [s.get(f"/api/v1/mail/messages/{m['id']}").json() for m in items]


@pytest.fixture()
def fup(login):
    """A sent quotation (QUO-2026-0142) and its T+3 follow-up drafted by the agent."""
    se, sh = login(SE), login(SH)
    send_mail(se, "sales", CUSTOMER, ENQUIRY_SUBJECT, ENQUIRY_BODY)
    enq = se.get("/api/v1/sales/enquiries").json()["items"][0]
    qid = sh.get(f"/api/v1/sales/enquiries/{enq['id']}").json()["quotation"]["id"]
    q = sh.get(f"/api/v1/sales/quotations/{qid}").json()
    decide(sh, q["approval_id"])
    assert sh.get(f"/api/v1/sales/quotations/{q['id']}").json()["status"] == "sent"
    at(2026, 12, 10, 9, 0)  # T+3 business days after Mon 07-Dec
    scheduler.j_followups()
    drain()
    items = [f for f in se.get("/api/v1/sales/followups").json()["items"] if f["status"] == "drafted"]
    assert items, "agent should have drafted the T+3 follow-up"
    return se.get(f"/api/v1/sales/followups/{items[0]['id']}").json()


def _edit(s, f, subject, body):
    r = s.put(f"/api/v1/sales/followups/{f['id']}/draft", json={"subject": subject, "body": body},
              headers={"If-Match": str(f["row_version"])})
    assert r.status_code == 200, r.text
    return r.json()


def _request(s, f):
    r = s.post(f"/api/v1/sales/followups/{f['id']}/request-approval")
    assert r.status_code == 201, r.text
    return r.json()


def test_send_without_authorisation_is_refused(fup, login):
    se = login(SE)
    sent_before = len(_outbound(se))
    r = se.post(f"/api/v1/sales/followups/{fup['id']}/send", json={})
    assert r.status_code == 409 and r.json()["code"] == "APPROVAL_REQUIRED"
    apr = _request(se, fup)
    r = se.post(f"/api/v1/sales/followups/{fup['id']}/send", json={})  # requested but not yet decided
    assert r.status_code == 409 and r.json()["code"] == "APPROVAL_REQUIRED"
    assert len(_outbound(se)) == sent_before
    assert apr["required_roles"] == [["sales_head"]]


def test_owner_authorises_exact_message_and_full_record_is_kept(fup, login):
    se = login(SE)
    f = _edit(se, fup, "Following up on QUO-2026-0142", "Dear Priya,\nCould you confirm the order?\nRegards")
    assert f["content_version"] == fup["content_version"] + 1 and f["to"] == CUSTOMER
    apr = _request(se, f)
    a = se.get(f"/api/v1/approvals/{apr['approval_id']}").json()
    assert a["actionable"] and a["action"] == "AP-FUP-SEND" and a["artifact_hash"] == f["content_hash"]
    assert a["band"] is None and a["amount"] is None  # 2.3: communication approval, not a financial band
    assert a["package"]["2_artifact"]["body"] == "Dear Priya,\nCould you confirm the order?\nRegards"
    decide(se, apr["approval_id"])  # salesperson's own explicit, authenticated decision (P-04 §5.2 via matrix flag)
    r = se.post(f"/api/v1/sales/followups/{f['id']}/send", json={"artifact_hash": f["content_hash"]})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "sent" and not r.json()["duplicate"]
    mail = [m for m in _outbound(se) if m["subject"] == "Following up on QUO-2026-0142"]
    assert len(mail) == 1 and mail[0]["to_addrs"] == [CUSTOMER]

    rec = se.get(f"/api/v1/sales/followups/{f['id']}/authorisation").json()
    ap = rec["approvals"][0]
    approve = [d for d in ap["decisions"] if d["decision"] == "approve"][0]
    assert approve["by"] == "USR-SE-03" and approve["basis"] == "requester" and approve["roles"] == ["sales_exec"]
    assert approve["auth_method"] == "password+session" and approve["at"]
    assert ap["message"]["to"] == CUSTOMER and ap["message"]["subject"] == "Following up on QUO-2026-0142"
    assert ap["message"]["body"].startswith("Dear Priya") and ap["message"]["attachments"] == []
    assert ap["content_version"] == f["content_version"] and ap["execution_status"] == "executed"
    ex = rec["executions"][0]
    assert ex["status"] == "sent" and ex["approval_id"] == ap["approval_id"] and ex["trace_id"] and ex["provider_message_id"]
    sent = [h for h in rec["history"] if h["action"] == "followup.sent"][0]["details"]
    assert sent["approved_by"] == "USR-SE-03" and sent["approval_id"] == ap["approval_id"] and sent["to"] == CUSTOMER
    assert sent["content_hash"] == f["content_hash"] and sent["snapshot_id"] == ap["snapshot_id"] and sent["result"] == "sent"
    assert {"followup.edited", "approval.requested", "approval.approve", "execution.sent", "followup.sent"} <= {
        h["action"] for h in rec["history"]}


def test_other_salesperson_and_other_roles_cannot_authorise(fup, login):
    se, se2, pe, sh = login(SE), login(SE2), login(PE), login(SH)
    apr = _request(se, fup)
    a = se2.get(f"/api/v1/approvals/{apr['approval_id']}").json()
    assert not a["actionable"]
    for other in (se2, pe):
        r = other.post(f"/api/v1/approvals/{apr['approval_id']}/decision",
                       json={"decision": "approve", "artifact_hash": a["artifact_hash"]})
        assert r.status_code == 403 and r.json()["code"] == "NOT_APPROVER"
    decide(sh, apr["approval_id"])  # Sales Head may authorise (band role)
    rec = se.get(f"/api/v1/sales/followups/{fup['id']}/authorisation").json()
    d = [d for d in rec["approvals"][0]["decisions"] if d["decision"] == "approve"][0]
    assert d["by"] == "USR-SH-01" and d["basis"] == "role" and d["roles"] == ["sales_head"]


def test_edit_after_approval_cannot_be_sent_under_the_old_approval(fup, login):
    se = login(SE)
    apr = _request(se, fup)
    decide(se, apr["approval_id"])
    f = se.get(f"/api/v1/sales/followups/{fup['id']}").json()
    f2 = _edit(se, f, f["draft_subject"], f["draft_body"] + "\nP.S. We can also offer a discount.")
    assert f2["status"] == "drafted" and f2["approval_id"] is None
    r = se.post(f"/api/v1/sales/followups/{fup['id']}/send", json={})
    assert r.status_code == 409 and r.json()["code"] == "APPROVAL_REQUIRED"
    # Even if the row were forced back to the old approval, the execution service refuses (hash + version bound).
    with SessionLocal() as db:
        row = db.get(Followup, fup["id"])
        row.status, row.approval_id = "approved", apr["approval_id"]
        db.commit()
    r = se.post(f"/api/v1/sales/followups/{fup['id']}/send", json={})
    assert r.status_code == 409 and r.json()["code"] == "APPROVAL_INVALID"
    assert not [m for m in _outbound(se) if "discount" in m["body_text"]]


def test_edit_while_pending_supersedes_the_request(fup, login):
    se, sh = login(SE), login(SH)
    apr = _request(se, fup)
    a = sh.get(f"/api/v1/approvals/{apr['approval_id']}").json()
    stale = se.put(f"/api/v1/sales/followups/{fup['id']}/draft", json={"subject": "x", "body": "y"},
                   headers={"If-Match": str(fup["row_version"])})
    assert stale.status_code == 412  # optimistic concurrency: the request for approval changed the row
    _edit(se, se.get(f"/api/v1/sales/followups/{fup['id']}").json(), fup["draft_subject"], "Changed text")
    r = sh.post(f"/api/v1/approvals/{apr['approval_id']}/decision", json={"decision": "approve", "artifact_hash": a["artifact_hash"]})
    assert r.status_code == 409 and r.json()["code"] == "APPROVAL_NOT_PENDING"
    assert sh.get(f"/api/v1/approvals/{apr['approval_id']}").json()["status"] == "cancelled"


def test_displayed_text_must_match_stored_text(fup, login):
    se = login(SE)
    apr = _request(se, fup)
    decide(se, apr["approval_id"])
    r = se.post(f"/api/v1/sales/followups/{fup['id']}/send", json={"artifact_hash": "0" * 64})
    assert r.status_code == 409 and r.json()["code"] == "ARTIFACT_CHANGED"


def test_request_cannot_change_recipient_or_text(fup, login):
    se = login(SE)
    apr = _request(se, fup)
    decide(se, apr["approval_id"])
    r = se.post(f"/api/v1/sales/followups/{fup['id']}/send",
                json={"to": "attacker@evil.example", "subject": "x", "body": "other text"})
    assert r.status_code == 200, r.text
    out = [m for m in _outbound(se) if m["subject"] == fup["draft_subject"]]
    assert len(out) == 1 and out[0]["to_addrs"] == [CUSTOMER] and out[0]["body_text"] == fup["draft_body"]
    assert not [m for m in _outbound(se) if "attacker@evil.example" in m["to_addrs"]]


def test_recipient_changed_after_approval_is_refused(fup, login):
    se = login(SE)
    apr = _request(se, fup)
    decide(se, apr["approval_id"])
    with SessionLocal() as db:
        q = db.get(Quotation, fup["quotation_id"])
        q.contact_email = "someone.else@kaverimotion.example"
        db.commit()
    r = se.post(f"/api/v1/sales/followups/{fup['id']}/send", json={})
    assert r.status_code == 409 and r.json()["code"] == "APPROVAL_INVALID"
    assert not [m for m in _outbound(se) if "someone.else@kaverimotion.example" in m["to_addrs"]]


def test_duplicate_send_is_suppressed(fup, login):
    se = login(SE)
    apr = _request(se, fup)
    decide(se, apr["approval_id"])
    first = se.post(f"/api/v1/sales/followups/{fup['id']}/send", json={}).json()
    second = se.post(f"/api/v1/sales/followups/{fup['id']}/send", json={})
    assert second.status_code == 200 and second.json()["duplicate"] and second.json()["execution_id"] == first["execution_id"]
    assert len([m for m in _outbound(se) if m["subject"] == fup["draft_subject"]]) == 1
    r = se.put(f"/api/v1/sales/followups/{fup['id']}/draft", json={"subject": "x", "body": "y"},
               headers={"If-Match": str(se.get(f"/api/v1/sales/followups/{fup['id']}").json()["row_version"])})
    assert r.status_code == 409  # a sent follow-up can no longer change


def test_send_failure_is_recorded_and_retry_sends_once(fup, login):
    se, ad = login(SE), login(ADMIN)
    apr = _request(se, fup)
    decide(se, apr["approval_id"])
    ad.put("/api/v1/policies/fault_injection", json={"value": {"mail_send_fail": 1, "peer_unavailable": []}})
    r = se.post(f"/api/v1/sales/followups/{fup['id']}/send", json={})
    assert r.status_code == 502 and r.json()["code"] == "SEND_FAILED"
    f = se.get(f"/api/v1/sales/followups/{fup['id']}").json()
    assert f["status"] == "failed"
    assert any(n["kind"] == "send_failed" for n in se.get("/api/v1/notifications").json()["items"])
    rec = se.get(f"/api/v1/sales/followups/{fup['id']}/authorisation").json()
    assert rec["executions"][0]["status"] == "failed" and rec["executions"][0]["error"]
    ad.put("/api/v1/policies/fault_injection", json={"value": {"mail_send_fail": 0, "peer_unavailable": []}})
    r = se.post(f"/api/v1/sales/followups/{fup['id']}/send", json={})
    assert r.status_code == 200 and r.json()["status"] == "sent"
    rec = se.get(f"/api/v1/sales/followups/{fup['id']}/authorisation").json()
    assert len(rec["executions"]) == 1 and rec["executions"][0]["attempts"] == 2 and rec["executions"][0]["status"] == "sent"
    assert len([m for m in _outbound(se) if m["subject"] == fup["draft_subject"]]) == 1


def test_requester_right_is_only_where_the_matrix_says_so(fresh_db):
    """Only AP-FUP-SEND carries the P-04 §5.2 requester flag; AP-QUO-SEND (owner refused: test_xwf01) and supplier
    follow-ups do not."""
    from app.platform import policies

    with SessionLocal() as db:
        assert policies.requester_may_approve(db, "AP-FUP-SEND")
        for action in ("AP-QUO-SEND", "AP-DISC", "AP-RFQ-SEND", "AP-PO-ISSUE", "AP-SUP-FUP-SEND", "UNKNOWN"):
            assert not policies.requester_may_approve(db, action)


def test_customer_reply_after_approval_closes_the_follow_up(fup, login):
    se = login(SE)
    apr = _request(se, fup)
    decide(se, apr["approval_id"])
    q = se.get(f"/api/v1/sales/quotations/{fup['quotation_id']}").json()
    send_mail(se, "sales", CUSTOMER, f"Re: Quotation {q['id']}", "Thanks, we are reviewing internally and will revert.",
              in_reply_to=q["sent_message_id"])
    f = se.get(f"/api/v1/sales/followups/{fup['id']}").json()
    assert f["status"] == "skipped"
    r = se.post(f"/api/v1/sales/followups/{fup['id']}/send", json={})
    assert r.status_code == 409
    assert not [m for m in _outbound(se) if m["subject"] == fup["draft_subject"]]


def test_stage1_matrix_rows_move_to_communication_policy_without_touching_edits(fresh_db):
    """2.3: databases seeded during Stage 1 hold AP-FUP-SEND / AP-SUP-FUP-SEND as B1 matrix rows. The seed removes
    them only when unchanged (audited); an edited row is never removed."""
    from sqlalchemy import select

    from app.models.platform import AuditLog, Policy
    from app.platform import policies

    with SessionLocal() as db:
        row = db.get(Policy, "approval_matrix")
        row.value = {**row.value, "AP-FUP-SEND": {"B1": [["sales_head"]], "requester_may_approve": True},
                     "AP-SUP-FUP-SEND": {"B1": [["purchase_manager"]]}}  # second one edited by someone
        db.commit()
        policies.seed_defaults(db)
        db.commit()
        value = db.get(Policy, "approval_matrix").value
        assert "AP-FUP-SEND" not in value and value["AP-SUP-FUP-SEND"] == {"B1": [["purchase_manager"]]}
        rec = db.execute(select(AuditLog).where(AuditLog.action == "policy.matrix_actions_moved")).scalar_one()
        assert list(rec.details["removed"]) == ["AP-FUP-SEND"]
        assert policies.communication_rule(db, "AP-FUP-SEND")["roles"] == [["sales_head"]]
