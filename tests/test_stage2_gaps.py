"""Stage 2 gap closure (Stage 3 brief §3): the UAT rows that were only partially evidenced.

- UAT-SA-03 (AG-02 §14): "Existing customer history shown"; AG-02 §7.2 "Identify existing customers, history, prior
  quotes, outstanding enquiries"; OUT-SA-02 "History, open items, owner".
- UAT-PR-01 (AG-04 §13) with the AG-04 §11 FRD example "350 kg aluminium shortage": approved suppliers with last price,
  RFQ drafts, send after approval, extract inbound quotes (one PDF and one Excel, as §11 requires), comparison.
- UAT-PR-03 (AG-04 §13): "Excel extract + tax line" (AG-04 §7.4: extract taxes; PR-BR-04 landed cost shows components).

The 350 kg shortage enters through the documented AG-03 -> AG-04 contract (event shortage.identified, AG-03 §9), the
same path the AG-03 stub uses; quotes are simulator mails. Nothing is sent outside the simulator.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.db import SessionLocal
from app.models.master import MaterialShortage
from app.platform import events
from app.platform.ids import next_id
from tests.conftest import at, drain
from tests.fixtures import ENQUIRY_BODY, ENQUIRY_SUBJECT, b64, pdf_quote_sup011, xlsx_quote_sup019
from tests.test_xwf01_scenario import PE, PM, SE, SH, decide, send_mail

CUSTOMER = "priya.raman@kaverimotion.example"


def test_uat_sa_03_second_enquiry_shows_the_customers_history(login):
    se, sh = login(SE), login(SH)
    send_mail(se, "sales", CUSTOMER, ENQUIRY_SUBJECT, ENQUIRY_BODY)
    first = se.get("/api/v1/sales/enquiries").json()["items"][0]
    q1 = sh.get(f"/api/v1/sales/enquiries/{first['id']}").json()["quotation"]
    decide(sh, sh.get(f"/api/v1/sales/quotations/{q1['id']}").json()["approval_id"])  # sent: a prior quote on record
    at(2026, 12, 9, 10, 0)
    send_mail(se, "sales", CUSTOMER, "RFQ - Aluminium motor housing 120 mm - repeat order 300 pcs",
              ENQUIRY_BODY.replace("500", "300"))
    second = next(e for e in se.get("/api/v1/sales/enquiries").json()["items"] if e["id"] != first["id"])
    enq = se.get(f"/api/v1/sales/enquiries/{second['id']}").json()
    assert enq["customer_id"] == "CUST-0042" and enq["repeat_flag"] is True
    hist = enq["customer"]
    assert q1["id"] in [q["id"] for q in hist["quotations"]]  # prior quote and its status
    assert next(q for q in hist["quotations"] if q["id"] == q1["id"])["status"] == "sent"
    assert first["id"] in [e["id"] for e in hist["enquiries"]]  # outstanding / earlier enquiries
    assert "outstanding_ar" not in hist  # sales_exec: AR stays internal (AG-02 §7.2)
    assert "outstanding_ar" in sh.get(f"/api/v1/sales/enquiries/{second['id']}").json()["customer"]
    # the agent's profile pack (OUT-SA-02) lists the prior quote too
    op = login("operator@company.example")
    tasks = op.get("/api/v1/tasks?capability=SALES.IDENTIFY_CUSTOMER").json()["items"]
    packs = [op.get(f"/api/v1/tasks/{t['id']}").json()["result"]["data"] for t in tasks]
    pack = next(p for p in packs if p.get("repeat_customer"))
    assert pack["customer_id"] == "CUST-0042" and q1["id"] in [q["id"] for q in pack["last_quotes"]]


def _shortage_350(need_by=date(2026, 12, 24)):
    """AG-03 raises a 350 kg ALU-6063-BILLET shortage (AG-04 §11 FRD example) through shortage.identified."""
    with SessionLocal() as db:
        sht = MaterialShortage(id=next_id(db, "SHT"), item_id="ALU-6063-BILLET", plant="P1", required_qty=Decimal("350"),
                               available_qty=Decimal("0"), incoming_qty=Decimal("0"), shortage_qty=Decimal("350"), uom="kg",
                               need_by=need_by, demand_ref="FRD-350", demand_status="provisional", reason="FRD example (AG-04 §11)",
                               calculation={"formula": "given by AG-03 (FRD example)", "rm_required": "350"},
                               dedupe_key=f"ALU-6063-BILLET|P1|FRD-350|{need_by}", created_by="AG-03")
        db.add(sht)
        db.flush()
        events.publish(db, "shortage.identified", "AG-03", dedupe_key="ALU-6063-BILLET|P1|FRD-350",
                       entity=("material_shortage", sht.id, None), data_mode="simulated",
                       data={"shortage_id": sht.id, "item_id": "ALU-6063-BILLET", "qty": "350", "uom": "kg",
                             "need_by": need_by.isoformat(), "plant": "P1", "demand_ref": "FRD-350", "reason": sht.reason,
                             "calculation": sht.calculation})
        db.commit()
        sid = sht.id
    drain()
    return sid


def test_uat_pr_01_350_kg_shortage_path_to_comparison_with_pdf_and_excel_quotes(login):
    pe, pm = login(PE), login(PM)
    sid = _shortage_350()
    sht = next(s for s in pm.get("/api/v1/procurement/shortages").json()["items"] if s["id"] == sid)
    assert Decimal(sht["shortage_qty"]) == 350
    pr = pm.get(f"/api/v1/procurement/requisitions/{sht['pr_id']}").json()
    assert Decimal(pr["lines"][0]["qty"]) == 350 and pr["calculation"]["sizing"]["pr_qty"] == "350"  # MOQ 100, lot 50: no rounding up
    # 1. approved suppliers with last price; 2. RFQ drafts for those suppliers
    rfq = next(r for r in pe.get("/api/v1/procurement/rfqs").json()["items"] if r.get("pr_id") == pr["id"])
    assert {s["supplier_id"] for s in rfq["suppliers"]} == {"SUP-011", "SUP-019"}  # approved only; SUP-044 is not
    assert all(s["status"] != "sent" for s in rfq["suppliers"])
    # 3. after approval, send
    decide(pm, pe.post(f"/api/v1/procurement/rfqs/{rfq['id']}/submit-send").json()["approval_id"])
    rfq = pe.get(f"/api/v1/procurement/rfqs/{rfq['id']}").json()
    assert rfq["status"] == "open" and all(s["status"] == "sent" for s in rfq["suppliers"])
    # 4. extract inbound quotes: one PDF, one Excel
    at(2026, 12, 8, 15, 20)
    send_mail(pe, "purchase", "sales@nilgirialloys.example", f"Re: RFQ {rfq['id']} quotation", "Please find our quotation attached.",
              [{"filename": "SQ-Nilgiri.pdf", "content_type": "application/pdf", "content_b64": b64(pdf_quote_sup011(350))}])
    send_mail(pe, "purchase", "quotes@palarmetals.example", f"Re: RFQ {rfq['id']} - our offer", "Quotation attached.",
              [{"filename": "Palar-quote.xlsx", "content_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "content_b64": b64(xlsx_quote_sup019(qty=350))}])
    sqs = {s["supplier_id"]: s for s in pe.get("/api/v1/procurement/supplier-quotations").json()["items"] if s["rfq_id"] == rfq["id"]}
    assert sqs["SUP-011"]["source_type"] == "pdf" and Decimal(sqs["SUP-011"]["qty"]) == 350 and sqs["SUP-011"]["unit_price"] == "279.00"
    assert sqs["SUP-019"]["source_type"] == "xlsx" and Decimal(sqs["SUP-019"]["qty"]) == 350
    assert sqs["SUP-011"]["landed_unit_cost"] == "283.29" and sqs["SUP-019"]["landed_unit_cost"] == "281.14"  # (350 x price + freight) / 350
    # 5. comparison: one row per quote, nothing dropped, a recommendation with reasons
    at(2026, 12, 10, 10, 0)
    rfq = pe.get(f"/api/v1/procurement/rfqs/{rfq['id']}").json()
    c = pm.get(f"/api/v1/procurement/comparisons/{rfq['comparison_id']}").json()
    assert {r["supplier_id"] for r in c["rows"]} == {"SUP-011", "SUP-019"}
    assert c["recommended_supplier_id"] in {"SUP-011", "SUP-019"}


def test_uat_pr_03_excel_quote_tax_line_is_extracted_with_its_cell(login):
    pe, pm = login(PE), login(PM)
    _shortage_350()
    rfq = pe.get("/api/v1/procurement/rfqs").json()["items"][0]
    decide(pm, pe.post(f"/api/v1/procurement/rfqs/{rfq['id']}/submit-send").json()["approval_id"])
    send_mail(pe, "purchase", "quotes@palarmetals.example", f"Re: RFQ {rfq['id']} - our offer", "Quotation attached.",
              [{"filename": "Palar-quote.xlsx", "content_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "content_b64": b64(xlsx_quote_sup019(qty=350))}])
    sq = next(s for s in pe.get("/api/v1/procurement/supplier-quotations").json()["items"] if s["supplier_id"] == "SUP-019")
    sq = pe.get(f"/api/v1/procurement/supplier-quotations/{sq['id']}").json()
    assert Decimal(sq["tax_amount"]) == 17712 and Decimal(sq["tax_pct"]) == 18  # "GST @18%" row
    assert sq["field_sources"]["tax_amount"] == "Quote!B9" and sq["field_sources"]["unit_price"] == "Quote!B7"
    assert Decimal(sq["total"]) == 116112 and not [c for c in sq["conflicts"] if "total" in str(c).lower()]  # 95200 + 3200 + 17712 foots
    # PR-BR-04: landed cost shows its components, GST excluded as recoverable (AS-19)
    comps = sq["landed_components"] if "landed_components" in sq else sq.get("landed", {})
    assert comps.get("gst_excluded_recoverable") == "17712.00"
