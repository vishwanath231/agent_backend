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
