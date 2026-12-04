"""AI usage and cost (read-only): aggregates over platform.agent_runs (one row per LLM call, Ch 18) for the console's
Operations & Cost screen. PROPOSED addition (not in the implementation document's API list); see
docs/implementation/open-questions.md. All sums are computed here in SQL/Decimal; the UI only formats them.

Costs are the estimated INR figures recorded per call by platform/llm.py (budget estimate, not an invoice). They are
returned as 4-dp strings, because a single call costs a fraction of a rupee."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Date, String, case, cast, func, literal, literal_column, or_, select
from sqlalchemy.orm import Session

from app.api.deps import require
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.money import pct, unit_price
from app.core.timeutil import IST, now, today_ist
from app.db import get_db
from app.models.platform import AgentRun, Approval, JobLock, Task, User, Workflow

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

    month_start = datetime.combine(today_ist().replace(day=1), time.min, tzinfo=IST)
    cost_month = db.execute(select(func.coalesce(func.sum(AgentRun.cost_inr), 0)).where(AgentRun.created_at >= month_start)).scalar()
    month = cast(func.date_trunc(literal_column("'month'"), func.timezone(literal_column("'Asia/Kolkata'"), AgentRun.created_at)), Date)
    by_month = [{"month": m.isoformat()[:7], "calls": n, "input_tokens": int(i), "output_tokens": int(o), "cost": _cost(c)}
                for m, n, i, o, c in db.execute(
                    select(month, func.count(AgentRun.id), func.coalesce(func.sum(AgentRun.input_tokens), 0),
                           func.coalesce(func.sum(AgentRun.output_tokens), 0), func.coalesce(func.sum(AgentRun.cost_inr), 0))
                    .where(in_window).group_by(literal_column("1")).order_by(literal_column("1")))]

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
        "cost_kind": "estimated",
        "totals": {
            "cost": _cost(cost), "cost_today": _cost(cost_today), "calls": calls, "failed": int(fails),
            "failed_pct": str(pct(Decimal(int(fails)) * 100 / calls)) if calls else "0.00",
            "input_tokens": int(tin), "output_tokens": int(tout), "tokens": int(tin) + int(tout),
            "avg_latency_ms": int(lat) if lat is not None else None, "tasks": tasks,
            "cost_month_to_date": _cost(cost_month),
            "avg_cost_per_task": _cost(cost / tasks) if tasks else None,
        },
        "by_month": by_month,
        "series": {"features": top + (["other"] if has_other else []),
                   "points": [{"date": d, "costs": v} for d, v in per_day.items()]},
        "by_agent": _breakdown(db, AgentRun.agent_id, start, cost, lambda k: AGENT_LABELS.get(k, k)),
        "by_feature": by_feature,
        "by_model": _breakdown(db, AgentRun.model, start, cost),
        "by_provider": _breakdown(db, AgentRun.provider, start, cost),
        "by_skill": _breakdown(db, AgentRun.skill_id, start, cost),
    }


@router.get("/runs")
def runs(days: int = Query(7, ge=1, le=90), q: str | None = None, agent: str | None = None, status: str | None = Query(None, pattern="^(ok|failed)$"),
         model: str | None = None, date_from: date | None = None, date_to: date | None = None,
         page_no: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100),
         user: User = Depends(require("agents.read")), db: Session = Depends(get_db)):
    """One row per task (all its LLM calls added up); a call without a task is its own row. Newest first.
    `date_from`/`date_to` (IST calendar days, inclusive, at most 90 days) replace `days` when given."""
    key = func.coalesce(AgentRun.task_id, literal("call-") + cast(AgentRun.id, String))
    if date_from or date_to:
        d_to = date_to or today_ist()
        d_from = date_from or d_to
        if d_from > d_to or (d_to - d_from).days >= 90:
            raise AppError("date range must be 1 to 90 days, from before to", code="INVALID_RANGE", status=422)
        conds = [AgentRun.created_at >= datetime.combine(d_from, time.min, tzinfo=IST),
                 AgentRun.created_at < datetime.combine(d_to + timedelta(days=1), time.min, tzinfo=IST)]
    else:
        start, _ = _window(days)
        conds = [AgentRun.created_at >= start]
    if agent:
        conds.append(AgentRun.agent_id == agent)
    if model:
        conds.append(AgentRun.model == model)
    if q:
        like = f"%{q.strip()}%"
        conds.append(or_(AgentRun.task_id.ilike(like), AgentRun.trace_id.ilike(like), AgentRun.model.ilike(like), AgentRun.purpose.ilike(like)))
    failed = func.sum(case((AgentRun.status != "ok", 1), else_=0))
    grouped = (select(key.label("key"), func.min(AgentRun.task_id).label("task_id"), func.min(AgentRun.trace_id).label("trace_id"),
                      func.min(AgentRun.agent_id).label("agent_id"), func.min(AgentRun.created_at).label("started_at"),
                      func.array_agg(func.distinct(AgentRun.purpose)).label("features"),
                      func.array_agg(func.distinct(AgentRun.model)).label("models"),
                      func.array_agg(func.distinct(AgentRun.skill_id)).label("skills"),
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
        "skills": sorted(k for k in r["skills"] if k),
        "input_tokens": int(r["input_tokens"] or 0), "output_tokens": int(r["output_tokens"] or 0),
        "tokens": int(r["input_tokens"] or 0) + int(r["output_tokens"] or 0), "cost": _cost(r["cost"]),
        "latency_ms": int(r["latency_ms"] or 0), "failed": int(r["failed"] or 0),
    } for r in page]
    return {"items": items, "total": total, "page": page_no, "page_size": page_size, "currency": "INR"}


# ------------------------------------------------------------------ operations overview (Operations & Cost screen)
BUSINESS_AGENTS = ("AG-02", "AG-04")
DONE = ("completed", "completed_with_gaps")
FAILED = ("failed", "dead_letter")
RUNNING = ("assigned", "in_progress", "waiting_peer")
PENDING = ("created", "retry_wait")


def _rate(part: int, whole: int) -> str | None:
    return str(pct(Decimal(part) * 100 / whole)) if whole else None


def _task_figures(db: Session, start: datetime, agent: str | None = None) -> dict:
    """Agent executions (tasks) created in the window: outcome counts, success rate, mean run time (started→finished)."""
    w = [Task.created_at >= start] + ([Task.agent_id == agent] if agent else [])
    counts = dict(db.execute(select(Task.status, func.count(Task.id)).where(*w).group_by(Task.status)).all())
    done, failed = sum(counts.get(k, 0) for k in DONE), sum(counts.get(k, 0) for k in FAILED)
    dur = db.execute(select(func.avg(func.extract("epoch", Task.finished_at - Task.started_at) * 1000))
                     .where(*w, Task.started_at.is_not(None), Task.finished_at.is_not(None))).scalar()
    return {"executions": sum(counts.values()), "completed": done, "completed_with_gaps": counts.get("completed_with_gaps", 0),
            "failed": failed, "cancelled": counts.get("cancelled", 0), "success_rate_pct": _rate(done, done + failed),
            "avg_duration_ms": int(dur) if dur is not None else None}


def _llm_figures(db: Session, start: datetime, agent: str) -> dict:
    n, bad, tin, tout, cost = db.execute(
        select(func.count(AgentRun.id), func.coalesce(func.sum(case((AgentRun.status != "ok", 1), else_=0)), 0),
               func.coalesce(func.sum(AgentRun.input_tokens), 0), func.coalesce(func.sum(AgentRun.output_tokens), 0),
               func.coalesce(func.sum(AgentRun.cost_inr), 0)).where(AgentRun.created_at >= start, AgentRun.agent_id == agent)).one()
    return {"llm_calls": n, "llm_failed": int(bad), "input_tokens": int(tin), "output_tokens": int(tout),
            "tokens": int(tin) + int(tout), "cost": _cost(cost), "_cost": Decimal(cost)}


def _health(db: Session) -> list[dict]:
    """What the API can actually observe. A component it cannot observe is `unavailable` with the reason."""
    from app.platform import controls, llm_client, outlook

    s, t = get_settings(), now()
    out: list[dict] = [{"key": "api", "label": "Backend API", "status": "ok", "detail": "Answering this request"}]
    try:
        ver = db.execute(select(func.current_setting("server_version"))).scalar()
        out.append({"key": "database", "label": "PostgreSQL", "status": "ok", "detail": f"Connected, version {ver}"})
    except Exception as exc:  # noqa: BLE001
        out.append({"key": "database", "label": "PostgreSQL", "status": "unavailable", "reason": type(exc).__name__})

    leased = db.execute(select(func.count(Task.id)).where(Task.status.in_(RUNNING), Task.lease_expires_at > t)).scalar()
    last_start = db.execute(select(func.max(Task.started_at))).scalar()
    out.append({"key": "workers", "label": "Agent execution service",
                "status": "ok" if s.run_workers else "disabled",
                "detail": (f"{s.worker_count} worker(s) in this API process; {leased} task(s) leased now" if s.run_workers
                           else "Workers are switched off in this API process (RUN_WORKERS=false); they may run elsewhere"),
                "last_activity_at": last_start.isoformat() if last_start else None,
                "emergency_stop": controls.is_paused(db, controls.EMERGENCY) is not None})

    jobs = db.execute(select(JobLock)).scalars().all()
    last = max((j.last_run_at for j in jobs if j.last_run_at), default=None)
    failing = sorted(j.job_id for j in jobs if j.last_status and j.last_status not in {"ok", "skipped"})
    out.append({"key": "scheduler", "label": "Background scheduler",
                "status": ("degraded" if failing else "ok") if s.run_scheduler else "disabled",
                "detail": ("Scheduler runs in this API process" if s.run_scheduler else
                           "Scheduler is switched off in this API process (RUN_SCHEDULER=false)")
                          + (f"; last run failed for {', '.join(failing)}" if failing else ""),
                "last_activity_at": last.isoformat() if last else None})

    g = llm_client.gateway_health()
    out.append({"key": "gateway", "label": "LiteLLM gateway",
                "status": {"ok": "ok", "degraded": "degraded", "unreachable": "unavailable", "not_used": "not_used"}.get(g.get("status"), "unavailable"),
                "detail": ("Readiness check passed (no model call)" if g.get("status") == "ok" else
                           f"Not used: LLM_MODE={g.get('mode')}" if g.get("status") == "not_used" else
                           f"Readiness check: {g.get('status')}"),
                "reason": g.get("error")})

    o = outlook.status(db)
    out.append({"key": "outlook", "label": "Outlook mailbox",
                "status": ("not_used" if not o["enabled"] else "ok" if o["status"] == "connected" and not o["last_error"] else
                           "degraded" if o["status"] == "connected" else "unavailable"),
                "detail": (f"Outlook is off; mail mode {s.mail_mode}" if not o["enabled"] else f"Connection {o['status']}")
                          + ("; external sending on" if o["send_enabled"] else "; external sending off"),
                "last_activity_at": o["last_sync_at"].isoformat() if o["last_sync_at"] else None,
                "reason": "Last error recorded" if o["last_error"] else None})
    return out


@router.get("/operations")
def operations(days: int = Query(7, ge=1, le=90), user: User = Depends(require("agents.read")), db: Session = Depends(get_db)):
    """Aggregate operations for the Operations & Cost screen: execution outcomes, SLA breaches, per-agent comparison
    (AG-02, AG-04), cost basis and component health. Every figure is computed here; the console only formats it.
    Individual tasks, traces and retries stay on the Agent monitor."""
    start, dates = _window(days)
    overview = _task_figures(db, start)
    overview["running_now"] = db.execute(select(func.count(Task.id)).where(Task.status.in_(RUNNING))).scalar()
    overview["pending_now"] = db.execute(select(func.count(Task.id)).where(Task.status.in_(PENDING))).scalar()
    overview["sla_breaches"] = {name: db.execute(select(func.count(m.id)).where(m.sla_breached_at >= start)).scalar()
                                for name, m in (("tasks", Task), ("workflows", Workflow), ("approvals", Approval))}
    agents = []
    for a in BUSINESS_AGENTS:
        tf, lf = _task_figures(db, start, a), _llm_figures(db, start, a)
        c = lf.pop("_cost")
        agents.append({"agent_id": a, "label": AGENT_LABELS[a], **tf, **lf,
                       "avg_cost_per_execution": _cost(c / tf["executions"]) if tf["executions"] else None})
    s = get_settings()
    today_start = datetime.combine(today_ist(), time.min, tzinfo=IST)
    today_cost = db.execute(select(func.coalesce(func.sum(AgentRun.cost_inr), 0)).where(AgentRun.created_at >= today_start)).scalar()
    budget = s.llm_daily_budget_inr
    return {
        "days": days, "from": dates[0].isoformat(), "to": dates[-1].isoformat(), "as_of": now().isoformat(), "currency": "INR",
        "overview": overview,
        "agents": agents,
        "cost": {
            "estimated": {"today": _cost(today_cost),
                          "basis": "Estimated from token counts and list prices at call time (platform/llm.py); not an invoice."},
            "provider_reported": {"available": False,
                                  "reason": "Provider-billed cost is not recorded by the application. The gateway's own spend "
                                            "log is in the separate litellm schema, which the application roles cannot read."},
            "budget": ({"daily_inr": _cost(Decimal(str(budget))), "used_today_pct": _rate_dec(Decimal(today_cost), Decimal(str(budget))),
                        "source": "LLM_DAILY_BUDGET_INR (application setting)"} if budget else
                       {"daily_inr": None, "reason": "No daily budget is configured (LLM_DAILY_BUDGET_INR)."}),
        },
        "health": _health(db),
    }


def _rate_dec(part: Decimal, whole: Decimal) -> str | None:
    return str(pct(part * 100 / whole)) if whole else None
