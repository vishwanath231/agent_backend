"""FastAPI application factory."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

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


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    setup_logging()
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
    yield
    if pool:
        pool.stop()
    if sched:
        sched.stop()


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title="AG-02 Sales & AG-04 Procurement Agents", version="0.1.0", lifespan=lifespan,
                  docs_url="/api/docs" if s.is_dev else None, openapi_url="/api/openapi.json")
    app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in s.cors_origins.split(",") if o.strip()],
                       allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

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

    from app.api import approvals, auth, llm, mail_connections, platform, procurement, sales, skills, usage

    for r in (auth.router, sales.router, procurement.router, approvals.router, platform.router, skills.router, usage.router, llm.router,
              mail_connections.router, mail_connections.callback_router):
        app.include_router(r)

    @app.get("/healthz")
    def healthz():
        return {"status": "ok"}

    @app.get("/readyz")
    def readyz():
        from app.db import engine

        with engine().connect() as c:
            c.execute(text("SELECT 1"))
        return {"status": "ready"}

    @app.get("/metrics", response_class=PlainTextResponse)
    def prom_metrics():
        """Prometheus text format; bind to an internal network in production."""
        from app.api.platform import collect_metrics
        from app.db import SessionLocal

        with SessionLocal() as db:
            m = collect_metrics(db)
        lines = [f'app_tasks{{status="{k}"}} {v}' for k, v in m["tasks_by_status"].items()]
        lines += [f"app_queue_depth {m['queue_depth']}", f"app_queue_oldest_age_seconds {m['queue_oldest_age_s']}",
                  f"app_approvals_pending {m['approvals_pending']}", f"app_llm_cost_inr {m['llm_cost_inr']}",
                  f"app_tool_errors_total {m['tool_errors']}", f"app_events_dead_letter {m['events_dead_letter']}"]
        lines += _llm_metric_lines()
        return "\n".join(lines) + "\n"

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


app = create_app()
