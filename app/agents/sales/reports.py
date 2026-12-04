"""OUT-SA-07..11 sales reports (deterministic SQL over platform tables)."""
from __future__ import annotations

from collections import Counter, defaultdict
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.timeutil import aware, now, today_ist
from app.models.sales import Customer, Enquiry, Opportunity, Quotation


def pipeline(db: Session, owner: str | None = None) -> dict:
    q = select(Opportunity)
    if owner:
        q = q.where(Opportunity.owner_user_id == owner)
    by_stage: dict[str, dict] = defaultdict(lambda: {"count": 0, "value": Decimal(0)})
    ageing = []
    for o in db.execute(q).scalars():
        s = by_stage[o.stage]
        s["count"] += 1
        s["value"] += o.value or 0
        if o.stage not in {"won", "lost"}:
            ageing.append({"opportunity_id": o.id, "enquiry_id": o.enquiry_id, "stage": o.stage,
                           "age_days": (now() - aware(o.created_at)).days, "value": str(o.value or 0)})
    stages = {k: {"count": v["count"], "value": str(v["value"])} for k, v in by_stage.items()}
    won = by_stage["won"]["count"]
    closed = won + by_stage["lost"]["count"]
    return {"by_stage": stages, "ageing": sorted(ageing, key=lambda x: -x["age_days"]),
            "totals": {"open_count": len(ageing), "conversion_pct": str(round(Decimal(won) * 100 / closed, 2)) if closed else None},
            "as_of": now().isoformat()}


def pending_quotes(db: Session) -> list[dict]:
    out = []
    for q in db.execute(select(Quotation).where(Quotation.status.in_(["pending_approval", "sent", "approved", "draft",
                                                                         "changes_requested"]))).scalars():
        out.append({"quotation_id": q.id, "version": q.version, "status": q.status,
                    "waiting_on": "approval" if q.status == "pending_approval" else ("customer" if q.status == "sent" else "sales"),
                    "customer_id": q.customer_id, "grand_total": str(q.grand_total),
                    "valid_until": q.valid_until.isoformat() if q.valid_until else None,
                    "sent_at": q.sent_at.isoformat() if q.sent_at else None})
    return out


def lost_analysis(db: Session) -> dict:
    opps = db.execute(select(Opportunity).where(Opportunity.stage == "lost")).scalars().all()
    reasons = Counter(o.lost_reason for o in opps)
    comps = Counter(o.competitor for o in opps if o.competitor)
    return {"count": len(opps), "by_reason": dict(reasons), "competitors": dict(comps),
            "items": [{"opportunity_id": o.id, "reason": o.lost_reason, "detail": o.lost_detail, "competitor": o.competitor,
                       "value": str(o.value or 0)} for o in opps]}


def repeat_customers(db: Session) -> list[dict]:
    rows = defaultdict(lambda: {"enquiries": 0, "won": 0, "value_won": Decimal(0)})
    for o in db.execute(select(Opportunity)).scalars():
        if not o.customer_id:
            continue
        r = rows[o.customer_id]
        r["enquiries"] += 1
        if o.stage == "won":
            r["won"] += 1
            r["value_won"] += o.value or 0
    out = []
    for cid, r in rows.items():
        c = db.get(Customer, cid)
        out.append({"customer_id": cid, "name": c.name if c else cid, "enquiries": r["enquiries"], "won": r["won"],
                    "value_won": str(r["value_won"]), "repeat": r["enquiries"] > 1})
    return sorted(out, key=lambda x: -Decimal(x["value_won"]))


def activity(db: Session) -> dict:
    today = today_ist()
    enq_today = [e for e in db.execute(select(Enquiry)).scalars() if aware(e.created_at).date() == today]
    sent_today = [q for q in db.execute(select(Quotation).where(Quotation.sent_at.is_not(None))).scalars()
                  if aware(q.sent_at).date() == today]
    return {"date": today.isoformat(), "enquiries_received": len(enq_today), "quotations_sent": len(sent_today),
            "enquiry_ids": [e.id for e in enq_today], "quotation_ids": [q.id for q in sent_today]}


# ------------------------------------------------------------------ Stage 2: D-SAL tiles, aggregated in SQL (M-10)
SALES_APPROVAL_ACTIONS = ("AP-QUO-SEND", "AP-DISC", "AP-DEL-COMMIT", "AP-FUP-SEND")


def _ist_day_bounds(day):
    from datetime import datetime, timedelta

    from app.core.timeutil import IST

    start = datetime(day.year, day.month, day.day, tzinfo=IST)
    return start, start + timedelta(days=1)


def summary(db: Session, owner: str | None, *, can_see_approvals: bool) -> dict:
    """Counts for the sales dashboard tiles (P-05 D-SAL), computed with SQL so they stay right at any volume.
    `owner` limits rows to that user's own and unassigned records (same visibility as the lists). A metric the user may
    not see is None and listed in `unavailable` (zero means "none", never "unknown")."""
    from sqlalchemy import func, or_

    from app.models.platform import Approval, Workflow
    from app.models.sales import Followup

    def scoped(q, col):
        return q.where(or_(col.is_(None), col == owner)) if owner else q

    def n(q) -> int:
        return int(db.execute(q).scalar_one())

    t = now()
    start, end = _ist_day_bounds(today_ist())
    cnt = select(func.count())
    m: dict[str, object] = {
        "enquiries_today": n(scoped(cnt.select_from(Enquiry).where(Enquiry.created_at >= start, Enquiry.created_at < end), Enquiry.owner_user_id)),
        "quotations_sent_today": n(scoped(cnt.select_from(Quotation).where(Quotation.sent_at >= start, Quotation.sent_at < end), Quotation.salesperson_id)),
        "needs_info": n(scoped(cnt.select_from(Enquiry).where(Enquiry.status == "needs_info"), Enquiry.owner_user_id)),
        "awaiting_approval": n(scoped(cnt.select_from(Quotation).where(Quotation.status == "pending_approval"), Quotation.salesperson_id)),
        "awaiting_customer": n(scoped(cnt.select_from(Quotation).where(Quotation.status == "sent"), Quotation.salesperson_id)),
        "followups_due": n(scoped(cnt.select_from(Followup).where(Followup.status.in_(["drafted", "scheduled"]),
                                                                   Followup.due_date <= today_ist()), Followup.owner_user_id)),
        "open_opportunities": n(scoped(cnt.select_from(Opportunity).where(Opportunity.stage.not_in(["won", "lost"])), Opportunity.owner_user_id)),
        "pipeline_value_open": str(db.execute(scoped(select(func.coalesce(func.sum(Opportunity.value), 0)).where(
            Opportunity.stage.not_in(["won", "lost"])), Opportunity.owner_user_id)).scalar_one()),
        # WF-01 §2.4 quote-pack clock past due (enquiry workflows still running)
        "enquiries_sla_overdue": n(scoped(cnt.select_from(Workflow).join(Enquiry, Enquiry.workflow_id == Workflow.id).where(
            Workflow.status.in_(["running", "waiting"]), Workflow.sla_due_at < t), Enquiry.owner_user_id)),
    }
    unavailable: dict[str, str] = {}
    if can_see_approvals:
        m["approvals_sla_overdue"] = n(cnt.select_from(Approval).where(Approval.status == "pending", Approval.action.in_(SALES_APPROVAL_ACTIONS),
                                                                       Approval.sla_due_at < t))
    else:
        m["approvals_sla_overdue"] = None
        unavailable["approvals_sla_overdue"] = "requires approvals.read"
    return {"metrics": m, "unavailable": unavailable, "scope": "own" if owner else "all", "as_of": t.isoformat()}
