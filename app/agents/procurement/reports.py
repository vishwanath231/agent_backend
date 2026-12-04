"""OUT-PR-02/05/06/09/10 procurement reports."""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.procurement import service
from app.core.money import D, pct
from app.core.timeutil import aware, now, today_ist
from app.models.procurement import (
    PurchaseHistory, PurchaseOrder, Rfq, RfqSupplier, Supplier, SupplierPerformance, SupplierQuotation,
)


def pending(db: Session) -> dict:
    awaiting = []
    for rs in db.execute(select(RfqSupplier).where(RfqSupplier.status == "sent")).scalars():
        rfq = db.get(Rfq, rs.rfq_id)
        awaiting.append({"rfq_id": rfq.id, "supplier_id": rs.supplier_id, "sent_at": rs.sent_at.isoformat() if rs.sent_at else None,
                         "due_date": str(rfq.due_date), "age_days": (now() - aware(rs.sent_at)).days if rs.sent_at else None,
                         "overdue": bool(rfq.due_date and rfq.due_date < today_ist())})
    pos = []
    for po in db.execute(select(PurchaseOrder).where(PurchaseOrder.status.in_(["pending_approval", "approved", "sent", "confirmed",
                                                                                  "unconfirmed", "delayed"]))).scalars():
        pos.append({"po_id": po.id, "supplier_id": po.supplier_id, "status": po.status, "grand_total": str(po.grand_total),
                    "committed_date": str(po.committed_date) if po.committed_date else None, "eta": str(po.eta) if po.eta else None,
                    "need_by": str(po.need_by) if po.need_by else None})
    quotes = [{"supplier_quotation_id": q.id, "supplier_id": q.supplier_id, "status": q.status, "rfq_id": q.rfq_id}
              for q in db.execute(select(SupplierQuotation).where(SupplierQuotation.status.in_(["conflict", "needs_info", "parse_failed"]))).scalars()]
    return {"rfqs_awaiting": awaiting, "pos_open": pos, "quotes_needing_review": quotes, "as_of": now().isoformat()}


def supplier_performance(db: Session) -> list[dict]:
    out = []
    for s in db.execute(select(Supplier)).scalars():
        p = service.compute_performance(db, s.id)
        out.append({"supplier_id": s.id, "name": s.name, "approved": s.approved, "otd_pct": str(p.otd_pct) if p.otd_pct is not None else None,
                    "on_time": p.on_time, "due": p.due, "incidents_12m": p.incidents_12m, "open_incidents": p.open_incidents})
    return out


def price_variation(db: Session) -> list[dict]:
    """OUT-PR-05: latest PO price vs previous PO price per supplier/item; and quoted vs last PO."""
    out = []
    by = defaultdict(list)
    for ph in db.execute(select(PurchaseHistory).order_by(PurchaseHistory.po_date)).scalars():
        by[(ph.supplier_id, ph.item_id)].append(ph)
    for (sid, iid), rows in by.items():
        if len(rows) >= 2:
            a, b = rows[-2], rows[-1]
            out.append({"supplier_id": sid, "item_id": iid, "previous": str(a.unit_price), "previous_po": a.po_ref,
                        "latest": str(b.unit_price), "latest_po": b.po_ref,
                        "variation_pct": str(pct((b.unit_price - a.unit_price) / a.unit_price * 100))})
    for q in db.execute(select(SupplierQuotation).where(SupplierQuotation.unit_price.is_not(None))).scalars():
        lp = service.last_price(db, q.supplier_id, q.item_id) if q.supplier_id and q.item_id else None
        if lp:
            out.append({"supplier_id": q.supplier_id, "item_id": q.item_id, "previous": str(lp.unit_price), "previous_po": lp.po_ref,
                        "latest": str(q.unit_price), "latest_po": q.id,
                        "variation_pct": str(pct((q.unit_price - lp.unit_price) / lp.unit_price * 100))})
    return out


def expected_deliveries(db: Session) -> list[dict]:
    return [{"po_id": p.id, "supplier_id": p.supplier_id, "eta": str(p.eta or p.committed_date), "need_by": str(p.need_by),
             "late_vs_need_by": bool(p.need_by and (p.eta or p.committed_date) and (p.eta or p.committed_date) > p.need_by)}
            for p in db.execute(select(PurchaseOrder).where(PurchaseOrder.status.in_(["sent", "confirmed", "delayed"]))).scalars()]


_ = (D, Decimal, SupplierPerformance)


# ------------------------------------------------------------------ Stage 2: D-PRC tiles, aggregated in SQL (M-10)
PROCUREMENT_APPROVAL_ACTIONS = ("AP-RFQ-SEND", "AP-SUP-SELECT", "AP-PO-ISSUE", "AP-SUP-FUP-SEND")
OPEN_PO = ("pending_approval", "approved", "sent", "confirmed", "unconfirmed", "delayed")


def summary(db: Session, *, can_see_approvals: bool) -> dict:
    """Counts and totals for the procurement dashboard tiles (P-05 D-PRC), computed with SQL. None + `unavailable`
    means the figure cannot be given (permission or no SLA configured), never zero."""
    from sqlalchemy import exists, func

    from app.models.master import MaterialShortage
    from app.models.platform import Approval
    from app.models.procurement import DelayRecord, PurchaseRequisition
    from app.platform import policies

    def n(q) -> int:
        return int(db.execute(q).scalar_one())

    t = now()
    cnt = select(func.count())
    has_pr = exists().where(PurchaseRequisition.shortage_id == MaterialShortage.id)
    m: dict[str, object] = {
        "open_shortages": n(cnt.select_from(MaterialShortage).where(MaterialShortage.status == "open")),
        "shortages_without_pr": n(cnt.select_from(MaterialShortage).where(MaterialShortage.status == "open", ~has_pr)),
        "open_prs": n(cnt.select_from(PurchaseRequisition).where(PurchaseRequisition.status.not_in(["closed", "cancelled", "ordered"]))),
        "rfq_replies_outstanding": n(cnt.select_from(RfqSupplier).where(RfqSupplier.status == "sent")),
        "rfq_replies_overdue": n(cnt.select_from(RfqSupplier).join(Rfq, Rfq.id == RfqSupplier.rfq_id).where(
            RfqSupplier.status == "sent", Rfq.due_date < today_ist())),
        "quotes_to_review": n(cnt.select_from(SupplierQuotation).where(SupplierQuotation.status.in_(["needs_info", "conflict", "parse_failed", "received"]))),
        "pos_unconfirmed": n(cnt.select_from(PurchaseOrder).where(PurchaseOrder.status.in_(["sent", "unconfirmed"]))),
        "open_delays": n(cnt.select_from(DelayRecord).where(DelayRecord.status != "closed")),
        "open_po_value": str(db.execute(select(func.coalesce(func.sum(PurchaseOrder.grand_total), 0)).where(PurchaseOrder.status.in_(OPEN_PO))).scalar_one()),
    }
    unavailable: dict[str, str] = {}
    if can_see_approvals:
        m["approvals_pending"] = n(cnt.select_from(Approval).where(Approval.status == "pending", Approval.action.in_(PROCUREMENT_APPROVAL_ACTIONS)))
        if set(policies.get(db, "sla")["approval_actions"]) & set(PROCUREMENT_APPROVAL_ACTIONS):
            m["approvals_sla_overdue"] = n(cnt.select_from(Approval).where(Approval.status == "pending", Approval.action.in_(PROCUREMENT_APPROVAL_ACTIONS),
                                                                           Approval.sla_due_at < t))
        else:
            m["approvals_sla_overdue"] = None
            unavailable["approvals_sla_overdue"] = "no approval SLA is configured for procurement actions (A-S2-SLA-2)"
    else:
        m["approvals_pending"] = m["approvals_sla_overdue"] = None
        unavailable["approvals_pending"] = unavailable["approvals_sla_overdue"] = "requires approvals.read"
    return {"metrics": m, "unavailable": unavailable, "scope": "all", "as_of": t.isoformat()}
