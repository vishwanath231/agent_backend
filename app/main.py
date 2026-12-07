"""FastAPI application factory."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from functools import lru_cache

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from sqlalchemy import text

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.logging import new_trace_id, setup_logging, trace_id_var
from app.core.security import limiter

log = logging.getLogger(__name__)


def load_agents() -> None:
    """Import modules that register capabilities, workflows, hashers and subscriptions."""
    import app.agents.procurement.capabilities  # noqa: F401
    import app.agents.procurement.workflows  # noqa: F401
    import app.agents.sales.capabilities  # noqa: F401
    import app.agents.sales.wf01  # noqa: F401
    import app.agents.stubs.peers  # noqa: F401
    import app.agents.subscriptions  # noqa: F401
    import app.agents.tool_registry  # noqa: F401
    import app.api.procurement  # noqa: F401  (AP-SUP-SELECT hook)

    from app.platform import skills

    errors = skills.reset_registry().check()  # runtime skills: metadata, files, tools, capabilities, schemas
    for e in errors:
        log.error("runtime skill check: %s", e)
    if errors and not get_settings().is_dev:
        raise RuntimeError(f"{len(errors)} runtime skill error(s); refusing to start (see log)")


def init_data() -> None:
    """Schema check (+ optional migration) and seeds. Tables are only ever created by Alembic revisions."""
    from app import migrate
    from app.db import SessionLocal, engine
    from app.seed import seed_demo, seed_system

    s = get_settings()
    if s.migrate_on_start:  # single-process development convenience; compose uses the one-shot `migrate` service
        migrate.upgrade()
    rev = migrate.assert_at_head(engine())  # refuse to run against a schema that does not match the code
    log.info("database schema at %s", rev)
    with SessionLocal() as db:
        n = seed_demo(db) if s.seed_demo_data else seed_system(db)
        db.commit()
        if n:
            log.info("seeded %d row(s) (%s)", n, "system + demo" if s.seed_demo_data else "system")


def check_environment() -> None:
    """Start-up report of the effective profile (no secret values) and, in pilot/production, the least-privilege check
    of the database role: an API connected as the schema owner or a superuser refuses to start."""
    import json

    from app.core.config import summary, validate_profile
    from app.db import engine
    from app.platform import ops

    s = get_settings()
    log.info("configuration profile %s", json.dumps(summary(s), default=str))
    for level, key, msg in validate_profile(s):
        if level == "warning":
            log.warning("configuration %s: %s", key, msg)
    if s.is_live:
        with engine().connect() as c:
            problems = ops.db_role_problems(c)
        if problems:
            raise RuntimeError("database role refused for a live profile: " + "; ".join(problems))
        from app.db import SessionLocal
        from app.platform import masterdata

        with SessionLocal() as db:
            synthetic = masterdata.simulated_counts(db)
        if synthetic:
            raise RuntimeError("synthetic (fixture) master data present in a live profile: "
                               + ", ".join(f"{k}={v}" for k, v in synthetic.items())
                               + ". Production uses only application-maintained records (Master Data import); restore a clean database")


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    setup_logging()
    check_environment()
    load_agents()
    init_data()
    pool = sched = None
    if s.run_workers:
        from app.platform.runtime import WorkerPool

        pool = WorkerPool(s.worker_count, s.worker_poll_s)
        pool.start()
    if s.run_scheduler:
        from app.platform.scheduler import Scheduler

        sched = Scheduler()
        sched.start()
    app.state.worker_pool, app.state.scheduler = pool, sched
    log.info("started: workers=%s scheduler=%s", pool.count if pool else 0, bool(sched))
    yield
    log.info("shutting down: claiming no new tasks, waiting up to %.0f s for tasks in progress", s.worker_shutdown_grace_s)
    if sched:
        sched.stop()
    if pool:
        pool.stop(s.worker_shutdown_grace_s)
    from app.db import dispose_engine

    dispose_engine()
    log.info("shutdown complete")


class BodyLimit:
    """Refuse request bodies over MAX_REQUEST_BYTES (413) and bodies without a length (411), before the app reads them."""

    def __init__(self, app, max_bytes: int):
        self.app, self.max_bytes = app, max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["method"] in {"POST", "PUT", "PATCH"}:
            h = dict(scope["headers"])
            cl = h.get(b"content-length", b"").decode()
            status = None
            if not cl and b"chunked" in h.get(b"transfer-encoding", b"").lower():
                status, code, title = 411, "LENGTH_REQUIRED", "request body without Content-Length"
            elif cl.isdigit() and int(cl) > self.max_bytes:
                status, code, title = 413, "PAYLOAD_TOO_LARGE", f"request body larger than {self.max_bytes} bytes"
            if status:
                resp = JSONResponse({"type": "about:blank", "title": title, "status": status, "code": code},
                                    status_code=status, media_type="application/problem+json")
                return await resp(scope, receive, send)
        return await self.app(scope, receive, send)


def create_app() -> FastAPI:
    s = get_settings()
    # API documentation and the OpenAPI schema only in development/test/demo (they map every route for an attacker)
    app = FastAPI(title="AG-02 Sales & AG-04 Procurement Agents", version="0.1.0", lifespan=lifespan,
                  docs_url="/api/docs" if s.is_dev else None, redoc_url=None,
                  openapi_url="/api/openapi.json" if s.is_dev else None)
    app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in s.cors_origins.split(",") if o.strip()],
                       allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
    app.add_middleware(BodyLimit, max_bytes=s.max_request_bytes)

    @app.middleware("http")
    async def trace_and_limits(request: Request, call_next):
        tp = request.headers.get("traceparent", "")
        parts = tp.split("-")
        tid = parts[1] if len(parts) == 4 and len(parts[1]) == 32 else new_trace_id()
        trace_id_var.set(tid)
        if request.url.path.startswith("/api/") and not request.url.path.startswith("/api/v1/auth/login"):
            key = request.cookies.get("sid") or (request.client.host if request.client else "anon")
            if not limiter.allow(f"api|{key}", s.api_rate_per_min):
                return JSONResponse({"type": "about:blank", "title": "rate limited", "status": 429, "code": "RATE_LIMITED",
                                     "trace_id": tid}, status_code=429, media_type="application/problem+json")
        resp = await call_next(request)
        resp.headers["X-Trace-Id"] = tid
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "same-origin"
        resp.headers["Content-Security-Policy"] = "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'"
        resp.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        resp.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        if s.cookie_secure:  # served over HTTPS (required in pilot/production)
            resp.headers["Strict-Transport-Security"] = "max-age=31536000"
        if request.url.path.startswith("/api/") and "cache-control" not in resp.headers:
            resp.headers["Cache-Control"] = "no-store"  # business data never stays in browser or proxy caches
        return resp

    @app.exception_handler(AppError)
    async def app_error(request: Request, exc: AppError):
        body = {"type": "about:blank", "title": exc.detail, "status": exc.status, "code": exc.code, "detail": exc.detail,
                "trace_id": trace_id_var.get(), **exc.extra}
        return JSONResponse(body, status_code=exc.status, media_type="application/problem+json")

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        return JSONResponse({"type": "about:blank", "title": "validation failed", "status": 422, "code": "VALIDATION_FAILED",
                             "errors": [{"loc": e["loc"], "msg": e["msg"]} for e in exc.errors()], "trace_id": trace_id_var.get()},
                            status_code=422, media_type="application/problem+json")

    from app.api import approvals, auth, flow, llm, mail_connections, master_data, platform, procurement, sales, skills, usage

    for r in (auth.router, sales.router, procurement.router, approvals.router, platform.router, skills.router, usage.router, llm.router,
              mail_connections.router, mail_connections.callback_router, master_data.router, flow.router):
        app.include_router(r)

    @app.get("/healthz")
    async def healthz():  # event loop, not the thread pool: liveness must not wait behind requests blocked on the DB pool
        return {"status": "ok"}

    @app.get("/readyz")
    def readyz(request: Request):
        """Readiness: database reachable, schema at the code's head revision, and this process's workers and scheduler
        running when enabled. 503 otherwise. No secrets, no business data."""
        from app import migrate
        from app.db import engine

        checks: dict[str, str] = {}
        ok = True
        try:
            with engine().connect() as c:
                c.execute(text("SELECT 1"))
                rev = migrate.current_revision(c)
            checks["database"] = "ok"
            head = _head_revision()
            checks["schema"] = "ok" if rev == head else f"at {rev}, code needs {head}"
            ok = rev == head
        except Exception:  # noqa: BLE001
            log.exception("readiness: database check failed")
            checks["database"], ok = "unreachable", False
        pool, sched = getattr(request.app.state, "worker_pool", None), getattr(request.app.state, "scheduler", None)
        if s.run_workers:
            alive = pool.alive() if pool else 0
            checks["workers"] = f"{alive}/{s.worker_count} running"
            ok = ok and alive == s.worker_count
        if s.run_scheduler:
            checks["scheduler"] = "running" if sched and sched.alive() else "stopped"
            ok = ok and checks["scheduler"] == "running"
        body = {"status": "ready" if ok else "not_ready", "checks": checks}
        return JSONResponse(body, status_code=200 if ok else 503)

    @app.get("/metrics", response_class=PlainTextResponse)
    def prom_metrics(request: Request):
        """Prometheus text format. Never proxied by the console; with METRICS_TOKEN set it needs that bearer token."""
        import hmac

        from app.api.platform import collect_metrics
        from app.db import SessionLocal
        from app.platform import ops

        token = s.metrics_token.get_secret_value()
        if token and not hmac.compare_digest(request.headers.get("authorization", "").encode(), f"Bearer {token}".encode()):
            return PlainTextResponse("unauthorised\n", status_code=401)
        with SessionLocal() as db:
            m = collect_metrics(db)
            snap = ops.snapshot(db)
        lines = [f'app_tasks{{status="{k}"}} {v}' for k, v in m["tasks_by_status"].items()]
        lines += [f"app_queue_depth {m['queue_depth']}", f"app_queue_oldest_age_seconds {m['queue_oldest_age_s']}",
                  f"app_approvals_pending {m['approvals_pending']}", f"app_llm_cost_inr {m['llm_cost_inr']}",
                  f"app_tool_errors_total {m['tool_errors']}", f"app_events_dead_letter {m['events_dead_letter']}"]
        lines += _llm_metric_lines()
        pool, sched = getattr(request.app.state, "worker_pool", None), getattr(request.app.state, "scheduler", None)
        hb = snap["scheduler"]["heartbeat_age_s"]
        audit_ok = {"ok": 1, "error": 0}.get(snap["audit"]["last_status"] or "", -1)
        lines += [f"app_workers_alive {pool.alive() if pool else 0}", f"app_scheduler_alive {int(bool(sched and sched.alive()))}",
                  f"app_scheduler_heartbeat_age_seconds {-1 if hb is None else hb}",
                  f"app_jobs_in_error {len(snap['scheduler']['jobs_in_error'])}",
                  f"app_tasks_expired_leases {snap['queue']['expired_leases']}",
                  f"app_approvals_oldest_pending_age_seconds {snap['approvals']['oldest_pending_age_s'] or 0}",
                  f"app_executions_failed_24h {snap['executions_24h']['by_status'].get('failed', 0)}",
                  f"app_executions_pending_too_long {snap['executions_24h']['pending_too_long']}",
                  f"app_llm_guardrail_blocks_24h {snap['llm_24h']['guardrail_blocked']}",
                  f"app_llm_budget_used_ratio {snap['llm_budget_today']['ratio'] or 0}",
                  f"app_sla_breaches_open {snap['sla_breaches_open']}",
                  f"app_emergency_stop {int(snap['emergency_stop'])}",
                  f"app_audit_chain_last_verification {audit_ok}"]
        return "\n".join(lines) + "\n"

    @app.post("/api/v1/internal/tick")
    async def internal_tick(request: Request):
        """Cloud Scheduler, every minute, with header "X-Tick-Token: <TICK_TOKEN>"; 404 while TICK_TOKEN is empty.

        Under Cloud Run request-based CPU the in-process scheduler and workers only get CPU while a request is open.
        This request wakes the scheduler, then stays open until a full pass has run (every due job) and the workers
        have been idle for 3 s, at most TICK_MAX_S. It runs nothing itself, so a tick racing the scheduler's own
        15 s loop cannot run a job twice (job locks), and an extra or missed tick changes timing only."""
        import asyncio
        import hmac
        import time

        from app.platform import presence

        def problem(status: int, code: str, title: str) -> JSONResponse:
            return JSONResponse({"type": "about:blank", "title": title, "status": status, "code": code,
                                 "trace_id": trace_id_var.get()}, status_code=status, media_type="application/problem+json")

        token = s.tick_token.get_secret_value()
        if not token:
            return problem(404, "NOT_FOUND", "not found")
        if not hmac.compare_digest(request.headers.get("x-tick-token", "").encode(), token.encode()):
            return problem(401, "UNAUTHORISED", "unauthorised")
        pool, sched = getattr(request.app.state, "worker_pool", None), getattr(request.app.state, "scheduler", None)
        start = time.monotonic()
        mark = sched.poke() if sched else None
        idle_s, timed_out = 0, True
        while time.monotonic() - start < s.tick_max_s:
            await asyncio.sleep(1)
            if (mark is not None and not sched.pass_done_since(mark)) or (pool and pool.busy()):
                idle_s = 0
                continue
            idle_s += 1
            if idle_s >= 3:  # workers poll every 0.5 s: a task the pass enqueued has been claimed by now
                timed_out = False
                break
        held = round(time.monotonic() - start, 1)
        if timed_out:
            log.warning("tick: still busy after %.0f s (scheduler pass or tasks in progress); the next tick continues", held)
        return {"held_s": held, "timed_out": timed_out,
                "scheduler_pass_done": bool(mark is not None and sched.pass_done_since(mark)),
                "workers_busy": pool.busy() if pool else 0, "consoles_connected": presence.count()}

    def _llm_metric_lines() -> list[str]:
        """Model calls by agent/alias/model/status and failures by category (labels only; never prompt content)."""
        from sqlalchemy import func, select

        from app.db import SessionLocal
        from app.models.platform import AgentRun
        from app.platform.llm_client import admission

        def esc(v) -> str:
            return str(v or "none").replace("\\", "").replace('"', "")

        out = []
        with SessionLocal() as db:
            q = (select(AgentRun.agent_id, AgentRun.model_alias, AgentRun.model, AgentRun.status, func.count(AgentRun.id),
                        func.coalesce(func.sum(AgentRun.input_tokens), 0), func.coalesce(func.sum(AgentRun.output_tokens), 0),
                        func.coalesce(func.sum(AgentRun.retries), 0))
                 .group_by(AgentRun.agent_id, AgentRun.model_alias, AgentRun.model, AgentRun.status))
            for a, al, mo, st, n, ti, to, rt in db.execute(q):
                lab = f'agent="{esc(a)}",alias="{esc(al)}",model="{esc(mo)}",status="{esc(st)}"'
                out += [f"app_llm_calls_total{{{lab}}} {n}", f"app_llm_input_tokens_total{{{lab}}} {ti}",
                        f"app_llm_output_tokens_total{{{lab}}} {to}", f"app_llm_retries_total{{{lab}}} {rt}"]
            q2 = (select(AgentRun.agent_id, AgentRun.error_category, func.count(AgentRun.id))
                  .where(AgentRun.error_category.is_not(None)).group_by(AgentRun.agent_id, AgentRun.error_category))
            out += [f'app_llm_errors_total{{agent="{esc(a)}",category="{esc(c)}"}} {n}' for a, c, n in db.execute(q2)]
        out += [f'app_llm_in_flight{{agent="{esc(a)}"}} {n}' for a, n in admission.in_flight.items()]
        return out

    # The React console is a separate service (agent-frontend repository). It serves the UI and reverse-proxies
    # /api to this API, so browsers stay same-origin (session cookie + CSRF header work without third-party cookies).
    return app


@lru_cache
def _head_revision() -> str:
    from app import migrate

    return migrate.head_revision()


app = create_app()
