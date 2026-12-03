"""TL-SA-13 quotes.render_pdf, TL-PR-06 rfq.render, TL-PR-12 po.render.

The customer quotation PDF is rendered ONLY from customer-facing fields; the internal cost
sheet/margin is never passed to the renderer (AG-02 §10.1, UAT-SA-10, CK-SA-06).
"""
from __future__ import annotations

from fpdf import FPDF

from app.core.money import inr

COMPANY = "Manufacturing Co. (demo)"


def _pdf(title: str) -> FPDF:
    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 8, COMPANY, new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, title, new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    return pdf


def _t(s) -> str:
    return str(s if s is not None else "").replace("₹", "Rs ").encode("latin-1", "replace").decode("latin-1")


def _kv(pdf: FPDF, rows: list[tuple[str, str]]) -> None:
    for k, v in rows:
        pdf.set_font("Helvetica", "B", 9)
        pdf.cell(45, 5, _t(k))
        pdf.set_font("Helvetica", "", 9)
        pdf.multi_cell(0, 5, _t(v), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)


def _table(pdf: FPDF, head: list[str], widths: list[int], rows: list[list[str]]) -> None:
    pdf.set_font("Helvetica", "B", 8)
    for h, w in zip(head, widths):
        pdf.cell(w, 6, _t(h), border=1)
    pdf.ln()
    pdf.set_font("Helvetica", "", 8)
    for r in rows:
        for c, w in zip(r, widths):
            pdf.cell(w, 6, _t(c)[:60], border=1)
        pdf.ln()
    pdf.ln(2)


def quotation_pdf(q: dict) -> bytes:
    """q contains customer-facing fields only: header, lines, totals, terms, notes."""
    pdf = _pdf(f"Quotation {q['id']} (version {q['version']})")
    _kv(pdf, [("Customer", q["customer"]), ("Attention", q.get("contact") or ""), ("Date", q["date"]),
              ("Valid until", q.get("valid_until") or ""), ("Currency", q["currency"]),
              ("Payment terms", q.get("payment_terms") or ""), ("Delivery terms", q.get("delivery_terms") or ""),
              ("Your reference", q.get("reference") or "")])
    rows = [[str(ln["line_no"]), ln["description"], f"{ln['qty']} {ln['uom'] or ''}",
             inr(ln["unit_price"]) if ln["unit_price"] is not None else "TBC",
             inr(ln["amount"]) if ln["amount"] is not None else "TBC", ln.get("promised_date") or "To be confirmed"]
            for ln in q["lines"]]
    _table(pdf, ["#", "Description", "Qty", "Unit price", "Amount", "Delivery"], [8, 72, 22, 25, 28, 35], rows)
    _kv(pdf, [("Sub-total", inr(q["subtotal"])), ("GST", inr(q["tax_total"])), ("Grand total", inr(q["grand_total"]))])
    if q.get("partial"):
        _kv(pdf, [("Note", "PARTIAL QUOTATION - lines marked TBC will be quoted separately.")])
    if q.get("drawing_refs"):
        _kv(pdf, [("Drawing references", ", ".join(q["drawing_refs"]))])
    _kv(pdf, [("Notes", q.get("notes") or ""), ("Exclusions", q.get("exclusions") or "")])
    pdf.set_font("Helvetica", "I", 8)
    pdf.multi_cell(0, 4, _t("This quotation is subject to our standard terms of sale. Prices exclude any item not listed."))
    return bytes(pdf.output())


def rfq_pdf(r: dict) -> bytes:
    pdf = _pdf(f"Request for Quotation {r['id']} (version {r['version']})")
    _kv(pdf, [("To", r["supplier"]), ("Date", r["date"]), ("Reply by", r.get("due_date") or ""),
              ("Delivery to", r.get("delivery_place") or ""), ("Required by", r.get("need_by") or "")])
    _table(pdf, ["Item", "Description / specification", "Qty", "UOM"], [35, 105, 25, 20],
           [[r["item_id"], r.get("spec") or r.get("description") or "", str(r["qty"]), r["uom"]]])
    pdf.multi_cell(0, 5, _t("Please quote unit price, freight, taxes, delivery lead time, payment terms, validity and "
                            "confirm conformity to specification (state any deviation explicitly), including mill test certificate."))
    return bytes(pdf.output())


def po_pdf(p: dict) -> bytes:
    pdf = _pdf(f"Purchase Order {p['id']} (version {p['version']})")
    _kv(pdf, [("Supplier", p["supplier"]), ("Date", p["date"]), ("Your quotation", p.get("quotation_ref") or ""),
              ("Delivery to", p.get("delivery_place") or ""), ("Required by", p.get("need_by") or ""),
              ("Payment terms", p.get("payment_terms") or "")])
    _table(pdf, ["#", "Item", "Description", "Qty", "Rate", "Amount"], [8, 30, 72, 22, 22, 30],
           [[str(ln["line_no"]), ln["item_id"], ln["description"], f"{ln['qty']} {ln['uom']}", inr(ln["unit_price"]), inr(ln["amount"])]
            for ln in p["lines"]])
    _kv(pdf, [("Sub-total", inr(p["subtotal"])), ("Freight", inr(p["freight"])), ("GST", inr(p["tax_total"])),
              ("Grand total", inr(p["grand_total"]))])
    return bytes(pdf.output())
