"""AG-02 Sales & CRM capabilities (autonomy levels per AG-02 §5)."""
from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select

from app.agents import matching
from app.agents.sales import extraction, followups, service  # noqa: F401 - followups registers AP-FUP-SEND hooks
from app.core.errors import ToolError
from app.core.money import D
from app.core.timeutil import add_business_days, now, today_ist
from app.models.master import Item
from app.models.platform import ConversationThread, MailMessage, User
from app.models.sales import Customer, Enquiry, EnquiryLine, Followup, Opportunity, Quotation, QuotationLine
from app.platform import approvals, audit, events, execution, mail, notifications, policies, skills, tools, workflow
from app.platform.envelope import Conflict, Envelope, NextAction, Source, fail, ok
from app.platform.ids import next_id
from app.platform.runtime import Ctx, capability

AG = "AG-02"


def _owner_for(db, customer: Customer | None) -> str | None:
    if customer and customer.owner_user_id:
        return customer.owner_user_id
    u = db.execute(select(User).where(User.active.is_(True))).scalars().all()
    execs = [x for x in u if "sales_exec" in (x.roles or [])]
    return execs[0].id if execs else None


@capability("SALES.MONITOR_MAIL", AG, "L4", timeout_s=60)
def monitor_mail(ctx: Ctx) -> Envelope:
    """Classify an inbound sales mail; file enquiries (start WF-01) and route replies to their quotation."""
    db = ctx.db
    msg = db.get(MailMessage, ctx.input["message_id"])
    if msg is None:
        return fail(AG, ctx.capability, "MAIL_NOT_FOUND", "message not found")
    if msg.processed:
        return ok(AG, ctx.capability, "already processed", {"message_id": msg.id})
    text = f"Subject: {msg.subject}\nFrom: {msg.from_addr}\n\n{msg.body_text}"
    cls, meta = extraction.classify(db, text, AG, ctx.task.id)
    msg.classification = cls.label
    msg.classification_confidence = Decimal(str(cls.confidence))
    msg.party_type = "customer"
    cust, method, _ = matching.match_customer(db, gstin=None, email=msg.from_addr, phone=None, name=None)
    msg.party_id = cust.id if cust else None
    msg.processed = True
    src = [Source(kind="mail", ref=msg.id), Source(kind="calculation", ref=f"llm:{meta['provider']}:{meta['model']}")]
    data = {"message_id": msg.id, "label": cls.label, "confidence": cls.confidence, "reason": cls.reason}

    # Replies within an existing quotation thread are routed first (SA-BR-05 same thread).
    q = _quotation_for_reply(db, msg)
    if q is not None and cls.label in {"quote_reply", "order_confirmation", "enquiry", "rfq", "other_business"}:
        return _handle_reply(ctx, msg, q, cls.label, text, data, src)

    if cls.label in {"enquiry", "rfq"}:
        existing = db.execute(select(Enquiry).where(Enquiry.source_message_id == msg.id)).scalar_one_or_none()
        if existing:
            return ok(AG, ctx.capability, f"enquiry {existing.id} already filed", {**data, "enquiry_id": existing.id})
        enq = Enquiry(id=next_id(db, "ENQ"), status="received", source_message_id=msg.id, thread_id=msg.thread_id,
                      contact_email=msg.from_addr, customer_id=cust.id if cust else None,
                      owner_user_id=_owner_for(db, cust), trace_id=ctx.trace_id, created_by=AG)
        db.add(enq)
        db.flush()
        th = db.get(ConversationThread, msg.thread_id)
        if th:
            th.entity_type, th.entity_id, th.party_type, th.party_id = "enquiry", enq.id, "customer", msg.party_id
        msg.linked_entity_type, msg.linked_entity_id = "enquiry", enq.id
        events.publish(db, "enquiry.created", AG, dedupe_key=enq.id, entity=("enquiry", enq.id, 1), data={"message_id": msg.id})
        wf = workflow.start(db, "WF-01", {"enquiry_id": enq.id}, entity=("enquiry", enq.id), actor=AG, trace_id=ctx.trace_id)
        enq.workflow_id = wf.id
        return ok(AG, ctx.capability, f"enquiry {enq.id} filed; WF-01 {wf.id} started", {**data, "enquiry_id": enq.id,
                  "workflow_id": wf.id}, sources=src, confidence=Decimal(str(cls.confidence)))
    if cls.label == "complaint":
        notifications.notify(db, role="sales_head", kind="complaint", title=f"Customer complaint from {msg.from_addr}",
                              body=msg.subject, link=f"/sales/inbox/{msg.id}", dedupe_key=f"cmp|{msg.id}")
    if cls.label == "order_confirmation":
        notifications.notify(db, role="sales_exec", kind="order_mail", title=f"Possible order from {msg.from_addr}",
                              body=msg.subject, link=f"/sales/inbox/{msg.id}", dedupe_key=f"ord|{msg.id}")
    return ok(AG, ctx.capability, f"classified as {cls.label}", data, sources=src, confidence=Decimal(str(cls.confidence)))


def _quotation_for_reply(db, msg: MailMessage) -> Quotation | None:
    m = re.search(r"QUO-\d{4}-\d{4}", f"{msg.subject} {msg.body_text}")
    if m:
        q = db.get(Quotation, m.group(0))
        if q:
            return q
    if msg.thread_id:
        enq = db.execute(select(Enquiry).where(Enquiry.thread_id == msg.thread_id)).scalars().first()
        if enq:
            return db.execute(select(Quotation).where(Quotation.enquiry_id == enq.id, Quotation.sent_at.is_not(None))
                              .order_by(Quotation.version.desc())).scalars().first()
    return None


def _handle_reply(ctx: Ctx, msg: MailMessage, q: Quotation, label: str, text: str, data: dict, src) -> Envelope:
    db = ctx.db
    it, _ = extraction.intent(db, text, AG, ctx.task.id)
    msg.linked_entity_type, msg.linked_entity_id = "quotation", q.id
    followups.close_unsent(db, q.id, "skipped", AG, "customer replied")  # pending follow-ups are no longer needed
    opp = db.execute(select(Opportunity).where(Opportunity.enquiry_id == q.enquiry_id)).scalar_one_or_none()
    nxt = []
    if it.intent == "negotiate" and opp and opp.stage == "quoted":
        service.set_stage(db, opp, "negotiation", AG)
    if it.intent == "reject":
        nxt.append(NextAction(action="confirm_lost", owner=q.salesperson_id,
                              detail=f"suggested lost reason: {it.lost_reason or 'other'}; SA-BR-10 requires human confirmation"))
    if it.intent == "accept" or label == "order_confirmation":
        nxt.append(NextAction(action="record_order", owner=q.salesperson_id, detail="enter customer PO reference to mark won"))
    notifications.notify(db, user_id=q.salesperson_id, role=None if q.salesperson_id else "sales_exec", kind="customer_reply",
                         title=f"Reply on {q.id}: {it.intent}", body=msg.subject, link=f"/sales/quotations/{q.id}",
                         dedupe_key=f"reply|{msg.id}")
    audit.record(db, AG, "customer.reply_classified", "quotation", q.id, {"intent": it.intent, "lost_reason": it.lost_reason,
                                                                           "message_id": msg.id})
    return ok(AG, "SALES.MONITOR_MAIL", f"reply on {q.id}: {it.intent}", {**data, "quotation_id": q.id, "intent": it.intent,
              "suggested_lost_reason": it.lost_reason, "competitor": it.competitor}, sources=src, next_actions=nxt,
              confidence=Decimal(str(it.confidence)))


@capability("SALES.EXTRACT_ENQUIRY", AG, "L1", timeout_s=120)
def extract_enquiry(ctx: Ctx) -> Envelope:
    """OUT-SA-01 structured enquiry with sources; never invents qty/price/date (SA-BR-01, SA-BR-07)."""
    db = ctx.db
    enq = db.get(Enquiry, ctx.input["enquiry_id"])
    msg = db.get(MailMessage, enq.source_message_id)
    text = f"Subject: {msg.subject}\nFrom: {msg.from_addr}\n\n{msg.body_text}"
    ex, dropped, meta = extraction.extract(db, text, AG, ctx.task.id)
    for old in db.execute(select(EnquiryLine).where(EnquiryLine.enquiry_id == enq.id)).scalars():
        db.delete(old)
    missing = list(ex.missing_fields)
    conflicts = [Conflict(field=d, values=["model value not found in source"], note="dropped by number grounding (SVC-22)") for d in dropped]
    if ex.suspected_instructions:
        conflicts.append(Conflict(field="suspected_instructions", values=ex.suspected_instructions,
                                  note="instructions found in customer content were ignored (P-09 §3, SKL-PL-01)"))
        audit.record(db, AG, "enquiry.suspected_instructions", "enquiry", enq.id, {"snippets": ex.suspected_instructions})
    matches = []
    with skills.execute(db, AG, "SKL-SA-04", capability=ctx.capability, purpose="item_matching", task_id=ctx.task.id):
        for ln in ex.lines:  # items.search (TL-SA-05) is the only tool the item-matching skill allows
            r = tools.call(db, AG, "TL-SA-05", task_id=ctx.task.id, text=f"{ln.product_text} {ln.specifications or ''}",
                           code=ln.item_code, drawing_refs=ln.drawing_refs)
            matches.append((db.get(Item, r["item_id"]) if r["item_id"] else None, Decimal(r["confidence"])))
    for n, ln in enumerate(ex.lines, 1):
        item, conf = matches[n - 1]
        uom = ln.uom
        if item and uom and uom != item.uom:
            conflicts.append(Conflict(field=f"lines[{n}].uom", values=[uom, item.uom], note="customer UOM differs from item master"))
        if item is None:
            missing.append(f"lines[{n}].item_id")
        db.add(EnquiryLine(enquiry_id=enq.id, line_no=n, item_id=item.id if item else None, product_text=ln.product_text,
                           specifications=ln.specifications, drawing_refs=ln.drawing_refs,
                           qty=D(ln.qty) if ln.qty else None, uom=uom or (item.uom if item and ln.qty else None),
                           target_price=D(ln.target_price) if ln.target_price else None, match_confidence=conf,
                           created_by=AG))
    enq.customer_text = ex.customer_name
    enq.contact_name = ex.contact_name
    enq.delivery_place, enq.incoterms = ex.delivery_place, ex.incoterms
    enq.need_by = date.fromisoformat(ex.need_by) if ex.need_by else None
    enq.quote_by = date.fromisoformat(ex.quote_by) if ex.quote_by else None
    enq.missing_fields = sorted(set(missing))
    enq.conflicts = [c.model_dump() for c in conflicts]
    enq.confidence = Decimal(str(ex.confidence))
    enq.extraction = {**ex.model_dump(), "gstin": ex.gstin, "provider": meta["provider"], "model": meta["model"]}
    enq.sources = [{"kind": "mail", "ref": msg.id, "locator": "body"}]
    enq.status = "needs_info" if not ex.lines or all(not ln.qty for ln in ex.lines) else "extracted"
    enq.row_version += 1
    db.flush()
    lines = db.execute(select(EnquiryLine).where(EnquiryLine.enquiry_id == enq.id)).scalars().all()
    return ok(AG, ctx.capability, f"{len(ex.lines)} line(s) extracted; {len(enq.missing_fields)} missing field(s)",
              {"enquiry_id": enq.id, "lines": [{"line_no": l.line_no, "item_id": l.item_id, "product_text": l.product_text,
                                                "qty": str(l.qty) if l.qty is not None else None, "uom": l.uom} for l in lines],
               "need_by": ex.need_by, "quote_by": ex.quote_by, "target_price_informational": True},
              missing_fields=enq.missing_fields, conflicts=conflicts, confidence=enq.confidence,
              sources=[Source(kind="mail", ref=msg.id), Source(kind="calculation", ref=f"llm:{meta['provider']}")])


@capability("SALES.IDENTIFY_CUSTOMER", AG, "L1", timeout_s=30)
def identify_customer(ctx: Ctx) -> Envelope:
    """OUT-SA-02 customer profile pack (history, open items, owner). AR is returned for internal roles only."""
    db = ctx.db
    enq = db.get(Enquiry, ctx.input["enquiry_id"])
    ex = enq.extraction or {}
    cust, method, conf = matching.match_customer(db, gstin=ex.get("gstin"), email=enq.contact_email, phone=ex.get("phone"),
                                                 name=ex.get("customer_name"))
    if cust is None:
        enq.match_method = None
        return ok(AG, ctx.capability, "customer not found in master; new customer to be created by Sales", {"enquiry_id": enq.id},
                  status="completed_with_gaps", missing_fields=["customer_id"],
                  next_actions=[NextAction(action="create_or_link_customer", owner=enq.owner_user_id)])
    enq.customer_id, enq.match_method = cust.id, method
    enq.owner_user_id = enq.owner_user_id or cust.owner_user_id
    prior = db.execute(select(Quotation).where(Quotation.customer_id == cust.id, Quotation.enquiry_id != enq.id)
                       .order_by(Quotation.created_at.desc()).limit(5)).scalars().all()
    open_enq = db.execute(select(func.count(Enquiry.id)).where(Enquiry.customer_id == cust.id, Enquiry.id != enq.id,
                                                               Enquiry.status.notin_(["won", "lost", "closed_not_enquiry", "expired"]))).scalar()
    won = db.execute(select(func.count(Opportunity.id)).where(Opportunity.customer_id == cust.id, Opportunity.stage == "won")).scalar()
    enq.repeat_flag = bool(prior or won)
    data = {"customer_id": cust.id, "name": cust.name, "match_method": method, "owner_user_id": cust.owner_user_id,
            "last_quotes": [{"id": q.id, "status": q.status, "grand_total": str(q.grand_total)} for q in prior],
            "open_enquiries": open_enq, "orders_won": won, "repeat_customer": enq.repeat_flag,
            "credit_hold": cust.credit_hold, "outstanding_ar_internal": str(cust.outstanding_ar)}
    return ok(AG, ctx.capability, f"matched {cust.id} by {method}", data, confidence=conf,
              sources=[Source(kind="crm", ref=f"customers:{cust.id}", locator=method)])


@capability("SALES.DRAFT_QUOTATION", AG, "L2", timeout_s=60)
def draft_quotation(ctx: Ctx) -> Envelope:
    """OUT-SA-03 draft: lines priced only where item identified (SA-BR-01); gaps listed; internal cost kept separate."""
    db = ctx.db
    enq = db.get(Enquiry, ctx.input["enquiry_id"])
    qp = policies.get(db, "quotation")
    cust = db.get(Customer, enq.customer_id) if enq.customer_id else None
    q = db.execute(select(Quotation).where(Quotation.enquiry_id == enq.id)).scalars().first()
    if q and q.status not in {"draft", "changes_requested", "revised"}:
        return ok(AG, ctx.capability, f"{q.id} already {q.status}", {"quotation_id": q.id})
    if q is None:
        q = Quotation(id=next_id(db, "QUO"), version=1, enquiry_id=enq.id, created_by=AG)
        db.add(q)
    else:
        for ln in service.lines_of(db, q.id):
            db.delete(ln)
    q.customer_id, q.contact_email = enq.customer_id, enq.contact_email
    q.status, q.currency = "draft", "INR"
    q.validity_days = int(qp["validity_days"])
    q.valid_until = today_ist() + timedelta(days=q.validity_days)
    q.payment_terms = cust.payment_terms if cust else qp["payment_terms"]
    q.delivery_terms = f"{enq.incoterms} {enq.delivery_place}" if enq.incoterms else qp["delivery_terms"]
    q.salesperson_id = enq.owner_user_id
    q.workflow_id = enq.workflow_id
    gaps, internal_lines, cs_ids, drawings, material_risk, peer_sources = [], {}, [], [], [], []
    partial = False
    for el in db.execute(select(EnquiryLine).where(EnquiryLine.enquiry_id == enq.id).order_by(EnquiryLine.line_no)).scalars():
        drawings += el.drawing_refs or []
        price = (el.pricing or {}).get("data", {})
        lt = (el.leadtime or {}).get("data", {})
        unit = None
        if el.item_id is None:
            gaps.append(f"line {el.line_no}: item not identified - no price (SA-BR-01)")
            partial = True
        elif el.qty is None:
            gaps.append(f"line {el.line_no}: quantity missing")
            partial = True
        elif not price.get("suggested_price"):
            gaps.append(f"line {el.line_no}: price not available from Finance ({(el.pricing or {}).get('status', 'no response')})")
            partial = True
        else:
            unit = D(price["suggested_price"])
            internal_lines[str(el.line_no)] = {"unit_cost": price.get("cost_total"), "suggested_price": price.get("suggested_price"),
                                               "margin_pct": price.get("margin_pct"), "cost_sheet_id": price.get("cost_sheet_id"),
                                               "cost_lines": price.get("cost_lines")}
            cs_ids.append(price.get("cost_sheet_id"))
        av = el.availability or {}
        if el.item_id and (av.get("status") not in {"completed", "completed_with_gaps"} or av.get("data", {}).get("shortage_qty") is None):
            gaps.append(f"line {el.line_no}: stock availability not available ({av.get('status', 'no response')}); delivery date to be confirmed")
            lt = {}
        ef = date.fromisoformat(lt["earliest_finish"]) if lt.get("earliest_finish") else None
        promised = None
        if ef and enq.need_by:
            promised = enq.need_by if ef <= enq.need_by else ef
            if ef > enq.need_by:
                gaps.append(f"line {el.line_no}: earliest finish {ef} is after requested {enq.need_by}; quoting {ef}")
        elif el.item_id and lt is not None and av.get("status") in {"completed", "completed_with_gaps"}:
            gaps.append(f"line {el.line_no}: delivery date to be confirmed (no lead-time estimate)")
        sup = el.supply or {}
        if sup.get("materials"):
            for m in sup["materials"]:
                if D(m.get("shortage_qty", "0")) > 0:
                    material_risk.append({"line": el.line_no, **{k: m.get(k) for k in ("item_id", "shortage_qty", "uom", "need_by", "shortage_id")},
                                          "supply_options": sup.get("options")})
        for k in ("availability", "leadtime", "pricing", "supply"):
            v = getattr(el, k) or {}
            if v.get("task_id"):
                peer_sources.append({"line": el.line_no, "kind": k, "task_id": v["task_id"], "data_mode": v.get("data_mode"),
                                     "status": v.get("status")})
        item = db.get(Item, el.item_id) if el.item_id else None
        db.add(QuotationLine(quotation_id=q.id, line_no=el.line_no, item_id=el.item_id,
                             description=item.description if item else el.product_text, qty=el.qty, uom=el.uom,
                             unit_price=unit, gst_pct=item.gst_pct if item else D(qp["gst_pct"]), promised_date=promised,
                             earliest_finish=ef, gap=None if unit is not None else "TBC", created_by=AG))
    db.flush()
    q.drawing_refs = list(dict.fromkeys(drawings))
    with skills.execute(db, AG, "SKL-SA-05", capability=ctx.capability, purpose="quotation_text", task_id=ctx.task.id):
        q.notes = skills.render(db, AG, "SKL-SA-05", "notes.txt", {}).strip()
        q.exclusions = skills.render(db, AG, "SKL-SA-05", "exclusions.txt", {}).strip()
    q.gaps, q.partial = gaps, partial
    q.internal = {"lines": internal_lines, "cost_sheet_ids": [c for c in cs_ids if c], "material_risk": material_risk,
                  "peer_sources": peer_sources,
                  "target_price_informational": {str(l.line_no): str(l.target_price) for l in
                                                 db.execute(select(EnquiryLine).where(EnquiryLine.enquiry_id == enq.id)).scalars() if l.target_price}}
    service.recompute(db, q)
    service.render_pdf(db, q)
    enq.status = "quote_draft"
    opp = db.execute(select(Opportunity).where(Opportunity.enquiry_id == enq.id)).scalar_one_or_none()
    if opp is None:
        db.add(Opportunity(id=next_id(db, "OPP"), enquiry_id=enq.id, customer_id=enq.customer_id, stage="qualified",
                           value=q.subtotal, owner_user_id=enq.owner_user_id, created_by=AG,
                           stage_history=[{"from": "new", "to": "qualified", "by": AG, "at": now().isoformat()}]))
    audit.record(db, AG, "quotation.drafted", "quotation", q.id, {"version": q.version, "hash": q.content_hash, "gaps": gaps})
    return ok(AG, ctx.capability, f"{q.id} v{q.version} drafted: {q.grand_total} INR incl. GST; {len(gaps)} gap(s)",
              {"quotation_id": q.id, "version": q.version, "grand_total": str(q.grand_total), "partial": partial},
              missing_fields=gaps, sources=[Source(kind="peer", ref=p["task_id"], data_mode=p.get("data_mode") or "live") for p in peer_sources])


@capability("SALES.SUBMIT_APPROVAL", AG, "L2", timeout_s=60)
def submit_approval(ctx: Ctx) -> Envelope:
    """OUT-SA-04: run commercial checks; open AP-DISC / AP-DEL-COMMIT first when needed, else AP-QUO-SEND."""
    db = ctx.db
    q = db.get(Quotation, ctx.input["quotation_id"])
    if not q.contact_email:
        return ok(AG, ctx.capability, "no recipient", {"quotation_id": q.id}, status="blocked", missing_fields=["contact_email"])
    if not any(ln.unit_price is not None for ln in service.lines_of(db, q.id)):
        return ok(AG, ctx.capability, "nothing priced; cannot request send approval", {"quotation_id": q.id},
                  status="blocked", missing_fields=q.gaps or ["unit_price"])
    checks = service.policy_checks(db, q)
    q.policy_flags = checks["flags"]
    if checks["blocked"]:
        notifications.notify(db, role="finance", kind="credit_hold", title=f"{checks['blocked'].replace('_', ' ').capitalize()} blocks {q.id}",
                             body="SA-BR-04: Finance override needed before send approval", link=f"/sales/quotations/{q.id}",
                             dedupe_key=f"ch|{q.id}|{q.version}")
        return ok(AG, ctx.capability, f"blocked: {checks['blocked']}", {"quotation_id": q.id, "blocked": checks["blocked"]},
                  status="blocked", next_actions=[NextAction(action="finance_override", owner="finance")])
    action = checks["needs"][0] if checks["needs"] else "AP-QUO-SEND"
    pkg = service.approval_package(db, q, action, checks)
    apr = approvals.create(db, action=action, artifact_type="quotation", artifact_id=q.id, artifact_version=q.version,
                           artifact_hash=q.content_hash, amount=q.grand_total, package=pkg, requested_by=AG,
                           requested_for_user=q.salesperson_id, workflow_id=q.workflow_id, valid_until=q.valid_until,
                           related={"enquiry_id": q.enquiry_id, "customer_id": q.customer_id})
    q.status = "pending_approval"
    q.approval_id = apr.id if action == "AP-QUO-SEND" else q.approval_id
    q.row_version += 1
    return ok(AG, ctx.capability, f"{action} {apr.id} requested ({apr.band})", {"quotation_id": q.id, "approval_id": apr.id,
              "action": action, "band": apr.band}, status="waiting_approval")


@approvals.on_decided("AP-QUO-SEND")
def _quo_decided(db, apr) -> None:
    q = db.get(Quotation, apr.artifact_id)
    if q and q.version == apr.artifact_version:
        q.status = {"approved": "approved", "rejected": "rejected", "changes_requested": "changes_requested"}.get(apr.status, q.status)
        q.approval_id = apr.id
        if apr.status == "approved":
            events.publish(db, "quotation.approved", AG, dedupe_key=f"{q.id}|{q.version}", entity=("quotation", q.id, q.version),
                           data={"approval_id": apr.id})


def _back_to_draft(db, apr) -> None:
    q = db.get(Quotation, apr.artifact_id)
    if q and apr.status != "approved":
        q.status = "changes_requested" if apr.status == "changes_requested" else "rejected"
    elif q:
        q.status = "draft"


approvals.on_decided("AP-DISC")(_back_to_draft)
approvals.on_decided("AP-DEL-COMMIT")(_back_to_draft)


@capability("SALES.SEND_QUOTATION", AG, "L3", timeout_s=60)
def send_quotation(ctx: Ctx) -> Envelope:
    """OUT-SA-05 via the execution service: one email per approved version, in the customer thread (SA-BR-05/06)."""
    db = ctx.db
    q = db.get(Quotation, ctx.input["quotation_id"])
    enq = db.get(Enquiry, q.enquiry_id)
    src = db.get(MailMessage, enq.source_message_id) if enq.source_message_id else None
    from app.platform import artifacts

    _, pdf = artifacts.read(db, q.pdf_artifact_id)
    first_name = (enq.contact_name or "").split(" ")[0] or "Sir/Madam"
    with skills.execute(db, AG, "SKL-SA-05", capability=ctx.capability, purpose="cover_email", task_id=ctx.task.id):
        partial = skills.render(db, AG, "SKL-SA-05", "partial_note.txt", {}) + "\n" if q.partial else ""
        body = skills.render(db, AG, "SKL-SA-05", "cover_email.txt", {
            "contact_first_name": first_name, "quotation_id": q.id, "version": q.version,
            "valid_until": q.valid_until.strftime("%d-%b-%Y") if q.valid_until else "the date stated in the quotation",
            "partial_note": partial})
    out = mail.OutboundMail(mailbox="sales", to=q.contact_email, subject=f"Re: {src.subject if src else 'Your enquiry'} - Quotation {q.id}",
                            body=body, thread_id=enq.thread_id, in_reply_to=src.provider_message_id if src else None,
                            attachments=[(f"{q.id}-v{q.version}.pdf", "application/pdf", pdf)])
    try:
        res = execution.execute_send(db, action_type="QUO_SEND", approval_action="AP-QUO-SEND", approval_id=q.approval_id,
                                     artifact_id=q.id, artifact_version=q.version,
                                     execution_key=f"QUO_SEND|{q.id}|{q.contact_email}|v{q.version}", out=out, agent_id=AG,
                                     capability=ctx.capability)
    except ToolError as exc:
        return fail(AG, ctx.capability, exc.code, exc.detail, retryable=exc.code == "SEND_FAILED")
    if res.duplicate:
        return ok(AG, ctx.capability, f"{q.id} v{q.version} already sent; duplicate suppressed",
                  {"quotation_id": q.id, "execution_id": res.execution.id, "duplicate": True})
    q.status, q.sent_at, q.sent_message_id = "sent", now(), res.message.provider_message_id
    enq.status = "quoted"
    opp = db.execute(select(Opportunity).where(Opportunity.enquiry_id == enq.id)).scalar_one_or_none()
    if opp:
        opp.value = q.subtotal
        if opp.stage in {"new", "qualified", "negotiation"}:
            service.set_stage(db, opp, "quoted", AG)
    qp = policies.get(db, "quotation")
    for n, off in enumerate(qp["followup_offsets_bd"]):
        kind = f"T+{off}"
        if not db.execute(select(Followup).where(Followup.quotation_id == q.id, Followup.quotation_version == q.version,
                                                 Followup.kind == kind)).first():
            db.add(Followup(id=next_id(db, "FUP"), quotation_id=q.id, quotation_version=q.version, kind=kind,
                            due_date=add_business_days(today_ist(), int(off)), owner_user_id=q.salesperson_id, created_by=AG))
    events.publish(db, "quotation.sent", AG, dedupe_key=f"{q.id}|{q.version}", entity=("quotation", q.id, q.version),
                   data={"execution_id": res.execution.id, "message_id": res.message.id, "mode": res.execution.target_mode})
    return ok(AG, ctx.capability, f"{q.id} v{q.version} sent to {q.contact_email} ({res.execution.target_mode})",
              {"quotation_id": q.id, "version": q.version, "execution_id": res.execution.id,
               "provider_message_id": res.message.provider_message_id, "mode": res.execution.target_mode})


@capability("SALES.FOLLOWUP_DRAFT", AG, "L2", timeout_s=60)
def followup_draft(ctx: Ctx) -> Envelope:
    """OUT-SA-06 follow-up draft using thread context; sending needs the salesperson (OQ-16)."""
    db = ctx.db
    f = db.get(Followup, ctx.input["followup_id"])
    q = db.get(Quotation, f.quotation_id)
    if f.status != "scheduled" or q.status != "sent":
        return ok(AG, ctx.capability, "follow-up no longer needed", {"followup_id": f.id, "status": f.status})
    enq = db.get(Enquiry, q.enquiry_id)
    name = (enq.contact_name or "").split(" ")[0] or "Sir/Madam"
    offsets = [f"T+{o}" for o in policies.get(db, "quotation")["followup_offsets_bd"]]
    tpl = "followup_final.txt" if len(offsets) > 1 and f.kind == offsets[-1] else "followup_first.txt"
    values = {"contact_first_name": name, "quotation_id": q.id,
              "sent_on": q.sent_at.astimezone().strftime("%d-%b-%Y") if q.sent_at else "earlier",
              "valid_until": q.valid_until.strftime("%d-%b-%Y") if q.valid_until else "the date stated in the quotation"}
    with skills.execute(db, AG, "SKL-SA-06", capability=ctx.capability, purpose=f"followup:{f.kind}", task_id=ctx.task.id):
        f.draft_subject = skills.render(db, AG, "SKL-SA-06", "followup_subject.txt", values).strip()
        f.draft_body = skills.render(db, AG, "SKL-SA-06", tpl, values)
    f.status = "drafted"
    notifications.notify(db, user_id=f.owner_user_id, role=None if f.owner_user_id else "sales_exec", kind="followup_due",
                         title=f"Follow-up {f.kind} due for {q.id}", link=f"/sales/followups/{f.id}", dedupe_key=f"fup|{f.id}")
    return ok(AG, ctx.capability, f"follow-up {f.id} drafted", {"followup_id": f.id, "quotation_id": q.id},
              next_actions=[NextAction(action="review_and_send", owner=f.owner_user_id)])


@capability("SALES.REPORT_PIPELINE", AG, "L4", timeout_s=60)
def report_pipeline(ctx: Ctx) -> Envelope:
    """OUT-SA-07/08 daily pipeline and pending quotations (JOB-06); with kind "summary", the P-02 §10 Daily Activity
    Summary of AG-02 (JOB-08)."""
    from app.agents.sales import reports

    if ctx.input.get("kind") == "summary":
        from app.platform import daily_summary

        art = daily_summary.produce(ctx.db, AG, actor=AG)
        return ok(AG, ctx.capability, f"daily activity summary {art.filename}", {"artifact_id": art.id})
    data = reports.pipeline(ctx.db)
    data["pending_quotes"] = reports.pending_quotes(ctx.db)
    notifications.notify(ctx.db, role="sales_head", kind="daily_summary", title=f"Sales pipeline {today_ist().isoformat()}",
                         body=f"{data['totals']['open_count']} open opportunities; {len(data['pending_quotes'])} pending quotations",
                         link="/sales/reports", dedupe_key=f"pipe|{today_ist().isoformat()}|{ctx.input.get('kind', 'daily')}")
    return ok(AG, ctx.capability, "pipeline report generated", data)


@capability("SALES.LOST_ANALYSIS", AG, "L1", timeout_s=60)
def lost_analysis(ctx: Ctx) -> Envelope:
    from app.agents.sales import reports

    with skills.execute(ctx.db, AG, "SKL-SA-08", capability=ctx.capability, purpose="lost_analysis", task_id=ctx.task.id):
        data = reports.lost_analysis(ctx.db)
    return ok(AG, ctx.capability, "lost analysis", data)


@capability("SALES.SEND_FOLLOWUP", AG, "L3", timeout_s=60)
def send_followup_deferred(ctx: Ctx) -> Envelope:
    """Scheduled resend of a follow-up that the send window deferred (P-01 §11). Runs at the window opening through
    the same send path, so the approval, the stored message and the need to send are checked again; a customer reply
    in the meantime (follow-up skipped) cancels it."""
    from app.core.errors import Conflict as ConflictError
    from app.models.platform import Approval

    db = ctx.db
    f = db.get(Followup, ctx.input["followup_id"])
    user = db.get(User, ctx.input["user_id"])
    if f is None or user is None:
        return fail(AG, ctx.capability, "NOT_FOUND", "follow-up or sender no longer exists")
    try:
        res = followups.send(db, f, user)
    except ConflictError as exc:
        apr = db.get(Approval, f.approval_id) if f.approval_id else None
        if apr is not None and apr.execution_status == "deferred":
            apr.execution_status = "cancelled"
        audit.record(db, AG, "execution.deferred_cancelled", "followup", f.id, {"reason": exc.detail, "code": exc.code})
        return ok(AG, ctx.capability, f"deferred send of {f.id} cancelled: {exc.detail}", {"followup_id": f.id, "cancelled": True})
    except ToolError as exc:
        return fail(AG, ctx.capability, exc.code, exc.detail)
    return ok(AG, ctx.capability, f"follow-up {f.id} sent after the send window opened",
              {"followup_id": f.id, "execution_id": res.execution.id, "duplicate": res.duplicate})
