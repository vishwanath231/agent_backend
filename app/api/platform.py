"""Platform APIs: mail simulator (API-03/04), agents/tasks/workflows/traces (API-60..67), controls (API-70/71),
policies (API-72), audit (API-73), notifications (API-74), artifacts, system info, dev tools."""
from __future__ import annotations

import asyncio
import base64
import json
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.deps import can, check_if_match, current_user, require, row, rows
from app.core.config import get_settings
from app.core.errors import Forbidden, Invalid, NotFound
from app.core.timeutil import now
from app.db import SessionLocal, get_db
from app.models.master import Item
from app.models.platform import (
    AgentControl, AgentRun, Approval, Artifact, AuditLog, ConversationThread, Event, JobLock, MailMessage, Notification, Policy,
    PolicyVersion, Task, ToolCall, User, Workflow,
)
from app.platform import artifacts, audit, controls, mail, policies, sla
from app.platform.runtime import CAPABILITIES
from app.platform.tools import llm_allowlist

router = APIRouter(prefix="/api/v1", tags=["platform"])

AGENTS = {"AG-02": "Sales & CRM", "AG-04": "Procurement & Supplier", "AG-03": "Inventory (stub)", "AG-05": "Production (stub)",
          "AG-08": "Finance (stub)"}


@router.get("/system/info")
def system_info(user: User = Depends(current_user), db: Session = Depends(get_db)):
    s = get_settings()
    stop = db.get(AgentControl, controls.EMERGENCY)
    return {"env": s.app_env, "mail_mode": mail.outbound_mode(),
            "llm_provider": "fixture" if s.llm_mode == "mock" else "litellm", "llm_mode": s.llm_mode, "erp_mode": s.erp_mode, "emergency_stop": bool(stop and stop.paused),
            "data_notice": "Development data from fixture adapters; peer agents AG-03/05/08 are simulated stubs."
            if s.erp_mode == "fixture" else None}


@router.get("/items")
def list_items(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {"items": rows(db.execute(select(Item).order_by(Item.id)).scalars())}


@router.get("/users")
def list_users(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {"items": [{"id": u.id, "name": u.name, "roles": u.roles} for u in db.execute(select(User).order_by(User.id)).scalars()]}


# ------------------------------------------------------------------ mail
class AttachmentIn(BaseModel):
    filename: str
    content_type: str
    content_b64: str


class InboundIn(BaseModel):
    mailbox: str
    from_addr: str
    to: list[str] = []
    subject: str
    body: str
    in_reply_to: str | None = None
    provider_message_id: str | None = None
    attachments: list[AttachmentIn] = []


def _mail_allowed(user: User, mailbox: str) -> None:
    if mailbox not in {"sales", "purchase"}:
        raise Invalid("mailbox must be sales or purchase")
    if not can(user, "mail.simulate"):
        raise Forbidden("mail simulator not permitted")


@router.post("/mail/inbound", status_code=201)
def inbound(body: InboundIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """API-03 mail simulator (UI-PL-08). Same ingest path as live mail (CK-IN-01). Content is untrusted."""
    if not get_settings().is_dev:
        raise Forbidden("mail simulator is disabled outside development/demo")
    _mail_allowed(user, body.mailbox)
    atts = []
    for a in body.attachments:
        data = base64.b64decode(a.content_b64)
        if len(data) > 10 * 1024 * 1024:
            raise Invalid("attachment too large")
        atts.append(mail.InboundAttachment(a.filename, a.content_type, data))
    msg, created = mail.ingest(db, mail.InboundMail(mailbox=body.mailbox, from_addr=body.from_addr, to_addrs=body.to or [f"{body.mailbox}@company.example"],
                                                    subject=body.subject, body_text=body.body, provider_message_id=body.provider_message_id,
                                                    in_reply_to=body.in_reply_to, attachments=atts, source="simulator"))
    audit.record(db, user.id, "mail.simulated", "mail_message", msg.id, {"mailbox": body.mailbox, "duplicate": not created})
    db.commit()
    return {"message_id": msg.id, "thread_id": msg.thread_id, "duplicate": not created}


@router.post("/mail/inbound/eml", status_code=201)
async def inbound_eml(mailbox: str = Form(...), file: UploadFile = File(...), user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Mail simulator, .eml upload. Disabled outside development/demo like /mail/inbound: in pilot and production, inbound
    mail comes only from the connected mailbox (security hardening, 05-Dec-2026)."""
    if not get_settings().is_dev:
        raise Forbidden("mail simulator is disabled outside development/demo")
    _mail_allowed(user, mailbox)
    raw = await file.read()
    if len(raw) > 20 * 1024 * 1024:
        raise Invalid("file too large")
    msg, created = mail.ingest(db, mail.parse_eml(raw, mailbox))
    audit.record(db, user.id, "mail.simulated", "mail_message", msg.id, {"mailbox": mailbox, "source": "eml", "duplicate": not created})
    db.commit()
    return {"message_id": msg.id, "thread_id": msg.thread_id, "duplicate": not created}


def _mailboxes_for(user: User) -> set[str]:
    boxes = set()
    if can(user, "sales.read"):
        boxes.add("sales")
    if can(user, "procurement.read"):
        boxes.add("purchase")
    return boxes


@router.get("/mail/messages")
def messages(mailbox: str | None = None, direction: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    boxes = _mailboxes_for(user)
    q = select(MailMessage).order_by(MailMessage.received_at.desc()).limit(300)
    out = []
    for m in db.execute(q).scalars():
        if m.mailbox not in boxes or (mailbox and m.mailbox != mailbox) or (direction and m.direction != direction):
            continue
        out.append(row(m, {"body_text"}) | {"snippet": m.body_text[:160]})
    return {"items": out, "total": len(out)}


@router.get("/mail/messages/{mid}")
def message(mid: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    m = db.get(MailMessage, mid)
    if m is None or m.mailbox not in _mailboxes_for(user):
        raise NotFound("message not found")
    out = row(m)
    out["attachments"] = [row(a) for a in (db.get(Artifact, aid) for aid in m.attachment_ids) if a]
    return out


@router.get("/threads/{tid}")
def thread(tid: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    t = db.get(ConversationThread, tid)
    if t is None or t.mailbox not in _mailboxes_for(user):
        raise NotFound("thread not found")
    out = row(t)
    out["messages"] = rows(db.execute(select(MailMessage).where(MailMessage.thread_id == tid).order_by(MailMessage.received_at)).scalars())
    return out


@router.get("/artifacts/{aid}")
def artifact(aid: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    art, data = artifacts.read(db, aid)
    if art.entity_type == "mail_message":
        m = db.get(MailMessage, art.entity_id)
        if m is None or m.mailbox not in _mailboxes_for(user):
            raise NotFound("artifact not found")
    elif art.kind == "quotation_pdf" and not can(user, "sales.read"):
        raise NotFound("artifact not found")
    elif art.kind in {"po_pdf", "rfq_pdf", "sq_review_evidence"} and not can(user, "procurement.read"):
        raise NotFound("artifact not found")
    elif art.kind == "master_data_import":
        from app.platform import mdm

        if not mdm.can_write(user, art.entity_id or ""):  # source files of imports: the data type's maintainers only
            raise NotFound("artifact not found")
    # Attachments are served as downloads, never rendered inline (untrusted content).
    return Response(data, media_type="application/octet-stream", headers={"Content-Disposition": f'attachment; filename="{art.filename}"',
                                                                          "X-Content-Type-Options": "nosniff"})


# ------------------------------------------------------------------ agents / tasks / workflows
@router.get("/agents")
def agents(user: User = Depends(require("agents.read")), db: Session = Depends(get_db)):
    out = []
    for aid, name in AGENTS.items():
        caps = []
        for c in CAPABILITIES.values():
            if c.agent_id == aid:
                why = controls.is_paused(db, aid, c.name)  # reason string or None
                caps.append({"name": c.name, "level": c.level, "description": c.description,
                             "paused": bool(why) and why != "emergency_stop", "pause_reason": why})
        counts = dict(db.execute(select(Task.status, func.count(Task.id)).where(Task.agent_id == aid).group_by(Task.status)).all())
        ctl = db.get(AgentControl, aid)
        out.append({"agent_id": aid, "name": name, "stub": aid not in {"AG-02", "AG-04"}, "paused": bool(ctl and ctl.paused),
                    "pause_reason": ctl.reason if ctl else None, "capabilities": caps, "task_counts": counts,
                    "llm_tool_allowlist": llm_allowlist(aid)})
    stop = db.get(AgentControl, controls.EMERGENCY)
    jobs = rows(db.execute(select(JobLock)).scalars())
    return {"agents": out, "emergency_stop": bool(stop and stop.paused), "jobs": jobs}


@router.get("/tasks")
def tasks(agent_id: str | None = None, status: str | None = None, capability: str | None = None, limit: int = 200,
          user: User = Depends(require("agents.read")), db: Session = Depends(get_db)):
    q = select(Task).order_by(Task.created_at.desc()).limit(min(limit, 500))
    if agent_id:
        q = q.where(Task.agent_id == agent_id)
    if status:
        q = q.where(Task.status == status)
    if capability:
        q = q.where(Task.capability == capability)
    p = policies.get(db, "sla")
    items = []
    for t in db.execute(q).scalars():
        r = row(t, {"input", "result"})
        r["sla"] = sla.task_view(db, t, p)
        items.append(r)
    return {"items": items}


@router.get("/tasks/{tid}")
def task(tid: str, user: User = Depends(require("agents.read")), db: Session = Depends(get_db)):
    t = db.get(Task, tid)
    if t is None:
        raise NotFound("task not found")
    out = row(t)
    out["sla"] = sla.task_view(db, t)
    out["tool_calls"] = rows(db.execute(select(ToolCall).where(ToolCall.task_id == tid)).scalars())
    out["llm_runs"] = rows(db.execute(select(AgentRun).where(AgentRun.task_id == tid)).scalars())
    return out


@router.get("/daily-summaries")
def daily_summaries(agent_id: str | None = None, user: User = Depends(require("agents.read")), db: Session = Depends(get_db)):
    """P-02 §10 Daily Activity Summaries (JOB-08), newest first."""
    from app.platform import daily_summary

    return {"items": daily_summary.listing(db, agent_id)}


@router.get("/daily-summaries/{aid}")
def daily_summary_detail(aid: str, user: User = Depends(require("agents.read")), db: Session = Depends(get_db)):
    import json

    art, data = artifacts.read(db, aid)
    if art.kind != "daily_summary":
        raise NotFound("daily summary not found")
    return {"id": art.id, "agent_id": art.entity_id, "sha256": art.sha256, **json.loads(data)}


@router.get("/workflows")
def workflows(status: str | None = None, user: User = Depends(require("agents.read")), db: Session = Depends(get_db)):
    q = select(Workflow).order_by(Workflow.created_at.desc()).limit(200)
    if status:
        q = q.where(Workflow.status == status)
    items = []
    for wf in db.execute(q).scalars():
        r = row(wf, {"state"})
        r["sla"] = sla.workflow_view(db, wf)
        items.append(r)
    return {"items": items}


@router.get("/workflows/{wid}")
def workflow_detail(wid: str, user: User = Depends(require("agents.read")), db: Session = Depends(get_db)):
    wf = db.get(Workflow, wid)
    if wf is None:
        raise NotFound("workflow not found")
    out = row(wf)
    out["sla"] = sla.workflow_view(db, wf)
    out["tasks"] = rows(db.execute(select(Task).where(Task.workflow_id == wid).order_by(Task.created_at)).scalars(), {"input"})
    return out


@router.get("/traces/{trace_id}")
def trace(trace_id: str, user: User = Depends(require("agents.read")), db: Session = Depends(get_db)):
    """End-to-end view of one trace (CK-MA-01): tasks, workflows, events, approvals and audit across agents."""
    return {
        "trace_id": trace_id,
        "workflows": rows(db.execute(select(Workflow).where(Workflow.trace_id == trace_id).order_by(Workflow.created_at)).scalars(), {"state"}),
        "tasks": rows(db.execute(select(Task).where(Task.trace_id == trace_id).order_by(Task.created_at)).scalars(), {"input", "result"}),
        "events": rows(db.execute(select(Event).where(Event.trace_id == trace_id).order_by(Event.occurred_at)).scalars()),
        "approvals": rows(db.execute(select(Approval).where(Approval.trace_id == trace_id).order_by(Approval.created_at)).scalars(), {"package"}),
        "audit": rows(db.execute(select(AuditLog).where(AuditLog.trace_id == trace_id).order_by(AuditLog.id)).scalars()),
    }


@router.get("/events")
def list_events(event_type: str | None = None, user: User = Depends(require("agents.read")), db: Session = Depends(get_db)):
    q = select(Event).order_by(Event.occurred_at.desc()).limit(300)
    if event_type:
        q = q.where(Event.event_type == event_type)
    return {"items": rows(db.execute(q).scalars())}


@router.get("/stream")
async def stream(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """API-67 SSE: new notifications for this user/roles and a heartbeat; RBAC applied per user.

    The request session (the same one current_user used) is closed before streaming starts. FastAPI runs a yield
    dependency's cleanup only after the response ends, so without this every open console tab held one pooled
    connection ('idle in transaction') for its whole life. With production's pool (4 + 2) a few tabs plus the workers
    exhausted it: requests waited 30 s (QueuePool timeout), pages stayed empty after sign-in and the liveness probe
    failed (production 07-Dec-2026). Each poll below uses its own short session."""
    uid, roles = user.id, list(user.roles)
    db.close()

    from app.platform import presence

    async def gen():
        # An open stream = a connected console (MAIL_POLL_REQUIRES_PRESENCE gates the Outlook poll on it). The finally
        # also runs when the client goes away and the server cancels the generator.
        presence.opened()
        try:
            last_id = 0
            with SessionLocal() as db:
                last_id = db.execute(select(func.max(Notification.id))).scalar() or 0
            while True:
                if await request.is_disconnected():
                    break
                with SessionLocal() as db:
                    q = select(Notification).where(Notification.id > last_id, or_(Notification.user_id == uid, Notification.role.in_(roles)))
                    for n in db.execute(q.order_by(Notification.id)).scalars():
                        last_id = max(last_id, n.id)
                        yield f"event: notification\ndata: {json.dumps(row(n))}\n\n"
                    mx = db.execute(select(func.max(Notification.id))).scalar() or 0
                    last_id = max(last_id, mx)
                yield f"event: heartbeat\ndata: {json.dumps({'at': now().isoformat()})}\n\n"
                await asyncio.sleep(3)
        finally:
            presence.closed()

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


class PauseIn(BaseModel):
    capability: str | None = None
    reason: str | None = None


@router.post("/agents/{agent_id}/pause")
def pause(agent_id: str, body: PauseIn, user: User = Depends(require("agents.control")), db: Session = Depends(get_db)):
    if agent_id not in AGENTS:
        raise NotFound("unknown agent")
    scope = f"{agent_id}:{body.capability}" if body.capability else agent_id
    controls.set_pause(db, scope, True, user.id, body.reason)
    db.commit()
    return {"scope": scope, "paused": True}


@router.post("/agents/{agent_id}/resume")
def resume(agent_id: str, body: PauseIn, user: User = Depends(require("agents.control")), db: Session = Depends(get_db)):
    scope = f"{agent_id}:{body.capability}" if body.capability else agent_id
    controls.set_pause(db, scope, False, user.id, body.reason)
    db.commit()
    return {"scope": scope, "paused": False}


class StopIn(BaseModel):
    active: bool
    reason: str


@router.post("/emergency-stop")
def emergency_stop(body: StopIn, user: User = Depends(require("emergency_stop")), db: Session = Depends(get_db)):
    """API-71: halts every agent task claim and every execution (send) immediately."""
    controls.set_pause(db, controls.EMERGENCY, body.active, user.id, body.reason)
    db.commit()
    return {"emergency_stop": body.active}


def _policy_view(db: Session, user: User, key: str) -> dict:
    """Value in force plus version metadata. The margin floor is commercial-confidential: shown only to
    `policies.margin_view` holders (Sales Head, Finance, Management, Auditor), masked for the others (ADR-022)."""
    row_ = db.get(Policy, key)
    value = policies.get(db, key)
    masked = False
    if key == "quotation" and not can(user, "policies.margin_view"):
        value = {**value, "min_margin_pct": None}
        masked = True
    perm = "policies.financial_write" if policies.is_financial(key) else "policies.write"
    nxt = next((h for h in policies.history(db, key) if h["state"] in {"scheduled", "due"}), None)
    return {"key": key, "value": value, "description": policies.DEFAULTS[key]["description"],
            "financial": policies.is_financial(key), "version": row_.version if row_ else 0,
            "effective_from": row_.effective_from if row_ else None, "row_version": row_.row_version if row_ else 0,
            "updated_by": row_.updated_by if row_ else None, "updated_at": row_.updated_at if row_ else None,
            "can_edit": can(user, perm), "edit_permission": perm, "masked": masked,
            "requires_sign_off": policies.is_financial(key), "versioned": key not in policies.UNVERSIONED,
            "scheduled": ({"version": nxt["version"], "effective_from": nxt["effective_from"], "created_by": nxt["created_by"]}
                          if nxt else None)}


def _visible_keys() -> list[str]:
    return [k for k in policies.DEFAULTS if k != "fault_injection" or get_settings().is_dev]


@router.get("/policies")
def list_policies(user: User = Depends(require("policies.read")), db: Session = Depends(get_db)):
    """API-72: every policy with its value in force, version, effective time, any scheduled change and whether the
    caller may edit it. (Response keeps the earlier {key: {value, description}} shape and adds fields.)"""
    return {k: _policy_view(db, user, k) for k in _visible_keys()}


class PolicyIn(BaseModel):
    value: dict
    reason: str | None = None
    sign_off_ref: str | None = None
    effective_from: datetime | None = None


@router.put("/policies/{key}")
def put_policy(key: str, body: PolicyIn, request: Request, user: User = Depends(require("policies.read")),
               db: Session = Depends(get_db)):
    """S-5: a change is a new version (validated, append-only, audited with old and new value). Approval and financial
    policies need policies.financial_write and a sign-off reference; others policies.write. If-Match (row_version)
    is required. A future effective_from schedules the version (JOB-14 activates it). Changing an approval policy
    re-derives every pending approval in the same transaction."""
    if key not in policies.DEFAULTS:
        raise NotFound("unknown policy")
    perm = "policies.financial_write" if policies.is_financial(key) else "policies.write"
    if not can(user, perm):
        raise Forbidden(f"requires {perm}" + (" (approval and financial policies are not a technical administrator's "
                                              "authority)" if policies.is_financial(key) else ""), code="FORBIDDEN")
    if key == "fault_injection":
        if not get_settings().is_dev:
            raise Forbidden("fault injection is development-only")
    else:
        row_ = db.get(Policy, key)
        check_if_match(request, row_.row_version if row_ else 0)
    pv = policies.put(db, key, body.value, user.id, reason=body.reason, sign_off_ref=body.sign_off_ref,
                      effective_from=body.effective_from)
    db.commit()
    out = _policy_view(db, user, key)
    if isinstance(pv, PolicyVersion):
        out["written_version"] = pv.version
        out["applied"] = out["version"] == pv.version
    return out


@router.get("/policies/{key}/versions")
def policy_versions(key: str, user: User = Depends(require("policies.read")), db: Session = Depends(get_db)):
    """Version history, newest first: value, the value it replaced, who, why, sign-off reference, effective time and
    state (active, superseded, scheduled, due)."""
    if key not in _visible_keys():
        raise NotFound("unknown policy")
    items = policies.history(db, key)
    if key == "quotation" and not can(user, "policies.margin_view"):
        for h in items:
            for f in ("value", "previous_value"):
                if h[f]:
                    h[f] = {**h[f], "min_margin_pct": None}
    return {"key": key, "items": items, "total": len(items)}


def _mask_audit(user: User, items: list[dict]) -> list[dict]:
    """Policy-change entries carry the old and new values; mask the quotation margin floor for callers without
    `policies.margin_view`. Sensitive master data (credit, prices, purchase prices, routing costs) shows values only to
    users who may read that data. The stored row and its hash are untouched (the chain is verified server-side)."""
    from app.platform import mdm

    items = [mdm.mask_audit_details(user, it) for it in items]
    if can(user, "policies.margin_view"):
        return items
    for it in items:
        if it.get("entity_type") == "policy" and it.get("entity_id") == "quotation" and isinstance(it.get("details"), dict):
            d = dict(it["details"])
            for k, v in d.items():
                if isinstance(v, dict) and "min_margin_pct" in v:
                    d[k] = {**v, "min_margin_pct": None}
            it["details"], it["masked"] = d, True
    return items


@router.get("/audit")
def audit_log(entity_id: str | None = None, actor: str | None = None, limit: int = 300,
              user: User = Depends(require("audit.read")), db: Session = Depends(get_db)):
    q = select(AuditLog).order_by(AuditLog.id.desc()).limit(min(limit, 1000))
    if entity_id:
        q = q.where(AuditLog.entity_id == entity_id)
    if actor:
        q = q.where(AuditLog.actor == actor)
    return {"items": _mask_audit(user, rows(db.execute(q).scalars()))}


@router.get("/audit/verify")
def audit_verify(user: User = Depends(require("audit.read")), db: Session = Depends(get_db)):
    ok, bad = audit.verify_chain(db)
    return {"intact": ok, "first_bad_id": bad}


@router.get("/audit/{entity_id}/history")
def entity_history(entity_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Activity timeline for one entity (UI-SA-09). Visible to users who can read sales or procurement."""
    if not (can(user, "sales.read") or can(user, "procurement.read") or can(user, "audit.read")):
        raise Forbidden("not permitted")
    return {"items": _mask_audit(user, rows(db.execute(select(AuditLog).where(AuditLog.entity_id == entity_id).order_by(AuditLog.id)).scalars()))}


@router.get("/notifications")
def notifications(unread: bool = False, user: User = Depends(current_user), db: Session = Depends(get_db)):
    q = select(Notification).where(or_(Notification.user_id == user.id, Notification.role.in_(user.roles))).order_by(Notification.id.desc()).limit(200)
    items = [row(n) for n in db.execute(q).scalars() if not unread or not n.read]
    return {"items": items, "unread": sum(1 for i in items if not i["read"])}


@router.post("/notifications/{nid}/read")
def read_notification(nid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    n = db.get(Notification, nid)
    if n is None or not (n.user_id == user.id or n.role in user.roles):
        raise NotFound("notification not found")
    n.read = True
    db.commit()
    return {"ok": True}


# ------------------------------------------------------------------ dev tools (development/demo only)
@router.post("/dev/run-job/{job_id}")
def run_job(job_id: str, user: User = Depends(require("agents.control")), db: Session = Depends(get_db)):
    if not get_settings().is_dev:
        raise Forbidden("development only")
    from app.platform.scheduler import JOBS, run_job as _run

    job = next((j for j in JOBS if j.id == job_id), None)
    if job is None:
        raise NotFound("unknown job")
    # The job uses its own sessions and row-locks its lease; end this request's transaction first.
    db.commit()
    return {"job_id": job_id, "detail": _run(job, owner=f"manual:{user.id}")}


@router.get("/metrics")
def metrics(user: User = Depends(require("agents.read")), db: Session = Depends(get_db)):
    """CK-MO-01: queue age, task counts, approvals pending, LLM cost, adapter errors (JSON; Prometheus text at /metrics)."""
    return collect_metrics(db)


def collect_metrics(db: Session) -> dict:
    from app.core.timeutil import aware

    queued = db.execute(select(Task).where(Task.status.in_(["created", "retry_wait"]))).scalars().all()
    oldest = max(((now() - aware(t.created_at)).total_seconds() for t in queued), default=0)
    return {
        "tasks_by_status": dict(db.execute(select(Task.status, func.count(Task.id)).group_by(Task.status)).all()),
        "queue_depth": len(queued), "queue_oldest_age_s": int(oldest),
        "approvals_pending": db.execute(select(func.count(Approval.id)).where(Approval.status == "pending")).scalar(),
        "llm_calls": db.execute(select(func.count(AgentRun.id))).scalar(),
        "llm_cost_inr": str(sum((r[0] or 0) for r in db.execute(select(AgentRun.cost_inr)))),
        "tool_errors": db.execute(select(func.count(ToolCall.id)).where(ToolCall.status != "ok")).scalar(),
        "events_dead_letter": db.execute(select(func.count(Event.id)).where(Event.dead_letter.is_(True))).scalar(),
        "workflows_by_status": dict(db.execute(select(Workflow.status, func.count(Workflow.id)).group_by(Workflow.status)).all()),
    }
