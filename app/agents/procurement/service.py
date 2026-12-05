"""AG-04 deterministic services: PR sizing, supplier lookup/performance (SVC-18 inputs), landed cost & FX
(SVC-16), footing (SVC-17), scoring (SVC-18), comparison, PO drafting, artifact hashers."""
from __future__ import annotations

import math
import re
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.platform import masterdata as md
from app.core.money import D, money, pct, unit_price
from app.core.timeutil import now, today_ist
from app.models.master import FxRate, Item
from app.models.procurement import (
    Comparison, ComparisonRow, PoLine, PurchaseHistory, PurchaseOrder, PurchaseRequisition, PrLine, QualityIncident, Rfq,
    RfqSupplier, Supplier, SupplierItem, SupplierPerformance, SupplierQuotation,
)
from app.platform import approvals, policies

# ------------------------------------------------------------------ PR sizing (IN-BR-07 calculation shown)


def pr_quantity(shortage: Decimal, moq: Decimal | None, lot: Decimal | None) -> tuple[Decimal, dict]:
    q = max(shortage, moq or Decimal(0))
    if lot and lot > 0:
        q = Decimal(math.ceil(q / lot)) * lot
    return q, {"shortage": str(shortage), "moq": str(moq) if moq else None, "lot_size": str(lot) if lot else None,
               "formula": "qty = roundup_to_lot(max(shortage, MOQ))", "pr_qty": str(q)}


def sourcing_terms(db: Session, item_id: str) -> tuple[Decimal | None, Decimal | None]:
    """MOQ/lot from approved supplier-item records (smallest MOQ among approved suppliers)."""
    rows = db.execute(select(SupplierItem).join(Supplier, Supplier.id == SupplierItem.supplier_id)
                      .where(SupplierItem.item_id == item_id, Supplier.approved.is_(True), SupplierItem.approved_for_item.is_(True),
                             *md.where_usable(SupplierItem), *md.where_usable(Supplier))).scalars().all()
    if not rows:
        return None, None
    best = min(rows, key=lambda r: r.moq or Decimal(0))
    return best.moq, best.lot_size


# ------------------------------------------------------------------ supplier performance (JOB-11)


def compute_performance(db: Session, supplier_id: str) -> SupplierPerformance:
    """OTD 12m = received on/before due / due in last 12 months (AS-10); incidents 12m from quality data."""
    since = today_ist() - timedelta(days=365)
    due = on_time = 0
    for ph in db.execute(select(PurchaseHistory).where(PurchaseHistory.supplier_id == supplier_id,
                                                       PurchaseHistory.due_date.is_not(None), *md.where_usable(PurchaseHistory))).scalars():
        if since <= ph.due_date <= today_ist():
            due += 1
            if ph.received_date and ph.received_date <= ph.due_date:
                on_time += 1
    inc = db.execute(select(QualityIncident).where(QualityIncident.supplier_id == supplier_id,
                                                   QualityIncident.incident_date >= since, *md.where_usable(QualityIncident))).scalars().all()
    perf = db.get(SupplierPerformance, supplier_id) or SupplierPerformance(supplier_id=supplier_id)
    perf.due, perf.on_time = due, on_time
    perf.otd_pct = pct(Decimal(on_time) * 100 / due) if due else None
    perf.incidents_12m = len(inc)
    perf.open_incidents = sum(1 for i in inc if i.status != "closed")
    perf.computed_at = now()
    db.merge(perf)
    db.flush()
    return perf


def last_price(db: Session, supplier_id: str, item_id: str) -> PurchaseHistory | None:
    return db.execute(select(PurchaseHistory).where(PurchaseHistory.supplier_id == supplier_id, PurchaseHistory.item_id == item_id,
                                                    *md.where_usable(PurchaseHistory))
                      .order_by(PurchaseHistory.po_date.desc()).limit(1)).scalar_one_or_none()


def supplier_lookup(db: Session, item_id: str, need_by: date | None = None) -> dict[str, Any]:
    """OUT-PR-01 approved supplier list per item with last price, lead time, OTD, incidents and risk flags."""
    pol = policies.get(db, "procurement")
    rows = []
    for si in db.execute(select(SupplierItem).where(SupplierItem.item_id == item_id, *md.where_usable(SupplierItem))).scalars():
        s = db.get(Supplier, si.supplier_id)
        if not md.usable(s):
            continue
        perf = compute_performance(db, s.id)
        lp = last_price(db, s.id, item_id)
        flags = []
        if lp and (today_ist() - lp.po_date).days > int(pol["price_stale_days"]):
            flags.append("price_stale")
        if perf.otd_pct is not None and perf.otd_pct < D(pol["otd_alert_pct"]):
            flags.append("otd_below_85")
        if perf.open_incidents:
            flags.append("open_quality_incident")
        if need_by and si.lead_time_days and today_ist() + timedelta(days=si.lead_time_days) > need_by:
            flags.append("lead_time_exceeds_need_by")
        rows.append({"supplier_id": s.id, "name": s.name, "approved": bool(s.approved and si.approved_for_item),
                     "lead_time_days": si.lead_time_days, "moq": str(si.moq) if si.moq else None,
                     "lot_size": str(si.lot_size) if si.lot_size else None,
                     "last_price": str(lp.unit_price) if lp else None, "last_po": lp.po_ref if lp else None,
                     "last_po_date": lp.po_date.isoformat() if lp else None,
                     "otd_pct": str(perf.otd_pct) if perf.otd_pct is not None else None,
                     "otd_basis": f"{perf.on_time}/{perf.due}", "incidents_12m": perf.incidents_12m, "risk_flags": flags})
    approved = [r for r in rows if r["approved"]]
    list_flags = []
    if not approved:
        list_flags.append("no_approved_supplier")
    elif len(approved) == 1:
        list_flags.append("single_source")
    return {"item_id": item_id, "suppliers": sorted(rows, key=lambda r: (not r["approved"], r["supplier_id"])),
            "list_flags": list_flags, "as_of": now().isoformat()}


# ------------------------------------------------------------------ SVC-16 landed cost / FX, SVC-17 footing


def fx_rate(db: Session, currency: str, on: date) -> FxRate | None:
    fx = db.execute(select(FxRate).where(FxRate.currency == currency, FxRate.rate_date <= on, *md.where_usable(FxRate))
                    .order_by(FxRate.rate_date.desc()).limit(1)).scalar_one_or_none()
    if fx is not None and md.standalone() and (on - fx.rate_date).days > int(md.limits(db)["fx_max_age_days"]):
        return None  # stale rate: a gap for a person (PR-BR-05), never an old rate silently
    return fx


def landed(db: Session, sq: SupplierQuotation) -> tuple[Decimal | None, dict, list[str]]:
    """PR-BR-04: landed/unit = (qty x price + freight + other) / qty, GST excluded as recoverable (AS-19).
    PR-BR-05: non-INR converted only with a dated rate, else gap."""
    gaps = []
    if sq.unit_price is None or sq.qty in (None, 0):
        return None, {}, ["unit_price/qty"]
    rate = Decimal(1)
    fx = None
    cur = (sq.currency or "INR").upper()
    if cur != "INR":
        fx = fx_rate(db, cur, today_ist())
        if fx is None:
            return None, {"currency": cur}, [f"no dated FX rate for {cur} (PR-BR-05)"]
        rate = fx.rate_to_inr
    goods = sq.qty * sq.unit_price * rate
    freight = (sq.freight or 0) * rate
    other = (sq.other_charges or 0) * rate
    lc = unit_price((goods + freight + other) / sq.qty)
    comps = {"goods": str(money(goods)), "freight": str(money(freight)), "other_charges": str(money(other)),
             "gst_excluded_recoverable": str(money((sq.tax_amount or 0) * rate)), "qty": str(sq.qty),
             "landed_per_unit": str(money(lc)), "currency": "INR",
             "fx": {"currency": cur, "rate": str(fx.rate_to_inr), "date": fx.rate_date.isoformat(), "source": fx.source} if fx else None,
             "formula": "(qty x unit price + freight + other charges) / qty; GST excluded (AS-19)"}
    return money(lc), comps, gaps


def footing(db: Session, sq: SupplierQuotation) -> list[dict]:
    """PR-BR-09: qty x price + freight + other + tax must equal stated total within tolerance."""
    if None in (sq.qty, sq.unit_price, sq.total):
        return []
    tol = D(policies.get(db, "procurement")["footing_tolerance_inr"])
    computed = money(sq.qty * sq.unit_price + (sq.freight or 0) + (sq.other_charges or 0) + (sq.tax_amount or 0))
    if abs(computed - sq.total) > tol:
        return [{"field": "total", "values": [str(sq.total), str(computed)],
                 "note": f"stated total does not foot (computed {computed}); human review required (PR-BR-09)"}]
    return []


# ------------------------------------------------------------------ SVC-18 scoring


def score_row(weights: dict, *, landed_unit: Decimal, lowest: Decimal, eta: date | None, need_by: date | None,
              incidents: int | None, spec: str | None, otd: Decimal | None, credit_days: int | None, advance: bool) -> dict:
    s_price = Decimal(100) * lowest / landed_unit
    late = max(0, (eta - need_by).days) if (eta and need_by) else 0
    s_delivery = Decimal(max(0, 100 - 20 * late)) if eta else Decimal(0)
    s_quality = Decimal(50) if incidents is None else Decimal(max(0, 100 - 15 * incidents))
    s_spec = {"Y": Decimal(100), "partial": Decimal(50), "N": Decimal(0)}.get(spec or "", Decimal(0))
    s_rel = Decimal(50) if otd is None else D(otd)
    s_pay = Decimal(0) if advance or credit_days is None else min(Decimal(100), Decimal(credit_days) * 100 / 45)
    parts = {"price": s_price, "delivery": s_delivery, "quality": s_quality, "spec": s_spec, "reliability": s_rel, "payment": s_pay}
    total = sum(parts[k] * Decimal(int(weights[k])) / 100 for k in parts)
    return {"criteria": {k: str(pct(v)) for k, v in parts.items()}, "late_days": late, "total": pct(total),
            "no_history": {"quality": incidents is None, "reliability": otd is None}}


def credit_days_of(terms: str | None) -> tuple[int | None, bool]:
    import re

    if not terms:
        return None, False
    low = terms.lower()
    if "advance" in low:
        return None, True
    m = re.search(r"(\d+)\s*days", low)
    return (int(m.group(1)), False) if m else (None, False)


REVIEW_STATUSES = {"conflict", "parse_failed", "needs_info"}


def build_comparison(db: Session, rfq: Rfq, actor: str = "AG-04") -> Comparison:
    """OUT-PR-04: one row per received quote (PR-BR-01), never hidden; unapproved never default winner (PR-BR-06).
    SQ-0: every quotation is revalidated by the fail-safe guard; one that needs review is shown but never scored, ranked
    or recommended, and the recommendation is withheld while any quotation of the RFQ needs review."""
    from app.agents.procurement import quote_guard
    weights = policies.get(db, "scoring_weights")
    policies.validate_weights(weights)
    cmp_ = db.execute(select(Comparison).where(Comparison.rfq_id == rfq.id)).scalar_one_or_none()
    if cmp_ is None:
        from app.platform.ids import next_id

        cmp_ = Comparison(id=next_id(db, "CMP"), rfq_id=rfq.id, created_by=actor)
        db.add(cmp_)
        db.flush()
    else:
        for r in db.execute(select(ComparisonRow).where(ComparisonRow.comparison_id == cmp_.id)).scalars():
            db.delete(r)
    quotes = db.execute(select(SupplierQuotation).where(SupplierQuotation.rfq_id == rfq.id,
                                                        SupplierQuotation.status.notin_(["superseded"]))).scalars().all()
    po_date = today_ist()  # ETA basis: expected PO date = comparison date (PROPOSED)
    scored = []
    review: list[tuple[str, str]] = []
    for sq in quotes:
        was = sq.status
        blocking = quote_guard.apply(db, sq, actor, why="comparison") if sq.status != "parse_failed" else []
        if was == "accepted_for_comparison" and sq.status != was:
            from app.platform import notifications

            notifications.notify(db, role="purchase_exec", kind="quote_review", title=f"{sq.id} needs review ({sq.status})",
                                 body=quote_guard.codes(blocking), link=f"/procurement/quotes/{sq.id}",
                                 dedupe_key=f"sqrev|{sq.id}|{sq.status}")
        needs_review = sq.status in REVIEW_STATUSES or bool(blocking)
        lc = sq.landed_unit_cost
        s = db.get(Supplier, sq.supplier_id) if sq.supplier_id else None
        si = db.execute(select(SupplierItem).where(SupplierItem.supplier_id == sq.supplier_id,
                                                   SupplierItem.item_id == rfq.item_id)).scalar_one_or_none() if s else None
        approved = bool(s and s.approved and (si is None or si.approved_for_item))
        perf = compute_performance(db, s.id) if s else None
        has_hist = bool(perf and perf.due)
        eta = po_date + timedelta(days=sq.lead_time_days) if sq.lead_time_days is not None else None
        flags = []
        reason = None
        eligible = True
        if not approved:
            eligible, reason = False, "supplier not approved for this item (PR-BR-06): exception approval required"
        if needs_review or lc is None:
            eligible = False
            why = quote_guard.codes(blocking) if blocking else (", ".join(sq.missing_fields or []) or "conflict")
            reason = (f"{reason}; " if reason else "") + f"needs review ({sq.status}): {why} - not scored or ranked"
            flags.append("needs_review")
            review.append((sq.id, quote_guard.codes(blocking) if blocking else sq.status))  # no free text: SKL-PR-07 number check
        if any(c.get("code") == quote_guard.MULTI for c in sq.conflicts or [] if isinstance(c, dict)):
            flags.append("multi_line_document")
        if sq.spec_match in {"partial", "N"}:
            flags.append("spec_deviation")
        if eta and rfq.need_by and eta > rfq.need_by:
            flags.append("lead_time_exceeds_need_by")
        if perf and perf.otd_pct is not None and perf.otd_pct < D(policies.get(db, "procurement")["otd_alert_pct"]):
            flags.append("otd_below_85")
        if perf and perf.open_incidents:
            flags.append("open_quality_incident")
        if not has_hist:
            flags.append("no_history")
        cd, adv = credit_days_of(sq.payment_terms)
        cols = {"supplier": s.name if s else "unknown", "unit_price": str(sq.unit_price) if sq.unit_price is not None else None,
                "landed_cost": str(lc) if lc is not None else None, "landed_components": sq.landed_components,
                "qty": str(sq.qty) if sq.qty is not None else None, "lead_time_days": sq.lead_time_days,
                "eta": eta.isoformat() if eta else None, "need_by": rfq.need_by.isoformat() if rfq.need_by else None,
                "payment_terms": sq.payment_terms, "validity": sq.valid_until.isoformat() if sq.valid_until else None,
                "spec_match": sq.spec_match, "spec_deviation": sq.spec_deviation,
                "otd_12m_pct": str(perf.otd_pct) if perf and perf.otd_pct is not None else None,
                "quality_incidents_12m": perf.incidents_12m if has_hist else None, "approved": approved,
                "total": str(sq.total) if sq.total is not None else None, "source": sq.source_type}
        row = ComparisonRow(comparison_id=cmp_.id, supplier_quotation_id=sq.id, supplier_id=sq.supplier_id, eligible=eligible,
                            ineligible_reason=reason, columns=cols, risk_flags=flags, created_by=actor)
        db.add(row)
        scored.append((row, sq, None if needs_review else lc, eta, perf if has_hist else None, cd, adv))
    priced = [x[2] for x in scored if x[2] is not None]  # needs-review quotes never set the price benchmark
    lowest = min(priced) if priced else None
    for row, sq, lc, eta, perf, cd, adv in scored:
        if lc is None or lowest is None:
            continue
        sc = score_row(weights, landed_unit=lc, lowest=lowest, eta=eta, need_by=rfq.need_by,
                       incidents=perf.incidents_12m if perf else None, spec=sq.spec_match,
                       otd=perf.otd_pct if perf else None, credit_days=cd, advance=adv)
        row.scores = sc
        row.total_score = sc["total"]
    ranked = sorted([x[0] for x in scored if x[0].total_score is not None], key=lambda r: -r.total_score)
    for i, r in enumerate(ranked, 1):
        r.rank = i
    eligible = [r for r in ranked if r.eligible]
    cmp_.weights = weights
    cmp_.as_of = now()
    cmp_.recommended_supplier_id = None
    cmp_.recommendation_reasons = []
    if review:
        cmp_.status = "ready"
        cmp_.recommendation_reasons = ["recommendation withheld: quotation(s) "
                                       + "; ".join(f"{sid} ({why})" for sid, why in review)
                                       + " need review before a supplier can be recommended (SQ-0)"]
    elif eligible:
        top = eligible[0]
        top.recommended = True
        cmp_.recommended_supplier_id = top.supplier_id
        reasons = [f"highest weighted score among eligible suppliers: {top.total_score} (weights {weights})"]
        cheapest = min(ranked, key=lambda r: D(r.columns["landed_cost"]))
        if cheapest is not top:
            reasons.append(f"cheapest landed cost is {cheapest.columns['supplier']} at {cheapest.columns['landed_cost']}"
                           f" - {'not eligible: ' + (cheapest.ineligible_reason or '') if not cheapest.eligible else 'lower total score'}")
        if len(eligible) > 1 and eligible[0].total_score - eligible[1].total_score < 1:
            reasons.append(f"tie within 1.0 point with {eligible[1].columns['supplier']}")
        cmp_.recommendation_reasons = reasons
        cmp_.status = "recommended"
    else:
        cmp_.status = "ready"
        cmp_.recommendation_reasons = ["no eligible quotation: exception path (PR-BR-06) or re-quote required"]
    cmp_.content_hash = comparison_hash(db, cmp_)
    db.flush()
    return cmp_


def rows_of(db: Session, cmp_id: str) -> list[ComparisonRow]:
    return list(db.execute(select(ComparisonRow).where(ComparisonRow.comparison_id == cmp_id)
                           .order_by(ComparisonRow.rank.is_(None), ComparisonRow.rank)).scalars())


@approvals.register_snapshot("comparison", Comparison)
def comparison_payload(db: Session, c: Comparison) -> dict:
    return ({"rows": [{"sq": r.supplier_quotation_id, "cols": r.columns, "score": str(r.total_score)}
                                            for r in rows_of(db, c.id)],
                                   "selected": c.selected_quotation_id, "reason": c.selection_reason, "weights": c.weights})


def comparison_hash(db: Session, c: Comparison) -> str:
    return approvals.content_hash(comparison_payload(db, c))


@approvals.register_hasher("comparison")
def _cmp_hasher(db: Session, cid: str) -> tuple[int, str]:
    c = db.get(Comparison, cid)
    return (c.row_version, comparison_hash(db, c)) if c else (0, "")


@approvals.register_snapshot("rfq", Rfq)
def rfq_payload(db: Session, r: Rfq) -> dict:
    sups = db.execute(select(RfqSupplier).where(RfqSupplier.rfq_id == r.id).order_by(RfqSupplier.supplier_id)).scalars().all()
    return ({"item": r.item_id, "qty": str(r.qty), "uom": r.uom, "need_by": str(r.need_by), "spec": r.spec,
                                   "due": str(r.due_date), "delivery": r.delivery_place, "version": r.version,
                                   "suppliers": [{"id": s.supplier_id, "subject": s.email_subject, "body": s.email_body,
                                                  "exception": s.exception_reason} for s in sups]})


def rfq_hash(db: Session, r: Rfq) -> str:
    return approvals.content_hash(rfq_payload(db, r))


@approvals.register_hasher("rfq")
def _rfq_hasher(db: Session, rid: str) -> tuple[int, str]:
    r = db.get(Rfq, rid)
    return (r.version, rfq_hash(db, r)) if r else (0, "")


def po_lines(db: Session, po_id: str) -> list[PoLine]:
    return list(db.execute(select(PoLine).where(PoLine.po_id == po_id).order_by(PoLine.line_no)).scalars())


@approvals.register_snapshot("purchase_order", PurchaseOrder)
def po_payload(db: Session, po: PurchaseOrder) -> dict:
    return ({"supplier": po.supplier_id, "version": po.version, "sq": po.supplier_quotation_id,
                                   "lines": [{"item": l.item_id, "qty": str(l.qty), "uom": l.uom, "price": str(l.unit_price),
                                              "amount": str(l.amount)} for l in po_lines(db, po.id)],
                                   "freight": str(po.freight), "tax": str(po.tax_total), "total": str(po.grand_total),
                                   "terms": po.payment_terms, "need_by": str(po.need_by), "delivery": po.delivery_place})


def po_hash(db: Session, po: PurchaseOrder) -> str:
    return approvals.content_hash(po_payload(db, po))


@approvals.register_hasher("purchase_order")
def _po_hasher(db: Session, pid: str) -> tuple[int, str]:
    p = db.get(PurchaseOrder, pid)
    return (p.version, po_hash(db, p)) if p else (0, "")


def pr_line(db: Session, pr_id: str) -> PrLine | None:
    return db.execute(select(PrLine).where(PrLine.pr_id == pr_id).order_by(PrLine.id)).scalars().first()


def item_or_none(db: Session, item_id: str | None) -> Item | None:
    return db.get(Item, item_id) if item_id else None


_ = PurchaseRequisition


_ID_TOKEN = re.compile(r"\b[A-Z]{2,}(?:-[A-Z0-9]+)+\b")


def recommendation_style_problems(reasons: list[str], rows, weights: dict) -> list[str]:
    """SKL-PR-07 (PR-FR-16): recommendation text must not use banned phrases, and every number it cites
    must be present in the comparison table or the scoring weights (cell citation, SVC-22 style)."""
    import json as _json

    from app.platform import grounding, skills

    style = skills.registry().get("SKL-PR-07").reference_data("style.yaml")
    table = _json.dumps({"rows": [{"cols": r.columns, "score": str(r.total_score), "scores": r.scores} for r in rows],
                         "weights": weights, "constants": style.get("allowed_constants", [])}, default=str)
    allowed = grounding.numbers_in(table)
    problems = []
    for text in reasons:
        low = text.lower()
        for phrase in style["banned_phrases"]:
            if re.search(rf"\b{re.escape(phrase)}\b", low):
                problems.append(f"banned phrase '{phrase}'")
        for n in grounding.numbers_in(_ID_TOKEN.sub(" ", text)) - allowed:
            problems.append(f"number {n} not in the comparison table")
    return problems
