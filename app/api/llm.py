"""LLM gateway status for the console (read-only). PROPOSED addition, see docs/architecture/llm-gateway.md.

GET /api/v1/llm/gateway   mode, gateway health (no model call), routing policy, configured limits, in-flight calls
GET /api/v1/llm/stats     model-call statistics over a window, from agent_runs: by alias/model/agent, error
                          categories, rate-limit and back-pressure events, retries, fallbacks, escalations, latency

Never returned: key values, the provider key, prompts, completions. Key and model administration is NOT exposed to the
application at all (master key only, infrastructure administrators). Pause / resume / emergency stop stay on the
existing /api/v1/agents/{id}/pause and /api/v1/emergency-stop endpoints (application-level enforcement).
"""
from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.api.deps import require
from app.core.config import get_settings
from app.core.timeutil import now
from app.db import get_db
from app.models.platform import AgentRun, User
from app.platform import controls, llm_client, model_routing, runtime, skills

router = APIRouter(prefix="/api/v1/llm", tags=["llm-gateway"])


@router.get("/gateway")
def gateway(user: User = Depends(require("agents.read")), db: Session = Depends(get_db)):
    s = get_settings()
    return {
        "mode": s.llm_mode,
        "health": llm_client.gateway_health(),
        "aliases": list(model_routing.ALIASES),
        "routing": model_routing.policy_table(skills.registry()),
        "identities": {name: bool(getattr(s, attr).get_secret_value()) for name, attr in llm_client.IDENTITIES.items()},
        "limits": {
            "request_timeout_s": s.llm_request_timeout_seconds, "max_retries": s.llm_max_retries,
            "retry_max_wait_s": s.llm_retry_max_wait_s, "max_concurrency_per_agent": s.llm_max_concurrency_per_agent,
            "admission_wait_s": s.llm_admission_wait_s, "worker_count": s.worker_count,
            "max_inflight_tasks_per_agent": runtime.max_inflight_per_agent(), "daily_budget_inr": s.llm_daily_budget_inr,
            "fallback_enabled": s.llm_fallback_enabled, "escalation_enabled": s.llm_escalation_enabled,
            "note": "Gateway rate limits, budgets and model allowlists per key are in ../litellm-gateway/keys.yaml.",
        },
        "in_flight": dict(llm_client.admission.in_flight),
        "agents": {a: {"paused": controls.is_paused(db, a)} for a in ("AG-02", "AG-04")},
    }


@router.get("/stats")
def stats(minutes: int = Query(60, ge=5, le=129600), agent_id: str | None = None,  # up to 90 days (Operations & Cost)
          user: User = Depends(require("agents.read")), db: Session = Depends(get_db)):
    since = now() - timedelta(minutes=minutes)
    w = [AgentRun.created_at >= since]
    if agent_id:
        w.append(AgentRun.agent_id == agent_id)
    ok = func.sum(case((AgentRun.status == "ok", 1), else_=0))

    def group(col):
        q = (select(col, func.count(AgentRun.id), ok, func.coalesce(func.sum(AgentRun.input_tokens), 0),
                    func.coalesce(func.sum(AgentRun.output_tokens), 0), func.coalesce(func.sum(AgentRun.cost_inr), 0),
                    func.coalesce(func.avg(AgentRun.latency_ms), 0))
             .where(*w).group_by(col).order_by(func.count(AgentRun.id).desc()))
        return [{"key": k or "unknown", "calls": n, "ok": int(o or 0), "input_tokens": int(i), "output_tokens": int(out),
                 "cost_inr": str(round(c, 4)), "avg_latency_ms": int(lat)} for k, n, o, i, out, c, lat in db.execute(q)]

    errors = dict(db.execute(select(AgentRun.error_category, func.count(AgentRun.id))
                             .where(*w, AgentRun.error_category.is_not(None)).group_by(AgentRun.error_category)).all())
    routes = dict(db.execute(select(AgentRun.route, func.count(AgentRun.id)).where(*w).group_by(AgentRun.route)).all())
    # gateway guardrail blocks per guardrail name (agent_runs.error = "blocked by gateway guardrail <name>")
    guardrails = {str(e).rsplit(" ", 1)[-1]: n for e, n in db.execute(
        select(AgentRun.error, func.count(AgentRun.id)).where(*w, AgentRun.error_category == "guardrail_blocked")
        .group_by(AgentRun.error)).all()}
    p = db.execute(select(func.percentile_cont(0.5).within_group(AgentRun.latency_ms),
                          func.percentile_cont(0.95).within_group(AgentRun.latency_ms),
                          func.coalesce(func.sum(AgentRun.retries), 0)).where(*w)).one()
    calls, okc = db.execute(select(func.count(AgentRun.id), func.coalesce(ok, 0)).where(*w)).one()
    return {
        "window_minutes": minutes, "since": since.isoformat(), "agent_id": agent_id,
        "totals": {"calls": calls, "failed": calls - int(okc)},
        "by_alias": group(AgentRun.model_alias), "by_model": group(AgentRun.model), "by_agent": group(AgentRun.agent_id),
        "errors_by_category": errors,
        "guardrail_blocks": guardrails,
        "rate_limit_events": int(errors.get("rate_limited", 0)), "backpressure_events": int(errors.get("backpressure", 0)),
        "fallbacks": int(routes.get("fallback", 0)), "escalations": int(routes.get("escalation", 0)),
        "retries": int(p[2]), "latency_ms": {"p50": int(p[0] or 0), "p95": int(p[1] or 0)},
    }
