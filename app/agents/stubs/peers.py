"""Peer stubs for AG-03 Inventory, AG-05 Production, AG-08 Finance (P-03 §8 stub policy).

They implement the documented capability contracts and formulas over development data and
label every result data_mode="simulated" (IN-BR-08). They cannot reach external systems.
"""
from __future__ import annotations

import math
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ToolError
from app.core.money import D, money, pct, unit_price
from app.core.timeutil import add_business_days, now, today_ist
from app.models.master import BomLine, Item, MaterialShortage, PriceListEntry, Routing, StockBalance
from app.models.procurement import PurchaseHistory, PurchaseOrder, PoLine
from app.platform import events, policies
from app.platform.envelope import Envelope, Source, ok
from app.platform.ids import next_id
from app.platform.runtime import Ctx, capability

SIM = "simulated"
DISPATCH_BUFFER_BD = 5  # PROPOSED: QC/packing/dispatch/transit buffer; reconciles Ch 13 (FG 30-Dec -> RM need-by 18-Dec, finish 24-Dec)


def _peer_fault(db: Session, cap: str) -> None:
    fi = policies.get(db, "fault_injection")
    if cap in fi.get("peer_unavailable", []):
        raise ToolError(f"{cap} unavailable (fault injection)", code="PEER_UNAVAILABLE", extra={"retryable": False})


def _d(v) -> date | None:
    return date.fromisoformat(v) if isinstance(v, str) and v else v


def availability(db: Session, item_id: str, required: Decimal, plant: str, need_by: date | None) -> dict:
    """IN formula: available = on_hand - reserved - blocked - rejected;
    shortage = max(0, required - available - incoming_within_need_by) where incoming = confirmed POs only (OQ-24)."""
    sb = db.execute(select(StockBalance).where(StockBalance.item_id == item_id, StockBalance.plant == plant)).scalar_one_or_none()
    on_hand = sb.on_hand if sb else Decimal(0)
    reserved = sb.reserved if sb else Decimal(0)
    blocked = sb.blocked if sb else Decimal(0)
    rejected = sb.rejected if sb else Decimal(0)
    available = on_hand - reserved - blocked - rejected
    incoming = Decimal(0)
    q = (select(PoLine.qty, PurchaseOrder.eta, PurchaseOrder.committed_date)
         .join(PurchaseOrder, PurchaseOrder.id == PoLine.po_id)
         .where(PoLine.item_id == item_id, PurchaseOrder.status.in_(["confirmed"])))
    for qty, eta, committed in db.execute(q):
        arrive = eta or committed
        if need_by is None or (arrive and arrive <= need_by):
            incoming += qty
    shortage = max(Decimal(0), required - available - incoming)
    return {"item_id": item_id, "plant": plant, "on_hand": str(on_hand), "reserved": str(reserved),
            "blocked": str(blocked), "rejected": str(rejected), "available": str(available),
            "incoming_within_need_by": str(incoming), "required": str(required), "shortage_qty": str(shortage),
            "need_by": need_by.isoformat() if need_by else None,
            "formula": "available = on_hand - reserved - blocked - rejected; shortage = max(0, required - available - incoming_confirmed_by_need_by)"}


@capability("INV.CHECK_AVAILABILITY", "AG-03", "L4", timeout_s=30)
def check_availability(ctx: Ctx) -> Envelope:
    """AG-03 stub: stock position and shortage for one item (AG-02 §9.1 contract)."""
    _peer_fault(ctx.db, "INV.CHECK_AVAILABILITY")
    i = ctx.input
    item = ctx.db.get(Item, i.get("item_id") or "")
    if item is None:
        return ok("AG-03", ctx.capability, "item not identified; availability not checked", {},
                  status="completed_with_gaps", missing_fields=["item_id"], data_mode=SIM)
    if i.get("qty") is None:
        return ok("AG-03", ctx.capability, "quantity missing; availability not checked", {"item_id": item.id},
                  status="completed_with_gaps", missing_fields=["qty"], data_mode=SIM)
    a = availability(ctx.db, item.id, D(i["qty"]), i.get("plant", "P1"), _d(i.get("need_by")))
    a["uom"] = item.uom
    a["as_of"] = now().isoformat()
    return ok("AG-03", ctx.capability, f"{item.id}: available {a['available']} {item.uom}, shortage {a['shortage_qty']}",
              a, data_mode=SIM, as_of=a["as_of"],
              sources=[Source(kind="erp", ref=f"stock_balances:{item.id}@{a['plant']}", data_mode=SIM)])


@capability("INV.SHORTAGE_CALC", "AG-03", "L4", timeout_s=30)
def shortage_calc(ctx: Ctx) -> Envelope:
    """AG-03 stub: explode an FG shortage through the BOM, check RM stock, raise shortage.identified (IN-BR-06/07)."""
    _peer_fault(ctx.db, "INV.SHORTAGE_CALC")
    db, i = ctx.db, ctx.input
    fg = db.get(Item, i["item_id"])
    fg_short = D(i["shortage_qty"])
    plant = i.get("plant", "P1")
    demand_ref = i.get("demand_ref")
    fg_need_by = _d(i.get("need_by"))
    # Stub-internal: AG-03 stub reads the AG-05 stub's routing to back-schedule the material need-by.
    production_bd = production_days(db, fg.id, fg_short)
    rm_need_by = add_business_days(fg_need_by, -(production_bd + DISPATCH_BUFFER_BD)) if fg_need_by else None
    raised = []
    for bl in db.execute(select(BomLine).where(BomLine.parent_item_id == fg.id)).scalars():
        req = (fg_short * bl.usage_per_unit * (1 + bl.scrap_pct / 100)).quantize(Decimal("0.001"))
        rm = db.get(Item, bl.component_item_id)
        a = availability(db, rm.id, req, plant, rm_need_by)
        short = D(a["shortage_qty"])
        calc = {"fg_item": fg.id, "fg_shortage": str(fg_short), "usage_per_unit": str(bl.usage_per_unit),
                "scrap_pct": str(bl.scrap_pct), "rm_required": str(req),
                "formula": "rm_required = fg_shortage x usage x (1 + scrap%)", **{f"rm_{k}": v for k, v in a.items() if k != "formula"}}
        if short <= 0:
            raised.append({"item_id": rm.id, "shortage_qty": "0", "calculation": calc})
            continue
        # IN-BR-06: one open shortage per item+plant+demand (and per need-by day).
        dkey = f"{rm.id}|{plant}|{demand_ref}|{rm_need_by}"
        sht = db.execute(select(MaterialShortage).where(MaterialShortage.dedupe_key == dkey)).scalar_one_or_none()
        if sht is None:
            sht = MaterialShortage(id=next_id(db, "SHT"), item_id=rm.id, plant=plant, required_qty=req,
                                   available_qty=D(a["available"]), incoming_qty=D(a["incoming_within_need_by"]),
                                   shortage_qty=short, uom=rm.uom, need_by=rm_need_by, demand_ref=demand_ref,
                                   demand_status="provisional", reason=f"BOM requirement for {fg.id} shortage {fg_short}",
                                   calculation=calc, dedupe_key=dkey, created_by="AG-03")
            db.add(sht)
            db.flush()
        events.publish(db, "shortage.identified", "AG-03", dedupe_key=f"{rm.id}|{plant}|{demand_ref}",
                       entity=("material_shortage", sht.id, None), data_mode=SIM, workflow_id=ctx.task.workflow_id,
                       data={"shortage_id": sht.id, "item_id": rm.id, "qty": str(short), "uom": rm.uom,
                             "need_by": rm_need_by.isoformat() if rm_need_by else None, "plant": plant,
                             "demand_ref": demand_ref, "reason": sht.reason, "calculation": calc})
        raised.append({"shortage_id": sht.id, "item_id": rm.id, "shortage_qty": str(short), "uom": rm.uom,
                       "need_by": rm_need_by.isoformat() if rm_need_by else None, "calculation": calc})
    return ok("AG-03", ctx.capability, f"{len([r for r in raised if r.get('shortage_id')])} material shortage(s) raised",
              {"materials": raised, "rm_need_by": rm_need_by.isoformat() if rm_need_by else None}, data_mode=SIM)


def production_days(db: Session, item_id: str, qty_to_make: Decimal) -> int:
    r = db.get(Routing, item_id)
    if r is None or qty_to_make <= 0:
        return 0
    return r.setup_days + r.queue_days + math.ceil(qty_to_make / r.capacity_per_day)


@capability("PRD.LEADTIME_ESTIMATE", "AG-05", "L1", timeout_s=30)
def leadtime_estimate(ctx: Ctx) -> Envelope:
    """AG-05 stub: earliest_finish = max(promised_from, material_ready) + setup + queue + ceil(qty/capacity) business days."""
    _peer_fault(ctx.db, "PRD.LEADTIME_ESTIMATE")
    db, i = ctx.db, ctx.input
    r = db.get(Routing, i.get("item_id") or "")
    if r is None:
        return ok("AG-05", ctx.capability, "no routing for item; lead time unknown", {}, status="completed_with_gaps",
                  missing_fields=["routing"], data_mode=SIM)
    qty_make = D(i.get("qty_to_make", i.get("qty", 0)))
    start = _d(i.get("promised_from")) or today_ist()
    constraints = []
    mat = _d(i.get("material_ready"))
    if mat and mat > start:
        start = mat
        constraints.append({"type": "material", "detail": f"material assumed available by {mat.isoformat()}"})
    days = production_days(db, r.item_id, qty_make)
    finish = add_business_days(start, days) if days else start
    if qty_make <= 0:
        constraints.append({"type": "stock", "detail": "full quantity available from stock"})
    conf = Decimal("0.80") if mat else Decimal("0.90")
    return ok("AG-05", ctx.capability, f"earliest finish {finish.isoformat()}",
              {"item_id": r.item_id, "qty_to_make": str(qty_make), "production_bd": days, "start": start.isoformat(),
               "earliest_finish": finish.isoformat(), "constraints": constraints,
               "formula": "start + setup_days + queue_days + ceil(qty/capacity_per_day) business days (Mon-Sat)"},
              confidence=conf, data_mode=SIM)


def last_purchase_price(db: Session, item_id: str) -> PurchaseHistory | None:
    return db.execute(select(PurchaseHistory).where(PurchaseHistory.item_id == item_id)
                      .order_by(PurchaseHistory.po_date.desc()).limit(1)).scalar_one_or_none()


@capability("FIN.PRICE_QUOTE", "AG-08", "L1", timeout_s=30)
def price_quote(ctx: Ctx) -> Envelope:
    """AG-08 stub: cost sheet (material at last PO price + routing costs) and price-list price with margin check."""
    _peer_fault(ctx.db, "FIN.PRICE_QUOTE")
    db, i = ctx.db, ctx.input
    item = db.get(Item, i.get("item_id") or "")
    r = db.get(Routing, i.get("item_id") or "")
    if item is None or r is None:
        return ok("AG-08", ctx.capability, "no cost basis for item", {}, status="completed_with_gaps",
                  missing_fields=["cost_basis"], data_mode=SIM)
    lines, gaps, srcs = [], [], []
    material = Decimal(0)
    for bl in db.execute(select(BomLine).where(BomLine.parent_item_id == item.id)).scalars():
        ph = last_purchase_price(db, bl.component_item_id)
        basis = r.material_cost_basis_qty or bl.usage_per_unit * (1 + bl.scrap_pct / 100)
        if ph is None:
            gaps.append(f"no purchase price for {bl.component_item_id}")
            continue
        amt = money(basis * ph.unit_price)
        material += amt
        lines.append({"component": bl.component_item_id, "qty": str(basis), "rate": str(ph.unit_price), "amount": str(amt),
                      "rate_source": f"{ph.po_ref} {ph.po_date.isoformat()}"})
        srcs.append(Source(kind="erp", ref=f"purchase_history:{ph.po_ref}", data_mode=SIM))
    cost = money(material + r.machine_cost_per_unit + r.labour_cost_per_unit + r.overhead_per_unit)
    pl = db.execute(select(PriceListEntry).where(PriceListEntry.item_id == item.id,
                                                 (PriceListEntry.customer_id == i.get("customer_id")) | PriceListEntry.customer_id.is_(None))
                    .order_by(PriceListEntry.customer_id.desc().nulls_last(), PriceListEntry.valid_from.desc())).scalars().first()
    qpol = policies.get(db, "quotation")
    min_margin = D(qpol["min_margin_pct"])
    if pl:
        price = unit_price(pl.unit_price)
        price_source = f"price_list#{pl.id}"
    else:
        price = unit_price(cost / (1 - min_margin / 100))
        price_source = "cost-plus at policy margin (no price list entry)"
    margin = pct((price - cost) / price * 100) if price else Decimal(0)
    cs_id = next_id(db, "CS")
    data = {"cost_sheet_id": cs_id, "item_id": item.id, "qty": i.get("qty"),
            "cost_lines": lines + [{"component": "machine", "amount": str(r.machine_cost_per_unit)},
                                   {"component": "labour", "amount": str(r.labour_cost_per_unit)},
                                   {"component": "overhead", "amount": str(r.overhead_per_unit)}],
            "cost_total": str(cost), "suggested_price": str(price), "price_source": price_source,
            "margin_pct": str(margin), "min_margin_pct": str(min_margin), "policy_ok": margin >= min_margin,
            "currency": "INR"}
    return ok("AG-08", ctx.capability, f"cost {cost}, price {price}, margin {margin}%", data,
              missing_fields=gaps, data_mode=SIM, sources=srcs)
