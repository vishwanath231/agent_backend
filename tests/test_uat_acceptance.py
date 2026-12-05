"""Automated acceptance for the UAT package (AG02-AG04_UAT_Package.xlsx), owner decision 05-Dec-2026: manual UAT waived and
replaced by automated acceptance. Each test runs a UAT case with the UAT's OWN test data (TD-E01…TD-E10, TD-S/F) through the
real API, the test database, the workers (drained inline) and the audit log. Cases already asserted by an existing test are
mapped to that test in docs/implementation/automated-acceptance-report.md; this module covers the remaining gaps.

Offline only: mock LLM (fixture rules), simulator mail, fixture ERP, PostgreSQL _test database, frozen clock.
"""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy import select

from tests.conftest import at, drain
from tests.fixtures import b64, pdf_quote_sup011, xlsx_quote_sup019
from tests.test_xwf01_scenario import PE, PM, SE, SH, decide, send_mail

SE2 = "sales.exec2@company.example"
FIN = "finance@company.example"
STORES = "stores@company.example"
OP = "operator@company.example"
PRIYA = "priya.raman@kaverimotion.example"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _body(qty: int, budget: bool = True) -> str:
    """TD-E01 / TD-E02 (UAT package sheet 6)."""
    return ("Dear Sales Team,\n\nPlease quote for the following requirement.\n\nItem: Aluminium motor housing 120 mm, 6063-T6, "
            f"anodised (our drawing KMS-HSG-120 Rev C attached)\nQuantity: {qty} pcs\nDelivery: DAP Hosur, required by "
            "30-Dec-2026\nPlease send your quotation by 9-Dec-2026." + (" Our budget is around Rs 480 per piece." if budget else "")
            + "\n\nRegards,\nPriya Raman\nPurchase, Kaveri Motion Systems Pvt Ltd\nGSTIN 33AABCK1234F1Z5\n")


TD_E01 = ("RFQ - Aluminium motor housing 120 mm - 200 pcs", _body(200))
TD_E02 = ("RFQ - Aluminium motor housing 120 mm - 40 pcs", _body(40, budget=False))
TD_E04 = ("Enquiry - Aluminium end cover 80 mm - 50 pcs",
          "Dear Sales Team,\n\nPlease quote for the following requirement.\n\nItem: Aluminium end cover 80 mm, 6061-T6\n"
          "Quantity: 50 pcs\nDelivery required by 30-Dec-2026.\n\nRegards,\nArun Mehta\nSample Industries Pvt Ltd\n")


def _audit(action: str, entity_id: str | None = None) -> list:
    from app.db import SessionLocal
    from app.models.platform import AuditLog

    with SessionLocal() as db:
        q = select(AuditLog).where(AuditLog.action == action)
        if entity_id:
            q = q.where(AuditLog.entity_id == entity_id)
        return list(db.execute(q).scalars())


def _enquiries(s) -> list[dict]:
    return s.get("/api/v1/sales/enquiries?page_size=200").json()["items"]


def _new_enquiry(s, before: set[str]) -> dict:
    e = next(x for x in _enquiries(s) if x["id"] not in before)
    return s.get(f"/api/v1/sales/enquiries/{e['id']}").json()


def _outbound(s, mailbox="sales") -> list[dict]:
    return s.get(f"/api/v1/mail/messages?mailbox={mailbox}&direction=out").json()["items"]


def _deliver_enquiry(se, subject_body, frm=PRIYA) -> dict:
    before = {e["id"] for e in _enquiries(se)}
    send_mail(se, "sales", frm, *subject_body)
    return _new_enquiry(se, before)


# ------------------------------------------------------------------ AG-02
def test_uat_02_01_03_04_08_10_enquiry_ingested_extracted_priced_and_sent_for_approval(login):
    """TD-E01 (200 pcs): ingestion, extraction with evidence, GSTIN match, stock without shortage, quotation and B2 approval."""
    se, sh = login(SE), login(SH)
    enq = _deliver_enquiry(se, TD_E01)
    # UAT-02-01 / 02-03 / 02-04
    assert enq["customer_id"] == "CUST-0042" and enq["match_method"] == "gstin" and enq["owner_user_id"] == "USR-SE-03"
    assert enq["need_by"] == "2026-12-30" and enq["quote_by"] == "2026-12-09"
    line = enq["lines"][0]
    assert line["item_id"] == "ALU-HSG-120" and Decimal(line["qty"]) == 200 and line["uom"] == "pcs"
    assert Decimal(line["target_price"]) == 480  # SA-BR-07: information only, not the price
    assert not enq["missing_fields"]
    # UAT-02-08: 380 on hand - 60 reserved - 20 blocked = 300 available; 200 required -> no shortage
    av = line["availability"]["data"]
    assert (Decimal(av["available"]), Decimal(av["required"]), Decimal(av["shortage_qty"])) == (300, 200, 0)
    assert line["availability"]["data_mode"] == "simulated" and "formula" in av
    # UAT-02-10: 200 x 528.00 = 105,600.00; GST 19,008.00; total 124,608.00; band B2 -> Sales Head; nothing sent yet
    q = sh.get(f"/api/v1/sales/quotations/{enq['quotation']['id']}").json()
    assert (q["subtotal"], q["tax_total"], q["grand_total"]) == ("105600.00", "19008.00", "124608.00")
    assert Decimal(q["lines"][0]["unit_price"]) == Decimal("528")
    apr = sh.get(f"/api/v1/approvals/{q['approval_id']}").json()
    assert apr["action"] == "AP-QUO-SEND" and apr["band"] == "B2" and apr["required_roles"] == [["sales_head"]]
    assert _outbound(se) == []
    assert _audit("mail.simulated") and _audit("quotation.drafted", q["id"]) and _audit("approval.requested", apr["id"])
    # UAT-CH13-27 (no spend): every model step ran on the fixture provider, 0 tokens, no cost
    from app.db import SessionLocal
    from app.models.platform import AgentRun

    with SessionLocal() as db:
        runs = list(db.execute(select(AgentRun)).scalars())
    assert runs and all(r.provider == "fixture" and not r.input_tokens and not r.output_tokens and not r.cost_inr for r in runs)


def test_uat_02_02_non_enquiries_create_no_enquiry_and_a_complaint_reaches_the_sales_head(login):
    se, sh = login(SE), login(SH)
    send_mail(se, "sales", PRIYA, "Out of office: Priya Raman",
              "Hello,\nI am out of office until 10-Dec-2026 with limited access to email.\nRegards, Priya Raman\n")  # TD-E05
    send_mail(se, "sales", PRIYA, "Complaint - rejected parts in last lot",
              "Dear Sales Team,\nWe found a defect in 20 pcs of the last lot of motor housings and have rejected them.\n"
              "Please arrange a non-conformance report.\nRegards, Priya Raman, Kaveri Motion Systems Pvt Ltd\n")  # TD-E06
    assert _enquiries(sh) == []
    notes = sh.get("/api/v1/notifications").json()["items"]
    assert any(n["kind"] == "complaint" for n in notes), notes
    assert not any(n["kind"] == "complaint" for n in se.get("/api/v1/notifications").json()["items"])
    assert _outbound(se) == []


def test_uat_02_05_an_unknown_sender_is_not_matched_to_a_customer(login):
    se, sh = login(SE), login(SH)
    send_mail(se, "sales", "buyer@sampleindustries.example", *TD_E04)
    enq = sh.get(f"/api/v1/sales/enquiries/{_enquiries(sh)[0]['id']}").json()
    assert enq["customer_id"] is None  # never guessed
    assert enq.get("quotation") is None or enq["quotation"].get("status") != "sent"
    assert _outbound(se) == []


def test_uat_02_17_band_b1_owner_cannot_approve_another_sales_executive_can(login):
    se, se2 = login(SE), login(SE2)
    enq = _deliver_enquiry(se, TD_E02)
    q = se.get(f"/api/v1/sales/quotations/{enq['quotation']['id']}").json()
    assert (q["subtotal"], q["tax_total"], q["grand_total"]) == ("21120.00", "3801.60", "24921.60")
    apr = se.get(f"/api/v1/approvals/{q['approval_id']}").json()
    assert apr["band"] == "B1" and apr["required_roles"] == [["sales_exec", "sales_head"]]
    r = se.post(f"/api/v1/approvals/{apr['id']}/decision", json={"decision": "approve", "artifact_hash": apr["artifact_hash"]})
    assert r.status_code == 403 and r.json()["code"] == "SELF_APPROVAL", r.text
    assert apr["id"] in {a["id"] for a in se2.get("/api/v1/approvals?mine=true").json()["items"]}
    decide(se2, apr["id"])
    q = se.get(f"/api/v1/sales/quotations/{q['id']}").json()
    assert q["status"] == "sent"
    out = _outbound(se)
    assert len(out) == 1 and PRIYA in str(out[0]["to_addrs"]) and out[0]["provider_message_id"].startswith("<sim-")


def test_uat_02_18_the_same_text_delivered_twice_creates_a_repeat_enquiry(login):
    se = login(SE)
    first = _deliver_enquiry(se, TD_E01)
    second = _deliver_enquiry(se, TD_E01)
    assert first["id"] != second["id"]  # each simulator delivery is a new message
    assert second["repeat_flag"] is True and second["customer_id"] == "CUST-0042"


def test_uat_02_22_customer_replies_are_linked_and_their_intent_recognised(login):
    se, sh = login(SE), login(SH)
    enq = _deliver_enquiry(se, TD_E01)
    q = sh.get(f"/api/v1/sales/quotations/{enq['quotation']['id']}").json()
    decide(sh, q["approval_id"])
    qid = q["id"]
    replies = [  # TD-E07 question, TD-E08 negotiate, TD-E09 reject (then TD-E10 accept on a fresh quotation)
        ("question", f"Dear Sales Team,\nThank you for quotation {qid}. Can you confirm the delivery date for the 200 pcs?\n"
                     "Regards, Priya Raman\n"),
        ("negotiate", f"Dear Sales Team,\nYour price in quotation {qid} is too high. Please send a better price.\nRegards, Priya Raman\n"),
        ("reject", f"Dear Sales Team,\nWe regret that we will not proceed with quotation {qid} as your price is too high; we have "
                   "placed the order with another supplier.\nRegards, Priya Raman\n"),
    ]
    for intent, body in replies:
        send_mail(se, "sales", PRIYA, f"Re: Quotation {qid}", body)
        logs = _audit("customer.reply_classified", qid)
        assert logs and logs[-1].details["intent"] == intent, (intent, [x.details for x in logs])
    assert logs[-1].details["lost_reason"] == "price"
    assert len(_enquiries(se)) == 1  # replies never create enquiries
    notes = [n for n in se.get("/api/v1/notifications").json()["items"] if n["kind"] == "customer_reply"]
    assert len(notes) == 3
    opp = next(o for o in se.get("/api/v1/sales/opportunities").json()["items"] if o["enquiry_id"] == enq["id"])
    assert opp["stage"] == "negotiation"  # reject only suggests 'lost' (SA-BR-10 needs a person)
    fups = se.get(f"/api/v1/sales/followups?quotation_id={qid}").json()["items"]
    assert fups and all(f["status"] in {"skipped", "cancelled", "closed"} for f in fups), fups
    # accept (TD-E10) on a second quotation suggests recording the order; a person marks it won
    enq2 = _deliver_enquiry(se, TD_E02)
    q2 = se.get(f"/api/v1/sales/quotations/{enq2['quotation']['id']}").json()
    decide(sh, q2["approval_id"])
    send_mail(se, "sales", PRIYA, f"Re: Quotation {q2['id']}",
              f"Dear Sales Team,\nThank you for quotation {q2['id']}. We accept your offer, please go ahead.\nRegards, Priya Raman\n")
    assert _audit("customer.reply_classified", q2["id"])[-1].details["intent"] == "accept"
    opp2 = next(o for o in se.get("/api/v1/sales/opportunities").json()["items"] if o["enquiry_id"] == enq2["id"])
    assert opp2["stage"] != "won"


def test_uat_02_23_won_needs_the_customer_po_reference_and_lost_needs_a_reason(login):
    se, sh = login(SE), login(SH)
    enq = _deliver_enquiry(se, TD_E01)
    decide(sh, sh.get(f"/api/v1/sales/quotations/{enq['quotation']['id']}").json()["approval_id"])
    opp = next(o for o in se.get("/api/v1/sales/opportunities").json()["items"] if o["enquiry_id"] == enq["id"])
    url, hdr = f"/api/v1/sales/opportunities/{opp['id']}/stage", {"If-Match": str(opp["row_version"])}
    r = se.post(url, json={"stage": "won"}, headers=hdr)
    assert r.status_code in (409, 422), r.text
    r = se.post(url, json={"stage": "lost"}, headers=hdr)
    assert r.status_code in (409, 422), r.text
    r = se.post(url, json={"stage": "lost", "lost_reason": "price", "competitor": "UAT Competitor"}, headers=hdr)
    assert r.status_code == 200 and r.json()["stage"] == "lost", r.text
    assert _audit("opportunity.stage", opp["id"])


def test_uat_02_26_sales_reports_return_the_uat_records(login):
    se, sh = login(SE), login(SH)
    enq = _deliver_enquiry(se, TD_E01)
    pending = sh.get("/api/v1/sales/reports/pending_quotes").json()["items"]
    assert any(p.get("id") == enq["quotation"]["id"] or p.get("quotation_id") == enq["quotation"]["id"] for p in pending), pending
    for kind in ("pipeline", "lost_analysis", "repeat_customers", "activity"):
        assert sh.get(f"/api/v1/sales/reports/{kind}").status_code == 200, kind
    assert sh.get("/api/v1/sales/reports/unknown").status_code == 404


def test_uat_02_27_a_person_can_mark_a_mail_as_not_an_enquiry(login):
    se, sh = login(SE), login(SH)
    send_mail(se, "sales", "buyer@sampleindustries.example", *TD_E04)
    e = sh.get(f"/api/v1/sales/enquiries/{_enquiries(sh)[0]['id']}").json()
    r = sh.patch(f"/api/v1/sales/enquiries/{e['id']}", json={"status": "closed_not_enquiry"}, headers={"If-Match": str(e["row_version"])})
    assert r.status_code == 200 and r.json()["status"] == "closed_not_enquiry", r.text


# ------------------------------------------------------------------ AG-04 (standard flow with a manual requisition)
def _manual_pr(pe, qty: str, need_by: str, reason: str) -> dict:
    before = {p["id"] for p in pe.get("/api/v1/procurement/requisitions").json()["items"]}
    r = pe.post("/api/v1/procurement/requisitions", json={"item_id": "ALU-6063-BILLET", "qty": qty, "uom": "kg", "need_by": need_by,
                                                          "reason": reason})
    assert r.status_code == 202, r.text
    drain()
    pr = next(p for p in pe.get("/api/v1/procurement/requisitions").json()["items"] if p["id"] not in before)
    return pe.get(f"/api/v1/procurement/requisitions/{pr['id']}").json()


def _rfq_of(pe, pr_id: str) -> dict:
    rfq = next(r for r in pe.get("/api/v1/procurement/rfqs").json()["items"] if r.get("pr_id") == pr_id)
    return pe.get(f"/api/v1/procurement/rfqs/{rfq['id']}").json()


def test_uat_04_02_03_04_05_manual_requisition_is_sized_validated_and_drafts_an_rfq(login):
    pe = login(PE)
    r = pe.post("/api/v1/procurement/requisitions", json={"item_id": "ALU-6063-BILLET", "uom": "kg", "need_by": "2026-12-24",
                                                          "reason": "missing quantity"})
    assert r.status_code == 422  # UAT-04-03: incomplete input refused
    pr = _manual_pr(pe, "350", "2026-12-24", "UAT: AG-04 FRD example 350 kg")
    assert Decimal(pr["lines"][0]["qty"]) == 350 and pr["status"] in {"validated", "rfq_draft", "rfq_open", "sourcing"}, pr
    assert pr["source"] == "manual"
    lookup = pe.get("/api/v1/procurement/suppliers?item_id=ALU-6063-BILLET").json()
    approved = {s["supplier_id"] for s in lookup["suppliers"] if s.get("approved")}
    assert approved == {"SUP-011", "SUP-019"}, lookup  # SUP-044 is not approved for the item
    rfq = _rfq_of(pe, pr["id"])
    assert rfq["status"] == "draft" and {s["supplier_id"] for s in rfq["suppliers"]} == {"SUP-011", "SUP-019"}
    r = pe.post(f"/api/v1/procurement/rfqs/{rfq['id']}/suppliers", json={"supplier_id": "SUP-044"})
    assert r.status_code == 422 and r.json()["code"] == "EXCEPTION_REASON_REQUIRED"  # UAT-04-06


def test_uat_04_07_to_18_and_31_manual_flow_to_po_late_eta_delay_follow_up_and_grn(login):
    """350 kg flow: RFQ approval, PDF + Excel quotes, landed cost, selection, PO, e-mail confirmation (ETA), a buyer-recorded
    later ETA starting WF-04, the delay follow-up, and a simulated goods receipt by Stores."""
    pe, pm, stores = login(PE), login(PM), login(STORES)
    pr = _manual_pr(pe, "350", "2026-12-24", "UAT: AG-04 FRD example 350 kg")
    rfq = _rfq_of(pe, pr["id"])
    apr_id = pe.post(f"/api/v1/procurement/rfqs/{rfq['id']}/submit-send").json()["approval_id"]
    apr = pe.get(f"/api/v1/approvals/{apr_id}").json()
    assert apr["action"] == "AP-RFQ-SEND" and apr["band"] == "B2"
    r = pe.post(f"/api/v1/approvals/{apr_id}/decision", json={"decision": "approve", "artifact_hash": apr["artifact_hash"]})
    assert r.status_code == 403  # UAT-04-07: the requester cannot approve
    decide(pm, apr_id)
    rfq = pe.get(f"/api/v1/procurement/rfqs/{rfq['id']}").json()
    assert rfq["status"] == "open" and len(_outbound(pe, "purchase")) == 2
    at(2026, 12, 8, 15, 20)
    send_mail(pe, "purchase", "sales@nilgirialloys.example", f"Re: RFQ {rfq['id']} quotation", "Please find our quotation attached.",
              [{"filename": "Nilgiri_SUP-011_quotation_350kg.pdf", "content_type": "application/pdf",
                "content_b64": b64(pdf_quote_sup011(350))}])
    send_mail(pe, "purchase", "quotes@palarmetals.example", f"Re: RFQ {rfq['id']} - our offer", "Quotation attached.",
              [{"filename": "Palar_SUP-019_quotation_350kg.xlsx", "content_type": XLSX, "content_b64": b64(xlsx_quote_sup019(qty=350))}])
    sqs = {s["supplier_id"]: s for s in pe.get("/api/v1/procurement/supplier-quotations").json()["items"] if s["rfq_id"] == rfq["id"]}
    nil, pal = sqs["SUP-011"], sqs["SUP-019"]
    assert (Decimal(nil["total"]), Decimal(nil["tax_amount"]), nil["landed_unit_cost"]) == (Decimal("116997"), Decimal("17847"), "283.29")
    assert (Decimal(pal["total"]), Decimal(pal["tax_amount"]), pal["landed_unit_cost"]) == (Decimal("116112"), Decimal("17712"), "281.14")
    rfq = pe.get(f"/api/v1/procurement/rfqs/{rfq['id']}").json()
    c = pm.get(f"/api/v1/procurement/comparisons/{rfq['comparison_id']}").json()
    assert len(c["rows"]) == 2 and c["recommended_supplier_id"] in {"SUP-011", "SUP-019"} and c["recommendation_reasons"]
    chosen = next(r for r in c["rows"] if r["recommended"])
    sel = pe.post(f"/api/v1/procurement/comparisons/{c['id']}/selection",
                  json={"supplier_quotation_id": chosen["supplier_quotation_id"], "reason": "UAT: recommended, best weighted score"})
    assert sel.status_code == 200, sel.text  # manual PR: not held by the provisional-demand rule
    decide(pm, sel.json()["approval_id"])
    po = pm.get("/api/v1/procurement/purchase-orders").json()["items"][0]
    po = pm.get(f"/api/v1/procurement/purchase-orders/{po['id']}").json()
    sq = sqs[po["supplier_id"]]
    assert po["status"] == "pending_approval" and Decimal(po["grand_total"]) == Decimal(sq["total"])  # PR-BR-08
    assert len(_outbound(pe, "purchase")) == 2  # UAT-PR-06: no PO e-mail before AP-PO-ISSUE
    decide(pm, po["approval_id"])
    po = pm.get(f"/api/v1/procurement/purchase-orders/{po['id']}").json()
    assert po["status"] == "sent" and (po.get("erp_ref") or "").startswith("SIM-ERP") and len(_outbound(pe, "purchase")) == 3
    committed = po["committed_date"]
    frm = "sales@nilgirialloys.example" if po["supplier_id"] == "SUP-011" else "quotes@palarmetals.example"
    from datetime import date, timedelta

    d = date.fromisoformat(committed)
    send_mail(pe, "purchase", frm, f"Re: Purchase Order {po['id']}",
              f"We acknowledge and confirm your purchase order {po['id']}. Delivery on {d.strftime('%d-%b-%Y')}.")
    po = pm.get(f"/api/v1/procurement/purchase-orders/{po['id']}").json()
    assert po["status"] == "confirmed" and po["eta"] == committed  # UAT-04-16
    late = d + timedelta(days=10)
    r = pe.post(f"/api/v1/procurement/purchase-orders/{po['id']}/confirmation",
                json={"eta": late.isoformat(), "note": "UAT: supplier phoned, furnace maintenance"})
    assert r.status_code == 200, r.text
    drain()
    po = pm.get(f"/api/v1/procurement/purchase-orders/{po['id']}").json()
    assert po["status"] == "delayed"  # UAT-04-17
    dly = next(x for x in pm.get("/api/v1/procurement/delays").json()["items"] if x["po_id"] == po["id"])
    assert dly["slip_days"] == 10 and dly["severity"] == ("high" if late > date(2026, 12, 24) else "medium")
    assert _audit("po.confirmation_recorded", po["id"])
    # UAT-04-18: the delay follow-up needs an approval; an edited message needs a second person
    sf = next(f for f in pe.get("/api/v1/procurement/supplier-followups").json()["items"] if f.get("po_id") == po["id"])
    sf = pe.get(f"/api/v1/procurement/supplier-followups/{sf['id']}").json()
    r = pe.post(f"/api/v1/procurement/supplier-followups/{sf['id']}/send", json={"artifact_hash": sf.get("content_hash")})
    assert r.status_code in (403, 409, 422), r.text  # not before approval
    # UAT-04-31: Stores records a simulated goods receipt; the Purchase Executive has no goods-receipt permission
    assert pe.post(f"/api/v1/procurement/purchase-orders/{po['id']}/grn", json={"qty": "350"}).status_code == 403
    r = stores.post(f"/api/v1/procurement/purchase-orders/{po['id']}/grn", json={"qty": "350", "note": "UAT simulated GRN"})
    assert r.status_code == 200, r.text
    assert _audit("grn.simulated", po["id"])


def test_uat_04_25_totals_mismatch_goes_to_review_and_a_reviewer_correction_is_accepted(login):
    pe, pm = login(PE), login(PM)
    pr = _manual_pr(pe, "100", "2026-12-26", "UAT: SQ-0 guard tests")
    rfq = _rfq_of(pe, pr["id"])
    decide(pm, pe.post(f"/api/v1/procurement/rfqs/{rfq['id']}/submit-send").json()["approval_id"])
    send_mail(pe, "purchase", "quotes@palarmetals.example", f"Re: RFQ {rfq['id']} - our offer", "Quotation attached.",
              [{"filename": "Palar_SUP-019_quotation_100kg_TOTAL-MISMATCH.xlsx", "content_type": XLSX,
                "content_b64": b64(xlsx_quote_sup019(total="39999"))}])  # TD-F03
    q = next(s for s in pe.get("/api/v1/procurement/supplier-quotations").json()["items"] if s["rfq_id"] == rfq["id"])
    assert q["status"] == "conflict" and any(c.get("field") == "total" for c in q["conflicts"])
    url, hdr = f"/api/v1/procurement/supplier-quotations/{q['id']}", {"If-Match": str(q["row_version"])}
    r = pe.patch(url, json={"total": "35872", "note": "ok"}, headers=hdr)
    assert r.status_code == 422 and r.json()["code"] == "REASON_REQUIRED"  # API enforces the screen rule (defect fixed)
    r = pe.patch(url, json={"total": "35872", "note": "UAT: corrected total from the supplier's line values"}, headers=hdr)
    assert r.status_code == 200 and r.json()["status"] == "accepted_for_comparison", r.text
    assert "entered by USR-PE-01" in r.json()["field_sources"]["total"]
    assert _audit("supplier_quotation.reviewed", q["id"])


def test_uat_04_29_a_supplier_selection_can_be_rejected_and_no_po_is_drafted(login):
    pe, pm = login(PE), login(PM)
    pr = _manual_pr(pe, "100", "2026-12-26", "UAT: selection rejection")
    rfq = _rfq_of(pe, pr["id"])
    decide(pm, pe.post(f"/api/v1/procurement/rfqs/{rfq['id']}/submit-send").json()["approval_id"])
    send_mail(pe, "purchase", "sales@nilgirialloys.example", f"Re: RFQ {rfq['id']} quotation", "Please find our quotation attached.",
              [{"filename": "q.pdf", "content_type": "application/pdf", "content_b64": b64(pdf_quote_sup011())}])
    send_mail(pe, "purchase", "quotes@palarmetals.example", f"Re: RFQ {rfq['id']} - our offer", "Quotation attached.",
              [{"filename": "q.xlsx", "content_type": XLSX, "content_b64": b64(xlsx_quote_sup019())}])
    rfq = pe.get(f"/api/v1/procurement/rfqs/{rfq['id']}").json()
    c = pm.get(f"/api/v1/procurement/comparisons/{rfq['comparison_id']}").json()
    pal = next(r for r in c["rows"] if r["supplier_id"] == "SUP-019")
    sel = pe.post(f"/api/v1/procurement/comparisons/{c['id']}/selection",
                  json={"supplier_quotation_id": pal["supplier_quotation_id"], "reason": "UAT: second best, longer credit"})
    assert sel.status_code == 200, sel.text
    apr_id = sel.json()["approval_id"]
    apr = pm.get(f"/api/v1/approvals/{apr_id}").json()
    r = pm.post(f"/api/v1/approvals/{apr_id}/decision", json={"decision": "reject", "reason": "", "artifact_hash": apr["artifact_hash"]})
    assert r.status_code == 422  # a rejection needs a reason
    decide(pm, apr_id, "reject", "UAT: hold until SQ-0 decision")
    assert pm.get(f"/api/v1/approvals/{apr_id}").json()["status"] == "rejected"
    assert pm.get("/api/v1/procurement/purchase-orders").json()["items"] == []
    assert _audit("approval.reject", apr_id)


# ------------------------------------------------------------------ platform controls
def test_uat_ui_16_an_operator_pauses_and_resumes_a_capability_with_a_reason(login):
    op, se = login(OP), login(SE)
    body = {"capability": "SALES.MONITOR_MAIL", "reason": "UAT pause test"}
    assert se.post("/api/v1/agents/AG-02/pause", json=body).status_code == 403  # no agents.control
    assert op.post("/api/v1/agents/AG-02/pause", json=body).status_code == 200
    send_mail(se, "sales", PRIYA, *TD_E01)  # delivered and queued, not processed while paused
    assert _enquiries(se) == []
    assert op.post("/api/v1/agents/AG-02/resume", json={**body, "reason": "UAT resume"}).status_code == 200
    drain()
    assert len(_enquiries(se)) == 1
    acts = {a.action for a in _audit("pause")} | {a.action for a in _audit("resume")}
    assert acts == {"pause", "resume"}


def test_uat_ui_17_emergency_stop_queues_work_until_released(login):
    op, se, md = login(OP), login(SE), login("md@company.example")
    assert se.post("/api/v1/emergency-stop", json={"active": True, "reason": "UAT emergency stop test"}).status_code == 403
    assert op.post("/api/v1/emergency-stop", json={"active": True, "reason": "UAT emergency stop test"}).status_code == 200
    assert op.get("/api/v1/system/info").json()["emergency_stop"] is True
    send_mail(se, "sales", PRIYA, *TD_E01)  # mail is still accepted; agent work waits
    assert _enquiries(se) == []
    assert md.post("/api/v1/emergency-stop", json={"active": False, "reason": "UAT release"}).status_code == 200  # management may
    drain()
    assert len(_enquiries(se)) == 1 and op.get("/api/v1/system/info").json()["emergency_stop"] is False
    assert _audit("emergency_stop") and _audit("emergency_release")
