"""AG-02 deterministic services: quotation maths, hashing, policy checks (SVC-14), approval packages,
opportunity stage machine (SA-BR-10)."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.platform import masterdata as md
from app.core.errors import Conflict, Invalid
from app.core.money import D, money, pct
from app.core.timeutil import now, today_ist
from app.models.master import Item
from app.models.sales import Customer, Enquiry, Opportunity, Quotation, QuotationLine
from app.platform import approvals, artifacts, audit, events, policies
from app.platform.ids import next_id

STAGES = ["new", "qualified", "quoted", "negotiation", "won", "lost"]
STAGE_TRANSITIONS = {
    "new": {"qualified", "quoted", "lost"},
    "qualified": {"quoted", "lost"},
    "quoted": {"negotiation", "won", "lost", "quoted"},
    "negotiation": {"quoted", "won", "lost"},
    "won": set(),
    "lost": set(),
}
LOST_REASONS = {"price", "delivery", "specification", "competitor", "project_cancelled", "no_response", "other"}


def lines_of(db: Session, qid: str) -> list[QuotationLine]:
    return list(db.execute(select(QuotationLine).where(QuotationLine.quotation_id == qid).order_by(QuotationLine.line_no)).scalars())


def recompute(db: Session, q: Quotation) -> None:
    """Totals from lines (Decimal, ROUND_HALF_UP) and internal margin from the cost sheet."""
    sub, tax = Decimal(0), Decimal(0)
    cost_total = Decimal(0)
    have_cost = True
    for ln in lines_of(db, q.id):
        if ln.qty is not None and ln.unit_price is not None:
            ln.amount = money(ln.qty * ln.unit_price)
            sub += ln.amount
            tax += money(ln.amount * ln.gst_pct / 100)
        else:
            ln.amount = None
        cl = (q.internal or {}).get("lines", {}).get(str(ln.line_no), {})
        if cl.get("unit_cost") and ln.qty is not None:
            cost_total += D(cl["unit_cost"]) * ln.qty
        elif ln.amount is not None:
            have_cost = False
    q.subtotal, q.tax_total, q.grand_total = money(sub), money(tax), money(sub + tax)
    internal = dict(q.internal or {})
    if have_cost and sub > 0:
        internal["cost_total"] = str(money(cost_total))
        internal["margin_pct"] = str(pct((sub - cost_total) / sub * 100))
    else:
        internal["margin_pct"] = None
    q.internal = internal
    q.content_hash = quotation_hash(db, q)


def customer_view(db: Session, q: Quotation) -> dict[str, Any]:
    """Customer-facing content only (what the PDF and email carry)."""
    cust = db.get(Customer, q.customer_id) if q.customer_id else None
    enq = db.get(Enquiry, q.enquiry_id)
    return {
        "id": q.id, "version": q.version, "customer": cust.name if cust else (enq.customer_text if enq else ""),
        "contact": enq.contact_name if enq else None, "date": today_ist().isoformat(),
        "valid_until": q.valid_until.isoformat() if q.valid_until else None, "currency": q.currency,
        "payment_terms": q.payment_terms, "delivery_terms": q.delivery_terms, "reference": enq.id if enq else None,
        "lines": [{"line_no": ln.line_no, "item_id": ln.item_id, "description": ln.description,
                   "qty": str(ln.qty) if ln.qty is not None else None, "uom": ln.uom,
                   "unit_price": ln.unit_price, "amount": ln.amount,
                   "promised_date": ln.promised_date.isoformat() if ln.promised_date else None} for ln in lines_of(db, q.id)],
        "subtotal": q.subtotal, "tax_total": q.tax_total, "grand_total": q.grand_total, "partial": q.partial,
        "drawing_refs": q.drawing_refs, "notes": q.notes, "exclusions": q.exclusions,
    }


@approvals.register_snapshot("quotation", Quotation)
def quotation_payload(db: Session, q: Quotation) -> dict:
    """Exactly what AP-QUO-SEND approves: the customer-facing quotation + the internal price basis (OQ-29)."""
    cv = customer_view(db, q)
    cv.pop("date", None)
    return {"customer": cv, "contact_email": q.contact_email, "internal_price_basis": {
        k: v for k, v in (q.internal or {}).items() if k in {"lines", "cost_sheet_ids"}}}


def quotation_hash(db: Session, q: Quotation) -> str:
    return approvals.content_hash(quotation_payload(db, q))


@approvals.register_hasher("quotation")
def _quotation_hasher(db: Session, qid: str) -> tuple[int, str]:
    q = db.get(Quotation, qid)
    if q is None:
        return 0, ""
    return q.version, quotation_hash(db, q)


def policy_checks(db: Session, q: Quotation) -> dict[str, Any]:
    """SVC-14 commercial checks. Returns {'blocked': reason|None, 'needs': [AP-DISC|AP-DEL-COMMIT], 'flags': [...]}"""
    flags, needs = [], []
    blocked = None
    cust = db.get(Customer, q.customer_id) if q.customer_id else None
    if cust is None:
        flags.append({"code": "UNKNOWN_CUSTOMER", "detail": "customer not matched to master; Sales Head must review"})
    elif not md.usable(cust):
        blocked = "CUSTOMER_INACTIVE"
        flags.append({"code": "CUSTOMER_INACTIVE", "detail": "the customer master record is inactive or not maintained; Sales Head must review"})
    elif cust.credit_hold and not (cust.credit_override_until and cust.credit_override_until >= today_ist()):
        blocked = "CREDIT_HOLD"
        flags.append({"code": "CREDIT_HOLD", "detail": "SA-BR-04: send approval blocked until Finance override"})
    elif md.standalone() and md.stale(cust.credit_verified_at, md.limits(db)["credit_max_age_days"]):
        blocked = "CREDIT_UNVERIFIED"
        flags.append({"code": "CREDIT_UNVERIFIED", "detail": "customer credit not verified by Finance within "
                      f"{md.limits(db)['credit_max_age_days']} days (Master Data > Customer credit); send approval blocked"})
    qp = policies.get(db, "quotation")
    m = (q.internal or {}).get("margin_pct")
    if m is not None and D(m) < D(qp["min_margin_pct"]):
        flags.append({"code": "MARGIN_BELOW_POLICY", "detail": f"margin {m}% < policy {qp['min_margin_pct']}%"})
        if not _approved(db, q, "AP-DISC"):
            needs.append("AP-DISC")
    for ln in lines_of(db, q.id):
        sugg = (q.internal or {}).get("lines", {}).get(str(ln.line_no), {}).get("suggested_price")
        if sugg and ln.unit_price is not None and D(ln.unit_price) < D(sugg) and "AP-DISC" not in needs and not _approved(db, q, "AP-DISC"):
            flags.append({"code": "PRICE_BELOW_SUGGESTED", "detail": f"line {ln.line_no} price {ln.unit_price} < suggested {sugg}"})
            needs.append("AP-DISC")
        if ln.promised_date and ln.earliest_finish and ln.promised_date < ln.earliest_finish:
            flags.append({"code": "DATE_BEYOND_CAPACITY", "detail": f"line {ln.line_no} promised {ln.promised_date} < earliest {ln.earliest_finish}"})
            if not _approved(db, q, "AP-DEL-COMMIT") and "AP-DEL-COMMIT" not in needs:
                needs.append("AP-DEL-COMMIT")
    if q.gaps:
        flags.append({"code": "GAPS", "detail": f"{len(q.gaps)} gap(s) listed; Sales Head may refuse send"})
    return {"blocked": blocked, "needs": needs, "flags": flags}


def _approved(db: Session, q: Quotation, action: str) -> bool:
    from app.models.platform import Approval

    a = db.execute(select(Approval).where(Approval.artifact_id == q.id, Approval.action == action,
                                          Approval.artifact_version == q.version, Approval.status == "approved")
                   .order_by(Approval.created_at.desc())).scalars().first()
    return bool(a and a.artifact_hash == quotation_hash(db, q))


def approval_package(db: Session, q: Quotation, action: str, checks: dict[str, Any]) -> dict[str, Any]:
    """P-04 §4 ten-section package. Internal cost/margin is visible only on approval screens (OQ-29)."""
    enq = db.get(Enquiry, q.enquiry_id)
    cust = db.get(Customer, q.customer_id) if q.customer_id else None
    cv = customer_view(db, q)
    return {
        "1_request": {"action": action, "summary": f"{action} for {q.id} v{q.version} to {cv['customer']}",
                      "requested_by": "AG-02", "salesperson": q.salesperson_id},
        "2_artifact": {"type": "quotation", "id": q.id, "version": q.version, "hash": q.content_hash,
                       "pdf_artifact_id": q.pdf_artifact_id, "customer_view": {k: (str(v) if isinstance(v, Decimal) else v) for k, v in cv.items() if k != "lines"},
                       "lines": [{**ln, "unit_price": str(ln["unit_price"]) if ln["unit_price"] is not None else None,
                                  "amount": str(ln["amount"]) if ln["amount"] is not None else None} for ln in cv["lines"]]},
        "3_amounts": {"subtotal": str(q.subtotal), "gst": str(q.tax_total), "grand_total": str(q.grand_total),
                      "currency": q.currency, "cost_total": q.internal.get("cost_total"),
                      "margin_pct": q.internal.get("margin_pct"), "min_margin_pct": policies.get(db, "quotation")["min_margin_pct"]},
        "4_policy_checks": checks["flags"] or [{"code": "OK", "detail": "all commercial checks passed"}],
        "5_evidence": {"enquiry": enq.id if enq else None, "source_message": enq.source_message_id if enq else None,
                       "peer_results": q.internal.get("peer_sources", []), "cost_sheets": q.internal.get("cost_sheet_ids", [])},
        "6_gaps_and_risks": {"gaps": q.gaps, "material_risk": q.internal.get("material_risk", []), "partial": q.partial},
        "7_alternatives": [{"option": "request changes", "effect": "returns draft to salesperson"},
                           {"option": "reject", "effect": "quotation not sent"}],
        "8_recipients": {"to": q.contact_email, "thread": enq.thread_id if enq else None, "customer_id": q.customer_id,
                         "credit_hold": bool(cust and cust.credit_hold)},
        "9_effect_of_approval": ("Execution service sends exactly one email with the PDF in the customer thread"
                                 if action == "AP-QUO-SEND" else f"Records {action} for this version; AP-QUO-SEND still required"),
        "10_audit": {"workflow_id": q.workflow_id, "trace": None, "created_at": now().isoformat()},
    }


def render_pdf(db: Session, q: Quotation, actor: str = "AG-02") -> None:
    from app.agents.render import quotation_pdf

    data = quotation_pdf(customer_view(db, q))
    art = artifacts.put(db, data, kind="quotation_pdf", filename=f"{q.id}-v{q.version}.pdf", content_type="application/pdf",
                        entity_type="quotation", entity_id=q.id, party_id=q.customer_id, classification="customer", actor=actor)
    q.pdf_artifact_id = art.id


def revise(db: Session, q: Quotation, changes: dict[str, Any], actor: str) -> Quotation:
    """Human edits. Editing a sent quotation creates a new version (SA-BR-06); any edit invalidates approvals (hash)."""
    if q.status in {"won", "lost", "expired"}:
        raise Conflict(f"quotation is {q.status}", code="ILLEGAL_TRANSITION")
    if q.status in {"sent", "approved", "pending_approval", "changes_requested", "rejected"}:
        q.revision_history = [*q.revision_history, {"version": q.version, "status": q.status, "hash": q.content_hash,
                                                    "at": now().isoformat(), "by": actor}]
        if q.status == "sent":
            q.version += 1
        q.status = "revised" if q.status == "sent" else "draft"
    for key in ("payment_terms", "delivery_terms", "notes", "exclusions", "validity_days"):
        if key in changes and changes[key] is not None:
            setattr(q, key, changes[key])
    if "validity_days" in changes and changes["validity_days"]:
        q.valid_until = today_ist() + timedelta(days=int(changes["validity_days"]))
    for lc in changes.get("lines", []) or []:
        ln = next((x for x in lines_of(db, q.id) if x.line_no == lc["line_no"]), None)
        if ln is None:
            raise Invalid(f"line {lc['line_no']} not found")
        if "unit_price" in lc and lc["unit_price"] is not None:
            if ln.item_id is None:
                raise Invalid("SA-BR-01: no unit price without an identified item", code="ITEM_NOT_FOUND")
            ln.unit_price = D(lc["unit_price"])
        if "qty" in lc and lc["qty"] is not None:
            ln.qty = D(lc["qty"])
        if "promised_date" in lc:
            ln.promised_date = date.fromisoformat(lc["promised_date"]) if lc["promised_date"] else None
    recompute(db, q)
    render_pdf(db, q, actor)
    q.row_version += 1
    q.updated_by = actor
    audit.record(db, actor, "quotation.revised", "quotation", q.id, {"version": q.version, "changes": changes, "hash": q.content_hash})
    return q


def set_stage(db: Session, opp: Opportunity, stage: str, actor: str, *, lost_reason: str | None = None,
              lost_detail: str | None = None, competitor: str | None = None, customer_po_ref: str | None = None) -> Opportunity:
    if stage not in STAGES:
        raise Invalid(f"unknown stage {stage}")
    if stage != opp.stage and stage not in STAGE_TRANSITIONS[opp.stage]:
        raise Conflict(f"cannot move {opp.stage} -> {stage}", code="ILLEGAL_TRANSITION")
    if stage == "lost":
        if not lost_reason or lost_reason not in LOST_REASONS:
            raise Invalid("SA-BR-10: lost reason is required", code="LOST_REASON_REQUIRED")
        opp.lost_reason, opp.lost_detail, opp.competitor = lost_reason, lost_detail, competitor
    if stage == "won" and not customer_po_ref:
        raise Invalid("customer PO reference is required to record an order", code="PO_REF_REQUIRED")
    prev = opp.stage
    opp.stage = stage
    opp.stage_history = [*opp.stage_history, {"from": prev, "to": stage, "by": actor, "at": now().isoformat(),
                                              "reason": lost_reason}]
    opp.row_version += 1
    opp.updated_by = actor
    enq = db.get(Enquiry, opp.enquiry_id)
    audit.record(db, actor, "opportunity.stage", "opportunity", opp.id, {"from": prev, "to": stage, "lost_reason": lost_reason})
    q = db.execute(select(Quotation).where(Quotation.enquiry_id == opp.enquiry_id).order_by(Quotation.version.desc())).scalars().first()
    from app.platform import workflow

    if stage == "won":
        opp.customer_po_ref = customer_po_ref
        opp.sales_order_ref = opp.sales_order_ref or next_id(db, "SO")
        enq.status = "won"
        if q:
            q.status = "won"
        _cancel_followups(db, q)
        events.publish(db, "order.confirmed", "AG-02", dedupe_key=opp.enquiry_id, entity=("opportunity", opp.id, opp.row_version),
                       data={"enquiry_id": opp.enquiry_id, "sales_order": opp.sales_order_ref, "customer_po": customer_po_ref,
                             "customer_id": opp.customer_id, "quotation_id": q.id if q else None,
                             "lines": [{"item_id": ln.item_id, "qty": str(ln.qty), "promised_date": ln.promised_date.isoformat() if ln.promised_date else None}
                                       for ln in (lines_of(db, q.id) if q else [])]})
        workflow.signal(db, f"opportunity.closed:{opp.enquiry_id}", {"stage": "won"})
    elif stage == "lost":
        enq.status = "lost"
        if q:
            q.status = "lost"
        _cancel_followups(db, q)
        events.publish(db, "opportunity.lost", "AG-02", dedupe_key=opp.enquiry_id, entity=("opportunity", opp.id, opp.row_version),
                       data={"enquiry_id": opp.enquiry_id, "reason": lost_reason})
        workflow.signal(db, f"opportunity.closed:{opp.enquiry_id}", {"stage": "lost"})
    return opp


def _cancel_followups(db: Session, q: Quotation | None) -> None:
    from app.agents.sales import followups

    if q is None:
        return
    followups.close_unsent(db, q.id, "cancelled", "AG-02", f"quotation {q.status}")


def item_desc(db: Session, item_id: str | None, fallback: str) -> str:
    it = db.get(Item, item_id) if item_id else None
    return it.description if it else fallback
