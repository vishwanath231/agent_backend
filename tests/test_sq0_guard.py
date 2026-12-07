"""SQ-0: interim fail-safe review guard for supplier quotations (supplier-quotation-enhancement-design.md §7).

Regression tests for defects D-1…D-5, written before the fix. Each blocked quotation must stay visible, must not be
scored, ranked or recommended, and the recommendation is withheld while any quotation of the RFQ needs review. Normal
quotations (single line, zero discount, ordinary totals, line-specific charges) must be unaffected.

Offline only: fixture extraction, simulator mail, test database. The multi-line PDF/Excel cases replay the extraction
the live model returned in C2-R1 (R1-02 / R1-03), because the offline fixture extractor does not read line tables.
"""
from __future__ import annotations

import re
from decimal import Decimal

import pytest
from sqlalchemy import select

from tests.fixtures import b64, pdf_quote_multiline, xlsx_quote_multiline, xlsx_quote_sup019
from tests.conftest import drain
from tests.test_failure_paths import _enquiry
from tests.test_xwf01_scenario import PE, PM, SE, decide, send_mail

NILGIRI = "sales@nilgirialloys.example"  # SUP-011 (approved)
PALAR = "quotes@palarmetals.example"  # SUP-019 (approved)
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

# A normal single-line offer (SUP-011 numbers from Chapter 13): 100 x 279 + 1500 + GST 5292 = 34692.
BASE = ["Our offer for Aluminium billet 6063-T6, as per your spec, mill test certificate will be provided.",
        "Quantity: 100 kg", "Unit price: 279.00 per kg", "Freight: 1500", "GST @18%: 5292", "Total: 34692",
        "Lead time: 7 days", "Payment terms: 30 days credit", "Valid till 23-Dec-2026"]


def _body(rfq_id: str, lines: list[str]) -> str:
    return f"Dear Purchase Team,\n\nRef: RFQ {rfq_id}\n\n" + "\n".join(lines) + "\n\nRegards,\nSupplier"


def _with(*replace_or_add: tuple[str, str | None]) -> list[str]:
    """BASE with lines replaced (prefix match) or added (prefix None)."""
    out = list(BASE)
    for prefix, new in replace_or_add:
        if prefix is None:
            out.insert(-3, new)
            continue
        out = [new if ln.startswith(prefix) else ln for ln in out if not (ln.startswith(prefix) and new is None)]
    return out


def _open_rfq(login):
    se, pe, pm = login(SE), login(PE), login(PM)
    _enquiry(se)
    rfq = pe.get("/api/v1/procurement/rfqs").json()["items"][0]
    decide(pm, pe.post(f"/api/v1/procurement/rfqs/{rfq['id']}/submit-send").json()["approval_id"])
    return pe, pm, rfq


def _quote(pe, frm: str, rfq_id: str, lines: list[str] | None = None, attachment: tuple[str, str, bytes] | None = None) -> dict:
    atts = [{"filename": attachment[0], "content_type": attachment[1], "content_b64": b64(attachment[2])}] if attachment else None
    send_mail(pe, "purchase", frm, f"Re: RFQ {rfq_id}", _body(rfq_id, lines) if lines else "Quotation attached.", atts)
    items = [q for q in pe.get("/api/v1/procurement/supplier-quotations").json()["items"] if q["rfq_id"] == rfq_id]
    sup = {NILGIRI: "SUP-011", PALAR: "SUP-019"}[frm]
    return next(q for q in items if q["supplier_id"] == sup and q["status"] != "superseded")


def _codes(q: dict) -> set[str]:
    return {c["code"] for c in q.get("conflicts") or [] if c.get("code") and c.get("blocking") and not c.get("resolved")}


def _comparison(pe, pm, rfq_id: str) -> dict:
    rfq = pe.get(f"/api/v1/procurement/rfqs/{rfq_id}").json()
    assert rfq["comparison_id"], "comparison not built"
    return pm.get(f"/api/v1/procurement/comparisons/{rfq['comparison_id']}").json()


def _assert_blocked_and_unranked(pe, pm, rfq_id: str, q: dict, code: str) -> dict:
    assert q["status"] == "conflict", q
    assert code in _codes(q), q["conflicts"]
    _quote(pe, PALAR, rfq_id, attachment=("q.xlsx", XLSX, xlsx_quote_sup019()))  # a clean second offer closes collection
    c = _comparison(pe, pm, rfq_id)
    row = next(r for r in c["rows"] if r["supplier_quotation_id"] == q["id"])  # PR-BR-01: still shown
    assert row["eligible"] is False and row["total_score"] is None and row["rank"] is None and not row["recommended"]
    assert code in (row["ineligible_reason"] or "") and "needs_review" in row["risk_flags"]
    assert c["recommended_supplier_id"] is None  # withheld while a quotation needs review
    assert any("withheld" in r for r in c["recommendation_reasons"])
    return c


def _replay(monkeypatch, values: dict, missing: list[str]):
    """Replay a recorded live extraction (C2-R1) instead of the fixture extractor."""
    from app.agents.procurement import extraction as px

    ex = px.QuoteExtraction(**{k: px.FieldValue(value=v, locator=loc) for k, (v, loc) in values.items()},
                            missing_fields=missing, confidence=0.9)
    monkeypatch.setattr(px, "extract_quote", lambda db, st, content, agent, task: (ex, {"model": "recorded-c2r1"}))


# ------------------------------------------------------------------ defects (fail before SQ-0)
def test_d2_line_discount_is_not_ranked(login):
    pe, pm, rfq = _open_rfq(login)
    q = _quote(pe, NILGIRI, rfq["id"], _with((None, "Special discount: 2% on unit price")))
    _assert_blocked_and_unranked(pe, pm, rfq["id"], q, "DISCOUNT_UNSUPPORTED")


@pytest.mark.parametrize("line", ["Less: 3% trade disc.", "Disc. 2.5% on basic rate", "Cash discount 1% if paid within 10 days",
                                  "Rebate of 500 on this order"])
def test_d2_discount_abbreviations_are_detected(login, line):
    pe, pm, rfq = _open_rfq(login)
    q = _quote(pe, NILGIRI, rfq["id"], _with((None, line)))
    assert q["status"] == "conflict" and "DISCOUNT_UNSUPPORTED" in _codes(q), (line, q["conflicts"])


def test_d1_multiline_pdf_shared_freight_and_discount_not_ranked(login, monkeypatch):
    """C2-R1 R1-02: billet = line 2 of 3, 'Special discount 2% on line 2', 'Freight (all lines): 1800'."""
    pe, pm, rfq = _open_rfq(login)
    _replay(monkeypatch, {"qty": ("100", "page 1"), "uom": ("kg", "page 1"), "unit_price": ("281.00", "page 1"),
                          "currency": ("INR", "page 1"), "lead_time_days": ("9", "page 1"),
                          "payment_terms": ("30 days credit", "page 1"), "valid_until": ("2026-12-20", "page 1"),
                          "spec_match": ("Y", "page 1")}, ["freight", "tax_amount", "total"])
    q = _quote(pe, NILGIRI, rfq["id"], attachment=("Q-7781.pdf", "application/pdf", pdf_quote_multiline()))
    monkeypatch.undo()
    assert {"SHARED_CHARGE_UNALLOCATED", "DISCOUNT_UNSUPPORTED"} <= _codes(q), q["conflicts"]
    _assert_blocked_and_unranked(pe, pm, rfq["id"], q, "SHARED_CHARGE_UNALLOCATED")


def test_d3_uom_mismatch_price_per_tonne_is_not_ranked(login):
    pe, pm, rfq = _open_rfq(login)
    q = _quote(pe, NILGIRI, rfq["id"], _with(("Unit price", "Rate: 281000.00 per MT"), ("GST", None), ("Total", None)))
    _assert_blocked_and_unranked(pe, pm, rfq["id"], q, "UOM_MISMATCH")


def test_d3_uom_mismatch_quoted_unit_differs_from_rfq(login):
    pe, pm, rfq = _open_rfq(login)
    q = _quote(pe, NILGIRI, rfq["id"], _with(("Quantity", "Quantity: 0.1 MT"), ("Unit price", "Unit price: 281000.00"),
                                             ("GST", None), ("Total", None)))
    assert q["status"] == "conflict" and "UOM_MISMATCH" in _codes(q), q["conflicts"]


def test_d4_quantity_differs_from_rfq_is_not_ranked(login):
    pe, pm, rfq = _open_rfq(login)
    q = _quote(pe, NILGIRI, rfq["id"], _with(("Quantity", "Quantity: 500 kg (MOQ 500 kg)"), ("Unit price", "Unit price: 270.00 per kg"),
                                             ("GST", None), ("Total", None)))
    _assert_blocked_and_unranked(pe, pm, rfq["id"], q, "QTY_BASIS_MISMATCH")


def test_d4_price_slabs_are_not_ranked(login):
    pe, pm, rfq = _open_rfq(login)
    q = _quote(pe, NILGIRI, rfq["id"], _with((None, "Price for 500 kg and above: 270.00 per kg")))
    assert q["status"] == "conflict" and "QTY_BASIS_MISMATCH" in _codes(q), q["conflicts"]


@pytest.mark.parametrize("lines", [
    ["Packing: 1200", "Insurance: 300"],  # two kinds, one other_charges field
    ["P&F: 2%"],  # percentage charge, abbreviation
    ["Loading charges: 400"],  # stated, not captured
])
def test_d5_unclassified_charges_are_not_ranked(login, lines):
    pe, pm, rfq = _open_rfq(login)
    extra = [(None, ln) for ln in lines] + [("GST", None), ("Total", None)]
    q = _quote(pe, NILGIRI, rfq["id"], _with(*extra))
    assert q["status"] == "conflict" and "CHARGE_UNCLASSIFIED" in _codes(q), (lines, q["conflicts"])


def test_d5_unquantified_freight_is_not_ranked(login):
    pe, pm, rfq = _open_rfq(login)
    q = _quote(pe, NILGIRI, rfq["id"], _with(("Freight", "Freight: extra at actuals"), ("GST", None), ("Total", None)))
    assert q["status"] == "conflict" and "CHARGE_UNCLASSIFIED" in _codes(q), q["conflicts"]


# ------------------------------------------------------------------ replies quoting our own RFQ (production 06/07-Dec-2026)
def _rfq_mail(pe, supplier_email: str) -> dict:
    """Our outbound RFQ message to this supplier (simulator outbox)."""
    msgs = pe.get("/api/v1/mail/messages").json()["items"]
    return next(m for m in msgs if m["direction"] == "out" and supplier_email in (m.get("to_addrs") or [])
                and m["subject"].startswith("RFQ"))


def _quoted_reply(rfq_body: str, width: int = 60) -> list[str]:
    """Gmail-style quote of our RFQ: '> ' prefix and re-wrapped at another width than the original."""
    import textwrap
    out = ["", "On Sun, Dec 6, 2026 at 11:31 PM Purchase Team <purchase@company.example>", "wrote:", ""]
    for para in rfq_body.splitlines():
        out += ["> " + w for w in (textwrap.wrap(para, width) or [""])]
    return out


def _reply(pe, rfq_id: str, supplier_email: str, own_lines: list[str], extra_after_quote: list[str] = ()) -> dict:
    """A real reply on the RFQ thread (In-Reply-To = our RFQ message), quoting the RFQ below the supplier's text."""
    rfq_mail = pe.get(f"/api/v1/mail/messages/{_rfq_mail(pe, supplier_email)['id']}").json()
    assert re.search(r"freight|other charges", rfq_mail["body_text"], re.I), "the RFQ asks for charges"
    body = _body(rfq_id, own_lines) + "\n" + "\n".join(_quoted_reply(rfq_mail["body_text"]) + list(extra_after_quote))
    send_mail(pe, "purchase", supplier_email, f"Re: {rfq_mail['subject']}", body,
              in_reply_to=rfq_mail["provider_message_id"])
    items = [q for q in pe.get("/api/v1/procurement/supplier-quotations").json()["items"] if q["rfq_id"] == rfq_id]
    return next(q for q in items if q["supplier_id"] == "SUP-011" and q["status"] != "superseded")


def test_reply_quoting_our_rfq_is_not_blocked_by_our_own_words(login):
    pe, pm, rfq = _open_rfq(login)
    q = _reply(pe, rfq["id"], NILGIRI, BASE)
    assert q["status"] == "accepted_for_comparison" and not _codes(q), q["conflicts"]


def test_supplier_inline_charge_in_a_quoting_reply_still_blocks(login):
    pe, pm, rfq = _open_rfq(login)
    # an answer typed under the quoted RFQ (inline reply) is the supplier's own text and is still assessed
    q = _reply(pe, rfq["id"], NILGIRI, BASE, ["Loading charges: 400", "> Regards"])
    assert q["status"] == "conflict" and "CHARGE_UNCLASSIFIED" in _codes(q), q["conflicts"]


# ------------------------------------------------------------------ normal quotations stay unaffected
@pytest.mark.parametrize("lines", [
    BASE,  # ordinary single-line offer with freight, GST and total
    _with((None, "Discount: Nil")),  # zero discount
    _with((None, "Discount: 0%")),
    _with((None, "Packing: included")),  # zero / included charges
    _with(("Total", "Grand total: 34692")),  # ordinary total wording
    _with((None, "We also supply aluminium disc 200 mm blanks on request.")),  # 'disc' as a product, not a discount
])
def test_normal_quotations_are_accepted_and_ranked(login, lines):
    pe, pm, rfq = _open_rfq(login)
    q = _quote(pe, NILGIRI, rfq["id"], lines)
    assert q["status"] == "accepted_for_comparison" and not _codes(q), q["conflicts"]
    _quote(pe, PALAR, rfq["id"], attachment=("q.xlsx", XLSX, xlsx_quote_sup019()))
    c = _comparison(pe, pm, rfq["id"])
    assert all(r["total_score"] is not None and r["rank"] for r in c["rows"])
    assert c["recommended_supplier_id"] in {"SUP-011", "SUP-019"}


def test_multiline_excel_with_line_specific_charges_is_ranked_with_flag(login, monkeypatch):
    """C2-R1 R1-03: billet = row 6; 'Freight for billet', 'GST @18% on billet', 'Billet total' are item-specific."""
    pe, pm, rfq = _open_rfq(login)
    _replay(monkeypatch, {"qty": ("100", "Quote!B6"), "uom": ("kg", "Quote!C6"), "unit_price": ("276", "Quote!D6"),
                          "currency": ("INR", "Quote!B2"), "freight": ("2500", "Quote!B8"), "tax_amount": ("5418", "Quote!B9"),
                          "tax_pct": ("18", "Quote!A9"), "total": ("35518", "Quote!B10"), "lead_time_days": ("10", "Quote!B11"),
                          "payment_terms": ("45 days credit", "Quote!B12"), "valid_until": ("2027-01-05", "Quote!B13"),
                          "spec_match": ("partial", "Quote!B14"),
                          "spec_deviation": ("Mill test certificate not available for billet", "Quote!B14")}, [])
    q = _quote(pe, NILGIRI, rfq["id"], attachment=("godavari.xlsx", XLSX, xlsx_quote_multiline()))
    monkeypatch.undo()
    assert q["status"] == "accepted_for_comparison" and not _codes(q), q["conflicts"]
    _quote(pe, PALAR, rfq["id"], attachment=("q.xlsx", XLSX, xlsx_quote_sup019()))
    row = next(r for r in _comparison(pe, pm, rfq["id"])["rows"] if r["supplier_quotation_id"] == q["id"])
    assert row["total_score"] is not None and "multi_line_document" in row["risk_flags"]


# ------------------------------------------------------------------ no bypass through manual API paths
def _evidence(text: str, name: str = "supplier-clarification.txt", ctype: str = "text/plain") -> dict:
    return {"filename": name, "content_type": ctype, "content_b64": b64(text.encode())}


def test_review_patch_cannot_clear_guard_without_evidence_backed_resolution(login):
    """SQ0/2 (KL-01 closed): a note alone never clears a guard reason; corrected commercial evidence does, audited."""
    pe, pm, rfq = _open_rfq(login)
    q = _quote(pe, NILGIRI, rfq["id"], _with((None, "Special discount: 2% on unit price")))
    r = pe.patch(f"/api/v1/procurement/supplier-quotations/{q['id']}", json={"payment_terms": "30 days credit", "note": "checked"},
                 headers={"If-Match": str(q["row_version"])})
    assert r.status_code == 200 and r.json()["status"] == "conflict" and "DISCOUNT_UNSUPPORTED" in _codes(r.json())
    q = r.json()
    fp = next(c["fingerprint"] for c in q["conflicts"] if c.get("code") == "DISCOUNT_UNSUPPORTED")
    url, hdr = f"/api/v1/procurement/supplier-quotations/{q['id']}", {"If-Match": str(q["row_version"])}
    r = pe.patch(url, json={"resolve": [fp], "note": ""}, headers=hdr)
    assert r.status_code == 422 and r.json()["code"] == "REASON_REQUIRED"
    # the pre-SQ0/2 path: corrected values and a reasoned note, but no evidence -> refused, nothing changes
    corrected = {"unit_price": "273.42", "total": "34072.00", "tax_amount": "5230.00"}
    r = pe.patch(url, json={**corrected, "resolve": [fp], "note": "net rate after the 2% discount confirmed with supplier by phone"},
                 headers=hdr)
    assert r.status_code == 422 and r.json()["code"] == "EVIDENCE_REQUIRED", r.text
    same = pe.get(url).json()
    assert same["status"] == "conflict" and Decimal(same["unit_price"]) == Decimal("279") and same["row_version"] == q["row_version"]
    # with the supplier's written clarification stating the net values: resolved, bound to the values, audited
    ev = _evidence("Nilgiri Alloys - clarification to our offer\nNet unit price after the 2% special discount: 273.42 per kg\n"
                   "GST: 5230.00\nRevised total: 34072.00\n")
    r = pe.patch(url, json={**corrected, "resolve": [fp], "evidence": ev,
                            "note": "net rate after the 2% discount, confirmed in writing by the supplier"}, headers=hdr)
    assert r.status_code == 200, r.text
    q = r.json()
    assert q["status"] == "accepted_for_comparison" and not _codes(q)
    res = next(c for c in q["conflicts"] if c.get("code") == "DISCOUNT_UNSUPPORTED")["resolved"]
    assert res["kind"] == "corrected_evidence" and res["by"] and "2% discount" in res["note"]
    assert res["evidence"]["artifact_id"] and res["corrected"]["unit_price"] == "273.42" and res["values_hash"]
    from app.db import SessionLocal
    from app.models.platform import AuditLog

    with SessionLocal() as db:
        log = db.execute(select(AuditLog).where(AuditLog.action == "supplier_quotation.review_resolved",
                                                AuditLog.entity_id == q["id"])).scalars().first()
        assert log is not None and log.details["evidence"]["artifact_id"] == res["evidence"]["artifact_id"]


def _legacy_accept(sq_id: str) -> None:
    """Simulate a quotation accepted before SQ-0 existed: accepted_for_comparison, no guard reasons."""
    from app.db import SessionLocal
    from app.models.procurement import SupplierQuotation

    with SessionLocal() as db:
        sq = db.get(SupplierQuotation, sq_id)
        sq.status, sq.conflicts = "accepted_for_comparison", []
        db.commit()


def _confirm_demand(rfq_id: str) -> None:
    from app.db import SessionLocal
    from app.models.procurement import PurchaseRequisition, Rfq

    with SessionLocal() as db:
        db.get(PurchaseRequisition, db.get(Rfq, rfq_id).pr_id).demand_status = "confirmed"
        db.commit()


def test_previously_accepted_quotation_is_revalidated_on_recompute(login):
    pe, pm, rfq = _open_rfq(login)
    q = _quote(pe, NILGIRI, rfq["id"], _with((None, "Special discount: 2% on unit price")))
    _legacy_accept(q["id"])
    _quote(pe, PALAR, rfq["id"], attachment=("q.xlsx", XLSX, xlsx_quote_sup019()))
    c = _comparison(pe, pm, rfq["id"])
    c = pm.post(f"/api/v1/procurement/comparisons/{c['id']}/recompute").json()
    row = next(r for r in c["rows"] if r["supplier_quotation_id"] == q["id"])
    assert row["total_score"] is None and row["rank"] is None and c["recommended_supplier_id"] is None
    q = pe.get(f"/api/v1/procurement/supplier-quotations/{q['id']}").json()
    assert q["status"] == "conflict" and "DISCOUNT_UNSUPPORTED" in _codes(q)
    from app.db import SessionLocal
    from app.models.platform import AuditLog

    with SessionLocal() as db:
        assert db.execute(select(AuditLog).where(AuditLog.action == "supplier_quotation.revalidated",
                                                 AuditLog.entity_id == q["id"])).scalars().first()


def test_selection_of_a_legacy_quotation_needing_review_is_refused(login):
    pe, pm, rfq = _open_rfq(login)
    q = _quote(pe, NILGIRI, rfq["id"], _with((None, "Special discount: 2% on unit price")))
    _quote(pe, PALAR, rfq["id"], attachment=("q.xlsx", XLSX, xlsx_quote_sup019()))
    _legacy_accept(q["id"])  # accepted after the comparison was built (e.g. before SQ-0 was deployed)
    _confirm_demand(rfq["id"])
    c = _comparison(pe, pm, rfq["id"])
    r = pm.post(f"/api/v1/procurement/comparisons/{c['id']}/selection", json={"supplier_quotation_id": q["id"], "reason": "cheapest"})
    assert r.status_code == 409 and r.json()["code"] == "QUOTE_NEEDS_REVIEW", r.text


def test_approval_and_po_draft_revalidate_the_selected_quotation(login, monkeypatch):
    """A selection requested before SQ-0 (guard not yet in force) cannot be approved, and no PO is drafted from it."""
    from app.agents.procurement import quote_guard

    pe, pm, rfq = _open_rfq(login)
    q = _quote(pe, NILGIRI, rfq["id"], _with((None, "Special discount: 2% on unit price")))
    _quote(pe, PALAR, rfq["id"], attachment=("q.xlsx", XLSX, xlsx_quote_sup019()))
    _legacy_accept(q["id"])
    _confirm_demand(rfq["id"])
    c = _comparison(pe, pm, rfq["id"])
    with monkeypatch.context() as m:  # the pre-SQ-0 world: no guard at selection
        m.setattr(quote_guard, "check", lambda db, sq: [])
        m.setattr(quote_guard, "apply", lambda *a, **k: [])
        assert pm.post(f"/api/v1/procurement/comparisons/{c['id']}/recompute").status_code == 200
        r = pe.post(f"/api/v1/procurement/comparisons/{c['id']}/selection", json={"supplier_quotation_id": q["id"], "reason": "cheapest"})
        assert r.status_code == 200, r.text
    apr_id = r.json()["approval_id"]
    apr = pm.get(f"/api/v1/approvals/{apr_id}").json()
    r = pm.post(f"/api/v1/approvals/{apr_id}/decision", json={"decision": "approve", "artifact_hash": apr["artifact_hash"]})
    assert r.status_code == 409 and r.json()["code"] == "QUOTE_NEEDS_REVIEW", r.text

    # PO creation: even with an approval recorded before SQ-0 (hook absent), the PO draft refuses the quotation
    from app.platform import approvals

    with monkeypatch.context() as m:
        m.setattr(approvals, "BEFORE_APPROVE", {})
        r = pm.post(f"/api/v1/approvals/{apr_id}/decision", json={"decision": "approve", "artifact_hash": apr["artifact_hash"]})
        assert r.status_code == 200, r.text
        drain()
    assert pm.get("/api/v1/procurement/purchase-orders").json()["items"] == []
    from app.db import SessionLocal
    from app.models.platform import Task

    with SessionLocal() as db:
        t = db.execute(select(Task).where(Task.capability == "PRC.DRAFT_PO")).scalars().first()
        assert t is not None and "QUOTE_NEEDS_REVIEW" in f"{t.result} {t.error}", (t.status, t.result, t.error) if t else None


def test_landed_cost_of_normal_quote_is_unchanged(login):
    pe, pm, rfq = _open_rfq(login)
    q = _quote(pe, NILGIRI, rfq["id"], BASE)
    assert Decimal(q["landed_unit_cost"]) == Decimal("294.00")  # (100 x 279 + 1500) / 100, GST excluded (AS-19)
