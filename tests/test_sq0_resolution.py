"""SQ0/2: resolution of SQ-0 review reasons only with corrected commercial evidence (owner decision 05-Dec-2026, KL-01).

Regression tests for the bypasses found in the acceptance review:
- a reason cleared with a written note only (API path, KL-01);
- a field-based reason (quantity / unit) cleared by editing the extracted value without any resolution;
- a resolved quotation whose commercial values are changed afterwards;
- legacy note-only resolutions stored before SQ0/2.
Offline only: fixture extraction, simulator mail, test database.
"""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy import select

from tests.fixtures import b64, pdf_quote_sup011, xlsx_quote_sup019
from tests.test_sq0_guard import (NILGIRI, PALAR, XLSX, _codes, _comparison, _confirm_demand, _evidence, _open_rfq, _quote,
                                  _with)

DISCOUNT_LINE = "Special discount: 2% on unit price"
NET = {"unit_price": "273.42", "total": "34072.00", "tax_amount": "5230.00"}
CLARIFICATION = ("Nilgiri Alloys - clarification to our offer\nNet unit price after the 2% special discount: 273.42 per kg\n"
                 "GST: 5230.00\nRevised total: 34072.00\n")


def _patch(pe, q: dict, body: dict):
    return pe.patch(f"/api/v1/procurement/supplier-quotations/{q['id']}", json=body, headers={"If-Match": str(q["row_version"])})


def _fp(q: dict, code: str) -> str:
    return next(c["fingerprint"] for c in q["conflicts"] if c.get("code") == code and c.get("blocking"))


def _audit(action: str, entity_id: str) -> list:
    from app.db import SessionLocal
    from app.models.platform import AuditLog

    with SessionLocal() as db:
        return list(db.execute(select(AuditLog).where(AuditLog.action == action, AuditLog.entity_id == entity_id)).scalars())


def _resolved_discount_quote(login):
    pe, pm, rfq = _open_rfq(login)
    q = _quote(pe, NILGIRI, rfq["id"], _with((None, DISCOUNT_LINE)))
    r = _patch(pe, q, {**NET, "resolve": [_fp(q, "DISCOUNT_UNSUPPORTED")], "evidence": _evidence(CLARIFICATION),
                       "note": "net rate confirmed in writing by the supplier"})
    assert r.status_code == 200 and r.json()["status"] == "accepted_for_comparison", r.text
    return pe, pm, rfq, r.json()


# ------------------------------------------------------------------ evidence rules
def test_evidence_must_be_new_complete_and_contain_the_corrected_values(login):
    pe, pm, rfq = _open_rfq(login)
    q = _quote(pe, NILGIRI, rfq["id"], _with((None, DISCOUNT_LINE)))
    fp = _fp(q, "DISCOUNT_UNSUPPORTED")
    note = "net rate per supplier clarification"
    # evidence without a resolution
    r = _patch(pe, q, {"evidence": _evidence(CLARIFICATION), "note": note})
    assert r.status_code == 422 and r.json()["code"] == "RESOLVE_REQUIRED"
    # unknown reason id
    r = _patch(pe, q, {**NET, "resolve": ["0000000000000000"], "evidence": _evidence(CLARIFICATION), "note": note})
    assert r.status_code == 422 and r.json()["code"] == "UNKNOWN_REASON"
    # the quotation's own source text is not new evidence
    src = pe.get(f"/api/v1/procurement/supplier-quotations/{q['id']}").json()
    from app.db import SessionLocal
    from app.models.platform import MailMessage

    with SessionLocal() as db:
        body = db.get(MailMessage, src["source_message_id"]).body_text
    r = _patch(pe, q, {**NET, "resolve": [fp], "evidence": _evidence(body), "note": note})
    assert r.status_code == 422 and r.json()["code"] == "EVIDENCE_IS_SOURCE", r.text
    # the corrected value the reason needs (net unit price) must be given
    r = _patch(pe, q, {"resolve": [fp], "evidence": _evidence(CLARIFICATION), "note": note})
    assert r.status_code == 422 and r.json()["code"] == "CORRECTION_REQUIRED"
    # the corrected value must be stated in the evidence
    r = _patch(pe, q, {"unit_price": "270.00", "resolve": [fp], "evidence": _evidence(CLARIFICATION), "note": note})
    assert r.status_code == 422 and r.json()["code"] == "EVIDENCE_MISMATCH"
    # other corrected numbers must be in the evidence or the source
    r = _patch(pe, q, {**NET, "freight": "999", "resolve": [fp], "evidence": _evidence(CLARIFICATION), "note": note})
    assert r.status_code == 422 and r.json()["code"] == "EVIDENCE_MISMATCH"
    # unsupported or unreadable evidence
    r = _patch(pe, q, {**NET, "resolve": [fp], "evidence": _evidence(CLARIFICATION, "c.docx", "application/msword"), "note": note})
    assert r.status_code == 422 and r.json()["code"] == "EVIDENCE_TYPE"
    r = _patch(pe, q, {**NET, "resolve": [fp], "evidence": {"filename": "c.pdf", "content_b64": b64(b"not a pdf")}, "note": note})
    assert r.status_code == 422 and r.json()["code"] == "EVIDENCE_UNREADABLE"
    r = _patch(pe, q, {**NET, "resolve": [fp], "evidence": {"filename": "c.txt", "content_b64": "%%%"}, "note": note})
    assert r.status_code == 422 and r.json()["code"] == "EVIDENCE_UNREADABLE"
    # every refusal left the quotation untouched
    same = pe.get(f"/api/v1/procurement/supplier-quotations/{q['id']}").json()
    assert same["row_version"] == q["row_version"] and same["status"] == "conflict" and Decimal(same["unit_price"]) == 279
    assert not _audit("supplier_quotation.review_resolved", q["id"])


def test_pdf_evidence_is_accepted(login):
    """A supplier's revised PDF works as evidence (text layer read, numbers found)."""
    pe, pm, rfq = _open_rfq(login)
    q = _quote(pe, NILGIRI, rfq["id"], _with((None, DISCOUNT_LINE)))
    from fpdf import FPDF

    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=11)
    for ln in CLARIFICATION.splitlines():
        pdf.cell(0, 8, ln, new_x="LMARGIN", new_y="NEXT")
    ev = {"filename": "nilgiri-net-price.pdf", "content_type": "application/pdf", "content_b64": b64(bytes(pdf.output()))}
    r = _patch(pe, q, {**NET, "resolve": [_fp(q, "DISCOUNT_UNSUPPORTED")], "evidence": ev, "note": "revised PDF from the supplier"})
    assert r.status_code == 200 and r.json()["status"] == "accepted_for_comparison", r.text


def test_qty_and_uom_resolutions_must_restate_the_offer_on_the_rfq_basis(login):
    pe, pm, rfq = _open_rfq(login)
    q = _quote(pe, NILGIRI, rfq["id"], _with(("Quantity", "Quantity: 500 kg (MOQ 500 kg)"), ("Unit price", "Unit price: 270.00 per kg"),
                                             ("GST", None), ("Total", None)))
    fps = [c["fingerprint"] for c in q["conflicts"] if c.get("code") == "QTY_BASIS_MISMATCH" and c.get("blocking")]
    ev = _evidence("Nilgiri Alloys: for your RFQ quantity of 100 kg our price is 281.00 per kg (no MOQ applies).")
    r = _patch(pe, q, {"qty": "500", "unit_price": "281.00", "resolve": fps, "evidence": ev, "note": "supplier waived the MOQ"})
    assert r.status_code == 422 and r.json()["code"] == "CORRECTION_NOT_RFQ_BASIS"
    r = _patch(pe, q, {"qty": "100", "unit_price": "281.00", "resolve": fps, "evidence": ev, "note": "supplier waived the MOQ"})
    assert r.status_code == 200, r.text
    assert "QTY_BASIS_MISMATCH" not in _codes(r.json())

    pe2, pm2, rfq2 = _open_rfq_again(login)
    q = _quote(pe2, NILGIRI, rfq2["id"], _with(("Unit price", "Rate: 281000.00 per MT"), ("GST", None), ("Total", None)))
    fps = [c["fingerprint"] for c in q["conflicts"] if c.get("code") == "UOM_MISMATCH" and c.get("blocking")]
    r = _patch(pe2, q, {"uom": "MT", "unit_price": "281.00", "resolve": fps,
                        "evidence": _evidence("Restated: 281.00 per kg"), "note": "supplier restated the price per kg"})
    assert r.status_code == 422 and r.json()["code"] == "CORRECTION_NOT_RFQ_BASIS"
    r = _patch(pe2, q, {"uom": "kg", "unit_price": "281.00", "resolve": fps,
                        "evidence": _evidence("Restated: 281.00 per tonne"), "note": "supplier restated the price per kg"})
    assert r.status_code == 422 and r.json()["code"] == "EVIDENCE_MISMATCH"  # the unit kg is not stated in the evidence
    r = _patch(pe2, q, {"uom": "kg", "unit_price": "281.00", "resolve": fps,
                        "evidence": _evidence("Restated: 281.00 per kg"), "note": "supplier restated the price per kg"})
    assert r.status_code == 200 and "UOM_MISMATCH" not in _codes(r.json()), r.text


def _open_rfq_again(login):
    """A second RFQ in the same test (new PR with another need-by date)."""
    from tests.test_xwf01_scenario import PE, PM, decide

    pe, pm = login(PE), login(PM)
    r = pe.post("/api/v1/procurement/requisitions", json={"item_id": "ALU-6063-BILLET", "qty": "100", "uom": "kg",
                                                          "need_by": "2026-12-28", "reason": "SQ0/2 second RFQ"})
    assert r.status_code == 202, r.text
    from tests.conftest import drain

    drain()
    rfq = next(x for x in pe.get("/api/v1/procurement/rfqs").json()["items"] if x["status"] == "draft")
    decide(pm, pe.post(f"/api/v1/procurement/rfqs/{rfq['id']}/submit-send").json()["approval_id"])
    return pe, pm, rfq


# ------------------------------------------------------------------ bypasses closed
def test_editing_a_value_never_clears_a_field_based_reason(login):
    """Before SQ0/2, changing the extracted quantity to the RFQ quantity made QTY_BASIS_MISMATCH disappear."""
    pe, pm, rfq = _open_rfq(login)
    q = _quote(pe, NILGIRI, rfq["id"], _with(("Quantity", "Quantity: 500 kg"), ("Unit price", "Unit price: 270.00 per kg"),
                                             ("GST", None), ("Total", None)))
    assert q["status"] == "conflict" and "QTY_BASIS_MISMATCH" in _codes(q)
    r = _patch(pe, q, {"qty": "100", "note": "RFQ quantity is 100"})
    assert r.status_code == 200
    q = r.json()
    assert q["status"] == "conflict" and "QTY_BASIS_MISMATCH" in _codes(q)
    assert any(c.get("carried") for c in q["conflicts"] if c.get("code") == "QTY_BASIS_MISMATCH")
    _quote(pe, PALAR, rfq["id"], attachment=("q.xlsx", XLSX, xlsx_quote_sup019()))
    c = _comparison(pe, pm, rfq["id"])
    row = next(r for r in c["rows"] if r["supplier_quotation_id"] == q["id"])
    assert row["total_score"] is None and c["recommended_supplier_id"] is None


def test_changing_values_after_a_resolution_voids_it(login):
    pe, pm, rfq, q = _resolved_discount_quote(login)
    r = _patch(pe, q, {"unit_price": "260.00", "note": "typo fix"})
    assert r.status_code == 200
    q = r.json()
    assert q["status"] == "conflict" and "DISCOUNT_UNSUPPORTED" in _codes(q)
    reason = next(c for c in q["conflicts"] if c.get("code") == "DISCOUNT_UNSUPPORTED")
    assert "resolved" not in reason and reason["void_resolutions"][0]["voided"] == "commercial values changed after the resolution"
    assert _audit("supplier_quotation.resolution_voided", q["id"])


def test_legacy_note_only_resolution_is_void_everywhere(login):
    """A note-only resolution stored before SQ0/2 no longer counts: comparison, selection and approval re-check it."""
    pe, pm, rfq = _open_rfq(login)
    q = _quote(pe, NILGIRI, rfq["id"], _with((None, DISCOUNT_LINE)))
    from app.db import SessionLocal
    from app.models.procurement import SupplierQuotation

    with SessionLocal() as db:  # simulate data written by SQ0/1
        sq = db.get(SupplierQuotation, q["id"])
        sq.conflicts = [{**c, "resolved": {"by": "USR-PE-01", "at": "2026-12-04T10:00:00", "note": "confirmed by phone"}}
                        if c.get("code") == "DISCOUNT_UNSUPPORTED" else c for c in sq.conflicts]
        sq.status = "accepted_for_comparison"
        db.commit()
    _quote(pe, PALAR, rfq["id"], attachment=("q.xlsx", XLSX, xlsx_quote_sup019()))
    _confirm_demand(rfq["id"])
    c = _comparison(pe, pm, rfq["id"])
    c = pm.post(f"/api/v1/procurement/comparisons/{c['id']}/recompute").json()
    row = next(r for r in c["rows"] if r["supplier_quotation_id"] == q["id"])
    assert row["total_score"] is None and c["recommended_supplier_id"] is None
    q = pe.get(f"/api/v1/procurement/supplier-quotations/{q['id']}").json()
    assert q["status"] == "conflict" and "DISCOUNT_UNSUPPORTED" in _codes(q)
    reason = next(x for x in q["conflicts"] if x.get("code") == "DISCOUNT_UNSUPPORTED")
    assert "without corrected commercial evidence" in reason["void_resolutions"][0]["voided"]
    r = pe.post(f"/api/v1/procurement/comparisons/{c['id']}/selection", json={"supplier_quotation_id": q["id"], "reason": "cheapest"})
    assert r.status_code == 409 and r.json()["code"] in {"QUOTE_NOT_ACCEPTED", "QUOTE_NEEDS_REVIEW"}
    assert _audit("supplier_quotation.resolution_voided", q["id"])


def test_resolved_quote_selection_shows_the_resolution_and_approval_rechecks_the_values(login):
    """Approval integrity: the approver sees who resolved what with which evidence; a value change made behind the
    review screen (direct data change) is caught when the selection is approved."""
    pe, pm, rfq, q = _resolved_discount_quote(login)
    _quote(pe, PALAR, rfq["id"], attachment=("q.xlsx", XLSX, xlsx_quote_sup019()))
    _confirm_demand(rfq["id"])
    c = _comparison(pe, pm, rfq["id"])
    row = next(r for r in c["rows"] if r["supplier_quotation_id"] == q["id"])
    assert row["total_score"] is not None, row  # resolved with evidence: ranked again
    r = pe.post(f"/api/v1/procurement/comparisons/{c['id']}/selection", json={"supplier_quotation_id": q["id"], "reason": "net price"})
    assert r.status_code == 200, r.text
    apr = pm.get(f"/api/v1/approvals/{r.json()['approval_id']}").json()
    res = apr["package"]["6_gaps_and_risks"]["review_resolutions"]
    assert res and res[0]["code"] == "DISCOUNT_UNSUPPORTED" and res[0]["evidence"]["artifact_id"]
    # the review screen refuses changes while the selection is pending
    cur = pe.get(f"/api/v1/procurement/supplier-quotations/{q['id']}").json()
    assert _patch(pe, cur, {"unit_price": "200.00", "note": "change during approval"}).json()["code"] == "QUOTE_FROZEN"
    from app.db import SessionLocal
    from app.models.procurement import SupplierQuotation

    with SessionLocal() as db:  # a change behind the API: the approval hook re-checks the bound values
        db.get(SupplierQuotation, q["id"]).unit_price = Decimal("200.00")
        db.commit()
    d = pm.post(f"/api/v1/approvals/{apr['id']}/decision", json={"decision": "approve", "artifact_hash": apr["artifact_hash"]})
    assert d.status_code == 409 and d.json()["code"] == "QUOTE_NEEDS_REVIEW", d.text


def test_evidence_is_stored_and_downloadable_by_procurement_only(login):
    pe, pm, rfq, q = _resolved_discount_quote(login)
    art = next(c for c in q["conflicts"] if c.get("code") == "DISCOUNT_UNSUPPORTED")["resolved"]["evidence"]["artifact_id"]
    r = pe.get(f"/api/v1/artifacts/{art}")
    assert r.status_code == 200 and b"273.42" in r.content
    from tests.test_xwf01_scenario import SE

    assert login(SE).get(f"/api/v1/artifacts/{art}").status_code == 404


def test_clean_pdf_quote_is_unaffected(login):
    pe, pm, rfq = _open_rfq(login)
    q = _quote(pe, NILGIRI, rfq["id"], attachment=("SQ-Nilgiri.pdf", "application/pdf", pdf_quote_sup011()))
    assert q["status"] == "accepted_for_comparison" and not _codes(q)
