"""AI usage and cost (read-only): aggregates over platform.agent_runs (one row per LLM call, Ch 18) for the console's
Operations & Cost screen. PROPOSED addition (not in the implementation document's API list); see
docs/implementation/open-questions.md. All sums are computed here in SQL/Decimal; the UI only formats them.

Costs are the estimated INR figures recorded per call by platform/llm.py (budget estimate, not an invoice). They are
returned as 4-dp strings, because a single call costs a fraction of a rupee."""
from __future__ import annotations

from datetime import datetime, time, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Date, String, case, cast, func, literal, literal_column, or_, select
from sqlalchemy.orm import Session

from app.api.deps import require
from app.core.money import pct, unit_price
from app.core.timeutil import IST, now, today_ist
from app.db import get_db
from app.models.platform import AgentRun, User

router = APIRouter(prefix="/api/v1/usage", tags=["usage"])

AGENT_LABELS = {"AG-02": "Sales & CRM", "AG-04": "Procurement & Supplier", "AG-03": "Inventory (stub)", "AG-05": "Production (stub)",
                "AG-08": "Finance (stub)"}
SERIES_FEATURES = 4  # the top N features by spend get their own series; the rest are "other"


def _window(days: int) -> tuple[datetime, list]:
    """IST calendar days ending today: start instant (UTC-aware) and the list of dates."""
    end = today_ist()
    dates = [end - timedelta(days=i) for i in range(days - 1, -1, -1)]
    start = datetime.combine(dates[0], time.min, tzinfo=IST)
    return start, dates


def _ist_date():
    # Literal (not a bound parameter) so SELECT and GROUP BY are the same expression for PostgreSQL.
    return cast(func.timezone(literal_column("'Asia/Kolkata'"), AgentRun.created_at), Date)


def _cost(v) -> str:
    return str(unit_price(v or 0))


def _breakdown(db: Session, key, start: datetime, total: Decimal, label=lambda k: k) -> list[dict]:
    q = (select(key.label("k"), func.count(AgentRun.id), func.coalesce(func.sum(AgentRun.cost_inr), 0))
         .where(AgentRun.created_at >= start).group_by(key).order_by(func.coalesce(func.sum(AgentRun.cost_inr), 0).desc()))
    out = []
    for k, calls, cost in db.execute(q):
        k = k or "unknown"
        out.append({"key": k, "label": label(k), "calls": calls, "cost": _cost(cost),
                    "share_pct": str(pct(Decimal(cost) * 100 / total)) if total else "0.00"})
    return out


@router.get("/summary")
def summary(days: int = Query(7, ge=1, le=90), user: User = Depends(require("agents.read")), db: Session = Depends(get_db)):
    start, dates = _window(days)
    in_window = AgentRun.created_at >= start
    failed = func.sum(case((AgentRun.status != "ok", 1), else_=0))
    calls, cost, fails, tin, tout, lat = db.execute(
        select(func.count(AgentRun.id), func.coalesce(func.sum(AgentRun.cost_inr), 0), func.coalesce(failed, 0),
               func.coalesce(func.sum(AgentRun.input_tokens), 0), func.coalesce(func.sum(AgentRun.output_tokens), 0),
               func.avg(AgentRun.latency_ms)).where(in_window)).one()
    cost = Decimal(cost)
    today_start = datetime.combine(today_ist(), time.min, tzinfo=IST)
    cost_today = db.execute(select(func.coalesce(func.sum(AgentRun.cost_inr), 0)).where(AgentRun.created_at >= today_start)).scalar()
    tasks = db.execute(select(func.count(func.distinct(AgentRun.task_id))).where(in_window)).scalar()

    by_feature = _breakdown(db, AgentRun.purpose, start, cost)
    top = [f["key"] for f in by_feature[:SERIES_FEATURES]]
    series_key = case((AgentRun.purpose.in_(top), AgentRun.purpose), else_=literal_column("'other'")) if top else literal_column("'other'")
    per_day: dict[str, dict[str, str]] = {d.isoformat(): {} for d in dates}
    for d, f, c in db.execute(select(_ist_date(), series_key, func.sum(AgentRun.cost_inr)).where(in_window).group_by(literal_column("1"), literal_column("2"))):
        if d.isoformat() in per_day:
            per_day[d.isoformat()][f] = _cost(c)
    has_other = any("other" in v for v in per_day.values())

    return {
        "days": days, "from": dates[0].isoformat(), "to": dates[-1].isoformat(), "currency": "INR", "as_of": now().isoformat(),
        "basis": "Estimated from token counts and list prices at call time (platform/llm.py); not an invoice.",
        "totals": {
            "cost": _cost(cost), "cost_today": _cost(cost_today), "calls": calls, "failed": int(fails),
            "failed_pct": str(pct(Decimal(int(fails)) * 100 / calls)) if calls else "0.00",
            "input_tokens": int(tin), "output_tokens": int(tout), "tokens": int(tin) + int(tout),
            "avg_latency_ms": int(lat) if lat is not None else None, "tasks": tasks,
        },
        "series": {"features": top + (["other"] if has_other else []),
                   "points": [{"date": d, "costs": v} for d, v in per_day.items()]},
        "by_agent": _breakdown(db, AgentRun.agent_id, start, cost, lambda k: AGENT_LABELS.get(k, k)),
        "by_feature": by_feature,
        "by_model": _breakdown(db, AgentRun.model, start, cost),
        "by_provider": _breakdown(db, AgentRun.provider, start, cost),
    }


@router.get("/runs")
def runs(days: int = Query(7, ge=1, le=90), q: str | None = None, agent: str | None = None, status: str | None = Query(None, pattern="^(ok|failed)$"),
         page_no: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100),
         user: User = Depends(require("agents.read")), db: Session = Depends(get_db)):
    """One row per task (all its LLM calls added up); a call without a task is its own row. Newest first."""
    start, _ = _window(days)
    key = func.coalesce(AgentRun.task_id, literal("call-") + cast(AgentRun.id, String))
    conds = [AgentRun.created_at >= start]
    if agent:
        conds.append(AgentRun.agent_id == agent)
    if q:
        like = f"%{q.strip()}%"
        conds.append(or_(AgentRun.task_id.ilike(like), AgentRun.trace_id.ilike(like), AgentRun.model.ilike(like), AgentRun.purpose.ilike(like)))
    failed = func.sum(case((AgentRun.status != "ok", 1), else_=0))
    grouped = (select(key.label("key"), func.min(AgentRun.task_id).label("task_id"), func.min(AgentRun.trace_id).label("trace_id"),
                      func.min(AgentRun.agent_id).label("agent_id"), func.min(AgentRun.created_at).label("started_at"),
                      func.array_agg(func.distinct(AgentRun.purpose)).label("features"),
                      func.array_agg(func.distinct(AgentRun.model)).label("models"),
                      func.count(AgentRun.id).label("calls"), func.sum(AgentRun.input_tokens).label("input_tokens"),
                      func.sum(AgentRun.output_tokens).label("output_tokens"), func.sum(AgentRun.cost_inr).label("cost"),
                      func.sum(AgentRun.latency_ms).label("latency_ms"), failed.label("failed"))
               .where(*conds).group_by(key))
    if status == "failed":
        grouped = grouped.having(failed > 0)
    elif status == "ok":
        grouped = grouped.having(failed == 0)
    sub = grouped.subquery()
    total = db.execute(select(func.count()).select_from(sub)).scalar()
    page = db.execute(select(sub).order_by(sub.c.started_at.desc(), sub.c.key.desc())
                      .offset((page_no - 1) * page_size).limit(page_size)).mappings().all()
    items = [{
        "key": r["key"], "task_id": r["task_id"], "trace_id": r["trace_id"], "agent_id": r["agent_id"],
        "agent_label": AGENT_LABELS.get(r["agent_id"] or "", r["agent_id"]), "started_at": r["started_at"].isoformat(),
        "features": sorted(f for f in r["features"] if f), "models": sorted(m for m in r["models"] if m), "calls": r["calls"],
        "input_tokens": int(r["input_tokens"] or 0), "output_tokens": int(r["output_tokens"] or 0), "cost": _cost(r["cost"]),
        "latency_ms": int(r["latency_ms"] or 0), "failed": int(r["failed"] or 0),
    } for r in page]
    return {"items": items, "total": total, "page": page_no, "page_size": page_size, "currency": "INR"}
