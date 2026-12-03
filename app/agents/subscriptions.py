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
    """OQ-12: confirmed order turns provisional material demand into confirmed demand; unlocks selection/PO."""
    ref = ev.data.get("enquiry_id")
    n = 0
    for s in db.execute(select(MaterialShortage).where(MaterialShortage.demand_ref == ref)).scalars():
        s.demand_status = "confirmed"
        n += 1
    for pr in db.execute(select(PurchaseRequisition).where(PurchaseRequisition.demand_ref == ref)).scalars():
        pr.demand_status = "confirmed"
    for req in db.execute(select(ProcurementRequirement).where(ProcurementRequirement.demand_ref == ref)).scalars():
        req.demand_type = "confirmed"
        notifications.notify(db, role="purchase_manager", kind="demand_confirmed", title=f"{pr.id}: demand confirmed by {ev.data.get('sales_order')}",
                             link=f"/procurement/requisitions/{pr.id}", dedupe_key=f"dc|{pr.id}")
    audit.record(db, "system", "demand.confirmed", "enquiry", ref, {"shortages": n, "sales_order": ev.data.get("sales_order")})
    workflow.signal(db, f"demand.confirmed:{ref}", ev.data)


@subscribe("grn.posted")
def grn_closes_po(db: Session, ev: Event) -> None:
    po = db.get(PurchaseOrder, ev.data.get("po_id"))
    if po:
        po.status = "received"
        workflow.signal(db, f"po.closed:{po.id}", ev.data)
