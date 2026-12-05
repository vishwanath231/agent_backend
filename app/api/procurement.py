"""AG-04 Procurement APIs (API-30..45)."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.procurement import capabilities as pc
from app.agents.procurement import quote_guard, reports, service
from app.agents.procurement import supplier_followups as sfu
from app.api.deps import can, check_if_match, idempotent, page, require, row, rows
from app.core.errors import Conflict, Invalid, NotFound, SendDeferred, ToolError
from app.core.money import D
from app.core.timeutil import now
from app.db import get_db
from app.models.master import Item, MaterialShortage
from app.models.platform import Artifact, MailMessage, User, Workflow
from app.models.procurement import (
    Comparison, DelayRecord, PoConfirmation, PurchaseHistory, PurchaseOrder, PurchaseRequisition, PrLine, QualityIncident, Rfq,
    RfqSupplier, Supplier, SupplierFollowup, SupplierItem, SupplierQuotation,
)
from app.platform import approvals, artifacts, audit, events, execution, policies, workflow
from app.platform.runtime import PRIORITY, enqueue

router = APIRouter(prefix="/api/v1/procurement", tags=["procurement"])


@router.get("/shortages")
def shortages(user: User = Depends(require("procurement.read")), db: Session = Depends(get_db)):
    out = []
    for s in db.execute(select(MaterialShortage).order_by(MaterialShortage.created_at.desc())).scalars():
        r = row(s)
        pr = db.execute(select(PurchaseRequisition).where(PurchaseRequisition.shortage_id == s.id)).scalars().first()
        r["pr_id"] = pr.id if pr else None
        out.append(r)
    return {"items": out, "total": len(out)}


def _pr_view(db: Session, pr: PurchaseRequisition) -> dict:
    r = row(pr)
    r["lines"] = rows(db.execute(select(PrLine).where(PrLine.pr_id == pr.id)).scalars())
    r["rfqs"] = [{"id": x.id, "status": x.status, "version": x.version} for x in db.execute(select(Rfq).where(Rfq.pr_id == pr.id)).scalars()]
    wf = db.get(Workflow, pr.workflow_id) if pr.workflow_id else None
    r["workflow"] = row(wf) if wf else None
    return r


@router.get("/requisitions")
def list_prs(status: str | None = None, page_no: int = 1, page_size: int = 50,
             user: User = Depends(require("procurement.read")), db: Session = Depends(get_db)):
    items = [_pr_view(db, p) for p in db.execute(select(PurchaseRequisition).order_by(PurchaseRequisition.created_at.desc())).scalars()
             if not status or p.status == status]
    return page(items, page_no, page_size)


@router.get("/requisitions/{pid}")
def get_pr(pid: str, user: User = Depends(require("procurement.read")), db: Session = Depends(get_db)):
    pr = db.get(PurchaseRequisition, pid)
    if pr is None:
        raise NotFound("PR not found")
    return _pr_view(db, pr)


class PrIn(BaseModel):
    item_id: str
    qty: str
    need_by: date
    reason: str
    uom: str | None = None


@router.post("/requisitions", status_code=202)
async def create_pr(body: PrIn, request: Request, user: User = Depends(require("procurement.write")), db: Session = Depends(get_db)):
    item = db.get(Item, body.item_id)
    if item is None:
        raise Invalid("unknown item", code="ITEM_NOT_FOUND")

    def run():
        t = enqueue(db, "PRC.HANDLE_PR", {"item_id": item.id, "qty": body.qty, "uom": body.uom or item.uom, "need_by": body.need_by.isoformat(),
                                          "reason": body.reason, "source": "manual", "requested_by": user.id,
                                          "calculation": {"manual": True, "entered_by": user.id}},
                    priority=PRIORITY["interactive"], requested_by=user.id)
        db.commit()
        return 202, {"task_id": t.id}

    status, payload = await idempotent(request, db, user, run)
    return JSONResponse(payload, status_code=status)


class PrPatch(BaseModel):
    item_id: str | None = None
    qty: str | None = None
    uom: str | None = None
    need_by: date | None = None


@router.patch("/requisitions/{pid}")
def patch_pr(pid: str, body: PrPatch, request: Request, user: User = Depends(require("procurement.write")), db: Session = Depends(get_db)):
    pr = db.get(PurchaseRequisition, pid)
    if pr is None:
        raise NotFound("PR not found")
    check_if_match(request, pr.row_version)
    if pr.status not in {"draft", "needs_info", "validated"}:
        raise Conflict(f"PR is {pr.status}", code="ILLEGAL_TRANSITION")
    ln = service.pr_line(db, pr.id)
    if body.item_id:
        if db.get(Item, body.item_id) is None:
            raise Invalid("unknown item", code="ITEM_NOT_FOUND")
        ln.item_id = body.item_id
    if body.qty:
        ln.qty = D(body.qty)
    if body.uom:
        ln.uom = body.uom
    if body.need_by:
        ln.need_by = body.need_by
    pc.validate(db, pr)
    pr.row_version += 1
    audit.record(db, user.id, "pr.updated", "purchase_requisition", pr.id, body.model_dump(exclude_none=True, mode="json"))
    if pr.status == "validated" and not pr.workflow_id:
        wf = workflow.start(db, "WF-02", {"pr_id": pr.id}, entity=("purchase_requisition", pr.id), actor=user.id)
        pr.workflow_id = wf.id
    db.commit()
    return _pr_view(db, pr)


@router.get("/suppliers")
def list_suppliers(item_id: str | None = None, user: User = Depends(require("procurement.read")), db: Session = Depends(get_db)):
    if item_id:
        return service.supplier_lookup(db, item_id)
    out = []
    for s in db.execute(select(Supplier).order_by(Supplier.id)).scalars():
        r = row(s)
        p = service.compute_performance(db, s.id)
        r.update({"otd_pct": str(p.otd_pct) if p.otd_pct is not None else None, "incidents_12m": p.incidents_12m})
        out.append(r)
    db.commit()
    return {"items": out, "total": len(out)}


@router.get("/suppliers/{sid}")
def supplier_360(sid: str, user: User = Depends(require("procurement.read")), db: Session = Depends(get_db)):
    s = db.get(Supplier, sid)
    if s is None:
        raise NotFound("supplier not found")
    p = service.compute_performance(db, s.id)
    out = row(s)
    out["performance"] = row(p)
    out["items"] = rows(db.execute(select(SupplierItem).where(SupplierItem.supplier_id == sid)).scalars())
    out["recent_purchases"] = rows(db.execute(select(PurchaseHistory).where(PurchaseHistory.supplier_id == sid)
                                              .order_by(PurchaseHistory.po_date.desc()).limit(10)).scalars())
    out["quality_incidents"] = rows(db.execute(select(QualityIncident).where(QualityIncident.supplier_id == sid)).scalars())
    out["quotations"] = rows(db.execute(select(SupplierQuotation).where(SupplierQuotation.supplier_id == sid)).scalars())
    out["purchase_orders"] = rows(db.execute(select(PurchaseOrder).where(PurchaseOrder.supplier_id == sid)).scalars())
    email = (s.email or "").lower()
    out["messages"] = [{"id": m.id, "direction": m.direction, "subject": m.subject, "at": m.received_at.isoformat(), "thread_id": m.thread_id}
                       for m in db.execute(select(MailMessage).order_by(MailMessage.received_at.desc()).limit(500)).scalars()
                       if m.party_id == sid or (email and (m.from_addr.lower() == email or email in [a.lower() for a in (m.to_addrs or [])]))][:50]
    db.commit()
    return out


def _rfq_view(db: Session, r: Rfq) -> dict:
    out = row(r)
    out["suppliers"] = []
    for rs in db.execute(select(RfqSupplier).where(RfqSupplier.rfq_id == r.id)).scalars():
        s = db.get(Supplier, rs.supplier_id)
        out["suppliers"].append({**row(rs), "supplier_name": s.name, "approved": s.approved})
    out["quotations"] = rows(db.execute(select(SupplierQuotation).where(SupplierQuotation.rfq_id == r.id)).scalars())
    c = db.execute(select(Comparison).where(Comparison.rfq_id == r.id)).scalar_one_or_none()
    out["comparison_id"] = c.id if c else None
    return out


@router.get("/rfqs")
def list_rfqs(user: User = Depends(require("procurement.read")), db: Session = Depends(get_db)):
    items = [_rfq_view(db, r) for r in db.execute(select(Rfq).order_by(Rfq.created_at.desc())).scalars()]
    return {"items": items, "total": len(items)}


@router.get("/rfqs/{rid}")
def get_rfq(rid: str, user: User = Depends(require("procurement.read")), db: Session = Depends(get_db)):
    r = db.get(Rfq, rid)
    if r is None:
        raise NotFound("RFQ not found")
    return _rfq_view(db, r)


class RfqSupplierIn(BaseModel):
    supplier_id: str
    exception_reason: str | None = None


def _editable_rfq(db: Session, rid: str) -> Rfq:
    r = db.get(Rfq, rid)
    if r is None:
        raise NotFound("RFQ not found")
    if r.status not in {"draft", "pending_approval"}:
        raise Conflict(f"RFQ is {r.status}; supplier list can no longer change", code="ILLEGAL_TRANSITION")
    return r


@router.post("/rfqs/{rid}/suppliers")
def add_rfq_supplier(rid: str, body: RfqSupplierIn, user: User = Depends(require("procurement.write")), db: Session = Depends(get_db)):
    r = _editable_rfq(db, rid)
    s = db.get(Supplier, body.supplier_id)
    if s is None:
        raise Invalid("unknown supplier")
    from app.platform import masterdata as md

    if not md.usable(s):
        raise Invalid("supplier is inactive or not a maintained master record", code="SUPPLIER_INACTIVE")
    if not s.approved and not (body.exception_reason or "").strip():
        raise Invalid("unapproved supplier needs an exception reason (PR-BR-06)", code="EXCEPTION_REASON_REQUIRED")
    if db.execute(select(RfqSupplier).where(RfqSupplier.rfq_id == r.id, RfqSupplier.supplier_id == s.id)).first():
        raise Conflict("supplier already on RFQ")
    pc._add_rfq_supplier(db, r, s.id, body.exception_reason if not s.approved else None)
    r.content_hash = service.rfq_hash(db, r)
    audit.record(db, user.id, "rfq.supplier_added", "rfq", r.id, {"supplier_id": s.id, "exception_reason": body.exception_reason})
    db.commit()
    return _rfq_view(db, r)


@router.delete("/rfqs/{rid}/suppliers/{sid}")
def remove_rfq_supplier(rid: str, sid: str, user: User = Depends(require("procurement.write")), db: Session = Depends(get_db)):
    r = _editable_rfq(db, rid)
    rs = db.execute(select(RfqSupplier).where(RfqSupplier.rfq_id == r.id, RfqSupplier.supplier_id == sid)).scalar_one_or_none()
    if rs is None:
        raise NotFound("supplier not on RFQ")
    db.delete(rs)
    db.flush()
    r.content_hash = service.rfq_hash(db, r)
    audit.record(db, user.id, "rfq.supplier_removed", "rfq", r.id, {"supplier_id": sid})
    db.commit()
    return _rfq_view(db, r)


@router.post("/rfqs/{rid}/submit-send")
def submit_rfq(rid: str, user: User = Depends(require("procurement.write")), db: Session = Depends(get_db)):
    """API-36: human confirms the supplier list; AP-RFQ-SEND is always required (OQ-10 default)."""
    r = _editable_rfq(db, rid)
    if not db.execute(select(RfqSupplier).where(RfqSupplier.rfq_id == r.id)).first():
        raise Invalid("RFQ has no suppliers")
    r.content_hash = service.rfq_hash(db, r)
    pkg = pc.rfq_approval_package(db, r)
    apr = approvals.create(db, action="AP-RFQ-SEND", artifact_type="rfq", artifact_id=r.id, artifact_version=r.version,
                           artifact_hash=r.content_hash, amount=None, package=pkg, requested_by="AG-04", requested_for_user=user.id,
                           workflow_id=r.workflow_id, band_override="B2", related={"pr_id": r.pr_id})
    r.approval_id, r.status = apr.id, "pending_approval"
    audit.record(db, user.id, "rfq.submitted", "rfq", r.id, {"approval_id": apr.id})
    woke = workflow.signal(db, f"rfq.submitted:{r.id}", {"approval_id": apr.id})
    if not woke and r.workflow_id:
        wf = db.get(Workflow, r.workflow_id)
        if wf and wf.wait_kind == "approval":  # resubmission while waiting on an older approval
            wf.current_step, wf.status = "rfq_approval", "running"
            workflow.advance(db, wf.id, {"payload": {"approval_id": apr.id}})
    db.commit()
    return {"rfq_id": r.id, "approval_id": apr.id}


@router.post("/rfqs/{rid}/retry-send")
def retry_rfq(rid: str, user: User = Depends(require("procurement.write")), db: Session = Depends(get_db)):
    woke = workflow.signal(db, f"rfq.retry_send:{rid}", {"by": user.id})
    db.commit()
    return {"resumed": woke}


@router.post("/rfqs/{rid}/close-collection")
def close_collection(rid: str, user: User = Depends(require("procurement.write")), db: Session = Depends(get_db)):
    """Purchase staff may close the response window early and compare the quotes received so far."""
    woke = workflow.signal(db, f"rfq.quotes_complete:{rid}", {"reason": f"closed by {user.id}"})
    audit.record(db, user.id, "rfq.collection_closed", "rfq", rid, {})
    db.commit()
    return {"resumed": woke}


@router.get("/supplier-quotations")
def list_sq(status: str | None = None, user: User = Depends(require("procurement.read")), db: Session = Depends(get_db)):
    items = []
    for q in db.execute(select(SupplierQuotation).order_by(SupplierQuotation.created_at.desc())).scalars():
        if status and q.status != status:
            continue
        r = row(q)
        s = db.get(Supplier, q.supplier_id) if q.supplier_id else None
        r["supplier_name"] = s.name if s else None
        items.append(r)
    return {"items": items, "total": len(items)}


@router.get("/supplier-quotations/{sqid}")
def get_sq(sqid: str, user: User = Depends(require("procurement.read")), db: Session = Depends(get_db)):
    q = db.get(SupplierQuotation, sqid)
    if q is None:
        raise NotFound("quotation not found")
    out = row(q)
    msg = db.get(MailMessage, q.source_message_id) if q.source_message_id else None
    out["source_message"] = {"id": msg.id, "subject": msg.subject, "body_text": msg.body_text, "from": msg.from_addr} if msg else None
    return out


class SqPatch(BaseModel):
    unit_price: str | None = None
    qty: str | None = None
    freight: str | None = None
    other_charges: str | None = None
    tax_amount: str | None = None
    total: str | None = None
    lead_time_days: int | None = None
    payment_terms: str | None = None
    valid_until: date | None = None
    spec_match: str | None = None
    spec_deviation: str | None = None
    uom: str | None = None
    # SQ-0 (SQ0/2): review-reason fingerprints to resolve. A resolution needs `evidence` (the supplier's corrected or
    # clarifying document), the corrected values the reason's code requires, each found in that document, and a note.
    resolve: list[str] = []
    evidence: EvidenceIn | None = None
    note: str


class EvidenceIn(BaseModel):
    filename: str
    content_type: str = "application/octet-stream"
    content_b64: str


SqPatch.model_rebuild()


def _resolution_evidence(db: Session, q: SupplierQuotation, body: SqPatch, corrected: dict) -> tuple[bytes, str]:
    """Validates an SQ-0 resolution request before anything changes. Returns (evidence bytes, evidence sha256)."""
    import base64
    import binascii
    import hashlib

    if len(body.note.strip()) < 5:
        raise Invalid("a resolution needs a reason (note of at least 5 characters)", code="REASON_REQUIRED")
    if body.evidence is None:
        raise Invalid("a resolution needs corrected commercial evidence (upload the supplier's document); a note alone "
                      "is not accepted", code="EVIDENCE_REQUIRED")
    try:
        data = base64.b64decode(body.evidence.content_b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise Invalid("evidence is not valid base64", code="EVIDENCE_UNREADABLE") from exc
    text = quote_guard.evidence_text(body.evidence.filename, data)
    stype, src, src_body = quote_guard.source_of(db, q)
    src_sha = None
    if q.source_artifact_id:
        art = db.get(Artifact, q.source_artifact_id)
        src_sha = art.sha256 if art else None
    rfq = db.get(Rfq, q.rfq_id) if q.rfq_id else None
    sha = hashlib.sha256(data).hexdigest()
    quote_guard.validate_resolution(q, body.resolve, corrected, text, source_text=src + "\n" + (src_body or ""),
                                    evidence_sha=sha, source_sha=src_sha, rfq_qty=rfq.qty if rfq else None,
                                    rfq_uom=rfq.uom if rfq else None)
    return data, sha


@router.patch("/supplier-quotations/{sqid}")
def review_sq(sqid: str, body: SqPatch, request: Request, user: User = Depends(require("procurement.write")), db: Session = Depends(get_db)):
    """Human review queue (parse failure / conflict): corrected values are attributed to the reviewer and re-checked.
    SQ-0 reasons are resolved only with corrected commercial evidence (SQ0/2); a value edit never clears them."""
    q = db.get(SupplierQuotation, sqid)
    if q is None:
        raise NotFound("quotation not found")
    check_if_match(request, q.row_version)
    # SQ-0: a quotation under a selection in progress (or selected) is frozen: a commercial correction would not reach the
    # approved comparison or the PO. Reject the selection approval first.
    frozen = db.execute(select(Comparison).where(Comparison.selected_quotation_id == q.id,
                                                 Comparison.status.in_(["pending_selection", "selected"]))).scalars().first()
    if frozen:
        raise Conflict(f"{q.id} is selected in {frozen.id} ({frozen.status}); reject the selection before changing it",
                       code="QUOTE_FROZEN")
    # Every corrected value is attributed to the reviewer with the reason (field_sources, audit): the API enforces the same
    # rule as the review screen, so a direct API call cannot change a supplier's figures without a stated reason.
    if len(body.note.strip()) < 5:
        raise Invalid("say where the corrected values come from (note of at least 5 characters)", code="REASON_REQUIRED")
    if body.evidence is not None and not body.resolve:
        raise Invalid("evidence belongs to a resolution: select the review reasons it resolves", code="RESOLVE_REQUIRED")
    ch = body.model_dump(exclude_none=True, exclude={"note", "resolve", "evidence"}, mode="json")
    corrected = {k: v for k, v in ch.items() if k in quote_guard.COMMERCIAL_FIELDS}
    evidence = None
    if body.resolve:  # validate everything before any value changes (422 leaves the quotation untouched)
        data, _sha = _resolution_evidence(db, q, body, corrected)
        art = artifacts.put(db, data, kind="sq_review_evidence", filename=body.evidence.filename,
                            content_type=body.evidence.content_type, entity_type="supplier_quotation", entity_id=q.id,
                            party_id=q.supplier_id, classification="supplier", actor=user.id)
        evidence = {"artifact_id": art.id, "sha256": art.sha256, "filename": art.filename}
    for k, v in ch.items():
        if k in {"unit_price", "qty", "freight", "other_charges", "tax_amount", "total"}:
            setattr(q, k, D(v))
        elif k == "valid_until":
            q.valid_until = date.fromisoformat(v)
        else:
            setattr(q, k, v)
        src = f" (evidence {evidence['artifact_id']})" if evidence and k in corrected else ""
        q.field_sources = {**q.field_sources, k: f"entered by {user.id}{src}: {body.note}"}
    cd, adv = service.credit_days_of(q.payment_terms)
    q.credit_days = cd
    conflicts = service.footing(db, q)
    lc, comps, gaps = service.landed(db, q)
    q.landed_unit_cost, q.landed_components = lc, comps
    q.conflicts = conflicts + [c for c in q.conflicts or [] if quote_guard.is_guard(c)]  # guard reasons survive a review
    resolved = (quote_guard.resolve(q, body.resolve, user.id, body.note, now(), evidence=evidence, corrected=corrected)
                if body.resolve else [])
    q.missing_fields = gaps + ([] if q.spec_match else ["spec_match"]) + [f for f in q.missing_fields or [] if f == "line_item"]
    q.status = "received"  # recomputed below; the guard can only add reasons, never clear them
    blocking = quote_guard.apply(db, q, user.id, why="review")
    q.status = "conflict" if (conflicts or blocking) else ("needs_info" if lc is None else "accepted_for_comparison")
    q.reviewed_by = user.id
    q.row_version += 1
    if resolved:
        audit.record(db, user.id, "supplier_quotation.review_resolved", "supplier_quotation", q.id,
                     {"codes": resolved, "fingerprints": body.resolve, "note": body.note, "guard": quote_guard.GUARD,
                      "kind": "corrected_evidence", "evidence": evidence, "corrected": corrected,
                      "values_hash": quote_guard.values_hash(q)})
    audit.record(db, user.id, "supplier_quotation.reviewed", "supplier_quotation", q.id,
                 {"changes": ch, "note": body.note, "status": q.status, "open_review_reasons": quote_guard.codes(blocking)})
    db.commit()
    return row(q)


def _cmp_view(db: Session, c: Comparison) -> dict:
    out = row(c)
    rfq = db.get(Rfq, c.rfq_id)
    pr = db.get(PurchaseRequisition, rfq.pr_id)
    out["rfq"] = row(rfq)
    out["pr"] = {"id": pr.id, "demand_status": pr.demand_status, "demand_ref": pr.demand_ref}
    out["rows"] = rows(service.rows_of(db, c.id))
    quoted = {r["supplier_id"] for r in out["rows"]}
    out["no_response"] = [{"supplier_id": rs.supplier_id, "status": rs.status, "reminders_sent": rs.reminders_sent}
                          for rs in db.execute(select(RfqSupplier).where(RfqSupplier.rfq_id == rfq.id)).scalars()
                          if rs.status in {"sent", "reminded", "no_response"} and rs.supplier_id not in quoted]
    return out


@router.get("/comparisons/{cid}")
def get_comparison(cid: str, user: User = Depends(require("procurement.read")), db: Session = Depends(get_db)):
    c = db.get(Comparison, cid)
    if c is None:
        raise NotFound("comparison not found")
    return _cmp_view(db, c)


class SelectionIn(BaseModel):
    supplier_quotation_id: str
    reason: str
    exception_reason: str | None = None


@router.post("/comparisons/{cid}/selection")
def select_supplier(cid: str, body: SelectionIn, user: User = Depends(require("procurement.select")), db: Session = Depends(get_db)):
    """API-40: human selection -> AP-SUP-SELECT. 409 while demand is provisional (OQ-12, TC-PR-21)."""
    c = db.get(Comparison, cid)
    if c is None:
        raise NotFound("comparison not found")
    rfq = db.get(Rfq, c.rfq_id)
    pr = db.get(PurchaseRequisition, rfq.pr_id)
    if policies.get(db, "procurement")["po_requires_confirmed_demand"] and pr.demand_status != "confirmed" and pr.source != "manual":
        raise Conflict("demand is still provisional: selection and PO wait for order.confirmed (OQ-12)", code="DEMAND_PROVISIONAL")
    row_ = next((r for r in service.rows_of(db, c.id) if r.supplier_quotation_id == body.supplier_quotation_id), None)
    if row_ is None:
        raise Invalid("quotation is not in this comparison")
    sq = db.get(SupplierQuotation, body.supplier_quotation_id)
    if sq.status != "accepted_for_comparison":
        raise Conflict(f"quotation is {sq.status}; resolve it in the review queue first", code="QUOTE_NOT_ACCEPTED")
    blocking = quote_guard.check(db, sq)  # SQ-0: revalidate, also quotations accepted before the guard existed
    if blocking:
        raise Conflict(f"{sq.id} needs review before selection: {quote_guard.codes(blocking)}", code="QUOTE_NEEDS_REVIEW")
    if not row_.eligible and not (body.exception_reason or "").strip():
        raise Invalid("selecting a non-eligible (unapproved) supplier needs an exception reason (PR-BR-06)", code="EXCEPTION_REASON_REQUIRED")
    c.selected_supplier_id, c.selected_quotation_id = sq.supplier_id, sq.id
    c.selection_reason = body.reason + (f" | EXCEPTION: {body.exception_reason}" if body.exception_reason else "")
    c.status = "pending_selection"
    c.content_hash = service.comparison_hash(db, c)
    pkg = pc.selection_package(db, c, row_)
    apr = approvals.create(db, action="AP-SUP-SELECT", artifact_type="comparison", artifact_id=c.id, artifact_version=c.row_version,
                           artifact_hash=c.content_hash, amount=sq.total, package=pkg, requested_by="AG-04", requested_for_user=user.id,
                           workflow_id=rfq.workflow_id, related={"pr_id": pr.id, "rfq_id": rfq.id},
                           band_override="B3" if not row_.eligible else None)
    c.selection_approval_id = apr.id
    audit.record(db, user.id, "supplier.selected", "comparison", c.id, {"supplier_quotation_id": sq.id, "reason": body.reason,
                                                                        "exception": body.exception_reason, "approval_id": apr.id})
    woke = workflow.signal(db, f"comparison.selected:{c.id}", {"approval_id": apr.id})
    if not woke and rfq.workflow_id:
        wf = db.get(Workflow, rfq.workflow_id)
        if wf and wf.wait_kind == "approval":
            wf.current_step, wf.status = "selection_approval", "running"
            workflow.advance(db, wf.id, {"payload": {"approval_id": apr.id}})
    db.commit()
    return {"comparison_id": c.id, "approval_id": apr.id, "band": apr.band}


@approvals.before_approve("AP-SUP-SELECT")
def _sel_revalidate(db, apr) -> None:
    c = db.get(Comparison, apr.artifact_id)
    sq = db.get(SupplierQuotation, c.selected_quotation_id) if c and c.selected_quotation_id else None
    blocking = quote_guard.check(db, sq) if sq else []
    if blocking:
        raise Conflict(f"{sq.id} needs review before this selection can be approved: {quote_guard.codes(blocking)}",
                       code="QUOTE_NEEDS_REVIEW")


@approvals.before_approve("AP-PO-ISSUE")
def _po_revalidate(db, apr) -> None:
    po = db.get(PurchaseOrder, apr.artifact_id)
    sq = db.get(SupplierQuotation, po.supplier_quotation_id) if po else None
    blocking = quote_guard.check(db, sq) if sq else []
    if blocking:
        raise Conflict(f"{sq.id} needs review before this PO can be approved: {quote_guard.codes(blocking)}",
                       code="QUOTE_NEEDS_REVIEW")


@approvals.on_decided("AP-SUP-SELECT")
def _sel_decided(db, apr) -> None:
    c = db.get(Comparison, apr.artifact_id)
    if c:
        c.status = "selected" if apr.status == "approved" else "recommended"


@router.post("/comparisons/{cid}/recompute")
def recompute(cid: str, user: User = Depends(require("procurement.write")), db: Session = Depends(get_db)):
    c = db.get(Comparison, cid)
    if c is None:
        raise NotFound("comparison not found")
    if c.status in {"pending_selection", "selected"}:
        raise Conflict("selection in progress; comparison is frozen", code="ILLEGAL_TRANSITION")
    service.build_comparison(db, db.get(Rfq, c.rfq_id))
    db.commit()
    return _cmp_view(db, c)


def _po_view(db: Session, po: PurchaseOrder) -> dict:
    out = row(po)
    out["lines"] = rows(service.po_lines(db, po.id))
    out["confirmations"] = rows(db.execute(select(PoConfirmation).where(PoConfirmation.po_id == po.id)).scalars())
    out["delays"] = rows(db.execute(select(DelayRecord).where(DelayRecord.po_id == po.id)).scalars())
    s = db.get(Supplier, po.supplier_id)
    out["supplier_name"] = s.name if s else None
    return out


@router.get("/purchase-orders")
def list_pos(user: User = Depends(require("procurement.read")), db: Session = Depends(get_db)):
    items = [_po_view(db, p) for p in db.execute(select(PurchaseOrder).order_by(PurchaseOrder.created_at.desc())).scalars()]
    return {"items": items, "total": len(items)}


@router.get("/purchase-orders/{pid}")
def get_po(pid: str, user: User = Depends(require("procurement.read")), db: Session = Depends(get_db)):
    po = db.get(PurchaseOrder, pid)
    if po is None:
        raise NotFound("PO not found")
    return _po_view(db, po)


@router.get("/purchase-orders/{pid}/pdf")
def po_pdf(pid: str, user: User = Depends(require("procurement.read")), db: Session = Depends(get_db)):
    po = db.get(PurchaseOrder, pid)
    if po is None or not po.pdf_artifact_id:
        raise NotFound("PO PDF not found")
    art, data = artifacts.read(db, po.pdf_artifact_id)
    return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{art.filename}"'})


@router.post("/purchase-orders/{pid}/retry-send")
def retry_po(pid: str, user: User = Depends(require("procurement.write")), db: Session = Depends(get_db)):
    woke = workflow.signal(db, f"po.retry_send:{pid}", {"by": user.id})
    db.commit()
    return {"resumed": woke}


class ConfirmIn(BaseModel):
    eta: date
    note: str


@router.post("/purchase-orders/{pid}/confirmation")
def record_confirmation(pid: str, body: ConfirmIn, user: User = Depends(require("procurement.write")), db: Session = Depends(get_db)):
    """API-44: confirmation/ETA received by phone etc.; same rules as mail (ETA after committed -> WF-04)."""
    po = db.get(PurchaseOrder, pid)
    if po is None or po.status not in {"sent", "confirmed", "unconfirmed", "delayed"}:
        raise Conflict("PO is not awaiting confirmation", code="ILLEGAL_TRANSITION")
    db.add(PoConfirmation(po_id=po.id, kind="confirmation", eta=body.eta, source_text=body.note, recorded_by=user.id))
    po.eta = body.eta
    po.status = "confirmed" if po.status in {"sent", "unconfirmed"} else po.status
    audit.record(db, user.id, "po.confirmation_recorded", "purchase_order", po.id, {"eta": body.eta.isoformat(), "note": body.note})
    events.publish(db, "po.confirmed", "AG-04", dedupe_key=f"{po.id}|{body.eta}", entity=("purchase_order", po.id, po.version),
                   data={"eta": body.eta.isoformat(), "by": user.id})
    if po.committed_date and body.eta > po.committed_date:
        pc.start_delay(db, po, body.eta)
    db.commit()
    return _po_view(db, po)


class GrnIn(BaseModel):
    qty: str
    note: str | None = None


@router.post("/purchase-orders/{pid}/grn")
def grn(pid: str, body: GrnIn, user: User = Depends(require("procurement.grn")), db: Session = Depends(get_db)):
    """Simulated GRN (AG-03/AG-07 own the real GRN; WF-02 steps 13-14 are out of scope). Emits grn.posted (simulated)."""
    po = db.get(PurchaseOrder, pid)
    if po is None or po.status not in {"sent", "confirmed", "delayed", "unconfirmed"}:
        raise Conflict("PO is not open for receipt", code="ILLEGAL_TRANSITION")
    events.publish(db, "grn.posted", "AG-03", dedupe_key=f"{po.id}|{body.qty}", entity=("purchase_order", po.id, po.version),
                   data_mode="simulated", data={"po_id": po.id, "qty": body.qty, "by": user.id, "note": body.note})
    audit.record(db, user.id, "grn.simulated", "purchase_order", po.id, {"qty": body.qty})
    db.commit()
    return {"po_id": po.id, "status": "grn event published"}


@router.get("/delays")
def list_delays(user: User = Depends(require("procurement.read")), db: Session = Depends(get_db)):
    items = rows(db.execute(select(DelayRecord).order_by(DelayRecord.created_at.desc())).scalars())
    return {"items": items, "total": len(items)}


@router.get("/delays/{did}")
def get_delay(did: str, user: User = Depends(require("procurement.read")), db: Session = Depends(get_db)):
    d = db.get(DelayRecord, did)
    if d is None:
        raise NotFound("delay not found")
    return row(d)


class SupplierFollowupDraftIn(BaseModel):
    subject: str
    body: str


class SupplierFollowupSendIn(BaseModel):
    artifact_hash: str | None = None  # hash of the message the user saw; refused if the stored message differs


def _sfu(db: Session, sid: str) -> SupplierFollowup:
    sf = db.get(SupplierFollowup, sid)
    if sf is None:
        raise NotFound("supplier follow-up not found")
    return sf


@router.get("/supplier-followups")
def list_supplier_followups(rfq_id: str | None = None, po_id: str | None = None, delay_id: str | None = None,
                            status: str | None = None, user: User = Depends(require("procurement.read")),
                            db: Session = Depends(get_db)):
    """S-3: supplier RFQ reminders and delay follow-ups with their approval / send state."""
    q = select(SupplierFollowup).order_by(SupplierFollowup.created_at.desc())
    for col, val in ((SupplierFollowup.rfq_id, rfq_id), (SupplierFollowup.po_id, po_id),
                     (SupplierFollowup.delay_id, delay_id), (SupplierFollowup.status, status)):
        if val:
            q = q.where(col == val)
    items = [sfu.view(db, sf) for sf in db.execute(q.limit(500)).scalars()]
    return {"items": items, "total": len(items)}


@router.get("/supplier-followups/{sid}")
def get_supplier_followup(sid: str, user: User = Depends(require("procurement.read")), db: Session = Depends(get_db)):
    return sfu.view(db, _sfu(db, sid))


@router.put("/supplier-followups/{sid}/draft")
def edit_supplier_followup(sid: str, body: SupplierFollowupDraftIn, request: Request,
                           user: User = Depends(require("procurement.write")), db: Session = Depends(get_db)):
    """Edit subject/body (recipient fixed to the supplier master address). A change is a new content version and
    cancels or invalidates the approval of the previous text."""
    sf = _sfu(db, sid)
    check_if_match(request, sf.row_version)
    sfu.edit(db, sf, body.subject, body.body, user)
    db.commit()
    return sfu.view(db, sf)


@router.post("/supplier-followups/{sid}/request-approval", status_code=201)
def request_supplier_followup_approval(sid: str, user: User = Depends(require("procurement.write")),
                                       db: Session = Depends(get_db)):
    sf = _sfu(db, sid)
    apr = sfu.request_approval(db, sf, user)
    db.commit()
    return {"supplier_followup_id": sf.id, "approval_id": apr.id, "content_version": sf.content_version,
            "artifact_hash": apr.artifact_hash, "required_roles": apr.required_roles, "expires_at": apr.expires_at}


@router.post("/supplier-followups/{sid}/send")
def send_supplier_followup(sid: str, body: SupplierFollowupSendIn | None = None,
                           user: User = Depends(require("procurement.write")), db: Session = Depends(get_db)):
    """Send an APPROVED supplier follow-up via the execution service in the RFQ / PO thread (S-3, PR-BR-07)."""
    sf = _sfu(db, sid)
    try:
        res = sfu.send(db, sf, user, expected_hash=body.artifact_hash if body else None)
    except SendDeferred as exc:  # P-01 §11: outside the send window -> scheduled resend, nothing sent now
        db.rollback()
        sf = _sfu(db, sid)
        t = execution.queue_resend(db, exc, "PRC.SEND_SUPPLIER_FOLLOWUP", {"supplier_followup_id": sf.id, "user_id": user.id}, user.id)
        db.commit()
        return JSONResponse(status_code=202, content=execution.deferred_response(exc, t, supplier_followup_id=sf.id,
                                                                                approval_id=sf.approval_id))
    except ToolError:
        db.commit()  # keep the failed execution, its audit entry and the notification; then report the error
        raise
    db.commit()
    return {"supplier_followup_id": sf.id, "execution_id": res.execution.id, "duplicate": res.duplicate,
            "status": sf.status, "approval_id": sf.approval_id}


@router.get("/supplier-followups/{sid}/authorisation")
def supplier_followup_authorisation(sid: str, user: User = Depends(require("procurement.read")),
                                    db: Session = Depends(get_db)):
    return sfu.authorisation_record(db, _sfu(db, sid))


@router.get("/summary")
def procurement_summary(user: User = Depends(require("procurement.read")), db: Session = Depends(get_db)):
    """D-PRC tile figures aggregated in SQL (review M-10): correct at any volume, with as_of."""
    return reports.summary(db, can_see_approvals=can(user, "approvals.read"))


@router.get("/reports/{kind}")
def report(kind: str, user: User = Depends(require("procurement.read")), db: Session = Depends(get_db)):
    if kind == "pending":
        return reports.pending(db)
    if kind == "supplier_performance":
        out = {"items": reports.supplier_performance(db)}
        db.commit()
        return out
    if kind == "price_variation":
        return {"items": reports.price_variation(db)}
    if kind == "expected_deliveries":
        return {"items": reports.expected_deliveries(db)}
    raise NotFound(f"unknown report {kind}")


@router.get("/items")
def items(user: User = Depends(require("procurement.read")), db: Session = Depends(get_db)):
    return {"items": rows(db.execute(select(Item).order_by(Item.id)).scalars())}
