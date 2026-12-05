"""Operational health for production readiness (docs/operations/monitoring-and-alerts.md).

One read-only snapshot of the signals an operator watches. It feeds /metrics, /readyz, JOB-15 and
`python -m app.platform.ops check`: the daily monitoring check, which needs no monitoring service. Only counts, ages,
statuses and ids are read, never prompt, mail or document content.

Gateway-side signals (spend per key, orphaned model calls) need the gateway master key and are reconciled outside the
app (`../litellm-gateway/scripts/c2_reconcile.py --steps`), because the app never reads the gateway spend log.
"""
from __future__ import annotations

import json
import sys
from datetime import timedelta

from sqlalchemy import case, func, or_, select, text
from sqlalchemy.orm import Session

from app.core.timeutil import aware, now
from app.models.platform import AgentControl, AgentRun, Approval, Event, Execution, JobLock, Task, Workflow
from app.platform import controls

# Alert thresholds. They are operational defaults, not business policy: change them here or per run (--set key=value).
THRESHOLDS: dict[str, float] = {
    "scheduler_heartbeat_max_age_s": 300,   # JOB-12 runs every 60 s; 5 min without it = the scheduler is not running
    "queue_oldest_max_age_s": 900,          # a runnable task waiting 15 min = workers down, paused or saturated
    "execution_pending_max_age_s": 900,     # an approved send still pending after 15 min
    "approval_pending_max_age_h": 24,       # approvals waiting longer than a working day
    "llm_budget_warn_ratio": 0.8,           # today's model cost against the effective daily cap
    "audit_verify_max_age_h": 26,           # JOB-15 verifies the chain daily at 03:00 IST
}

QUEUED = ("created", "retry_wait")


def _age_s(ts) -> int | None:
    return int((now() - aware(ts)).total_seconds()) if ts else None


def snapshot(db: Session, *, gateway: bool = False) -> dict:
    """Current operational signals (all read-only). gateway=True also probes the LiteLLM gateway's readiness endpoint
    (no key, no model call, no tokens); /metrics leaves it off so a scrape never depends on the gateway."""
    t = now()
    day = t - timedelta(hours=24)
    stop = db.get(AgentControl, controls.EMERGENCY)
    paused = sorted(c.scope for c in db.execute(select(AgentControl).where(AgentControl.paused.is_(True))).scalars()
                    if c.scope != controls.EMERGENCY)
    locks = {lk.job_id: lk for lk in db.execute(select(JobLock)).scalars()}
    hb = locks.get("JOB-12")
    audit_job = locks.get("JOB-15")

    runnable = (Task.status.in_(QUEUED), or_(Task.not_before.is_(None), Task.not_before <= t))
    q_depth, q_oldest = db.execute(select(func.count(Task.id), func.min(Task.created_at)).where(*runnable)).one()
    exp_leases = db.execute(select(func.count(Task.id)).where(Task.status == "in_progress", Task.lease_expires_at < t)).scalar()
    tasks = dict(db.execute(select(Task.status, func.count(Task.id)).group_by(Task.status)).all())
    failed_24h = db.execute(select(func.count(Task.id)).where(Task.status == "failed", Task.updated_at >= day)).scalar()

    ap_n, ap_oldest = db.execute(select(func.count(Approval.id), func.min(Approval.created_at)).where(Approval.status == "pending")).one()
    ap_expiring = db.execute(select(func.count(Approval.id)).where(
        Approval.status == "pending", Approval.expires_at.is_not(None), Approval.expires_at < t + timedelta(hours=24))).scalar()

    runs = select(AgentRun).where(AgentRun.created_at >= day).subquery()
    calls, failed_calls, tin, tout, cost = db.execute(select(
        func.count(runs.c.id), func.coalesce(func.sum(case((runs.c.status != "ok", 1), else_=0)), 0),
        func.coalesce(func.sum(runs.c.input_tokens), 0), func.coalesce(func.sum(runs.c.output_tokens), 0),
        func.coalesce(func.sum(runs.c.cost_inr), 0))).one()
    errors = dict(db.execute(select(AgentRun.error_category, func.count(AgentRun.id))
                             .where(AgentRun.created_at >= day, AgentRun.error_category.is_not(None))
                             .group_by(AgentRun.error_category)).all())
    from app.platform import llm

    spent, budget = llm._spent_today(db), llm._budget_inr(db)

    ex = dict(db.execute(select(Execution.status, func.count(Execution.id)).where(Execution.updated_at >= day)
                         .group_by(Execution.status)).all())
    ex_stuck = db.execute(select(func.count(Execution.id)).where(
        Execution.status == "pending", Execution.created_at < t - timedelta(seconds=THRESHOLDS["execution_pending_max_age_s"]))).scalar()

    sla_open = (db.execute(select(func.count(Task.id)).where(Task.sla_breached_at.is_not(None), Task.status.in_(QUEUED + ("in_progress", "waiting_approval", "blocked")))).scalar()
                + db.execute(select(func.count(Workflow.id)).where(Workflow.sla_breached_at.is_not(None), Workflow.status.in_(("running", "waiting")))).scalar())
    return {
        "at": t.isoformat(),
        "emergency_stop": bool(stop and stop.paused), "paused_scopes": paused,
        "scheduler": {"heartbeat_job": "JOB-12", "heartbeat_age_s": _age_s(hb.last_run_at) if hb else None,
                      "jobs_in_error": sorted(j for j, lk in locks.items() if lk.last_status == "error"),
                      "jobs": {j: {"last_run_age_s": _age_s(lk.last_run_at), "status": lk.last_status} for j, lk in sorted(locks.items())}},
        "queue": {"runnable": q_depth, "oldest_age_s": _age_s(q_oldest), "expired_leases": exp_leases},
        "tasks": {"by_status": tasks, "failed_24h": failed_24h, "blocked": tasks.get("blocked", 0)},
        "events_dead_letter": db.execute(select(func.count(Event.id)).where(Event.dead_letter.is_(True))).scalar(),
        "approvals": {"pending": ap_n, "oldest_pending_age_s": _age_s(ap_oldest), "expiring_24h": ap_expiring},
        "llm_24h": {"calls": calls, "failed": int(failed_calls), "errors_by_category": errors,
                    "guardrail_blocked": int(errors.get("guardrail_blocked", 0)),
                    "input_tokens": int(tin), "output_tokens": int(tout), "cost_inr": str(round(cost, 2))},
        "llm_budget_today": {"spent_inr": str(round(spent, 2)), "cap_inr": str(round(budget, 2)),
                             "ratio": float(spent / budget) if budget else None},
        "executions_24h": {"by_status": ex, "pending_too_long": ex_stuck},
        "sla_breaches_open": sla_open,
        "audit": {"verify_job": "JOB-15", "last_status": audit_job.last_status if audit_job else None,
                  "last_detail": audit_job.last_detail if audit_job else None,
                  "last_age_s": _age_s(audit_job.last_run_at) if audit_job else None},
        "gateway": _gateway() if gateway else None,
        "master_data": _master_data(db),
    }


def _master_data(db: Session) -> dict | None:
    """Standalone mode only: synthetic rows (must be none), stock counts and customer credit past their age limits."""
    from app.models.master import StockBalance
    from app.models.sales import Customer
    from app.platform import masterdata as md

    if not md.standalone():
        return None
    lim = md.limits(db)
    t = now()
    stock_cut = t - timedelta(days=int(lim["stock_max_age_days"]))
    credit_cut = t - timedelta(days=int(lim["credit_max_age_days"]))
    return {"synthetic_rows": md.simulated_counts(db),
            "stale_stock_counts": db.execute(select(func.count(StockBalance.id)).where(
                StockBalance.active.is_(True), StockBalance.data_mode == md.LIVE, StockBalance.as_of < stock_cut)).scalar(),
            "credit_unverified": db.execute(select(func.count(Customer.id)).where(
                Customer.active.is_(True), Customer.data_mode == md.LIVE,
                or_(Customer.credit_verified_at.is_(None), Customer.credit_verified_at < credit_cut))).scalar(),
            "limits": lim}


def _gateway() -> dict:
    from app.platform.llm_client import gateway_health

    h = gateway_health()
    return {k: h.get(k) for k in ("mode", "status", "http_status", "db", "error")}


def evaluate(snap: dict, thresholds: dict[str, float] | None = None) -> list[dict]:
    """Alert conditions over a snapshot: [{severity: critical|warning|info, code, message}]."""
    th = {**THRESHOLDS, **(thresholds or {})}
    out: list[dict] = []

    def add(sev: str, code: str, msg: str) -> None:
        out.append({"severity": sev, "code": code, "message": msg})

    if snap["emergency_stop"]:
        add("warning", "EMERGENCY_STOP", "emergency stop is active: no task runs and no external write happens until it is released")
    if snap["paused_scopes"]:
        add("info", "PAUSED", f"paused: {', '.join(snap['paused_scopes'])}")
    hb = snap["scheduler"]["heartbeat_age_s"]
    if hb is None or hb > th["scheduler_heartbeat_max_age_s"]:
        add("critical", "SCHEDULER_DOWN", f"JOB-12 last ran {'never' if hb is None else f'{hb} s ago'}: the scheduler is not running "
            "(no lease recovery, approval expiry or SLA checks)")
    if snap["scheduler"]["jobs_in_error"]:
        add("warning", "JOB_ERROR", f"last run failed: {', '.join(snap['scheduler']['jobs_in_error'])}")
    q = snap["queue"]
    if q["oldest_age_s"] is not None and q["oldest_age_s"] > th["queue_oldest_max_age_s"] and not snap["emergency_stop"]:
        add("critical", "QUEUE_STALLED", f"{q['runnable']} runnable task(s), oldest waiting {q['oldest_age_s']} s: workers down, "
            "paused or saturated")
    if q["expired_leases"]:
        add("warning", "LEASES_EXPIRED", f"{q['expired_leases']} task(s) in progress past their lease (a worker died); JOB-12 re-queues them")
    if snap["tasks"]["failed_24h"]:
        add("warning", "TASKS_FAILED", f"{snap['tasks']['failed_24h']} task(s) failed in 24 h")
    if snap["tasks"]["blocked"]:
        add("warning", "TASKS_BLOCKED", f"{snap['tasks']['blocked']} task(s) blocked for human review (guardrail or rule)")
    if snap["events_dead_letter"]:
        add("warning", "DEAD_LETTERS", f"{snap['events_dead_letter']} event(s) in the dead letter")
    ap = snap["approvals"]
    if ap["oldest_pending_age_s"] is not None and ap["oldest_pending_age_s"] > th["approval_pending_max_age_h"] * 3600:
        add("warning", "APPROVAL_DELAY", f"{ap['pending']} pending approval(s), oldest {ap['oldest_pending_age_s'] // 3600} h")
    if ap["expiring_24h"]:
        add("info", "APPROVALS_EXPIRING", f"{ap['expiring_24h']} pending approval(s) expire within 24 h")
    llm24 = snap["llm_24h"]
    if llm24["guardrail_blocked"]:
        add("warning", "GUARDRAIL_BLOCKS", f"{llm24['guardrail_blocked']} model call(s) blocked by a gateway guardrail in 24 h")
    other = {k: v for k, v in llm24["errors_by_category"].items() if k != "guardrail_blocked"}
    if other:
        add("warning", "LLM_ERRORS", "model call errors in 24 h: " + ", ".join(f"{k}={v}" for k, v in sorted(other.items())))
    ratio = snap["llm_budget_today"]["ratio"]
    if ratio is not None and ratio >= 1:
        add("critical", "LLM_BUDGET_EXHAUSTED", f"today's model cost {snap['llm_budget_today']['spent_inr']} INR reached the cap "
            f"{snap['llm_budget_today']['cap_inr']} INR: model calls are refused")
    elif ratio is not None and ratio >= th["llm_budget_warn_ratio"]:
        add("warning", "LLM_BUDGET_HIGH", f"today's model cost is {ratio:.0%} of the daily cap")
    ex = snap["executions_24h"]
    if ex["by_status"].get("failed"):
        add("critical", "EXTERNAL_ACTION_FAILED", f"{ex['by_status']['failed']} external action(s) failed in 24 h")
    if ex["pending_too_long"]:
        add("warning", "EXTERNAL_ACTION_STUCK", f"{ex['pending_too_long']} external action(s) pending too long")
    if snap["sla_breaches_open"]:
        add("warning", "SLA_BREACHES", f"{snap['sla_breaches_open']} open item(s) past their SLA")
    gw = snap.get("gateway")
    if gw and gw.get("mode") == "gateway" and gw.get("status") != "ok":
        add("critical", "GATEWAY_DOWN", f"the LiteLLM gateway is {gw.get('status')} (db={gw.get('db')}, error={gw.get('error')}): "
            "every model call fails and tasks wait in retry; no other route is used")
    mdm_ = snap.get("master_data")
    if mdm_:
        if mdm_["synthetic_rows"]:
            add("critical", "SYNTHETIC_MASTER_DATA", f"synthetic (fixture) master data in a standalone database: {mdm_['synthetic_rows']}")
        if mdm_["stale_stock_counts"]:
            add("warning", "STOCK_COUNTS_STALE", f"{mdm_['stale_stock_counts']} stock record(s) counted more than "
                f"{mdm_['limits']['stock_max_age_days']} days ago: availability for them is reported as unavailable")
        if mdm_["credit_unverified"]:
            add("warning", "CREDIT_UNVERIFIED", f"{mdm_['credit_unverified']} active customer(s) without Finance credit verification in "
                f"{mdm_['limits']['credit_max_age_days']} days: their quotations cannot get send approval")
    au = snap["audit"]
    if au["last_status"] == "error" or (au["last_detail"] or "").startswith("BROKEN"):
        add("critical", "AUDIT_CHAIN_BROKEN", f"audit chain verification failed: {au['last_detail']}")
    elif au["last_age_s"] is None or au["last_age_s"] > th["audit_verify_max_age_h"] * 3600:
        add("warning", "AUDIT_NOT_VERIFIED", "the audit chain has not been verified in the last day (JOB-15)")
    return out


def verify_audit_chain(db: Session) -> str:
    """JOB-15: recompute the whole audit hash chain. A break notifies auditors and administrators and fails the job."""
    from app.models.platform import AuditLog
    from app.platform import audit, notifications

    ok, bad = audit.verify_chain(db)
    n = db.execute(select(func.count(AuditLog.id))).scalar()
    if ok:
        return f"intact: {n} row(s)"
    for role in ("auditor", "platform_admin"):
        notifications.notify(db, role=role, kind="audit_chain_broken", title="Audit chain verification failed",
                             body=f"The audit hash chain is broken at row {bad}. Do not change data; follow the incident procedure.",
                             link="/admin/audit", dedupe_key=f"auditbreak|{bad}|{role}")
    db.commit()
    raise RuntimeError(f"BROKEN at audit row {bad} of {n}")


def db_role_problems(conn) -> list[str]:
    """Least-privilege check of the connected (runtime) role. Empty = DML-only role as designed (database-security.md)."""
    out = []
    sup, crole, cdb = conn.execute(text("SELECT rolsuper, rolcreaterole, rolcreatedb FROM pg_roles WHERE rolname = current_user")).one()
    if sup or crole or cdb:
        out.append("the runtime role is a superuser or may create roles/databases")
    from app.db import SCHEMAS

    for schema in SCHEMAS:
        if conn.execute(text("SELECT has_schema_privilege(current_user, :s, 'CREATE')"), {"s": schema}).scalar():
            out.append(f"the runtime role may CREATE in schema {schema} (it should run DML only; migrations use agents_migrator)")
            break
    owned = conn.execute(text("SELECT count(*) FROM pg_tables WHERE tableowner = current_user AND schemaname = ANY(:s)"),
                         {"s": list(SCHEMAS)}).scalar()
    if owned:
        out.append(f"the runtime role owns {owned} application table(s) (it can alter or drop them)")
    if conn.execute(text("SELECT has_table_privilege(current_user, 'audit.audit_log', 'UPDATE')")).scalar():
        out.append("the runtime role may UPDATE audit.audit_log (the audit log must be append-only)")
    return out


def main(argv: list[str] | None = None) -> int:
    """`python -m app.platform.ops check [--json] [--no-gateway] [--set name=value ...]`: the daily monitoring check.
    Exit 0 = no alert, 1 = warnings, 2 = at least one critical alert. --no-gateway skips the gateway readiness probe, for
    a scheduled job that cannot reach a gateway listening on the service's localhost (the database signals still run)."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] != "check":
        print(main.__doc__)
        return 64
    th: dict[str, float] = {}
    for i, a in enumerate(argv):
        if a == "--set" and i + 1 < len(argv):
            k, v = argv[i + 1].split("=", 1)
            if k not in THRESHOLDS:
                raise SystemExit(f"unknown threshold {k}; known: {', '.join(THRESHOLDS)}")
            th[k] = float(v)
    from app.db import SessionLocal

    with SessionLocal() as db:
        snap = snapshot(db, gateway="--no-gateway" not in argv)
        db.rollback()
    alerts = evaluate(snap, th)
    worst = 2 if any(a["severity"] == "critical" for a in alerts) else 1 if any(a["severity"] == "warning" for a in alerts) else 0
    if "--json" in argv:
        print(json.dumps({"status": ["ok", "warning", "critical"][worst], "alerts": alerts, "snapshot": snap}, indent=2, default=str))
    else:
        for a in alerts:
            print(f"{a['severity'].upper():9} {a['code']:24} {a['message']}")
        if not alerts:
            print("OK        no alert")
        print(f"\nqueue={snap['queue']} approvals={snap['approvals']} llm_24h_calls={snap['llm_24h']['calls']} "
              f"cost_today={snap['llm_budget_today']['spent_inr']}/{snap['llm_budget_today']['cap_inr']} INR")
    return worst


if __name__ == "__main__":
    sys.exit(main())
