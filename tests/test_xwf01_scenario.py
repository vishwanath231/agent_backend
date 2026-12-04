"""XWF-01 / Chapter 13 end-to-end: enquiry 500 pcs (300 available) -> quotation -> approval -> send ->
order -> BOM shortage -> PR -> RFQ -> 3 quotes (email/PDF/Excel) -> comparison -> selection -> PO -> confirmation.
One trace id across both agents (TC-MA-01)."""
from __future__ import annotations

from decimal import Decimal

from tests.conftest import at, drain
from tests.fixtures import ENQUIRY_BODY, ENQUIRY_SUBJECT, SUP044_BODY, b64, pdf_quote_sup011, xlsx_quote_sup019

SE = "sales.exec@company.example"
SH = "sales.head@company.example"
PE = "purchase.exec@company.example"
PM = "purchase.manager@company.example"


def send_mail(s, mailbox, frm, subject, body, attachments=None, in_reply_to=None):
    r = s.post("/api/v1/mail/inbound", json={"mailbox": mailbox, "from_addr": frm, "subject": subject, "body": body,
                                             "attachments": attachments or [], "in_reply_to": in_reply_to})
    assert r.status_code == 201, r.text
    drain()
    return r.json()


def decide(s, apr_id, decision="approve", reason=None):
    a = s.get(f"/api/v1/approvals/{apr_id}").json()
    r = s.post(f"/api/v1/approvals/{apr_id}/decision", json={"decision": decision, "reason": reason, "artifact_hash": a["artifact_hash"]})
    assert r.status_code == 200, r.text
    drain()
    return r.json()


def test_chapter13_end_to_end(login):
    se, sh, pe, pm = login(SE), login(SH), login(PE), login(PM)

    # --- X-01..X-03: enquiry arrives, extracted, customer identified
    send_mail(se, "sales", "priya.raman@kaverimotion.example", ENQUIRY_SUBJECT, ENQUIRY_BODY)
    enqs = se.get("/api/v1/sales/enquiries").json()["items"]
    assert len(enqs) == 1
    enq = se.get(f"/api/v1/sales/enquiries/{enqs[0]['id']}").json()
    assert enq["id"] == "ENQ-2026-000418"
    assert enq["customer_id"] == "CUST-0042" and enq["match_method"] == "gstin"
    assert enq["need_by"] == "2026-12-30" and enq["quote_by"] == "2026-12-09"
    line = enq["lines"][0]
    assert line["item_id"] == "ALU-HSG-120" and Decimal(line["qty"]) == 500 and line["uom"] == "pcs"
    assert Decimal(line["target_price"]) == 480  # SA-BR-07 informational
    # --- X-04..X-08 availability 300 -> shortage 200 -> BOM 168 kg -> RM shortage 68 kg; lead time; price
    av = line["availability"]["data"]
    assert (Decimal(av["available"]), Decimal(av["shortage_qty"])) == (300, 200)
    assert line["availability"]["data_mode"] == "simulated"
    mats = line["supply"]["materials"]
    assert mats[0]["item_id"] == "ALU-6063-BILLET" and Decimal(mats[0]["shortage_qty"]) == 68
    assert mats[0]["need_by"] == "2026-12-18"
    assert line["leadtime"]["data"]["earliest_finish"] == "2026-12-24"
    pr_data = line["pricing"]["data"]
    assert (pr_data["cost_total"], pr_data["suggested_price"], pr_data["margin_pct"]) == ("411.90", "528.0000", "21.99")
    # --- quotation QUO-2026-0142 v1
    q = sh.get(f"/api/v1/sales/quotations/{enq['quotation']['id']}").json()
    assert q["id"] == "QUO-2026-0142" and q["version"] == 1
    assert (q["subtotal"], q["tax_total"], q["grand_total"]) == ("264000.00", "47520.00", "311520.00")
    assert q["lines"][0]["promised_date"] == "2026-12-30"
    assert q["internal"]["margin_pct"] == "21.99"
    assert "internal" not in se.get(f"/api/v1/sales/quotations/{q['id']}").json()  # cost hidden from sales_exec (OQ-29)
    assert q["status"] == "pending_approval"
    # --- shortage raised (provisional) and PR-2026-0087 for 100 kg (MOQ 100, lot 50) exists before order
    sht = pm.get("/api/v1/procurement/shortages").json()["items"]
    assert len(sht) == 1 and Decimal(sht[0]["shortage_qty"]) == 68 and sht[0]["demand_status"] == "provisional"
    pr = pm.get(f"/api/v1/procurement/requisitions/{sht[0]['pr_id']}").json()
    assert pr["id"] == "PR-2026-0087" and Decimal(pr["lines"][0]["qty"]) == 100 and pr["status"] in {"validated", "rfq_open"}
    assert pr["calculation"]["sizing"]["pr_qty"] == "100"

    # --- AP-QUO-SEND B2 by Sales Head; sales_exec cannot approve own request
    apr_id = q["approval_id"]
    a = sh.get(f"/api/v1/approvals/{apr_id}").json()
    assert a["action"] == "AP-QUO-SEND" and a["band"] == "B2" and a["required_roles"] == [["sales_head"]]
    assert set(a["package"]) >= {"1_request", "5_evidence", "10_audit"}
    r = se.post(f"/api/v1/approvals/{apr_id}/decision", json={"decision": "approve", "artifact_hash": a["artifact_hash"]})
    assert r.status_code == 403
    decide(sh, apr_id)
    q = sh.get(f"/api/v1/sales/quotations/{q['id']}").json()
    assert q["status"] == "sent" and q["sent_message_id"]
    out = [m for m in se.get("/api/v1/mail/messages?mailbox=sales&direction=out").json()["items"]]
    assert len(out) == 1 and out[0]["thread_id"] == enq["thread_id"]  # SA-BR-05 same thread
    fups = se.get("/api/v1/sales/followups").json()["items"]
    assert {f["kind"] for f in fups} == {"T+3", "T+7"}

    # --- RFQ: purchase exec confirms list and submits; AP-RFQ-SEND; send to approved suppliers only
    rfq = pe.get("/api/v1/procurement/rfqs").json()["items"][0]
    assert rfq["id"] == "RFQ-2026-0121"
    assert {s["supplier_id"] for s in rfq["suppliers"]} == {"SUP-011", "SUP-019"}
    r = pe.post(f"/api/v1/procurement/rfqs/{rfq['id']}/suppliers", json={"supplier_id": "SUP-044"})
    assert r.status_code == 422 and r.json()["code"] == "EXCEPTION_REASON_REQUIRED"
    r = pe.post(f"/api/v1/procurement/rfqs/{rfq['id']}/suppliers",
                json={"supplier_id": "SUP-044", "exception_reason": "price discovery; supplier under qualification"})
    assert r.status_code == 200
    r = pe.post(f"/api/v1/procurement/rfqs/{rfq['id']}/submit-send")
    assert r.status_code == 200, r.text
    decide(pm, r.json()["approval_id"])
    rfq = pe.get(f"/api/v1/procurement/rfqs/{rfq['id']}").json()
    assert rfq["status"] == "open" and all(s["status"] == "sent" for s in rfq["suppliers"])

    # --- supplier responses: email body (SUP-044), PDF (SUP-011), Excel (SUP-019)
    at(2026, 12, 8, 15, 20)
    send_mail(pe, "purchase", "sales@nilgirialloys.example", f"Re: RFQ {rfq['id']} quotation", "Please find our quotation attached.",
              [{"filename": "SQ-Nilgiri.pdf", "content_type": "application/pdf", "content_b64": b64(pdf_quote_sup011())}])
    send_mail(pe, "purchase", "sales@konkannf.example", f"Re: RFQ {rfq['id']}", SUP044_BODY.format(rfq=rfq["id"]))
    at(2026, 12, 9, 11, 45)
    send_mail(pe, "purchase", "quotes@palarmetals.example", f"Re: RFQ {rfq['id']} - our offer", "Quotation attached.",
              [{"filename": "Palar-quote.xlsx", "content_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "content_b64": b64(xlsx_quote_sup019())}])
    sqs = {s["supplier_id"]: s for s in pe.get("/api/v1/procurement/supplier-quotations").json()["items"]}
    assert sqs["SUP-011"]["source_type"] == "pdf" and sqs["SUP-011"]["unit_price"] == "279.00"
    assert sqs["SUP-011"]["landed_unit_cost"] == "294.00" and sqs["SUP-011"]["status"] == "accepted_for_comparison"
    assert sqs["SUP-044"]["landed_unit_cost"] == "285.00"
    assert sqs["SUP-019"]["source_type"] == "xlsx" and sqs["SUP-019"]["field_sources"]["unit_price"] == "Quote!B7"
    assert sqs["SUP-019"]["landed_unit_cost"] == "304.00" and sqs["SUP-019"]["spec_match"] == "partial"

    # --- comparison (all replied -> compare automatically), recompute on comparison date 10-Dec
    at(2026, 12, 10, 10, 0)
    rfq = pe.get(f"/api/v1/procurement/rfqs/{rfq['id']}").json()
    cmp_id = rfq["comparison_id"]
    assert cmp_id == "CMP-2026-0061"
    c = pm.post(f"/api/v1/procurement/comparisons/{cmp_id}/recompute").json()
    scores = {r["supplier_id"]: r for r in c["rows"]}
    assert len(scores) == 3  # PR-BR-01 one row per quote
    assert scores["SUP-011"]["total_score"] == "93.81" and scores["SUP-011"]["recommended"]
    assert scores["SUP-019"]["total_score"] == "63.73"
    assert scores["SUP-044"]["total_score"] == "80.00" and not scores["SUP-044"]["eligible"]
    assert c["recommended_supplier_id"] == "SUP-011"

    # --- OQ-12: selection blocked while demand provisional (TC-PR-21)
    r = pm.post(f"/api/v1/procurement/comparisons/{cmp_id}/selection",
                json={"supplier_quotation_id": scores["SUP-011"]["supplier_quotation_id"], "reason": "recommended"})
    assert r.status_code == 409 and r.json()["code"] == "DEMAND_PROVISIONAL"

    # --- customer order: won with PO ref -> order.confirmed -> demand confirmed
    opp = se.get("/api/v1/sales/opportunities").json()["items"][0]
    r = se.post(f"/api/v1/sales/opportunities/{opp['id']}/stage", json={"stage": "won", "customer_po_ref": "KMS/PO/7781"},
                headers={"If-Match": str(opp["row_version"])})
    assert r.status_code == 200, r.text
    drain()
    assert r.json()["sales_order_ref"] == "SO-2026-0519"
    pr = pm.get(f"/api/v1/procurement/requisitions/{pr['id']}").json()
    assert pr["demand_status"] == "confirmed"

    # --- selection -> AP-SUP-SELECT -> PO draft -> AP-PO-ISSUE (B2, purchase manager) -> send
    r = pe.post(f"/api/v1/procurement/comparisons/{cmp_id}/selection",
                json={"supplier_quotation_id": scores["SUP-011"]["supplier_quotation_id"], "reason": "highest score, approved supplier"})
    assert r.status_code == 200, r.text
    drain()
    decide(pm, r.json()["approval_id"])
    po = pm.get("/api/v1/procurement/purchase-orders").json()["items"][0]
    assert po["id"] == "PO-2026-0412" and po["grand_total"] == "34692.00" and po["status"] == "pending_approval"
    assert po["lines"][0]["qty"] == "100" and po["lines"][0]["unit_price"] == "279.00"  # PR-BR-08
    a = pm.get(f"/api/v1/approvals/{po['approval_id']}").json()
    assert a["band"] == "B2" and a["required_roles"] == [["purchase_manager"]]
    decide(pm, po["approval_id"])
    po = pm.get(f"/api/v1/procurement/purchase-orders/{po['id']}").json()
    assert po["status"] == "sent" and po["erp_ref"].startswith("SIM-ERP-")
    assert po["committed_date"] == "2026-12-17"

    # --- supplier confirms ETA 17-Dec
    send_mail(pe, "purchase", "sales@nilgirialloys.example", f"Re: Purchase Order {po['id']}",
              f"We acknowledge and confirm your purchase order {po['id']}. Delivery on 17-Dec-2026.")
    po = pm.get(f"/api/v1/procurement/purchase-orders/{po['id']}").json()
    assert po["status"] == "confirmed" and po["eta"] == "2026-12-17"

    # --- one trace id across AG-02 and AG-04 (TC-MA-01); no lost tasks
    op = login("operator@company.example")
    wf = op.get(f"/api/v1/workflows/{enq['workflow_id']}").json()
    tr = op.get(f"/api/v1/traces/{wf['trace_id']}").json()
    agents = {t["agent_id"] for t in tr["tasks"]}
    assert {"AG-02", "AG-03", "AG-04", "AG-05", "AG-08"} <= agents
    assert not [t for t in tr["tasks"] if t["status"] in {"created", "in_progress", "retry_wait", "failed"}]
    assert op.get("/api/v1/audit/verify").status_code == 403
    assert login("auditor@company.example").get("/api/v1/audit/verify").json()["intact"] is True

    # --- WF-04: supplier revises ETA to 22-Dec (after need-by 18-Dec) -> delay record, sales owner warned
    at(2026, 12, 14, 11, 0)
    send_mail(pe, "purchase", "sales@nilgirialloys.example", f"Re: Purchase Order {po['id']}",
              f"Due to a furnace breakdown, delivery of {po['id']} will now be on 22-Dec-2026. Sorry for the inconvenience.")
    dl = pm.get("/api/v1/procurement/delays").json()["items"]
    assert len(dl) == 1 and dl[0]["po_id"] == po["id"] and dl[0]["slip_days"] == 5 and dl[0]["severity"] == "high"
    assert pm.get(f"/api/v1/procurement/purchase-orders/{po['id']}").json()["status"] == "delayed"
    assert any(n["kind"] == "supply_delay" for n in se.get("/api/v1/notifications").json()["items"])
    # the same mail delivered twice does not create a second delay
    send_mail(pe, "purchase", "sales@nilgirialloys.example", f"Re: Purchase Order {po['id']}",
              f"Due to a furnace breakdown, delivery of {po['id']} will now be on 22-Dec-2026. Sorry for the inconvenience.")
    assert len(pm.get("/api/v1/procurement/delays").json()["items"]) == 1
    # supplier-facing follow-up is a draft only; nothing is sent without a human
    outbound = pe.get("/api/v1/mail/messages?mailbox=purchase&direction=out").json()["items"]
    assert outbound  # RFQs and the PO were sent ...
    assert not [m for m in outbound if "recovered" in pe.get(f"/api/v1/mail/messages/{m['id']}").json()["body_text"]]  # ... the delay follow-up was not
    # S-3 / WF-04 step 5: the follow-up is a stored message awaiting AP-SUP-FUP-SEND; after approval it goes once, in the PO thread
    sfus = pm.get(f"/api/v1/procurement/supplier-followups?po_id={po['id']}").json()["items"]
    assert len(sfus) == 1
    sf = sfus[0]
    assert sf["kind"] == "delay_followup" and sf["status"] == "pending_approval" and sf["delay_id"] == dl[0]["id"]
    assert sf["to"] == "sales@nilgirialloys.example" and sf["body"] == dl[0]["followup_draft"]
    assert sf["thread_id"] == po["thread_id"] and sf["in_reply_to"] == po["sent_message_id"]
    assert pm.post(f"/api/v1/procurement/supplier-followups/{sf['id']}/send", json={}).status_code == 409
    decide(pm, sf["approval_id"])
    r = pm.post(f"/api/v1/procurement/supplier-followups/{sf['id']}/send", json={"artifact_hash": sf["content_hash"]})
    assert r.status_code == 200 and r.json()["status"] == "sent", r.text
    sent = [pe.get(f"/api/v1/mail/messages/{m['id']}").json() for m in pe.get("/api/v1/mail/messages?mailbox=purchase&direction=out").json()["items"]]
    fu = [m for m in sent if m["subject"] == sf["subject"] and m["body_text"] == sf["body"]]
    assert len(fu) == 1 and fu[0]["thread_id"] == po["thread_id"] and fu[0]["to_addrs"] == ["sales@nilgirialloys.example"]

    # --- runtime skills: every skill-backed step ran inside its skill, was traced, and succeeded
    ex = op.get("/api/v1/skills/executions?limit=500").json()["items"]
    used = {e["skill_id"] for e in ex}
    assert {"SKL-SA-02", "SKL-SA-03", "SKL-SA-04", "SKL-SA-05", "SKL-PR-02", "SKL-PR-03", "SKL-PR-04", "SKL-PR-05",
            "SKL-PR-07", "SKL-PR-08"} <= used
    assert all(e["status"] == "ok" for e in ex)
    assert any(e["skill_id"] == "SKL-SA-02" and e["trace_id"] == wf["trace_id"] for e in ex)  # same trace as WF-01
    assert {e["purpose"] for e in ex if e["skill_id"] == "SKL-PR-08"} >= {"procurement.extract_eta", "delay_pack"}
    assert next(e for e in ex if e["skill_id"] == "SKL-PR-07")["tools_invoked"] == ["TL-PR-11"]
    assert "can be recovered" in dl[0]["followup_draft"] and set(dl[0]["affected"]) >= {"materials", "orders", "business_impact"}
