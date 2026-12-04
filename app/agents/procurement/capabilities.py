"""AG-04 Procurement & Supplier capabilities (autonomy per AG-04 §5)."""
from __future__ import annotations

from contextlib import nullcontext
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select

from app.agents import matching
from app.agents.procurement import extraction, quote_guard, service, supplier_followups
from app.agents.textparse import dates_in
from app.core.errors import ToolError
from app.core.money import D, money
from app.core.timeutil import add_business_days, now, today_ist
from app.models.master import Item, MaterialShortage
from app.models.platform import MailMessage
from app.models.procurement import (
    Comparison, DelayRecord, PoConfirmation, PoLine, PrLine, ProcurementRequirement, PurchaseOrder, PurchaseRequisition, Rfq,
    RfqSupplier, Supplier,
    SupplierQuotation,
)
from app.platform import (
    approvals, artifacts, audit, documents, events, execution, grounding, mail, notifications, policies, skills, tools, workflow,
)
from app.platform.envelope import Conflict, Envelope, NextAction, Source, fail, ok
from app.platform.ids import next_id
from app.platform.runtime import Ctx, capability

AG = "AG-04"


# ------------------------------------------------------------------ PR intake / validation
@capability("PRC.HANDLE_PR", AG, "L1", timeout_s=60)
def handle_pr(ctx: Ctx) -> Envelope:
    """OUT-PR-07: PR from shortage (calculation shown, IN-BR-07); dedupe item+need_by+plant (IN-BR-06); validate; start WF-02."""
    db, i = ctx.db, ctx.input
    item = db.get(Item, i.get("item_id") or "")
    need_by = date.fromisoformat(i["need_by"]) if i.get("need_by") else None
    dkey = f"{i.get('item_id')}|{i.get('plant', 'P1')}|{need_by}"
    existing = db.execute(select(PurchaseRequisition).where(PurchaseRequisition.dedupe_key == dkey)).scalar_one_or_none()
    if existing:
        return ok(AG, ctx.capability, f"PR {existing.id} already open for this shortage (IN-BR-06)", {"pr_id": existing.id, "duplicate": True})
    shortage = D(i["qty"]) if i.get("qty") else None
    # 16.3.18 procurement requirement: the AG-03 -> AG-04 demand record, converted into this PR below
    req = db.execute(select(ProcurementRequirement).where(ProcurementRequirement.dedupe_key == dkey,
                                                          ProcurementRequirement.status == "open")).scalar_one_or_none()
    if req is None:
        req = ProcurementRequirement(id=next_id(db, "REQ"), shortage_id=i.get("shortage_id") or None,
                                     item_id=item.id if item else None, plant=i.get("plant", "P1"), qty=shortage,
                                     uom=i.get("uom") or (item.uom if item else None), need_by=need_by,
                                     demand_ref=i.get("demand_ref"), dedupe_key=dkey, trace_id=ctx.trace_id, created_by=AG)
        db.add(req)
    moq, lot = service.sourcing_terms(db, item.id) if item else (None, None)
    qty, calc = service.pr_quantity(shortage, moq, lot) if shortage is not None else (None, {})
    pr = PurchaseRequisition(id=next_id(db, "PR"), status="draft", source=i.get("source", "shortage"), shortage_id=i.get("shortage_id") or None,
                             demand_ref=i.get("demand_ref"), plant=i.get("plant", "P1"), reason=i.get("reason"),
                             calculation={"shortage": i.get("calculation", {}), "sizing": calc}, dedupe_key=dkey,
                             requested_by=i.get("requested_by", "AG-03"), trace_id=ctx.trace_id, created_by=AG)
    if i.get("shortage_id"):
        sht = db.get(MaterialShortage, i["shortage_id"])
        if sht:
            pr.demand_status = sht.demand_status
            sht.status = "pr_raised"
    req.demand_type = "confirmed" if pr.demand_status == "confirmed" else "provisional"
    pr.requirement_id = req.id
    db.add(pr)
    db.flush()
    req.status, req.pr_id = "converted", pr.id
    db.add(PrLine(pr_id=pr.id, item_id=item.id if item else None, item_text=i.get("item_text"), spec=item.spec if item else None,
                  shortage_qty=shortage, qty=qty, uom=i.get("uom") or (item.uom if item else None), need_by=need_by, created_by=AG))
    db.flush()
    v = validate(db, pr)
    if pr.status == "validated":
        wf = workflow.start(db, "WF-02", {"pr_id": pr.id}, entity=("purchase_requisition", pr.id), actor=AG, trace_id=ctx.trace_id)
        pr.workflow_id = wf.id
    else:
        notifications.notify(db, role="purchase_exec", kind="pr_needs_info", title=f"{pr.id} needs information",
                             body=", ".join(pr.missing_fields), link=f"/procurement/requisitions/{pr.id}", dedupe_key=f"prni|{pr.id}")
    return ok(AG, ctx.capability, f"{pr.id} {pr.status}: {qty} {item.uom if item else ''} {item.id if item else ''}",
              {"pr_id": pr.id, "qty": str(qty) if qty is not None else None, "calculation": pr.calculation, "validation": v},
              missing_fields=pr.missing_fields, sources=[Source(kind="peer", ref=i.get("shortage_id") or "manual", data_mode="simulated")])


def validate(db, pr: PurchaseRequisition) -> dict:
    """PR-FR-03 / AG-04 §7.2: item, spec, qty, UOM, need-by against master; free text -> missing_fields."""
    ln = service.pr_line(db, pr.id)
    missing, checks = [], {}
    item = db.get(Item, ln.item_id) if ln and ln.item_id else None
    checks["item"] = bool(item)
    if not item:
        missing.append("item_id")
    checks["qty"] = bool(ln and ln.qty and ln.qty > 0)
    if not checks["qty"]:
        missing.append("qty")
    checks["uom"] = bool(item and ln.uom == item.uom)
    if item and ln.uom and ln.uom != item.uom:
        missing.append("uom (does not match item master)")
    checks["need_by"] = bool(ln and ln.need_by and ln.need_by >= today_ist())
    if not checks["need_by"]:
        missing.append("need_by (missing or in the past)")
    checks["spec"] = bool(item and item.spec)
    if item and not item.spec:
        missing.append("spec")
    pr.missing_fields = missing
    pr.validation = {"checks": checks, "at": now().isoformat()}
    pr.status = "validated" if not missing else "needs_info"
    return pr.validation


# ------------------------------------------------------------------ supplier lookup / supply options
@capability("PRC.SUPPLIER_LOOKUP", AG, "L1", timeout_s=30)
def supplier_lookup(ctx: Ctx) -> Envelope:
    """OUT-PR-01/02: approved suppliers with last price, lead time, OTD, incidents and risk flags."""
    nb = date.fromisoformat(ctx.input["need_by"]) if ctx.input.get("need_by") else None
    data = service.supplier_lookup(ctx.db, ctx.input["item_id"], nb)
    approved = [s for s in data["suppliers"] if s["approved"]]
    st = "completed" if approved else "completed_with_gaps"
    return ok(AG, ctx.capability, f"{len(approved)} approved supplier(s) for {ctx.input['item_id']}", data, status=st,
              missing_fields=[] if approved else ["approved_supplier"],
              sources=[Source(kind="erp", ref=f"supplier_items:{ctx.input['item_id']}")])


@capability("PRC.SUPPLY_OPTIONS", AG, "L1", timeout_s=30)
def supply_options(ctx: Ctx) -> Envelope:
    """PR-FR-08: material risk for the Sales quote pack - approved sources, last price, earliest ETA."""
    i = ctx.input
    nb = date.fromisoformat(i["need_by"]) if i.get("need_by") else None
    data = service.supplier_lookup(ctx.db, i["item_id"], nb)
    approved = [s for s in data["suppliers"] if s["approved"]]
    eta = min((today_ist() + timedelta(days=s["lead_time_days"]) for s in approved if s["lead_time_days"]), default=None)
    risk = "low" if approved and eta and nb and eta <= nb else ("high" if not approved else "medium")
    out = {"item_id": i["item_id"], "qty": i.get("qty"), "need_by": i.get("need_by"), "approved_sources": len(approved),
           "best_last_price": min((s["last_price"] for s in approved if s["last_price"]), default=None, key=lambda x: D(x)),
           "earliest_eta_if_ordered_today": eta.isoformat() if eta else None, "material_risk": risk,
           "flags": data["list_flags"] + sorted({f for s in approved for f in s["risk_flags"]}),
           "suppliers": [{k: s[k] for k in ("supplier_id", "name", "last_price", "lead_time_days", "otd_pct")} for s in approved]}
    return ok(AG, ctx.capability, f"material risk {risk} for {i['item_id']}", out)


# ------------------------------------------------------------------ RFQ
@capability("PRC.DRAFT_RFQ", AG, "L2", timeout_s=60)
def draft_rfq(ctx: Ctx) -> Envelope:
    """OUT-PR-03: RFQ + per-supplier email drafts for approved suppliers only (unapproved only via human exception)."""
    db = ctx.db
    pr = db.get(PurchaseRequisition, ctx.input["pr_id"])
    ln = service.pr_line(db, pr.id)
    item = db.get(Item, ln.item_id)
    existing = db.execute(select(Rfq).where(Rfq.pr_id == pr.id, Rfq.status.in_(["draft", "pending_approval", "open"]))).scalars().first()
    if existing:
        return ok(AG, ctx.capability, f"{existing.id} already exists", {"rfq_id": existing.id})
    pol = policies.get(db, "procurement")
    rfq = Rfq(id=next_id(db, "RFQ"), pr_id=pr.id, status="draft", version=1, item_id=item.id, qty=ln.qty, uom=ln.uom,
              need_by=ln.need_by, spec=item.spec, due_date=add_business_days(today_ist(), int(pol["rfq_response_days"])),
              workflow_id=pr.workflow_id, created_by=AG)
    db.add(rfq)
    db.flush()
    lookup = service.supplier_lookup(db, item.id, ln.need_by)
    added = []
    with skills.execute(db, AG, "SKL-PR-04", capability=ctx.capability, purpose="rfq_email", task_id=ctx.task.id):
        for s in lookup["suppliers"]:
            if not s["approved"]:
                continue
            _add_rfq_supplier(db, rfq, s["supplier_id"])
            added.append(s["supplier_id"])
    rfq.content_hash = service.rfq_hash(db, rfq)
    pr.status = "rfq_open"
    notifications.notify(db, role="purchase_exec", kind="rfq_draft", title=f"{rfq.id} drafted for {len(added)} supplier(s)",
                         body="Confirm the supplier list and submit for send approval", link=f"/procurement/rfqs/{rfq.id}",
                         dedupe_key=f"rfqd|{rfq.id}")
    gaps = ["approved_supplier"] if not added else []
    return ok(AG, ctx.capability, f"{rfq.id} drafted for {', '.join(added) or 'no approved supplier'}",
              {"rfq_id": rfq.id, "suppliers": added, "due_date": rfq.due_date.isoformat(), "list_flags": lookup["list_flags"]},
              missing_fields=gaps, next_actions=[NextAction(action="confirm_supplier_list_and_submit", owner="purchase_exec")])


def _add_rfq_supplier(db, rfq: Rfq, supplier_id: str, exception_reason: str | None = None) -> RfqSupplier:
    s = db.get(Supplier, supplier_id)
    values = {"rfq_id": rfq.id, "supplier_name": s.name, "item_id": rfq.item_id, "spec": rfq.spec or "as per item master",
              "qty": rfq.qty, "uom": rfq.uom, "delivery_place": rfq.delivery_place or "our plant",
              "need_by": rfq.need_by.strftime("%d-%b-%Y") if rfq.need_by else "to be confirmed",
              "reply_by": rfq.due_date.strftime("%d-%b-%Y") if rfq.due_date else "at the earliest"}
    cur = skills.current()
    with nullcontext() if (cur and cur.skill.id == "SKL-PR-04") else skills.execute(db, AG, "SKL-PR-04", purpose="rfq_email"):
        subj = skills.render(db, AG, "SKL-PR-04", "rfq_subject.txt", values).strip()
        body = skills.render(db, AG, "SKL-PR-04", "rfq_email.txt", values)
    rs = RfqSupplier(rfq_id=rfq.id, supplier_id=supplier_id, status="draft", email_subject=subj, email_body=body,
                     exception_reason=exception_reason, created_by="AG-04")
    db.add(rs)
    db.flush()
    return rs


def rfq_approval_package(db, rfq: Rfq) -> dict:
    sups = db.execute(select(RfqSupplier).where(RfqSupplier.rfq_id == rfq.id)).scalars().all()
    pr = db.get(PurchaseRequisition, rfq.pr_id)
    return {
        "1_request": {"action": "AP-RFQ-SEND", "summary": f"Send {rfq.id} v{rfq.version} to {len(sups)} supplier(s)"},
        "2_artifact": {"type": "rfq", "id": rfq.id, "version": rfq.version, "hash": rfq.content_hash, "item": rfq.item_id,
                       "qty": str(rfq.qty), "uom": rfq.uom, "need_by": str(rfq.need_by), "due_date": str(rfq.due_date)},
        "3_amounts": {"note": "no commitment; RFQ only"},
        "4_policy_checks": [{"code": "UNAPPROVED_SUPPLIER", "detail": f"{s.supplier_id}: {s.exception_reason}"} for s in sups if s.exception_reason]
        or [{"code": "OK", "detail": "all recipients are approved suppliers"}],
        "5_evidence": {"pr": pr.id, "calculation": pr.calculation},
        "6_gaps_and_risks": {"demand_status": pr.demand_status},
        "7_alternatives": [{"option": "edit supplier list", "effect": "new hash; re-approval"}],
        "8_recipients": [{"supplier_id": s.supplier_id, "subject": s.email_subject} for s in sups],
        "9_effect_of_approval": "Execution service sends one RFQ email per supplier (key rfq_id|supplier_id|version)",
        "10_audit": {"workflow_id": rfq.workflow_id},
    }


@capability("PRC.SEND_RFQ", AG, "L3", timeout_s=120)
def send_rfq(ctx: Ctx) -> Envelope:
    """Idempotent RFQ send: key rfq_id + supplier_id + version (AG-04 §14); approval verified by execution service."""
    db = ctx.db
    rfq = db.get(Rfq, ctx.input["rfq_id"])
    sent, failed, dup = [], [], []
    from app.agents.render import rfq_pdf

    for rs in db.execute(select(RfqSupplier).where(RfqSupplier.rfq_id == rfq.id)).scalars():
        s = db.get(Supplier, rs.supplier_id)
        pdf = rfq_pdf({"id": rfq.id, "version": rfq.version, "supplier": f"{s.name} ({s.id})", "date": today_ist().isoformat(),
                       "due_date": str(rfq.due_date), "delivery_place": rfq.delivery_place, "need_by": str(rfq.need_by),
                       "item_id": rfq.item_id, "spec": rfq.spec, "qty": rfq.qty, "uom": rfq.uom})
        out = mail.OutboundMail(mailbox="purchase", to=s.email, subject=rs.email_subject, body=rs.email_body, thread_id=rs.thread_id,
                                in_reply_to=None, attachments=[(f"{rfq.id}-{s.id}.pdf", "application/pdf", pdf)])
        try:
            res = execution.execute_send(db, action_type="RFQ_SEND", approval_action="AP-RFQ-SEND", approval_id=rfq.approval_id,
                                         artifact_id=rfq.id, artifact_version=rfq.version,
                                         execution_key=f"RFQ_SEND|{rfq.id}|{s.id}|v{rfq.version}", out=out, agent_id=AG,
                                         capability=ctx.capability)
        except ToolError as exc:
            failed.append({"supplier_id": s.id, "error": exc.code, "detail": exc.detail})
            if exc.code in {"APPROVAL_INVALID", "EXECUTION_BLOCKED"}:
                return fail(AG, ctx.capability, exc.code, exc.detail)
            continue
        if res.duplicate:
            dup.append(s.id)
            continue
        rs.status, rs.sent_at, rs.sent_message_id, rs.thread_id = "sent", now(), res.message.provider_message_id, res.message.thread_id
        sent.append(s.id)
        events.publish(db, "rfq.sent", AG, dedupe_key=f"{rfq.id}|{s.id}|{rfq.version}", entity=("rfq", rfq.id, rfq.version),
                       data={"supplier_id": s.id})
    if failed:
        return fail(AG, ctx.capability, "SEND_FAILED", f"RFQ send failed for {[f['supplier_id'] for f in failed]}", retryable=True,
                    data={"sent": sent, "failed": failed, "duplicates": dup})
    rfq.status = "open"
    return ok(AG, ctx.capability, f"{rfq.id} sent to {len(sent)} supplier(s)" + (f"; {len(dup)} duplicate(s) suppressed" if dup else ""),
              {"rfq_id": rfq.id, "sent": sent, "duplicates": dup})


@capability("PRC.REMIND_SUPPLIER", AG, "L2", timeout_s=60)
def remind_supplier(ctx: Ctx) -> Envelope:
    """PR-BR-07: reminder drafts in the same RFQ thread for suppliers who have not replied. Each draft is stored and
    an AP-SUP-FUP-SEND approval is requested; sending is a separate, human-approved step (S-3)."""
    db = ctx.db
    rfq = db.get(Rfq, ctx.input["rfq_id"])
    drafts = []
    with skills.execute(db, AG, "SKL-PR-06", capability=ctx.capability, purpose="rfq_reminder", task_id=ctx.task.id):
        for rs in db.execute(select(RfqSupplier).where(RfqSupplier.rfq_id == rfq.id, RfqSupplier.status == "sent")).scalars():
            s = db.get(Supplier, rs.supplier_id)
            body = skills.render(db, AG, "SKL-PR-06", "rfq_reminder.txt", {
                "supplier_name": s.name if s else rs.supplier_id, "rfq_id": rfq.id,
                "due_date": rfq.due_date.strftime("%d-%b-%Y") if rfq.due_date else "the stated date"})
            # PR-BR-07: same RFQ thread, so the subject is the original subject as a reply
            subject = f"Re: {rs.email_subject}"
            # S-3: persisted draft + AP-SUP-FUP-SEND request; sent only after a person approves (no auto-send)
            sf = supplier_followups.draft_reminder(db, rfq, rs, subject, body)
            drafts.append({"supplier_id": rs.supplier_id, "thread_id": rs.thread_id, "subject": subject, "body": body,
                           "supplier_followup_id": sf.id if sf else None, "approval_id": sf.approval_id if sf else None,
                           "already_open": sf is None})
    if drafts:
        notifications.notify(db, role="purchase_exec", kind="rfq_reminder", title=f"{len(drafts)} supplier(s) yet to reply on {rfq.id}",
                             link=f"/procurement/rfqs/{rfq.id}", dedupe_key=f"rem|{rfq.id}|{today_ist()}")
    return ok(AG, ctx.capability, f"{len(drafts)} reminder draft(s)", {"rfq_id": rfq.id, "drafts": drafts})


# ------------------------------------------------------------------ supplier mail and quotations
@capability("PRC.MONITOR_MAIL", AG, "L4", timeout_s=60)
def monitor_mail(ctx: Ctx) -> Envelope:
    """PR-FR-11 (PROPOSED capability name): classify purchase-mailbox mail and route to quote extraction / PO tracking."""
    db = ctx.db
    msg = db.get(MailMessage, ctx.input["message_id"])
    if msg.processed:
        return ok(AG, ctx.capability, "already processed", {"message_id": msg.id})
    text = f"Subject: {msg.subject}\nFrom: {msg.from_addr}\n\n{msg.body_text}"
    cls, meta = extraction.classify(db, text, AG, ctx.task.id)
    if msg.attachment_ids and cls.label in {"other", "query"}:
        cls.label = "quotation"  # an attachment on an RFQ thread is treated as a quotation candidate
    msg.classification, msg.classification_confidence = cls.label, Decimal(str(cls.confidence))
    sup = matching.match_supplier(db, msg.from_addr)
    msg.party_type, msg.party_id = "supplier", sup.id if sup else None
    msg.processed = True
    data = {"message_id": msg.id, "label": cls.label, "supplier_id": sup.id if sup else None}
    from app.platform.runtime import enqueue

    if cls.label in {"quotation", "revised_quotation", "regret"}:
        t = enqueue(db, "PRC.EXTRACT_QUOTE", {"message_id": msg.id, "label": cls.label}, idempotency_key=f"xq|{msg.id}",
                    workflow_id=None, requested_by=AG)
        data["task_id"] = t.id
    elif cls.label in {"po_confirmation", "eta_update"}:
        t = enqueue(db, "PRC.TRACK_CONFIRM", {"message_id": msg.id, "label": cls.label}, idempotency_key=f"tc|{msg.id}", requested_by=AG)
        data["task_id"] = t.id
    elif cls.label == "invoice":
        notifications.notify(db, role="finance", kind="supplier_invoice", title=f"Supplier invoice mail from {msg.from_addr}",
                             link=f"/procurement/mail/{msg.id}", dedupe_key=f"inv|{msg.id}")
    return ok(AG, ctx.capability, f"supplier mail classified {cls.label}", data, confidence=Decimal(str(cls.confidence)),
              sources=[Source(kind="mail", ref=msg.id)])


def _rfq_for_message(db, msg: MailMessage, supplier_id: str | None) -> Rfq | None:
    import re

    m = re.search(r"RFQ-\d{4}-\d{4}", f"{msg.subject} {msg.body_text}")
    if m:
        r = db.get(Rfq, m.group(0))
        if r:
            return r
    if msg.thread_id:
        rs = db.execute(select(RfqSupplier).where(RfqSupplier.thread_id == msg.thread_id)).scalars().first()
        if rs:
            return db.get(Rfq, rs.rfq_id)
    if supplier_id:
        rs = db.execute(select(RfqSupplier).where(RfqSupplier.supplier_id == supplier_id, RfqSupplier.status == "sent")
                        .order_by(RfqSupplier.id.desc())).scalars().first()
        if rs:
            return db.get(Rfq, rs.rfq_id)
    return None


def _content_for(db, msg: MailMessage) -> tuple[str, str, str | None]:
    """Returns (source_type, content-with-locators, artifact_id). Prefers Excel, then PDF, then body."""
    for aid in msg.attachment_ids or []:
        art, data = artifacts.read(db, aid)
        if art.filename.lower().endswith((".xlsx", ".xlsm")):
            cells = documents.xlsx_cells(data)
            return "xlsx", "\n".join(f"{loc}\t{v}" for loc, v in cells), aid
    for aid in msg.attachment_ids or []:
        art, data = artifacts.read(db, aid)
        if art.filename.lower().endswith(".pdf"):
            pages = documents.pdf_text(data)
            return "pdf", "\n".join(f"--- page {n} ---\n{p}" for n, p in enumerate(pages, 1)), aid
    return "email", msg.body_text, None


@capability("PRC.EXTRACT_QUOTE", AG, "L1", timeout_s=120)
def extract_quote(ctx: Ctx) -> Envelope:
    """OUT-PR-11: extracted supplier quotation with field locators; footing (PR-BR-09), landed cost (PR-BR-04/05);
    parse failures go to the human purchase queue, never skipped (AG-04 §14)."""
    db = ctx.db
    msg = db.get(MailMessage, ctx.input["message_id"])
    sup = matching.match_supplier(db, msg.from_addr)
    rfq = _rfq_for_message(db, msg, sup.id if sup else None)
    rs = db.execute(select(RfqSupplier).where(RfqSupplier.rfq_id == rfq.id, RfqSupplier.supplier_id == sup.id)).scalar_one_or_none() if (rfq and sup) else None
    if ctx.input.get("label") == "regret":
        if rs:
            rs.status = "regret"
        _maybe_complete(db, rfq)
        return ok(AG, ctx.capability, f"{sup.id if sup else msg.from_addr} regretted", {"rfq_id": rfq.id if rfq else None})
    sq = SupplierQuotation(id=next_id(db, "SQ"), rfq_id=rfq.id if rfq else None, supplier_id=sup.id if sup else None,
                           status="received", source_type="email", source_message_id=msg.id,
                           item_id=rfq.item_id if rfq else None, created_by=AG)
    db.add(sq)
    db.flush()
    try:
        stype, content, aid = _content_for(db, msg)
    except ToolError as exc:
        sq.status, sq.missing_fields = "parse_failed", [exc.code]
        _human_queue(db, sq, exc.detail)
        return ok(AG, ctx.capability, f"{sq.id} parse failed ({exc.code}); sent to human purchase queue",
                  {"supplier_quotation_id": sq.id}, status="completed_with_gaps", missing_fields=[exc.code])
    sq.source_type, sq.source_artifact_id = stype, aid
    ex, meta = extraction.extract_quote(db, stype, content, AG, ctx.task.id)
    numeric = ["qty", "unit_price", "freight", "other_charges", "tax_pct", "tax_amount", "total", "lead_time_days"]
    conflicts, sources = [], {}
    full_text = content + "\n" + msg.body_text
    for f in numeric:
        fv = getattr(ex, f)
        if fv.value is None:
            continue
        val = D(fv.value)
        if not grounding.grounded(val, full_text):
            conflicts.append({"field": f, "values": [fv.value], "note": "value not found in source (SVC-22); dropped"})
            continue
        sources[f] = fv.locator
        setattr(sq, f, int(val) if f == "lead_time_days" else val)
    if ex.valid_until.value:
        try:
            vd = date.fromisoformat(ex.valid_until.value)
            if vd in dates_in(full_text) or vd.strftime("%d-%b").lower() in full_text.lower():
                sq.valid_until = vd
                sources["valid_until"] = ex.valid_until.locator
        except ValueError:
            pass
    sq.uom = ex.uom.value or (rfq.uom if rfq else None)
    sq.currency = (ex.currency.value or "INR").upper()
    sq.payment_terms = ex.payment_terms.value
    cd, adv = service.credit_days_of(sq.payment_terms)
    sq.credit_days, sq.advance_pct = cd, (Decimal(50) if adv and "50" in (sq.payment_terms or "") else (Decimal(100) if adv else None))
    sq.spec_match = ex.spec_match.value if ex.spec_match.value in {"Y", "N", "partial"} else None
    sq.spec_deviation = ex.spec_deviation.value
    sq.field_sources = sources
    if sq.qty is None and rfq:
        sq.qty = rfq.qty  # RFQ quantity applies when the supplier quotes a rate only; recorded as an assumption
        sources["qty"] = "RFQ quantity (supplier quoted rate only)"
    # a quoted quantity that differs from the RFQ is a blocking SQ-0 reason (QTY_BASIS_MISMATCH), raised by quote_guard below
    conflicts += service.footing(db, sq)
    if ex.suspected_instructions:
        conflicts.append({"field": "suspected_instructions", "values": ex.suspected_instructions,
                          "note": "instructions found in supplier content were ignored (P-09 §3, SKL-PL-01)"})
        audit.record(db, AG, "supplier_quotation.suspected_instructions", "supplier_quotation", sq.id,
                     {"snippets": ex.suspected_instructions})
    missing = [f for f in ex.missing_fields if getattr(sq, f, None) is None]
    if sq.spec_match is None:
        missing.append("spec_match (supplier did not confirm conformity)")
    lc, comps, lgaps = service.landed(db, sq)
    sq.landed_unit_cost, sq.landed_components = lc, comps
    missing += lgaps
    sq.missing_fields, sq.conflicts = missing, conflicts
    sq.confidence = Decimal(str(ex.confidence))
    # SQ-0 fail-safe guard: terms the v2 contract cannot carry (discounts, shared or unclassified charges, UoM, quantity basis)
    blocking = quote_guard.apply(db, sq, AG, source=(stype, content, msg.body_text if stype != "email" else None))
    conflicts = sq.conflicts
    hard_conflict = any(c["field"] == "total" for c in conflicts) or bool(blocking)
    sq.status = "conflict" if hard_conflict else ("needs_info" if (lc is None or sq.unit_price is None) else "accepted_for_comparison")
    if sq.status != "accepted_for_comparison":
        _human_queue(db, sq, "; ".join(c["note"] for c in conflicts if not c.get("resolved") and c.get("blocking", True))
                     or ", ".join(missing))
    if rs:
        rs.status = "responded"
    # supersede an older quote from the same supplier on the same RFQ (revised quotation)
    for old in db.execute(select(SupplierQuotation).where(SupplierQuotation.rfq_id == sq.rfq_id, SupplierQuotation.supplier_id == sq.supplier_id,
                                                          SupplierQuotation.id != sq.id, SupplierQuotation.status != "superseded")).scalars():
        old.status = "superseded"
    events.publish(db, "supplier.quote.received", AG, dedupe_key=sq.id, entity=("supplier_quotation", sq.id, None),
                   data={"rfq_id": sq.rfq_id, "supplier_id": sq.supplier_id, "status": sq.status})
    _maybe_complete(db, rfq)
    return ok(AG, ctx.capability, f"{sq.id} from {sq.supplier_id}: {sq.unit_price} {sq.currency}/{sq.uom}, landed {lc} ({sq.status})",
              {"supplier_quotation_id": sq.id, "status": sq.status, "field_sources": sources, "landed": comps},
              missing_fields=missing, conflicts=[Conflict(**c) for c in conflicts], confidence=sq.confidence,
              sources=[Source(kind="attachment" if aid else "mail", ref=aid or msg.id)])


def _human_queue(db, sq: SupplierQuotation, why: str) -> None:
    notifications.notify(db, role="purchase_exec", kind="quote_review", title=f"{sq.id} needs review ({sq.status})", body=why,
                         link=f"/procurement/quotes/{sq.id}", dedupe_key=f"sqrev|{sq.id}|{sq.status}")
    audit.record(db, AG, "supplier_quotation.human_queue", "supplier_quotation", sq.id, {"status": sq.status, "why": why})


def _maybe_complete(db, rfq: Rfq | None) -> None:
    if rfq is None:
        return
    rows = db.execute(select(RfqSupplier).where(RfqSupplier.rfq_id == rfq.id)).scalars().all()
    if rows and all(r.status in {"responded", "regret", "no_response", "closed"} for r in rows):
        workflow.signal(db, f"rfq.quotes_complete:{rfq.id}", {"reason": "all suppliers replied"})


# ------------------------------------------------------------------ comparison / recommendation
@capability("PRC.COMPARE", AG, "L1", timeout_s=60)
def compare(ctx: Ctx) -> Envelope:
    """OUT-PR-04 comparison + PRC.RECOMMEND_SUPPLIER weighted recommendation (PR-BR-01/02/03/06)."""
    db = ctx.db
    rfq = db.get(Rfq, ctx.input["rfq_id"])
    for rs in db.execute(select(RfqSupplier).where(RfqSupplier.rfq_id == rfq.id, RfqSupplier.status == "sent")).scalars():
        rs.status = "no_response"
    c = service.build_comparison(db, rfq)
    rows = service.rows_of(db, c.id)
    with skills.execute(db, AG, "SKL-PR-07", capability=ctx.capability, purpose="recommendation_style", task_id=ctx.task.id):
        weights = tools.call(db, AG, "TL-PR-11", task_id=ctx.task.id)["weights"]
        problems = service.recommendation_style_problems(c.recommendation_reasons or [], rows, weights)
        if problems:
            raise ToolError(f"recommendation text violates SKL-PR-07: {problems}", code="RECOMMENDATION_STYLE")
    pr = db.get(PurchaseRequisition, rfq.pr_id)
    pr.status = "recommended" if c.recommended_supplier_id else "quotes_in"
    events.publish(db, "comparison.ready", AG, dedupe_key=f"{c.id}|{c.row_version}", entity=("comparison", c.id, c.row_version),
                   data={"rfq_id": rfq.id, "recommended": c.recommended_supplier_id})
    notifications.notify(db, role="purchase_manager", kind="comparison_ready", title=f"{c.id} ready: recommended {c.recommended_supplier_id}",
                         link=f"/procurement/comparisons/{c.id}", dedupe_key=f"cmp|{c.id}|{c.row_version}")
    return ok(AG, ctx.capability, f"{c.id}: {len(rows)} quote(s), recommended {c.recommended_supplier_id}",
              {"comparison_id": c.id, "recommended_supplier_id": c.recommended_supplier_id, "reasons": c.recommendation_reasons,
               "rows": [{"supplier_id": r.supplier_id, "score": str(r.total_score) if r.total_score is not None else None,
                         "eligible": r.eligible, "rank": r.rank} for r in rows]},
              next_actions=[NextAction(action="select_supplier", owner="purchase_manager")])


def selection_package(db, c: Comparison, row) -> dict:
    rfq = db.get(Rfq, c.rfq_id)
    pr = db.get(PurchaseRequisition, rfq.pr_id)
    rows = service.rows_of(db, c.id)
    return {
        "1_request": {"action": "AP-SUP-SELECT", "summary": f"Select {row.supplier_id} for {rfq.item_id} {rfq.qty} {rfq.uom}"},
        "2_artifact": {"type": "comparison", "id": c.id, "selected_quotation": row.supplier_quotation_id, "hash": c.content_hash},
        "3_amounts": {"landed_unit": row.columns.get("landed_cost"), "quote_total": row.columns.get("total"), "currency": "INR"},
        "4_policy_checks": ([{"code": "UNAPPROVED_SUPPLIER", "detail": row.ineligible_reason}] if not row.eligible else [])
        + ([{"code": "NOT_RECOMMENDED", "detail": "selection differs from recommendation; reason recorded"}] if not row.recommended else [])
        or [{"code": "OK", "detail": "recommended, approved supplier"}],
        "5_evidence": {"rows": [{"supplier": r.supplier_id, "score": str(r.total_score), "eligible": r.eligible, "cols": r.columns}
                                for r in rows], "weights": c.weights, "reasons": c.recommendation_reasons},
        "6_gaps_and_risks": {"risk_flags": row.risk_flags, "demand_status": pr.demand_status,
                             "review_resolutions": quote_guard.resolutions(db.get(SupplierQuotation, row.supplier_quotation_id))},
        "7_alternatives": [{"supplier": r.supplier_id, "score": str(r.total_score)} for r in rows if r.id != row.id],
        "8_recipients": {"supplier": row.supplier_id},
        "9_effect_of_approval": "PO draft is generated from this selection (PR-BR-08); AP-PO-ISSUE still required",
        "10_audit": {"workflow_id": rfq.workflow_id, "selection_reason": c.selection_reason},
    }


# ------------------------------------------------------------------ PO
@capability("PRC.DRAFT_PO", AG, "L2", timeout_s=60)
def draft_po(ctx: Ctx) -> Envelope:
    """OUT-PR-08: PO lines equal the approved selection (PR-BR-08); requests AP-PO-ISSUE."""
    db = ctx.db
    c = db.get(Comparison, ctx.input["comparison_id"])
    if not c.selection_approval_id:
        return fail(AG, ctx.capability, "APPROVAL_INVALID", "no approved supplier selection")
    approvals.verify_for_execution(db, c.selection_approval_id, "AP-SUP-SELECT", c.id)
    sq = db.get(SupplierQuotation, c.selected_quotation_id)
    blocking = quote_guard.check(db, sq)  # SQ-0: revalidate before any PO is created from the quotation
    if blocking:
        return fail(AG, ctx.capability, "QUOTE_NEEDS_REVIEW",
                    f"{sq.id} needs review before a PO can be drafted: {quote_guard.codes(blocking)}")
    rfq = db.get(Rfq, c.rfq_id)
    s = db.get(Supplier, sq.supplier_id)
    item = db.get(Item, rfq.item_id)
    existing = db.execute(select(PurchaseOrder).where(PurchaseOrder.comparison_id == c.id, PurchaseOrder.status != "cancelled")).scalars().first()
    if existing:
        return ok(AG, ctx.capability, f"{existing.id} already drafted", {"po_id": existing.id})
    po = PurchaseOrder(id=next_id(db, "PO"), version=1, status="draft", supplier_id=s.id, comparison_id=c.id, supplier_quotation_id=sq.id,
                       pr_id=rfq.pr_id, currency="INR", payment_terms=sq.payment_terms, delivery_place=rfq.delivery_place,
                       need_by=rfq.need_by, workflow_id=rfq.workflow_id, created_by=AG)
    db.add(po)
    db.flush()
    amount = money(sq.qty * sq.unit_price)
    db.add(PoLine(po_id=po.id, line_no=1, item_id=item.id, description=f"{item.description} - {item.spec or ''}", qty=sq.qty, uom=sq.uom or item.uom,
                  unit_price=sq.unit_price, amount=amount, gst_pct=sq.tax_pct or item.gst_pct, created_by=AG))
    db.flush()
    po.subtotal = amount
    po.freight = money(sq.freight or 0) + money(sq.other_charges or 0)
    po.tax_total = money(sq.tax_amount) if sq.tax_amount is not None else money((amount + po.freight) * (sq.tax_pct or item.gst_pct) / 100)
    po.grand_total = money(po.subtotal + po.freight + po.tax_total)
    po.committed_date = today_ist() + timedelta(days=sq.lead_time_days or 0)
    po.content_hash = service.po_hash(db, po)
    from app.agents.render import po_pdf

    pdf = po_pdf({"id": po.id, "version": po.version, "supplier": f"{s.name} ({s.id})", "date": today_ist().isoformat(),
                  "quotation_ref": sq.id, "delivery_place": po.delivery_place, "need_by": str(po.need_by), "payment_terms": po.payment_terms,
                  "lines": [{"line_no": l.line_no, "item_id": l.item_id, "description": l.description, "qty": l.qty, "uom": l.uom,
                             "unit_price": l.unit_price, "amount": l.amount} for l in service.po_lines(db, po.id)],
                  "subtotal": po.subtotal, "freight": po.freight, "tax_total": po.tax_total, "grand_total": po.grand_total})
    po.pdf_artifact_id = artifacts.put(db, pdf, kind="po_pdf", filename=f"{po.id}-v{po.version}.pdf", content_type="application/pdf",
                                       entity_type="purchase_order", entity_id=po.id, party_id=s.id, classification="supplier").id
    pkg = po_package(db, po, c, sq)
    apr = approvals.create(db, action="AP-PO-ISSUE", artifact_type="purchase_order", artifact_id=po.id, artifact_version=po.version,
                           artifact_hash=po.content_hash, amount=po.grand_total, package=pkg, requested_by=AG,
                           workflow_id=po.workflow_id, related={"pr_id": po.pr_id, "comparison_id": c.id})
    po.status, po.approval_id = "pending_approval", apr.id
    return ok(AG, ctx.capability, f"{po.id} drafted: {po.grand_total} INR; {apr.id} ({apr.band})",
              {"po_id": po.id, "approval_id": apr.id, "band": apr.band, "grand_total": str(po.grand_total)}, status="waiting_approval")


def po_package(db, po: PurchaseOrder, c: Comparison, sq: SupplierQuotation) -> dict:
    lines = service.po_lines(db, po.id)
    match = all(l.qty == sq.qty and l.unit_price == sq.unit_price for l in lines)
    return {
        "1_request": {"action": "AP-PO-ISSUE", "summary": f"Issue {po.id} v{po.version} to {po.supplier_id}"},
        "2_artifact": {"type": "purchase_order", "id": po.id, "version": po.version, "hash": po.content_hash, "pdf": po.pdf_artifact_id,
                       "lines": [{"item": l.item_id, "qty": str(l.qty), "uom": l.uom, "rate": str(l.unit_price), "amount": str(l.amount)} for l in lines]},
        "3_amounts": {"subtotal": str(po.subtotal), "freight": str(po.freight), "gst": str(po.tax_total), "grand_total": str(po.grand_total)},
        "4_policy_checks": [{"code": "PO_MATCHES_SELECTION" if match else "PO_SELECTION_MISMATCH",
                             "detail": "PO lines equal approved selection (PR-BR-08)" if match else "PO differs from selection"}],
        "5_evidence": {"comparison": c.id, "selection_approval": c.selection_approval_id, "supplier_quotation": sq.id,
                       "quote_source": sq.field_sources},
        "6_gaps_and_risks": {"quote_valid_until": str(sq.valid_until), "conflicts": sq.conflicts},
        "7_alternatives": [{"option": "reject", "effect": "PO not issued; selection stands"}],
        "8_recipients": {"supplier": po.supplier_id},
        "9_effect_of_approval": "Execution service emails the PO (key PO_SEND|po_id|supplier_id|version) and records the ERP posting",
        "10_audit": {"workflow_id": po.workflow_id},
    }


@approvals.on_decided("AP-PO-ISSUE")
def _po_decided(db, apr) -> None:
    po = db.get(PurchaseOrder, apr.artifact_id)
    if po and po.version == apr.artifact_version:
        po.status = "approved" if apr.status == "approved" else "draft"
        if apr.status == "approved":
            events.publish(db, "po.approved", AG, dedupe_key=f"{po.id}|{po.version}", entity=("purchase_order", po.id, po.version))


@capability("PRC.SEND_PO", AG, "L3", timeout_s=120)
def send_po(ctx: Ctx) -> Envelope:
    """PO issue via execution service; ERP posting only through the ERP adapter (fixture mode records a simulated reference)."""
    db = ctx.db
    po = db.get(PurchaseOrder, ctx.input["po_id"])
    s = db.get(Supplier, po.supplier_id)
    _, pdf = artifacts.read(db, po.pdf_artifact_id)
    rs = None
    c = db.get(Comparison, po.comparison_id)
    if c:
        rs = db.execute(select(RfqSupplier).where(RfqSupplier.rfq_id == c.rfq_id, RfqSupplier.supplier_id == s.id)).scalar_one_or_none()
    with skills.execute(db, AG, "SKL-PR-05", capability=ctx.capability, purpose="po_email", task_id=ctx.task.id):
        values = {"po_id": po.id, "version": po.version, "supplier_name": s.name, "quotation_ref": po.supplier_quotation_id or "your offer"}
        subject = skills.render(db, AG, "SKL-PR-05", "po_subject.txt", values).strip()
        body = skills.render(db, AG, "SKL-PR-05", "po_email.txt", values)
    out = mail.OutboundMail(mailbox="purchase", to=s.email, subject=subject, body=body,
                            thread_id=rs.thread_id if rs else None, in_reply_to=rs.sent_message_id if rs else None,
                            attachments=[(f"{po.id}.pdf", "application/pdf", pdf)])
    try:
        res = execution.execute_send(db, action_type="PO_SEND", approval_action="AP-PO-ISSUE", approval_id=po.approval_id,
                                     artifact_id=po.id, artifact_version=po.version,
                                     execution_key=f"PO_SEND|{po.id}|{s.id}|v{po.version}", out=out, agent_id=AG, capability=ctx.capability)
    except ToolError as exc:
        return fail(AG, ctx.capability, exc.code, exc.detail, retryable=exc.code == "SEND_FAILED")
    if res.duplicate:
        return ok(AG, ctx.capability, f"{po.id} already sent; duplicate suppressed", {"po_id": po.id, "duplicate": True})
    from app.core.config import get_settings

    po.erp_ref = f"SIM-ERP-{po.id}" if get_settings().erp_mode == "fixture" else None  # live ERP adapter: DP-01/DP-02
    po.status, po.sent_at, po.sent_message_id, po.thread_id = "sent", now(), res.message.provider_message_id, res.message.thread_id
    pr = db.get(PurchaseRequisition, po.pr_id)
    pr.status = "ordered"
    events.publish(db, "po.sent", AG, dedupe_key=f"{po.id}|{po.version}", entity=("purchase_order", po.id, po.version),
                   data={"supplier_id": s.id, "erp_ref": po.erp_ref, "erp_mode": get_settings().erp_mode})
    return ok(AG, ctx.capability, f"{po.id} sent to {s.id} ({res.execution.target_mode}); ERP ref {po.erp_ref}",
              {"po_id": po.id, "execution_id": res.execution.id, "erp_ref": po.erp_ref, "erp_data_mode": "simulated"})


@capability("PRC.TRACK_CONFIRM", AG, "L1", timeout_s=60)
def track_confirm(ctx: Ctx) -> Envelope:
    """OUT-PR-10: supplier PO confirmation / ETA; ETA later than committed date starts WF-04 (PR-BR-10)."""
    db = ctx.db
    msg = db.get(MailMessage, ctx.input["message_id"])
    text = f"Subject: {msg.subject}\n\n{msg.body_text}"
    ex, _ = extraction.extract_eta(db, text, AG, ctx.task.id)
    po = db.get(PurchaseOrder, ex.po_ref) if ex.po_ref else None
    if po is None and msg.thread_id:
        po = db.execute(select(PurchaseOrder).where(PurchaseOrder.thread_id == msg.thread_id)).scalars().first()
    if po is None:
        return ok(AG, ctx.capability, "PO reference not found", {"message_id": msg.id}, status="completed_with_gaps", missing_fields=["po_ref"])
    eta = date.fromisoformat(ex.eta.value) if ex.eta.value else None
    if eta and eta not in dates_in(text):
        eta = None
    db.add(PoConfirmation(po_id=po.id, kind=ctx.input.get("label", "confirmation"), eta=eta, source_message_id=msg.id,
                          source_text=msg.body_text[:2000], recorded_by=AG))
    if eta is None:
        return ok(AG, ctx.capability, f"{po.id}: supplier mail without a grounded date", {"po_id": po.id},
                  status="completed_with_gaps", missing_fields=["eta"])
    prev = po.eta or po.committed_date
    po.eta = eta
    if po.status in {"sent", "unconfirmed"}:
        po.status = "confirmed"
    events.publish(db, "po.confirmed" if ctx.input.get("label") == "po_confirmation" else "po.eta_changed", AG,
                   dedupe_key=f"{po.id}|{eta}", entity=("purchase_order", po.id, po.version), data={"eta": eta.isoformat()})
    if po.committed_date and eta > po.committed_date:
        start_delay(db, po, eta)
        return ok(AG, ctx.capability, f"{po.id}: ETA {eta} later than committed {po.committed_date}; WF-04 started",
                  {"po_id": po.id, "eta": eta.isoformat(), "delay": True})
    return ok(AG, ctx.capability, f"{po.id} confirmed, ETA {eta}", {"po_id": po.id, "eta": eta.isoformat(), "previous": str(prev)})


def start_delay(db, po: PurchaseOrder, eta: date) -> DelayRecord:
    slip = (eta - po.committed_date).days if po.committed_date else 0
    sev = "high" if (po.need_by and eta > po.need_by) else "medium"  # OQ-25 default
    dr = db.execute(select(DelayRecord).where(DelayRecord.po_id == po.id, DelayRecord.new_eta == eta)).scalar_one_or_none()
    if dr:
        return dr
    po.status = "delayed"
    dr = DelayRecord(id=next_id(db, "DLY"), po_id=po.id, committed_date=po.committed_date, new_eta=eta, slip_days=slip, severity=sev,
                     created_by=AG)
    db.add(dr)
    db.flush()
    wf = workflow.start(db, "WF-04", {"delay_id": dr.id, "po_id": po.id}, entity=("delay_record", dr.id), actor=AG)
    dr.workflow_id = wf.id
    return dr


@capability("PRC.DELAY_MANAGE", AG, "L2", timeout_s=60)
def delay_manage(ctx: Ctx) -> Envelope:
    """WF-04 pack: affected materials -> affected orders -> supplier follow-up draft -> business impact (UAT-PR-07)."""
    from app.models.sales import Enquiry, Opportunity

    db = ctx.db
    dr = db.get(DelayRecord, ctx.input["delay_id"])
    po = db.get(PurchaseOrder, dr.po_id)
    pr = db.get(PurchaseRequisition, po.pr_id)
    lines = service.po_lines(db, po.id)
    affected_orders = []
    if pr and pr.demand_ref:
        enq = db.get(Enquiry, pr.demand_ref)
        opp = db.execute(select(Opportunity).where(Opportunity.enquiry_id == pr.demand_ref)).scalar_one_or_none()
        if enq:
            affected_orders.append({"enquiry_id": enq.id, "sales_order": opp.sales_order_ref if opp else None,
                                    "customer_id": enq.customer_id, "sales_owner": enq.owner_user_id,
                                    "customer_need_by": str(enq.need_by)})
    s = db.get(Supplier, po.supplier_id)
    with skills.execute(db, AG, "SKL-PR-08", capability=ctx.capability, purpose="delay_pack", task_id=ctx.task.id):
        dr.followup_draft = skills.render(db, AG, "SKL-PR-08", "supplier_followup.txt", {
            "supplier_name": s.name, "po_id": po.id, "new_eta": dr.new_eta.strftime("%d-%b-%Y"), "slip_days": dr.slip_days,
            "committed_date": dr.committed_date.strftime("%d-%b-%Y") if dr.committed_date else "the committed date"})
        pack = skills.registry().get("SKL-PR-08").reference_data("pack-structure.yaml")
        dr.affected = {"materials": [{"item_id": l.item_id, "qty": str(l.qty), "uom": l.uom} for l in lines],
                       "orders": affected_orders,
                       "business_impact": pack["business_impact"][dr.severity],
                       "alternatives": pack["alternatives"]}
        missing = [sec for sec in pack["sections"] if sec not in dr.affected]
        if missing:
            raise ToolError(f"delay pack is missing sections {missing}", code="DELAY_PACK_INCOMPLETE")
    # S-3: the supplier follow-up is a stored, approval-bound message in the PO thread (WF-04 step 5); not sent here.
    sfu = supplier_followups.draft_delay_followup(db, dr, po, dr.followup_draft)
    for o in affected_orders:
        notifications.notify(db, user_id=o["sales_owner"], role=None if o["sales_owner"] else "sales_head", kind="supply_delay",
                             title=f"Supplier delay on {po.id} may affect {o['enquiry_id']}",
                             body=f"New ETA {dr.new_eta}; severity {dr.severity}", link=f"/procurement/delays/{dr.id}",
                             dedupe_key=f"dly|{dr.id}|{o['enquiry_id']}")
    notifications.notify(db, role="purchase_manager", kind="supply_delay", title=f"{po.id} delayed {dr.slip_days} day(s) ({dr.severity})",
                         link=f"/procurement/delays/{dr.id}", dedupe_key=f"dlyp|{dr.id}")
    return ok(AG, ctx.capability, f"delay pack {dr.id}: {dr.slip_days} day(s), {dr.severity}",
              {"delay_id": dr.id, **dr.affected, "supplier_followup_id": sfu.id if sfu else None})


@capability("PRC.REPORT_DAILY", AG, "L4", timeout_s=60)
def report_daily(ctx: Ctx) -> Envelope:
    """OUT-PR-09/10 pending RFQ/PO report (JOB-07, PROPOSED capability name); with kind "summary", the P-02 §10 Daily
    Activity Summary of AG-04, the procurement evening summary (JOB-08)."""
    from app.agents.procurement import reports

    if ctx.input.get("kind") == "summary":
        from app.platform import daily_summary

        art = daily_summary.produce(ctx.db, AG, actor=AG)
        return ok(AG, ctx.capability, f"daily activity summary {art.filename}", {"artifact_id": art.id})

    d = reports.pending(ctx.db)
    notifications.notify(ctx.db, role="purchase_manager", kind="daily_summary", title=f"Procurement pending {today_ist()}",
                         body=f"{len(d['rfqs_awaiting'])} supplier response(s) pending; {len(d['pos_open'])} open PO(s)",
                         link="/procurement/reports", dedupe_key=f"prc|{today_ist()}|{ctx.input.get('kind', 'daily')}")
    return ok(AG, ctx.capability, "procurement pending report", d)


@capability("PRC.SEND_SUPPLIER_FOLLOWUP", AG, "L3", timeout_s=60)
def send_supplier_followup_deferred(ctx: Ctx) -> Envelope:
    """Scheduled resend of a supplier follow-up that the send window deferred (P-01 §11). Same send path, so the
    approval, the stored message and the need to send (supplier replied, PO confirmed...) are re-checked."""
    from app.core.errors import Conflict as ConflictError
    from app.models.platform import Approval, User
    from app.models.procurement import SupplierFollowup

    db = ctx.db
    sf = db.get(SupplierFollowup, ctx.input["supplier_followup_id"])
    user = db.get(User, ctx.input["user_id"])
    if sf is None or user is None:
        return fail(AG, ctx.capability, "NOT_FOUND", "supplier follow-up or sender no longer exists")
    try:
        res = supplier_followups.send(db, sf, user)
    except ConflictError as exc:
        apr = db.get(Approval, sf.approval_id) if sf.approval_id else None
        if apr is not None and apr.execution_status == "deferred":
            apr.execution_status = "cancelled"
        audit.record(db, AG, "execution.deferred_cancelled", "supplier_followup", sf.id, {"reason": exc.detail, "code": exc.code})
        return ok(AG, ctx.capability, f"deferred send of {sf.id} cancelled: {exc.detail}", {"supplier_followup_id": sf.id, "cancelled": True})
    except ToolError as exc:
        return fail(AG, ctx.capability, exc.code, exc.detail)
    return ok(AG, ctx.capability, f"supplier follow-up {sf.id} sent after the send window opened",
              {"supplier_followup_id": sf.id, "execution_id": res.execution.id, "duplicate": res.duplicate})
