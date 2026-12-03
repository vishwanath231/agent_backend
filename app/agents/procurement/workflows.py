"""WF-02 Material shortage -> purchase order (P-07 §3) and WF-04 supplier delay (P-07 §5), AG-04 side."""
from __future__ import annotations

from datetime import datetime, time, timezone

from sqlalchemy import select

from app.core.timeutil import now
from app.models.procurement import Comparison, PurchaseOrder, PurchaseRequisition, Rfq
from app.platform import notifications
from app.platform.runtime import PRIORITY, enqueue
from app.platform.workflow import Finish, Goto, WaitApproval, WaitEvent, WaitHuman, WaitTasks, WfCtx, define


def _t(c: WfCtx, cap: str, inp: dict, prio: int = PRIORITY["event"]) -> str:
    return enqueue(c.db, cap, inp, workflow_id=c.wf.id, workflow_step=c.wf.current_step, priority=prio, requested_by="AG-04").id


def _result(c: WfCtx, key: str) -> dict:
    info = c.resume.get("tasks", {}).get(c.state.get(key), {}) or {}
    return {"status": info.get("status"), **((info.get("result") or {}))}


def s_suppliers(c: WfCtx):
    pr = c.db.get(PurchaseRequisition, c.state["pr_id"])
    from app.agents.procurement.service import pr_line

    ln = pr_line(c.db, pr.id)
    c.state["lookup_task"] = _t(c, "PRC.SUPPLIER_LOOKUP", {"item_id": ln.item_id, "need_by": str(ln.need_by) if ln.need_by else None})
    return WaitTasks([c.state["lookup_task"]], "rfq_draft")


def s_rfq_draft(c: WfCtx):
    c.state["rfq_task"] = _t(c, "PRC.DRAFT_RFQ", {"pr_id": c.state["pr_id"]}, PRIORITY["interactive"])
    return WaitTasks([c.state["rfq_task"]], "rfq_confirm")


def s_rfq_confirm(c: WfCtx):
    r = _result(c, "rfq_task")
    rfq_id = (r.get("data") or {}).get("rfq_id") or c.state.get("rfq_id")
    c.state["rfq_id"] = rfq_id
    rfq = c.db.get(Rfq, rfq_id)
    rfq.workflow_id = c.wf.id
    # Human confirms the supplier list and submits (API-36), which opens AP-RFQ-SEND and signals us with the approval id.
    return WaitHuman(f"rfq.submitted:{rfq_id}", "rfq_approval")


def s_rfq_approval(c: WfCtx):
    apr = (c.resume.get("payload") or {}).get("approval_id") or c.db.get(Rfq, c.state["rfq_id"]).approval_id
    return WaitApproval(apr, "rfq_send", "rfq_confirm")


def s_rfq_send(c: WfCtx):
    c.state["send_task"] = _t(c, "PRC.SEND_RFQ", {"rfq_id": c.state["rfq_id"]}, PRIORITY["execution"])
    return WaitTasks([c.state["send_task"]], "collect")


def s_collect(c: WfCtx):
    r = _result(c, "send_task")
    rfq = c.db.get(Rfq, c.state["rfq_id"])
    if r.get("status") not in ("completed", "completed_with_gaps"):
        notifications.notify(c.db, role="purchase_manager", kind="send_failed", title=f"RFQ {rfq.id} send failed",
                             body=str(r.get("summary")), link=f"/procurement/rfqs/{rfq.id}", dedupe_key=f"rfqsf|{rfq.id}|{c.state['send_task']}")
        return WaitHuman(f"rfq.retry_send:{rfq.id}", "rfq_send")
    pr = c.db.get(PurchaseRequisition, c.state["pr_id"])
    pr.status = "rfq_open"
    due_end = datetime.combine(rfq.due_date, time(23, 59), tzinfo=timezone.utc) if rfq.due_date else None
    timeout = max(60, int((due_end - now()).total_seconds())) if due_end else None
    return WaitEvent(f"rfq.quotes_complete:{rfq.id}", "compare", timeout_s=timeout)


def s_compare(c: WfCtx):
    pr = c.db.get(PurchaseRequisition, c.state["pr_id"])
    pr.status = "quotes_in"
    c.state["compare_task"] = _t(c, "PRC.COMPARE", {"rfq_id": c.state["rfq_id"]}, PRIORITY["interactive"])
    return WaitTasks([c.state["compare_task"]], "selection")


def s_selection(c: WfCtx):
    r = _result(c, "compare_task")
    if r.get("data", {}).get("comparison_id"):
        c.state["comparison_id"] = r["data"]["comparison_id"]
    # Human selects via API-40 (blocked 409 while demand is provisional, OQ-12); that opens AP-SUP-SELECT and signals.
    return WaitHuman(f"comparison.selected:{c.state['comparison_id']}", "selection_approval")


def s_selection_approval(c: WfCtx):
    apr = (c.resume.get("payload") or {}).get("approval_id") or c.db.get(Comparison, c.state["comparison_id"]).selection_approval_id
    return WaitApproval(apr, "po_draft", "selection")


def s_po_draft(c: WfCtx):
    pr = c.db.get(PurchaseRequisition, c.state["pr_id"])
    pr.status = "selected"
    c.state["po_task"] = _t(c, "PRC.DRAFT_PO", {"comparison_id": c.state["comparison_id"]}, PRIORITY["interactive"])
    return WaitTasks([c.state["po_task"]], "po_approval")


def s_po_approval(c: WfCtx):
    r = _result(c, "po_task")
    d = r.get("data") or {}
    if not d.get("approval_id"):
        po = c.db.execute(select(PurchaseOrder).where(PurchaseOrder.comparison_id == c.state["comparison_id"])).scalars().first()
        if po is None:
            return Finish("failed", f"PO draft failed: {r.get('summary')}")
        d = {"po_id": po.id, "approval_id": po.approval_id}
    c.state["po_id"] = d["po_id"]
    return WaitApproval(d["approval_id"], "po_send", "po_revise")


def s_po_revise(c: WfCtx):
    return WaitHuman(f"po.revised:{c.state['po_id']}", "po_approval_again")


def s_po_approval_again(c: WfCtx):
    po = c.db.get(PurchaseOrder, c.state["po_id"])
    return WaitApproval(po.approval_id, "po_send", "po_revise")


def s_po_send(c: WfCtx):
    c.state["po_send_task"] = _t(c, "PRC.SEND_PO", {"po_id": c.state["po_id"]}, PRIORITY["execution"])
    return WaitTasks([c.state["po_send_task"]], "track")


def s_track(c: WfCtx):
    r = _result(c, "po_send_task")
    if r.get("status") != "completed":
        notifications.notify(c.db, role="purchase_manager", kind="send_failed", title=f"PO {c.state['po_id']} send failed",
                             body=str(r.get("summary")), link=f"/procurement/purchase-orders/{c.state['po_id']}",
                             dedupe_key=f"posf|{c.state['po_id']}|{c.state['po_send_task']}")
        return WaitHuman(f"po.retry_send:{c.state['po_id']}", "po_send")
    return WaitEvent(f"po.closed:{c.state['po_id']}", "done")


def s_done(c: WfCtx):
    pr = c.db.get(PurchaseRequisition, c.state["pr_id"])
    pr.status = "closed"
    return Finish("completed", "GRN posted / PO closed")


define("WF-02", "suppliers", {
    "suppliers": s_suppliers, "rfq_draft": s_rfq_draft, "rfq_confirm": s_rfq_confirm, "rfq_approval": s_rfq_approval,
    "rfq_send": s_rfq_send, "collect": s_collect, "compare": s_compare, "selection": s_selection,
    "selection_approval": s_selection_approval, "po_draft": s_po_draft, "po_approval": s_po_approval, "po_revise": s_po_revise,
    "po_approval_again": s_po_approval_again, "po_send": s_po_send, "track": s_track, "done": s_done,
})


# ------------------------------------------------------------------ WF-04
def d_pack(c: WfCtx):
    c.state["pack_task"] = _t(c, "PRC.DELAY_MANAGE", {"delay_id": c.state["delay_id"]}, PRIORITY["interactive"])
    return WaitTasks([c.state["pack_task"]], "monitor")


def d_monitor(c: WfCtx):
    return WaitEvent(f"po.closed:{c.state['po_id']}", "d_done")


def d_done(c: WfCtx):
    from app.models.procurement import DelayRecord

    dr = c.db.get(DelayRecord, c.state["delay_id"])
    dr.status = "closed"
    return Finish("completed", "material received")


define("WF-04", "pack", {"pack": d_pack, "monitor": d_monitor, "d_done": d_done})
_ = Goto
