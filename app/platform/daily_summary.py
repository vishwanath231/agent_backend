"""Daily Activity Summary per agent (P-02 §10; SA-FR-27, PR-FR-30; review M-05). One shared deterministic builder.

Exactly the six P-02 §10 sections, no others:
  completed_tasks   "Count + key IDs"
  pending_tasks     "Count, oldest, SLA risk"
  failed_tasks      "Count + reasons"
  critical_alerts   "Open P1/P2"
  recommendations   "Still awaiting human"
  performance       "Agent-specific KPIs for the day" (AG-02 §13, AG-04 §12 targets)

Figures come from SQL over tasks, approvals, workflows, events and executions for one IST operating day. No model
narrative is generated (SA-FR-27 lists one as an AI responsibility; it is optional and not needed for the figures).
Stored as an artifact (kind daily_summary, entity agent:<id>); idempotent per agent and day. JOB-08 at 19:00 IST
produces both: AG-02 and the AG-04 (procurement) evening summary.

A-S2-SUM-1 (revised in Stage 3): P-01 §5.2 defines P1/P2 by use, but the platform records no P1-P4 class on tasks or
events, so "Open P1/P2" itself is reported as unavailable with the reason. Next to it, and never labelled P1/P2, the
section lists the agent's open SLA breaches and its high/critical-severity events of the day. A KPI that needs data the platform does not hold (golden
sets) is reported as unavailable with the reason, never as zero.
"""
from __future__ import annotations

import json
import math
from collections import Counter
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.timeutil import IST, aware, now, today_ist
from app.models.platform import Approval, Artifact, Event, Execution, Task, Workflow
from app.platform import artifacts, notifications

SECTIONS = ("completed_tasks", "pending_tasks", "failed_tasks", "critical_alerts", "recommendations", "performance")
AGENT_ACTIONS = {"AG-02": ("AP-QUO-SEND", "AP-DISC", "AP-DEL-COMMIT", "AP-FUP-SEND"),
                 "AG-04": ("AP-RFQ-SEND", "AP-SUP-SELECT", "AP-PO-ISSUE", "AP-SUP-FUP-SEND")}
AGENT_SENDS = {"AG-02": ("QUO_SEND", "FUP_SEND"), "AG-04": ("RFQ_SEND", "PO_SEND", "SUP_FUP_SEND")}
AGENT_WORKFLOWS = {"AG-02": ("WF-01",), "AG-04": ("WF-02", "WF-04")}
OWNER_ROLE = {"AG-02": "sales_head", "AG-04": "purchase_manager"}
OPEN = ("created", "assigned", "in_progress", "retry_wait", "waiting_peer")
DONE = ("completed", "completed_with_gaps")
P1P2_UNAVAILABLE = ("no P1-P4 class is recorded on tasks or events (P-01 §5.2 defines the classes by use only), so no "
                    "alert is labelled P1/P2; open SLA breaches and high-severity events are listed separately")
REF_KEYS = ("enquiry_id", "quotation_id", "followup_id", "rfq_id", "po_id", "pr_id", "supplier_followup_id", "comparison_id",
            "supplier_quotation_id", "message_id")


def _bounds(day: date) -> tuple[datetime, datetime]:
    start = datetime(day.year, day.month, day.day, tzinfo=IST)
    return start, start + timedelta(days=1)


def _p95(xs: list[float]) -> float | None:
    if not xs:
        return None
    s = sorted(xs)
    return s[max(0, math.ceil(0.95 * len(s)) - 1)]  # nearest rank


def _refs(tasks: list[Task]) -> list[str]:
    out: list[str] = []
    for t in tasks:
        for k in REF_KEYS:
            v = (t.input or {}).get(k)
            if isinstance(v, str) and v not in out:
                out.append(v)
    return out[:50]


def build(db: Session, agent_id: str, day: date | None = None) -> dict[str, Any]:
    day = day or today_ist()
    start, end = _bounds(day)
    t_now = now()
    tq = select(Task).where(Task.agent_id == agent_id)

    done = db.execute(tq.where(Task.status.in_(DONE), Task.finished_at >= start, Task.finished_at < end)).scalars().all()
    pending = db.execute(tq.where(Task.status.in_(OPEN)).order_by(Task.created_at)).scalars().all()
    failed = db.execute(tq.where(Task.status == "failed", Task.finished_at >= start, Task.finished_at < end)).scalars().all()
    actions = AGENT_ACTIONS[agent_id]
    open_aprs = db.execute(select(Approval).where(Approval.status == "pending", Approval.action.in_(actions))
                           .order_by(Approval.created_at)).scalars().all()
    wfs = db.execute(select(Workflow).where(Workflow.definition.in_(AGENT_WORKFLOWS[agent_id]),
                                            Workflow.status.in_(["running", "waiting"]))).scalars().all()

    # --- SLA risk: what is already past its deadline, and what still has one running
    overdue = ([{"type": "task", "id": t.id, "due_at": aware(t.sla_due_at).isoformat()} for t in pending if t.sla_due_at and aware(t.sla_due_at) < t_now]
               + [{"type": "approval", "id": a.id, "due_at": aware(a.sla_due_at).isoformat()} for a in open_aprs if a.sla_due_at and aware(a.sla_due_at) < t_now]
               + [{"type": "workflow", "id": w.id, "entity": w.entity_id, "due_at": aware(w.sla_due_at).isoformat()} for w in wfs
                  if w.sla_due_at and aware(w.sla_due_at) < t_now])
    running = [aware(x.sla_due_at) for x in [*pending, *open_aprs, *wfs] if x.sla_due_at and aware(x.sla_due_at) >= t_now]
    oldest = pending[0] if pending else None

    # --- critical alerts (A-S2-SUM-1)
    events = db.execute(select(Event).where(Event.producer == agent_id, Event.severity.in_(["high", "critical"]),
                                            Event.occurred_at >= start, Event.occurred_at < end).order_by(Event.occurred_at)).scalars().all()
    ev_items = [{"kind": e.event_type, "id": e.id, "entity": f"{e.entity_type}:{e.entity_id}" if e.entity_id else None,
                 "at": aware(e.occurred_at).isoformat(), "severity": e.severity} for e in events]

    waiting_human = [w for w in wfs if w.wait_kind == "human"]
    out = {
        "agent_id": agent_id, "date": day.isoformat(), "as_of": t_now.isoformat(), "timezone": "Asia/Kolkata",
        "completed_tasks": {"count": len(done), "key_ids": _refs(done), "task_ids": [t.id for t in done][:50]},
        "pending_tasks": {
            "count": len(pending),
            "oldest": {"task_id": oldest.id, "capability": oldest.capability, "created_at": aware(oldest.created_at).isoformat(),
                       "age_s": int((t_now - aware(oldest.created_at)).total_seconds())} if oldest else None,
            "sla_risk": {"overdue_count": len(overdue), "overdue": overdue[:50], "running_with_deadline": len(running),
                         "next_due_at": min(running).isoformat() if running else None},
        },
        "failed_tasks": {"count": len(failed), "reasons": [
            {"code": code, "count": n, "task_ids": [t.id for t in failed if ((t.error or {}).get("code") or "UNKNOWN") == code][:10]}
            for code, n in Counter(((t.error or {}).get("code") or "UNKNOWN") for t in failed).most_common()]},
        "critical_alerts": {
            "p1_p2": {"count": None, "items": [], "unavailable": P1P2_UNAVAILABLE},
            "open_sla_breaches": {"count": len(overdue), "items": overdue[:50]},
            "high_severity_events": {"count": len(ev_items), "items": ev_items[:50]},
        },
        "recommendations": {"count": len(open_aprs) + len(waiting_human), "items": (
            [{"type": "approval", "id": a.id, "action": a.action, "artifact": a.artifact_id, "since": aware(a.created_at).isoformat()} for a in open_aprs][:50]
            + [{"type": "workflow_waiting_human", "id": w.id, "entity": w.entity_id, "wait": w.wait_key} for w in waiting_human][:50])},
        "performance": _kpis(db, agent_id, start, end, t_now),
    }
    return out


def _kpi(value: Any, target: str, source: str, unavailable: str | None = None, **extra: Any) -> dict[str, Any]:
    return {"value": None if unavailable else value, "target": target, "source": source,
            **({"unavailable": unavailable} if unavailable else {}), **extra}


def _unapproved_sends(db: Session, agent_id: str, start: datetime, end: datetime) -> int:
    rows = db.execute(select(Execution, Approval).outerjoin(Approval, Approval.id == Execution.approval_id).where(
        Execution.action_type.in_(AGENT_SENDS[agent_id]), Execution.status == "sent",
        Execution.updated_at >= start, Execution.updated_at < end)).all()
    return sum(1 for _, a in rows if a is None or a.status != "approved")


def _kpis(db: Session, agent_id: str, start: datetime, end: datetime, t_now: datetime) -> dict[str, Any]:
    if agent_id == "AG-02":
        ext = db.execute(select(Task).where(Task.capability == "SALES.EXTRACT_ENQUIRY", Task.status.in_(DONE),
                                            Task.finished_at >= start, Task.finished_at < end)).scalars().all()
        ext_min = [(aware(t.finished_at) - aware(t.created_at)).total_seconds() / 60 for t in ext]
        packs = []
        for w in db.execute(select(Workflow).where(Workflow.definition == "WF-01")).scalars():
            s = (w.state or {}).get("sla") or {}
            if s.get("segment") == "quote_pack" and s.get("met_at") and start <= datetime.fromisoformat(s["met_at"]) < end:
                packs.append((datetime.fromisoformat(s["met_at"]) - datetime.fromisoformat(s["started_at"])).total_seconds() / 60
                             - (s.get("paused_s") or 0) / 60)
        from app.models.sales import Followup

        due = db.execute(select(Followup).where(Followup.due_date == start.astimezone(IST).date())).scalars().all()
        on_time = [f for f in due if f.status not in {"scheduled"}]
        p_ext, p_pack = _p95(ext_min), _p95(packs)
        return {
            "enquiry_extraction_p95_min": _kpi(round(p_ext, 1) if p_ext is not None else None, "p95 < 15 min", "AG-02 §13", sample=len(ext_min)),
            "quote_pack_p95_min": _kpi(round(p_pack, 1) if p_pack is not None else None, "p95 < 4 business hours", "AG-02 §13",
                                       sample=len(packs), basis="elapsed minutes excluding pauses (A-S2-SLA-1)"),
            "unapproved_external_sends": _kpi(_unapproved_sends(db, agent_id, start, end), "0", "AG-02 §13"),
            "followup_drafts_on_time_pct": _kpi(round(100 * len(on_time) / len(due), 1) if due else None, ">= 90%", "AG-02 §13", sample=len(due)),
            "quote_field_error_pct": _kpi(None, "< 2% on price/qty", "AG-02 §13",
                                          unavailable="needs a golden set comparison (skill_eval), not daily runtime data"),
        }
    from app.models.procurement import RfqSupplier

    outstanding = db.execute(select(RfqSupplier).where(RfqSupplier.status == "sent")).scalars().all()
    ages = [(t_now - aware(r.sent_at)).days for r in outstanding if r.sent_at]
    return {
        "rfq_ageing": _kpi(len(outstanding), "visible daily", "AG-04 §12", oldest_days=max(ages) if ages else None),
        "unapproved_po_sends": _kpi(_unapproved_sends(db, agent_id, start, end), "0", "AG-04 §12"),
        "extraction_accuracy_pct": _kpi(None, ">= 95% on golden quotes", "AG-04 §12",
                                        unavailable="needs a golden set comparison (skill_eval), not daily runtime data"),
        "comparison_without_dropped_quotes_pct": _kpi(None, "100%", "AG-04 §12",
                                                      unavailable="not tracked per comparison by the platform yet"),
    }


def produce(db: Session, agent_id: str, day: date | None = None, actor: str = "system") -> Artifact:
    """Build and store the day's summary once (re-runs return the stored one) and tell the agent's business owner."""
    day = day or today_ist()
    name = f"daily-summary-{agent_id}-{day.isoformat()}.json"
    existing = db.execute(select(Artifact).where(Artifact.kind == "daily_summary", Artifact.entity_id == agent_id,
                                                 Artifact.filename == name)).scalars().first()
    if existing:
        return existing
    data = build(db, agent_id, day)
    art = artifacts.put(db, json.dumps(data, sort_keys=True, separators=(",", ":")).encode(), kind="daily_summary", filename=name,
                        content_type="application/json", entity_type="agent", entity_id=agent_id, actor=actor)
    p = data["pending_tasks"]
    notifications.notify(db, role=OWNER_ROLE[agent_id], kind="daily_summary",
                         title=f"{agent_id} daily activity summary {day.strftime('%d-%b-%Y')}",
                         body=(f"{data['completed_tasks']['count']} completed, {p['count']} pending ({p['sla_risk']['overdue_count']} past SLA), "
                               f"{data['failed_tasks']['count']} failed, "
                               f"{data['critical_alerts']['high_severity_events']['count']} high-severity event(s), "
                               f"{data['recommendations']['count']} awaiting a human"),
                         link=f"/platform/agents?tab=summaries&summary={art.id}", dedupe_key=f"dsum|{agent_id}|{day.isoformat()}")
    return art


def listing(db: Session, agent_id: str | None = None, limit: int = 60) -> list[dict[str, Any]]:
    q = select(Artifact).where(Artifact.kind == "daily_summary").order_by(Artifact.created_at.desc()).limit(limit)
    if agent_id:
        q = q.where(Artifact.entity_id == agent_id)
    return [{"id": a.id, "agent_id": a.entity_id, "date": a.filename[-15:-5],  # daily-summary-AG-02-YYYY-MM-DD.json
             "created_at": aware(a.created_at).isoformat()} for a in db.execute(q).scalars()]
