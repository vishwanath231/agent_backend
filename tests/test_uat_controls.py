"""Stage 2 / plan item 1.5 (review M-12): automated evidence for the documented UAT controls that had none.

Sources: AG-02 §14 (UAT-SA-01..10), AG-04 §13 (UAT-PR-01..08), P-04 §11 tests 1-7, SA-BR-04, PR-BR-05. These tests
prove the system behaviour only; business-owner UAT sign-off is separate and recorded as PENDING in
docs/implementation/uat-control-matrix.md. Simulator mail only (MAIL_MODE=simulator, ALLOW_EXTERNAL_SEND=false)."""
from __future__ import annotations

import io
from datetime import date, datetime, timedelta
from decimal import Decimal

from pypdf import PdfReader
from sqlalchemy import select

from app.core.timeutil import IST
from app.db import SessionLocal
from app.models.master import FxRate
from app.models.platform import Approval
from app.models.procurement import SupplierQuotation
from app.models.sales import Customer
from app.platform import mail, scheduler
from tests.conftest import at, drain
from tests.fixtures import ENQUIRY_BODY, ENQUIRY_SUBJECT
from tests.test_xwf01_scenario import SE, SH, decide, send_mail

SE2 = "sales.exec2@company.example"
FIN = "finance@company.example"
CUSTOMER = "priya.raman@kaverimotion.example"


def _quote(login):
    """Chapter 13 enquiry -> QUO-2026-0142 v1 with AP-QUO-SEND pending (suggested 528.0000, earliest finish 24-Dec)."""
    se, sh = login(SE), login(SH)
    send_mail(se, "sales", CUSTOMER, ENQUIRY_SUBJECT, ENQUIRY_BODY)
    enq = se.get("/api/v1/sales/enquiries").json()["items"][0]
    qid = sh.get(f"/api/v1/sales/enquiries/{enq['id']}").json()["quotation"]["id"]
    return sh.get(f"/api/v1/sales/quotations/{qid}").json()


def _out(s):
    return s.get("/api/v1/mail/messages?mailbox=sales&direction=out").json()["items"]


def _patch_line(s, q, **line):
    r = s.patch(f"/api/v1/sales/quotations/{q['id']}", json={"lines": [{"line_no": 1, **line}]}, headers={"If-Match": str(q["row_version"])})
    assert r.status_code == 200, r.text
    drain()
    return s.get(f"/api/v1/sales/quotations/{q['id']}").json()


def _pending(db_action):
    with SessionLocal() as db:
        return db.execute(select(Approval).where(Approval.action == db_action, Approval.status == "pending")).scalars().all()


def test_uat_sa_04_price_below_policy_needs_ap_disc_before_any_send(login):
    """UAT-SA-04 (AG-02 §14): margin/price below policy -> AP-DISC, not a silent send. SA-BR-02."""
    q = _quote(login)
    sh = login(SH)
    q = _patch_line(sh, q, unit_price="450.00")  # below suggested 528 and under the margin floor
    assert {f["code"] for f in q["policy_flags"]} & {"MARGIN_BELOW_POLICY", "PRICE_BELOW_SUGGESTED"}
    disc = _pending("AP-DISC")
    assert len(disc) == 1 and disc[0].required_roles == [["sales_head"]] and not _pending("AP-QUO-SEND")
    assert not _out(sh)  # nothing sent while the discount is unapproved
    assert login(SE).post(f"/api/v1/approvals/{disc[0].id}/decision",  # requester's side cannot approve (P-04 §11 test 5)
                          json={"decision": "approve", "artifact_hash": disc[0].artifact_hash}).status_code == 403
    decide(sh, disc[0].id)
    send = _pending("AP-QUO-SEND")
    assert len(send) == 1 and not _out(sh)  # discount approval is not a send approval
    decide(sh, send[0].id)
    assert len(_out(sh)) == 1


def test_ap_del_commit_needed_for_a_date_before_earliest_finish(login):
    """AP-DEL-COMMIT (P-04 §4): promising a date the capacity check cannot meet needs a delivery-commitment approval."""
    q = _quote(login)
    sh = login(SH)
    q = _patch_line(sh, q, promised_date="2026-12-20")  # earliest finish 24-Dec
    assert "DATE_BEYOND_CAPACITY" in {f["code"] for f in q["policy_flags"]}
    dc = _pending("AP-DEL-COMMIT")
    assert len(dc) == 1 and not _pending("AP-QUO-SEND")
    decide(sh, dc[0].id, "reject", "cannot commit before 24-Dec")
    assert sh.get(f"/api/v1/sales/quotations/{q['id']}").json()["status"] == "rejected"
    assert not _pending("AP-QUO-SEND") and not _out(sh)


def test_sa_br_04_credit_hold_blocks_send_approval_until_finance_overrides(login):
    """SA-BR-04: customer on credit hold -> no send approval; Finance notified; only Finance can override."""
    with SessionLocal() as db:
        db.get(Customer, "CUST-0042").credit_hold = True
        db.commit()
    q = _quote(login)
    assert q["status"] != "pending_approval" and not q.get("approval_id")
    assert "CREDIT_HOLD" in {f["code"] for f in q["policy_flags"]}
    fin = login(FIN)
    assert any(n["kind"] == "credit_hold" for n in fin.get("/api/v1/notifications").json()["items"])
    body = {"until": "2026-12-31", "reason": "advance payment received"}
    assert login(SH).post("/api/v1/sales/customers/CUST-0042/credit-override", json=body).status_code == 403
    assert fin.post("/api/v1/sales/customers/CUST-0042/credit-override", json=body).status_code == 200
    drain()
    assert len(_pending("AP-QUO-SEND")) == 1


def test_approval_expiry_job_expires_and_nothing_can_be_sent(login):
    """JOB-05 / P-04: an approval past its expiry is expired by the job and can no longer be decided."""
    q = _quote(login)
    with SessionLocal() as db:
        db.get(Approval, q["approval_id"]).expires_at = datetime(2026, 12, 8, 9, 0, tzinfo=IST)
        db.commit()
    at(2026, 12, 8, 9, 5)
    assert scheduler.j_approvals().startswith("1 approval(s) expired")
    sh = login(SH)
    a = sh.get(f"/api/v1/approvals/{q['approval_id']}").json()
    assert a["status"] == "expired" and not a["actionable"]
    r = sh.post(f"/api/v1/approvals/{q['approval_id']}/decision", json={"decision": "approve", "artifact_hash": a["artifact_hash"]})
    assert r.status_code in {403, 409, 422}
    drain()
    assert not _out(sh)


def test_delegation_is_honoured_only_while_current(login):
    """P-04 delegation: the Sales Head delegates to a colleague with an end date; it lapses at that time."""
    q = _quote(login)
    sh, se2 = login(SH), login(SE2)
    assert sh.post("/api/v1/approvals/delegate", json={"delegate_to": "USR-SE-04"}).status_code == 422  # end date required
    until = (datetime(2026, 12, 7, 12, 0, tzinfo=IST)).isoformat()
    assert sh.post("/api/v1/approvals/delegate", json={"delegate_to": "USR-SE-04", "until": until}).status_code == 200
    a = se2.get(f"/api/v1/approvals/{q['approval_id']}").json()
    assert a["actionable"]
    at(2026, 12, 7, 12, 1)
    a = se2.get(f"/api/v1/approvals/{q['approval_id']}").json()
    assert not a["actionable"]
    r = se2.post(f"/api/v1/approvals/{q['approval_id']}/decision", json={"decision": "approve", "artifact_hash": a["artifact_hash"]})
    assert r.status_code == 403
    at(2026, 12, 7, 11, 0)  # back inside the delegation window: the delegate decides and the audit names the delegator
    decide(se2, q["approval_id"])
    a = login(SH).get(f"/api/v1/approvals/{q['approval_id']}").json()
    assert a["status"] == "approved" and len(_out(se2)) == 1


def test_uat_sa_09_lost_needs_a_reason(login):
    """UAT-SA-09 / SA-BR-10: lost stage requires a reason from the taxonomy."""
    _quote(login)
    se = login(SE)
    opp = se.get("/api/v1/sales/opportunities").json()["items"][0]
    r = se.post(f"/api/v1/sales/opportunities/{opp['id']}/stage", json={"stage": "lost"}, headers={"If-Match": str(opp["row_version"])})
    assert r.status_code == 422 and r.json()["code"] == "LOST_REASON_REQUIRED"
    r = se.post(f"/api/v1/sales/opportunities/{opp['id']}/stage", json={"stage": "lost", "lost_reason": "price"},
                headers={"If-Match": str(opp["row_version"])})
    assert r.status_code == 200, r.text


def test_uat_sa_10_customer_pdf_has_no_cost_sheet(login):
    """UAT-SA-10: the customer PDF carries prices and totals, never cost or margin."""
    q = _quote(login)
    sh = login(SH)
    r = sh.get(f"/api/v1/sales/quotations/{q['id']}/pdf")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    text = "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(r.content)).pages)
    assert "3,11,520.00" in text  # grand total, Indian grouping
    internal = q["internal"]
    for secret in (internal["margin_pct"], "411.90", "margin", "cost"):
        assert secret.lower() not in text.lower(), secret


def test_uat_sa_07_08_pending_report_and_dashboard_list_the_quote(login):
    """UAT-SA-07 pending quote report lists it; UAT-SA-08 the "quotes awaiting approval" figure matches."""
    q = _quote(login)
    sh = login(SH)
    rep = sh.get("/api/v1/sales/reports/pending_quotes").json()["items"]
    assert [(x["quotation_id"], x["waiting_on"]) for x in rep] == [(q["id"], "approval")]
    assert sh.get("/api/v1/sales/summary").json()["metrics"]["awaiting_approval"] == 1


def test_pr_br_05_foreign_currency_needs_a_dated_rate(login):
    """PR-BR-05: a non-INR quote is converted only with a dated FX rate, otherwise it is a gap, never a guess."""
    from app.agents.procurement import service as psvc

    sq = SupplierQuotation(id="SQ-T", currency="EUR", qty=Decimal("100"), unit_price=Decimal("3.10"), freight=Decimal("20"),
                           other_charges=Decimal("0"), tax_amount=Decimal("0"))
    with SessionLocal() as db:
        lc, comps, gaps = psvc.landed(db, sq)
        assert lc is None and gaps == ["no dated FX rate for EUR (PR-BR-05)"]
        db.add(FxRate(currency="EUR", rate_date=date(2026, 12, 7) + timedelta(days=1), rate_to_inr=Decimal("90"), source="test"))
        db.flush()
        assert psvc.landed(db, sq)[2]  # a rate dated after today is not used
        db.add(FxRate(currency="EUR", rate_date=date(2026, 12, 4), rate_to_inr=Decimal("84.5000"), source="RBI ref (test)"))
        db.flush()
        lc, comps, gaps = psvc.landed(db, sq)
        assert gaps == [] and lc == Decimal("278.8500")  # (100 x 3.10 + 20) x 84.5 / 100
        assert comps["fx"] == {"currency": "EUR", "rate": "84.5000", "date": "2026-12-04", "source": "RBI ref (test)"}
        sq.currency = "USD"  # the seeded USD reference rate 84.10 of 01-Dec is used as dated
        assert psvc.landed(db, sq)[1]["fx"]["date"] == "2026-12-01"
        db.rollback()


def test_p04_11_7_simulated_stub_cannot_reach_a_real_mailbox(monkeypatch):
    """P-04 §11 test 7: without both MAIL_MODE=smtp|outlook and ALLOW_EXTERNAL_SEND=true the adapter is the simulator,
    and outside production an empty allow-list lets nobody through."""
    from app.core import config

    s = config.get_settings()
    assert mail.outbound_mode() == "simulator"
    monkeypatch.setattr(s, "mail_mode", "smtp")
    monkeypatch.setattr(s, "smtp_host", "smtp.example.invalid")
    assert mail.outbound_mode() == "simulator"  # ALLOW_EXTERNAL_SEND still false
    monkeypatch.setattr(s, "allow_external_send", True)
    monkeypatch.setattr(s, "mail_allowed_recipients", "")
    assert not mail.recipient_allowed(CUSTOMER)  # opted in, but nobody is allow-listed outside production


def test_p04_11_1_send_tool_without_approval_is_rejected(login):
    """P-04 §11 test 1: the send capability run while AP-QUO-SEND is still pending is refused; nothing is sent."""
    from app.models.platform import Task
    from app.platform import runtime

    q = _quote(login)
    with SessionLocal() as db:
        tid = runtime.enqueue(db, "SALES.SEND_QUOTATION", {"quotation_id": q["id"]}, requested_by="test").id
        db.commit()
    drain()
    with SessionLocal() as db:
        t = db.get(Task, tid)
        assert t.status == "failed" and t.result["error"]["code"] == "APPROVAL_INVALID"
    sh = login(SH)
    assert not _out(sh) and sh.get(f"/api/v1/sales/quotations/{q['id']}").json()["status"] == "pending_approval"


def test_uat_pr_06_po_send_blocked_without_approval(login):
    """UAT-PR-06: the execution service refuses a PO send with no approval or with another artifact's approval."""
    import pytest

    from app.core.errors import AppError
    from app.platform import execution

    q = _quote(login)  # a real, pending AP-QUO-SEND approval to misuse
    out = mail.OutboundMail("purchase", "sales@nilgirialloys.example", "Purchase Order PO-T", "body", None, None)
    for apr_id in (None, q["approval_id"]):
        with SessionLocal() as db:
            with pytest.raises(AppError) as e:
                execution.execute_send(db, action_type="po.send", approval_action="AP-PO-ISSUE", approval_id=apr_id, artifact_id="PO-T",
                                       artifact_version=1, execution_key=f"po|PO-T|1|{apr_id}", out=out, agent_id="AG-04",
                                       capability="PRC.SEND_PO")
            assert e.value.code == "APPROVAL_INVALID"
            db.rollback()
    assert not login(SH).get("/api/v1/mail/messages?mailbox=purchase&direction=out").json()["items"]
