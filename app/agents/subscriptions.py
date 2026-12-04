"""Event subscriptions: the only coupling between agents (P-01 §2: no direct agent-to-agent calls)."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.master import MaterialShortage
from app.models.platform import Event
from app.models.procurement import ProcurementRequirement, PurchaseOrder, PurchaseRequisition
from app.platform import audit, notifications, workflow
from app.platform.events import subscribe
from app.platform.runtime import PRIORITY, enqueue


@subscribe("mail.received")
def route_mail(db: Session, ev: Event) -> None:
    cap = "SALES.MONITOR_MAIL" if ev.data.get("mailbox") == "sales" else "PRC.MONITOR_MAIL"
    enqueue(db, cap, {"message_id": ev.data["message_id"]}, priority=PRIORITY["inbound_mail"],
            idempotency_key=f"mail|{ev.data['message_id']}", requested_by="platform")


@subscribe("shortage.identified")
def shortage_to_procurement(db: Session, ev: Event) -> None:
    """AG-03 -> AG-04 contract: PRC.HANDLE_PR with item, qty, need_by, reason, calculation (AG-03 §9)."""
    enqueue(db, "PRC.HANDLE_PR", {**ev.data, "source": "shortage", "requested_by": ev.producer}, priority=PRIORITY["event"],
            idempotency_key=f"handle_pr|{ev.dedupe_key}", requested_by=ev.producer)


@subscribe("order.confirmed")
def confirm_demand(db: Session, ev: Event) -> None:
    """OQ-12: confirmed order turns provisional material demand into confirmed demand; unlocks selection/PO.

    Only rows whose demand_ref is this enquiry change, and only from 'provisional' (a cancelled demand stays cancelled).
    One notification per PR, raised from the PR itself, so a PR can never be linked to another order's confirmation.
    Safe to run again (redelivery after a failed dispatch): already-confirmed rows are left alone and notifications dedupe.
    """
    ref = ev.data.get("enquiry_id")
    if not ref:
        audit.record(db, "system", "demand.confirm_skipped", "event", ev.id, {"reason": "order.confirmed without enquiry_id"})
        return
    sales_order = ev.data.get("sales_order")
    shortages = [s for s in db.execute(select(MaterialShortage).where(MaterialShortage.demand_ref == ref)).scalars()
                 if s.demand_status == "provisional"]
    for s in shortages:
        s.demand_status = "confirmed"
    prs = [pr for pr in db.execute(select(PurchaseRequisition).where(PurchaseRequisition.demand_ref == ref)
                                   .order_by(PurchaseRequisition.id)).scalars() if pr.demand_status == "provisional"]
    for pr in prs:
        pr.demand_status = "confirmed"
        notifications.notify(db, role="purchase_manager", kind="demand_confirmed",
                             title=f"{pr.id}: demand confirmed by {sales_order or ref}",
                             link=f"/procurement/requisitions/{pr.id}", dedupe_key=f"dc|{pr.id}")
    reqs = [r for r in db.execute(select(ProcurementRequirement).where(ProcurementRequirement.demand_ref == ref)).scalars()
            if r.demand_type == "provisional"]
    for req in reqs:
        req.demand_type = "confirmed"
    if shortages or prs or reqs:
        audit.record(db, "system", "demand.confirmed", "enquiry", ref,
                     {"shortages": [s.id for s in shortages], "prs": [p.id for p in prs], "requirements": [r.id for r in reqs],
                      "sales_order": sales_order})
    workflow.signal(db, f"demand.confirmed:{ref}", ev.data)


@subscribe("grn.posted")
def grn_closes_po(db: Session, ev: Event) -> None:
    po = db.get(PurchaseOrder, ev.data.get("po_id"))
    if po:
        po.status = "received"
        workflow.signal(db, f"po.closed:{po.id}", ev.data)
