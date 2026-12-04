"""WF-01 Enquiry -> Quotation -> Order (P-07 §2.2), AG-02 side. Deterministic; no LLM routing.

extract -> identify -> check_info -> avail (per line) -> supply (shortage>0, else not_applicable)
-> supply_options -> leadtime -> price -> draft (peer timeout => completed_with_gaps) -> policy
-> approval(s) -> send (execution) -> wait for order/lost -> closed
"""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy import select

from app.core.money import D
from app.models.platform import MailMessage, Task
from app.models.sales import Enquiry, EnquiryLine, Quotation
from app.platform import notifications, sla
from app.platform.runtime import PRIORITY, enqueue
from app.platform.workflow import Finish, Goto, WaitApproval, WaitEvent, WaitHuman, WaitTasks, WfCtx, define

PEER_TIMEOUT_S = 300


def _enq(c: WfCtx) -> Enquiry:
    return c.db.get(Enquiry, c.state["enquiry_id"])


def _lines(c: WfCtx) -> list[EnquiryLine]:
    return list(c.db.execute(select(EnquiryLine).where(EnquiryLine.enquiry_id == c.state["enquiry_id"]).order_by(EnquiryLine.line_no)).scalars())


def _task(c: WfCtx, cap: str, inp: dict, prio: int = PRIORITY["event"]) -> str:
    return enqueue(c.db, cap, inp, workflow_id=c.wf.id, workflow_step=c.wf.current_step, priority=prio,
                   requested_by="AG-02", deadline_s=PEER_TIMEOUT_S).id


def _record(c: WfCtx, field: str) -> None:
    """Copy peer results (or timeout gaps) from the resumed tasks onto the enquiry lines."""
    tmap = c.state.get(f"{field}_tasks", {})
    res = c.resume.get("tasks", {})
    for tid, line_no in tmap.items():
        el = next((l for l in _lines(c) if l.line_no == line_no), None)
        if el is None:
            continue
        info = res.get(tid) or {}
        r = info.get("result") or {}
        status = info.get("status")
        if status in (None, "created", "in_progress", "retry_wait"):
            status = "timeout"
        setattr(el, field, {"task_id": tid, "status": status, "data": r.get("data", {}), "data_mode": r.get("data_mode"),
                            "missing_fields": r.get("missing_fields", []), "summary": r.get("summary")})


def s_extract(c: WfCtx):
    tid = _task(c, "SALES.EXTRACT_ENQUIRY", {"enquiry_id": c.state["enquiry_id"]}, PRIORITY["inbound_mail"])
    enq = _enq(c)
    msg = c.db.get(MailMessage, enq.source_message_id) if enq and enq.source_message_id else None
    sla.start_task(c.db, c.db.get(Task, tid), start=msg.received_at if msg else None)  # WF-01 §2.4: email -> structured
    return WaitTasks([tid], "identify")


def s_identify(c: WfCtx):
    sla.start_workflow(c.db, c.wf, "quote_pack", c.state)  # WF-01 §2.4: structured enquiry -> quotation pack
    return WaitTasks([_task(c, "SALES.IDENTIFY_CUSTOMER", {"enquiry_id": c.state["enquiry_id"]})], "check_info")


def s_check_info(c: WfCtx):
    enq = _enq(c)
    usable = [l for l in _lines(c) if l.item_id and l.qty is not None]
    if not usable:
        sla.pause_workflow(c.db, c.wf, "missing information (customer-owned fields)", c.state)  # WF-01 §2.4 clock pauses
        enq.status = "needs_info"
        notifications.notify(c.db, user_id=enq.owner_user_id, role=None if enq.owner_user_id else "sales_exec",
                             kind="needs_info", title=f"{enq.id} needs information",
                             body=f"missing: {', '.join(enq.missing_fields)}", link=f"/sales/enquiries/{enq.id}",
                             dedupe_key=f"ni|{enq.id}|{enq.row_version}")
        return WaitHuman(f"enquiry.updated:{enq.id}", "check_info")
    sla.resume_workflow(c.db, c.wf, c.state)
    enq.status = "pack_building"
    return Goto("avail")


def s_avail(c: WfCtx):
    enq = _enq(c)
    tmap = {}
    for l in _lines(c):
        if l.item_id and l.qty is not None:
            tid = _task(c, "INV.CHECK_AVAILABILITY", {"item_id": l.item_id, "qty": str(l.qty), "uom": l.uom, "plant": "P1",
                                                      "need_by": enq.need_by.isoformat() if enq.need_by else None,
                                                      "demand_ref": enq.id})
            tmap[tid] = l.line_no
    c.state["availability_tasks"] = tmap
    return WaitTasks(list(tmap), "supply", timeout_s=PEER_TIMEOUT_S)


def s_supply(c: WfCtx):
    _record(c, "availability")
    enq = _enq(c)
    tmap = {}
    for l in _lines(c):
        av = (l.availability or {}).get("data", {}).get("shortage_qty")
        if av is None:
            l.supply = {"status": "unknown", "reason": "availability not available"}
            continue
        short = D(av)
        if short > 0:
            tid = _task(c, "INV.SHORTAGE_CALC", {"item_id": l.item_id, "shortage_qty": str(short), "plant": "P1",
                                                 "need_by": enq.need_by.isoformat() if enq.need_by else None, "demand_ref": enq.id})
            tmap[tid] = l.line_no
        else:
            l.supply = {"status": "not_applicable", "reason": "no shortage"}
    c.state["supply_tasks"] = tmap
    if not tmap:
        return Goto("leadtime")
    return WaitTasks(list(tmap), "supply_options", timeout_s=PEER_TIMEOUT_S)


def s_supply_options(c: WfCtx):
    _record(c, "supply")
    tmap = {}
    for l in _lines(c):
        for m in (l.supply or {}).get("data", {}).get("materials", []):
            if D(m.get("shortage_qty") or "0") > 0:
                tid = _task(c, "PRC.SUPPLY_OPTIONS", {"item_id": m["item_id"], "qty": m["shortage_qty"], "need_by": m.get("need_by")})
                tmap[tid] = l.line_no
    c.state["options_tasks"] = tmap
    if not tmap:
        return Goto("leadtime")
    return WaitTasks(list(tmap), "leadtime", timeout_s=PEER_TIMEOUT_S)


def s_leadtime(c: WfCtx):
    res = c.resume.get("tasks", {})
    for tid, line_no in c.state.get("options_tasks", {}).items():
        el = next((l for l in _lines(c) if l.line_no == line_no), None)
        info = res.get(tid) or {}
        if el is not None:
            sup = dict(el.supply or {})
            sup["materials"] = sup.get("data", {}).get("materials", [])
            sup["options"] = (info.get("result") or {}).get("data") if info.get("status") not in (None, "in_progress") else {"status": "timeout"}
            el.supply = sup
    tmap = {}
    for l in _lines(c):
        if l.item_id and l.qty is not None:
            av = l.availability or {}
            if av.get("status") not in {"completed", "completed_with_gaps"} or av.get("data", {}).get("shortage_qty") is None:
                continue  # availability unknown -> no lead time, no promised date (never invented)
            short = D(l.availability["data"]["shortage_qty"])
            mats = (l.supply or {}).get("data", {}).get("materials", [])
            mat_ready = max((m.get("need_by") for m in mats if D(m.get("shortage_qty") or "0") > 0 and m.get("need_by")), default=None)
            tid = _task(c, "PRD.LEADTIME_ESTIMATE", {"item_id": l.item_id, "qty": str(l.qty), "qty_to_make": str(short),
                                                     "material_ready": mat_ready})
            tmap[tid] = l.line_no
    c.state["leadtime_tasks"] = tmap
    return WaitTasks(list(tmap), "price", timeout_s=PEER_TIMEOUT_S) if tmap else Goto("price")


def s_price(c: WfCtx):
    _record(c, "leadtime")
    enq = _enq(c)
    tmap = {}
    for l in _lines(c):
        if l.item_id and l.qty is not None:
            tmap[_task(c, "FIN.PRICE_QUOTE", {"item_id": l.item_id, "qty": str(l.qty), "customer_id": enq.customer_id})] = l.line_no
    c.state["pricing_tasks"] = tmap
    return WaitTasks(list(tmap), "draft", timeout_s=PEER_TIMEOUT_S) if tmap else Goto("draft")


def s_draft(c: WfCtx):
    _record(c, "pricing")
    return WaitTasks([_task(c, "SALES.DRAFT_QUOTATION", {"enquiry_id": c.state["enquiry_id"]}, PRIORITY["interactive"])], "policy")


def _quotation(c: WfCtx) -> Quotation | None:
    return c.db.execute(select(Quotation).where(Quotation.enquiry_id == c.state["enquiry_id"])).scalars().first()


def s_policy(c: WfCtx):
    q = _quotation(c)
    if q is None:
        return Finish("failed", "quotation draft missing")
    c.state["quotation_id"] = q.id
    sla.complete_workflow(c.db, c.wf, c.state, "met")  # the quotation pack exists
    t = _task(c, "SALES.SUBMIT_APPROVAL", {"quotation_id": q.id}, PRIORITY["interactive"])
    c.state["policy_task"] = t
    return WaitTasks([t], "await_approval")


def s_await_approval(c: WfCtx):
    info = c.resume.get("tasks", {}).get(c.state.get("policy_task"), {}) or {}
    r = (info.get("result") or {})
    d = r.get("data", {})
    qid = c.state["quotation_id"]
    if r.get("status") == "waiting_approval" and d.get("approval_id"):
        c.state["approval_action"] = d["action"]
        return WaitApproval(d["approval_id"], "after_approval", "revise_wait")
    return WaitHuman(f"quotation.revised:{qid}", "policy")  # blocked (credit hold / nothing priced) -> human fixes


def s_after_approval(c: WfCtx):
    return Goto("send") if c.state.get("approval_action") == "AP-QUO-SEND" else Goto("policy")


def s_revise_wait(c: WfCtx):
    return WaitHuman(f"quotation.revised:{c.state['quotation_id']}", "policy")


def s_send(c: WfCtx):
    t = _task(c, "SALES.SEND_QUOTATION", {"quotation_id": c.state["quotation_id"]}, PRIORITY["execution"])
    sla.start_task(c.db, c.db.get(Task, t))  # WF-01 §2.4: send after approval
    c.state["send_task"] = t
    return WaitTasks([t], "after_send")


def s_after_send(c: WfCtx):
    info = c.resume.get("tasks", {}).get(c.state.get("send_task"), {}) or {}
    if info.get("status") != "completed":
        q = _quotation(c)
        notifications.notify(c.db, role="sales_head", kind="send_failed", title=f"Sending {q.id} failed",
                             body=str((info.get("result") or {}).get("summary")), link=f"/sales/quotations/{q.id}",
                             dedupe_key=f"sf|{q.id}|{c.state.get('send_task')}")
        return WaitHuman(f"quotation.retry_send:{q.id}", "send")
    return WaitEvent(f"opportunity.closed:{c.state['enquiry_id']}", "closed")


def s_closed(c: WfCtx):
    return Finish("completed", (c.resume.get("payload") or {}).get("stage"))


define("WF-01", "extract", {
    "extract": s_extract, "identify": s_identify, "check_info": s_check_info, "avail": s_avail, "supply": s_supply,
    "supply_options": s_supply_options, "leadtime": s_leadtime, "price": s_price, "draft": s_draft, "policy": s_policy,
    "await_approval": s_await_approval, "after_approval": s_after_approval, "revise_wait": s_revise_wait,
    "send": s_send, "after_send": s_after_send, "closed": s_closed,
})
_ = Decimal
