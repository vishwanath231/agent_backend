"""AG-02 Sales APIs (API-10..23). Row-level filter: sales_exec sees own records unless sales.all_rows."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.sales import followups, reports, service
from app.api.deps import can, check_if_match, idempotent, page, require, row, rows
from app.core.errors import Conflict, Forbidden, Invalid, NotFound, SendDeferred, ToolError
from app.core.money import D
from app.db import get_db
from app.models.platform import MailMessage, Task, User, Workflow
from app.models.sales import Customer, CustomerContact, Enquiry, EnquiryLine, Followup, Opportunity, Quotation
from app.platform import artifacts, audit, execution, policies, sla, workflow
from app.platform.runtime import PRIORITY, enqueue

router = APIRouter(prefix="/api/v1/sales", tags=["sales"])


def _visible(user: User, owner: str | None) -> bool:
    return can(user, "sales.all_rows") or owner is None or owner == user.id


def _enq(db: Session, user: User, eid: str) -> Enquiry:
    e = db.get(Enquiry, eid)
    if e is None or not _visible(user, e.owner_user_id):
        raise NotFound("enquiry not found")
    return e


def _enquiry_sla(db: Session, e: Enquiry, wf: Workflow | None, p: dict) -> dict | None:
    """The enquiry's current SLA clock: the quote-pack segment once the enquiry is structured, else the extraction
    task's (WF-01 §2.4)."""
    v = sla.workflow_view(db, wf, p)
    if v is not None:
        return v
    if wf is None:
        return None
    t = db.execute(select(Task).where(Task.workflow_id == wf.id, Task.capability == "SALES.EXTRACT_ENQUIRY")
                   .order_by(Task.created_at.desc())).scalars().first()
    return sla.task_view(db, t, p) if t else None


@router.get("/enquiries")
def list_enquiries(status: str | None = None, q: str | None = None, page_no: int = 1, page_size: int = 50,
                   user: User = Depends(require("sales.read")), db: Session = Depends(get_db)):
    items = []
    p = policies.get(db, "sla")
    for e in db.execute(select(Enquiry).order_by(Enquiry.created_at.desc())).scalars():
        if not _visible(user, e.owner_user_id) or (status and e.status != status):
            continue
        cust = db.get(Customer, e.customer_id) if e.customer_id else None
        r = row(e, {"extraction"})
        r["customer_name"] = cust.name if cust else e.customer_text
        lines = db.execute(select(EnquiryLine).where(EnquiryLine.enquiry_id == e.id)).scalars().all()
        r["products"] = "; ".join(f"{l.product_text} x {l.qty or '?'}" for l in lines)
        if q and q.lower() not in f"{e.id} {r['customer_name']} {r['products']}".lower():
            continue
        r["sla"] = _enquiry_sla(db, e, db.get(Workflow, e.workflow_id) if e.workflow_id else None, p)
        items.append(r)
    return page(items, page_no, page_size)


@router.get("/enquiries/{eid}")
def get_enquiry(eid: str, user: User = Depends(require("sales.read")), db: Session = Depends(get_db)):
    e = _enq(db, user, eid)
    out = row(e)
    out["lines"] = rows(db.execute(select(EnquiryLine).where(EnquiryLine.enquiry_id == e.id).order_by(EnquiryLine.line_no)).scalars())
    msg = db.get(MailMessage, e.source_message_id) if e.source_message_id else None
    out["source_message"] = row(msg) if msg else None
    cust = db.get(Customer, e.customer_id) if e.customer_id else None
    out["customer"] = _customer_view(db, user, cust) if cust else None
    q = db.execute(select(Quotation).where(Quotation.enquiry_id == e.id)).scalars().first()
    out["quotation"] = {"id": q.id, "version": q.version, "status": q.status, "grand_total": str(q.grand_total)} if q else None
    wf = db.get(Workflow, e.workflow_id) if e.workflow_id else None
    out["workflow"] = row(wf) if wf else None
    out["sla"] = _enquiry_sla(db, e, wf, policies.get(db, "sla"))
    opp = db.execute(select(Opportunity).where(Opportunity.enquiry_id == e.id)).scalar_one_or_none()
    out["opportunity"] = row(opp) if opp else None
    return out


class LinePatch(BaseModel):
    line_no: int
    item_id: str | None = None
    qty: str | None = None
    uom: str | None = None


class EnquiryPatch(BaseModel):
    customer_id: str | None = None
    need_by: date | None = None
    quote_by: date | None = None
    contact_email: str | None = None
    lines: list[LinePatch] = []
    status: str | None = None  # only "closed_not_enquiry"


@router.patch("/enquiries/{eid}")
def patch_enquiry(eid: str, body: EnquiryPatch, request: Request, user: User = Depends(require("sales.write")), db: Session = Depends(get_db)):
    from app.models.master import Item

    e = _enq(db, user, eid)
    check_if_match(request, e.row_version)
    changes = body.model_dump(exclude_none=True, mode="json")
    if body.customer_id:
        if db.get(Customer, body.customer_id) is None:
            raise Invalid("unknown customer")
        e.customer_id = body.customer_id
        e.missing_fields = [m for m in e.missing_fields if m != "customer_id"]
    if body.need_by:
        e.need_by = body.need_by
        e.missing_fields = [m for m in e.missing_fields if m != "need_by"]
    if body.quote_by:
        e.quote_by = body.quote_by
    if body.contact_email:
        e.contact_email = body.contact_email
    for lp in body.lines:
        ln = db.execute(select(EnquiryLine).where(EnquiryLine.enquiry_id == e.id, EnquiryLine.line_no == lp.line_no)).scalar_one_or_none()
        if ln is None:
            raise Invalid(f"line {lp.line_no} not found")
        if lp.item_id is not None:
            if db.get(Item, lp.item_id) is None:
                raise Invalid(f"unknown item {lp.item_id}", code="ITEM_NOT_FOUND")
            ln.item_id, ln.match_confidence = lp.item_id, Decimal("1")
        if lp.qty is not None:
            ln.qty = D(lp.qty)
        if lp.uom is not None:
            ln.uom = lp.uom
        e.missing_fields = [m for m in e.missing_fields if not m.startswith(f"lines[{lp.line_no}]")]
    if body.status == "closed_not_enquiry":
        e.status = "closed_not_enquiry"
    e.row_version += 1
    e.updated_by = user.id
    audit.record(db, user.id, "enquiry.updated", "enquiry", e.id, changes, ip=request.client.host if request.client else None)
    workflow.signal(db, f"enquiry.updated:{e.id}", {"by": user.id})
    db.commit()
    return get_enquiry(eid, user, db)


@router.post("/enquiries/{eid}/quote-pack", status_code=202)
async def quote_pack(eid: str, request: Request, user: User = Depends(require("sales.write")), db: Session = Depends(get_db)):
    """API-13: (re)build the quote pack - resumes a waiting WF-01 or starts one."""
    e = _enq(db, user, eid)

    def run():
        wf = db.get(Workflow, e.workflow_id) if e.workflow_id else None
        if wf and wf.status in {"running", "waiting"}:
            woke = workflow.signal(db, f"enquiry.updated:{e.id}", {"by": user.id})
            db.commit()
            return 202, {"workflow_id": wf.id, "resumed": bool(woke), "status": wf.status, "current_step": wf.current_step}
        nwf = workflow.start(db, "WF-01", {"enquiry_id": e.id}, entity=("enquiry", e.id), actor=user.id)
        e.workflow_id = nwf.id
        db.commit()
        return 202, {"workflow_id": nwf.id, "resumed": False}

    status, payload = await idempotent(request, db, user, run)
    return JSONResponse(payload, status_code=status)


def _quotation(db: Session, user: User, qid: str) -> Quotation:
    q = db.get(Quotation, qid)
    if q is None or not _visible(user, q.salesperson_id):
        raise NotFound("quotation not found")
    return q


def _quotation_view(db: Session, user: User, q: Quotation) -> dict:
    out = row(q, {"internal"})
    out["lines"] = rows(service.lines_of(db, q.id))
    if can(user, "sales.cost_view"):
        out["internal"] = q.internal  # cost/margin only for sales_head/finance/management (OQ-29)
    cust = db.get(Customer, q.customer_id) if q.customer_id else None
    out["customer_name"] = cust.name if cust else None
    return out


@router.get("/quotations")
def list_quotations(status: str | None = None, page_no: int = 1, page_size: int = 50,
                    user: User = Depends(require("sales.read")), db: Session = Depends(get_db)):
    items = [_quotation_view(db, user, q) for q in db.execute(select(Quotation).order_by(Quotation.created_at.desc())).scalars()
             if _visible(user, q.salesperson_id) and (not status or q.status == status)]
    for i in items:
        i.pop("lines", None)
    return page(items, page_no, page_size)


@router.get("/quotations/{qid}")
def get_quotation(qid: str, user: User = Depends(require("sales.read")), db: Session = Depends(get_db)):
    return _quotation_view(db, user, _quotation(db, user, qid))


class QLinePatch(BaseModel):
    line_no: int
    unit_price: str | None = None
    qty: str | None = None
    promised_date: str | None = None


class QuotationPatch(BaseModel):
    payment_terms: str | None = None
    delivery_terms: str | None = None
    notes: str | None = None
    exclusions: str | None = None
    validity_days: int | None = None
    lines: list[QLinePatch] = []


def _redirect_wf_to_policy(db: Session, q: Quotation) -> None:
    from app.models.platform import Approval

    wf = db.get(Workflow, q.workflow_id) if q.workflow_id else None
    if wf is None or wf.status != "waiting":
        return
    if wf.wait_kind == "approval":
        apr = db.get(Approval, wf.wait_key)
        if apr and apr.status == "pending":
            apr.status = "cancelled"
            apr.decisions = [*apr.decisions, {"decision": "cancelled", "by": "system", "reason": "quotation edited; re-approval required"}]
        wf.current_step, wf.status = "policy", "running"
        workflow.advance(db, wf.id)
    elif wf.wait_kind == "human" and wf.wait_key == f"quotation.revised:{q.id}":
        workflow.signal(db, wf.wait_key, {})
    elif wf.wait_kind == "event" and wf.wait_key == f"opportunity.closed:{q.enquiry_id}":
        wf.current_step, wf.status = "policy", "running"  # revision after send: new version needs approval and a new send
        workflow.advance(db, wf.id)


@router.patch("/quotations/{qid}")
def patch_quotation(qid: str, body: QuotationPatch, request: Request, user: User = Depends(require("sales.write")), db: Session = Depends(get_db)):
    q = _quotation(db, user, qid)
    check_if_match(request, q.row_version)
    service.revise(db, q, body.model_dump(exclude_none=True), user.id)
    _redirect_wf_to_policy(db, q)
    db.commit()
    return _quotation_view(db, user, q)


@router.post("/quotations/{qid}/submit")
def submit_quotation(qid: str, user: User = Depends(require("sales.write")), db: Session = Depends(get_db)):
    """API-17: resubmit after changes / unblock; the workflow re-runs the commercial checks and opens approvals."""
    q = _quotation(db, user, qid)
    if q.status in {"pending_approval", "sent", "won", "lost", "expired"}:
        raise Conflict(f"quotation is {q.status}", code="ILLEGAL_TRANSITION")
    _redirect_wf_to_policy(db, q)
    db.commit()
    return _quotation_view(db, user, q)


@router.post("/quotations/{qid}/retry-send")
def retry_send(qid: str, user: User = Depends(require("sales.write")), db: Session = Depends(get_db)):
    q = _quotation(db, user, qid)
    woke = workflow.signal(db, f"quotation.retry_send:{q.id}", {"by": user.id})
    db.commit()
    return {"resumed": woke}


@router.get("/quotations/{qid}/pdf")
def quotation_pdf(qid: str, user: User = Depends(require("sales.read")), db: Session = Depends(get_db)):
    q = _quotation(db, user, qid)
    if not q.pdf_artifact_id:
        raise NotFound("no PDF yet")
    art, data = artifacts.read(db, q.pdf_artifact_id)
    return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{art.filename}"'})


def _customer_view(db: Session, user: User, c: Customer) -> dict:
    out = row(c)
    if not can(user, "customer.ar_view"):
        out.pop("outstanding_ar", None)  # AR only for sales_head/finance/management; never to the customer
    out["contacts"] = rows(db.execute(select(CustomerContact).where(CustomerContact.customer_id == c.id)).scalars())
    out["quotations"] = [{"id": q.id, "version": q.version, "status": q.status, "grand_total": str(q.grand_total),
                          "created_at": q.created_at.isoformat()}
                         for q in db.execute(select(Quotation).where(Quotation.customer_id == c.id).order_by(Quotation.created_at.desc())).scalars()]
    out["enquiries"] = [{"id": e.id, "status": e.status, "created_at": e.created_at.isoformat()}
                        for e in db.execute(select(Enquiry).where(Enquiry.customer_id == c.id).order_by(Enquiry.created_at.desc())).scalars()]
    out["orders"] = [row(o) for o in db.execute(select(Opportunity).where(Opportunity.customer_id == c.id, Opportunity.stage == "won")).scalars()]
    return out


@router.get("/customers")
def list_customers(q: str | None = None, user: User = Depends(require("sales.read")), db: Session = Depends(get_db)):
    out = []
    for c in db.execute(select(Customer).order_by(Customer.name)).scalars():
        if q and q.lower() not in f"{c.id} {c.name} {c.gstin}".lower():
            continue
        r = row(c)
        if not can(user, "customer.ar_view"):
            r.pop("outstanding_ar", None)
        out.append(r)
    return {"items": out, "total": len(out)}


@router.get("/customers/{cid}")
def get_customer(cid: str, user: User = Depends(require("sales.read")), db: Session = Depends(get_db)):
    c = db.get(Customer, cid)
    if c is None:
        raise NotFound("customer not found")
    return _customer_view(db, user, c)


class Override(BaseModel):
    until: date
    reason: str


@router.post("/customers/{cid}/credit-override")
def credit_override(cid: str, body: Override, user: User = Depends(require("finance.override")), db: Session = Depends(get_db)):
    """SA-BR-04: Finance override of a credit hold; unblocks waiting quotations of this customer."""
    c = db.get(Customer, cid)
    if c is None:
        raise NotFound("customer not found")
    c.credit_override_until = body.until
    c.row_version += 1
    audit.record(db, user.id, "customer.credit_override", "customer", c.id, {"until": body.until.isoformat(), "reason": body.reason})
    for q in db.execute(select(Quotation).where(Quotation.customer_id == c.id)).scalars():
        workflow.signal(db, f"quotation.revised:{q.id}", {"credit_override": True})
    db.commit()
    return row(c)


@router.get("/opportunities")
def list_opps(user: User = Depends(require("sales.read")), db: Session = Depends(get_db)):
    out = []
    for o in db.execute(select(Opportunity).order_by(Opportunity.created_at.desc())).scalars():
        if not _visible(user, o.owner_user_id):
            continue
        r = row(o)
        c = db.get(Customer, o.customer_id) if o.customer_id else None
        r["customer_name"] = c.name if c else None
        out.append(r)
    return {"items": out, "total": len(out)}


class StageIn(BaseModel):
    stage: str
    lost_reason: str | None = None
    lost_detail: str | None = None
    competitor: str | None = None
    customer_po_ref: str | None = None


@router.post("/opportunities/{oid}/stage")
def set_stage(oid: str, body: StageIn, request: Request, user: User = Depends(require("sales.write")), db: Session = Depends(get_db)):
    o = db.get(Opportunity, oid)
    if o is None or not _visible(user, o.owner_user_id):
        raise NotFound("opportunity not found")
    check_if_match(request, o.row_version)
    service.set_stage(db, o, body.stage, user.id, lost_reason=body.lost_reason, lost_detail=body.lost_detail,
                      competitor=body.competitor, customer_po_ref=body.customer_po_ref)
    db.commit()
    return row(o)


@router.get("/followups")
def list_followups(user: User = Depends(require("sales.read")), db: Session = Depends(get_db)):
    out = [row(f) for f in db.execute(select(Followup).order_by(Followup.due_date)).scalars() if _visible(user, f.owner_user_id)]
    return {"items": out, "total": len(out)}


class FollowupDraftIn(BaseModel):
    subject: str
    body: str


def _followup(db: Session, user: User, fid: str) -> Followup:
    f = db.get(Followup, fid)
    if f is None or not _visible(user, f.owner_user_id):
        raise NotFound("follow-up not found")
    return f


def _followup_view(db: Session, f: Followup) -> dict:
    return {**row(f), "content_hash": followups.followup_hash(db, f), "to": followups.followup_payload(db, f)["to"]}


@router.get("/followups/{fid}")
def get_followup(fid: str, user: User = Depends(require("sales.read")), db: Session = Depends(get_db)):
    return _followup_view(db, _followup(db, user, fid))


@router.put("/followups/{fid}/draft")
def edit_followup(fid: str, body: FollowupDraftIn, request: Request, user: User = Depends(require("sales.write")),
                  db: Session = Depends(get_db)):
    """Edit subject/body (recipient is fixed to the quotation contact). A change is a new content version and
    invalidates any approval of the previous text (S-2)."""
    f = _followup(db, user, fid)
    check_if_match(request, f.row_version)
    followups.edit(db, f, body.subject, body.body, user)
    db.commit()
    return _followup_view(db, f)


@router.post("/followups/{fid}/request-approval", status_code=201)
def request_followup_approval(fid: str, user: User = Depends(require("sales.write")), db: Session = Depends(get_db)):
    """Open AP-FUP-SEND for the exact current message (snapshot + SHA-256). Decide it via /approvals/{id}/decision."""
    f = _followup(db, user, fid)
    apr = followups.request_approval(db, f, user)
    db.commit()
    return {"followup_id": f.id, "approval_id": apr.id, "content_version": f.content_version,
            "artifact_hash": apr.artifact_hash, "required_roles": apr.required_roles, "expires_at": apr.expires_at}


class FollowupSendIn(BaseModel):
    artifact_hash: str | None = None  # hash of the message the user saw; refused if the stored message differs


@router.post("/followups/{fid}/send")
def send_followup(fid: str, body: FollowupSendIn | None = None, user: User = Depends(require("sales.write")),
                  db: Session = Depends(get_db)):
    """API-22: send an APPROVED follow-up via the execution service, in the customer thread. The message is the
    approved, stored one; there is no way to pass other text or another recipient here (S-2, F-01)."""
    f = _followup(db, user, fid)
    try:
        res = followups.send(db, f, user, expected_hash=body.artifact_hash if body else None)
    except SendDeferred as exc:  # P-01 §11: outside the send window -> scheduled resend, nothing sent now
        db.rollback()
        f = _followup(db, user, fid)
        t = execution.queue_resend(db, exc, "SALES.SEND_FOLLOWUP", {"followup_id": f.id, "user_id": user.id}, user.id)
        db.commit()
        return JSONResponse(status_code=202, content=execution.deferred_response(exc, t, followup_id=f.id, approval_id=f.approval_id))
    except ToolError:
        db.commit()  # keep the failed execution, its audit entry and the owner's notification; then report the error
        raise
    db.commit()
    return {"followup_id": f.id, "execution_id": res.execution.id, "duplicate": res.duplicate, "status": f.status,
            "approval_id": f.approval_id}


@router.get("/followups/{fid}/authorisation")
def followup_authorisation(fid: str, user: User = Depends(require("sales.read")), db: Session = Depends(get_db)):
    """Authorisation record: approver, role, time, exact message, version, approval, send result, trace (P-04 §8)."""
    return followups.authorisation_record(db, _followup(db, user, fid))


@router.get("/summary")
def sales_summary(user: User = Depends(require("sales.read")), db: Session = Depends(get_db)):
    """D-SAL tile figures aggregated in SQL (review M-10): correct at any volume, scoped like the lists, with as_of."""
    owner = None if can(user, "sales.all_rows") else user.id
    return reports.summary(db, owner, can_see_approvals=can(user, "approvals.read"))


@router.get("/reports/{kind}")
def report(kind: str, user: User = Depends(require("sales.read")), db: Session = Depends(get_db)):
    owner = None if can(user, "sales.all_rows") else user.id
    if kind == "pipeline":
        return reports.pipeline(db, owner)
    if kind == "pending_quotes":
        return {"items": reports.pending_quotes(db)}
    if kind == "lost_analysis":
        return reports.lost_analysis(db)
    if kind == "repeat_customers":
        return {"items": reports.repeat_customers(db)}
    if kind == "activity":
        return reports.activity(db)
    raise NotFound(f"unknown report {kind}")


@router.post("/enquiries/{eid}/reextract", status_code=202)
def reextract(eid: str, user: User = Depends(require("sales.write")), db: Session = Depends(get_db)):
    e = _enq(db, user, eid)
    t = enqueue(db, "SALES.EXTRACT_ENQUIRY", {"enquiry_id": e.id}, priority=PRIORITY["interactive"], requested_by=user.id)
    db.commit()
    return {"task_id": t.id}


_ = Forbidden
