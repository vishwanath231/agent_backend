"""Stage 13 production hardening: configuration profiles, authentication/authorisation, security headers, request limits,
readiness, metrics, operational alerts, audit verification job, graceful shutdown, user provisioning."""
from __future__ import annotations

import io
import json
import time

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.core.config import Settings, validate_profile
from tests.conftest import PW

GOOD_SECRET = "9f1c2e7a4b6d8e0f3a5c7e9b1d3f5a7c9e1b3d5f7a9c1e3b5d7f9a1c3e5b7d9f"


def live(**over) -> Settings:
    """A configuration that the production profile accepts; each test changes one thing."""
    base = dict(app_env="production", secret_key=GOOD_SECRET, database_url="postgresql+psycopg://agents_app:x@127.0.0.1:5432/manufacturing_agents",
                migration_database_url="", test_database_url="", cookie_secure=True, cors_origins="", seed_demo_data=False,
                demo_password="", demo_login_email="", llm_mode="gateway", llm_provider="", litellm_sales_api_key="k1", litellm_procurement_api_key="k2",
                mail_mode="simulator", allow_external_send=False, outlook_enabled=False, erp_mode="fixture",
                allow_simulated_integrations=True, session_ttl_hours=12, metrics_token="m" * 40, mail_allowed_recipients="")
    base.update(over)
    return Settings(_env_file=None, **base)


def errors(s: Settings) -> set[str]:
    return {k for level, k, _ in validate_profile(s) if level == "error"}


# ------------------------------------------------------------------ configuration profiles
def test_valid_production_and_pilot_profiles_are_accepted():
    assert errors(live()) == set()
    assert errors(live(app_env="pilot")) == set()
    dev = Settings(_env_file=None, app_env="development", database_url="postgresql+psycopg://a:b@127.0.0.1/x", demo_password="x",
                   seed_demo_data=True, llm_mode="mock", cookie_secure=False, cors_origins="http://localhost:5173")
    assert errors(dev) == set()  # development keeps its convenient defaults


@pytest.mark.parametrize("over,key", [
    ({"app_env": "prod"}, "APP_ENV"),                                   # a typo must not skip the live checks
    ({"app_env": "Staging"}, "APP_ENV"),
    ({"cookie_secure": False}, "COOKIE_SECURE"),
    ({"seed_demo_data": True}, "SEED_DEMO_DATA"),
    ({"demo_password": "shared-demo-pw"}, "DEMO_PASSWORD"),
    ({"demo_login_email": "admin@company.example"}, "DEMO_LOGIN_EMAIL"),  # passwordless sign-in
    ({"llm_mode": "mock"}, "LLM_MODE"),
    ({"cors_origins": "http://console.company.example"}, "CORS_ORIGINS"),
    ({"cors_origins": "*"}, "CORS_ORIGINS"),
    ({"database_url": "postgresql+psycopg://agents_app:x@127.0.0.1:5432/manufacturing_agents_test"}, "DATABASE_URL"),
    ({"allow_simulated_integrations": False}, "ALLOW_SIMULATED_INTEGRATIONS"),
    ({"secret_key": "short"}, "SECRET_KEY"),
    ({"secret_key": "change-me-change-me-change-me-change-me"}, "SECRET_KEY"),
    ({"secret_key": "a" * 64}, "SECRET_KEY"),
    ({"session_ttl_hours": 24}, "SESSION_TTL_HOURS"),
    ({"allow_external_send": True}, "EXTERNAL_SEND_AUTHORIZATION"),
    ({"erp_mode": "live"}, "ERP_MODE"),
    ({"mail_mode": "sendgrid"}, "MAIL_MODE"),
    ({"outlook_enabled": True}, "OUTLOOK_ENABLED"),
])
def test_live_profile_refuses_unsafe_settings(over, key):
    assert key in errors(live(**over))


def test_external_send_needs_written_authorisation_and_a_pilot_allowlist():
    assert "MAIL_ALLOWED_RECIPIENTS" in errors(live(app_env="pilot", allow_external_send=True, external_send_authorization="CHG-1"))
    assert errors(live(app_env="pilot", allow_external_send=True, external_send_authorization="CHG-1",
                       mail_allowed_recipients="pilot.buyer@company.example")) == set()
    warn = {k for level, k, _ in validate_profile(live(allow_external_send=True, external_send_authorization="CHG-1")) if level == "warning"}
    assert "MAIL_ALLOWED_RECIPIENTS" in warn  # production: allowed, but reported


def test_get_settings_refuses_an_unknown_app_env(monkeypatch):
    from app.core import config

    monkeypatch.setenv("APP_ENV", "prod")
    monkeypatch.setenv("SECRET_KEY", GOOD_SECRET)
    with pytest.raises(RuntimeError, match="APP_ENV"):
        config.get_settings.__wrapped__()


def test_configuration_check_cli_reports_without_secret_values(monkeypatch, capsys):
    from app.core import config

    for k, v in {"APP_ENV": "production", "SECRET_KEY": GOOD_SECRET, "COOKIE_SECURE": "false", "SEED_DEMO_DATA": "false",
                 "DEMO_PASSWORD": "", "LLM_MODE": "mock", "CORS_ORIGINS": "", "MIGRATION_DATABASE_URL": "", "TEST_DATABASE_URL": ""}.items():
        monkeypatch.setenv(k, v)
    assert config.check(["--json"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["accepted"] is False
    assert {"COOKIE_SECURE", "LLM_MODE", "ALLOW_SIMULATED_INTEGRATIONS"} <= {p["setting"] for p in out["problems"] if p["level"] == "error"}
    assert GOOD_SECRET not in json.dumps(out) and out["profile"]["secret_key"].startswith("set (64")


# ------------------------------------------------------------------ authentication and authorisation
# /auth/demo and /auth/demo-login answer only in non-live profiles with DEMO_LOGIN_EMAIL set (tests/test_demo_login.py)
PUBLIC = {"/api/v1/auth/login", "/api/v1/auth/demo", "/api/v1/auth/demo-login"}
# Machine-to-machine routes with their own shared-secret header instead of a session. Each one must be listed here AND
# proven to refuse a request without its token (404 while the token is unset, 401 for a wrong one):
# /api/v1/internal/tick -> tests/test_request_based_cpu.py::test_tick_is_off_without_a_token / ..._refuses_a_wrong_...
TOKEN_ROUTES = {"/api/v1/internal/tick"}


def _depends_on(dependant, fn) -> bool:
    return any(d.call is fn or _depends_on(d, fn) for d in dependant.dependencies)


def _flatten(routes):
    for r in routes:
        inner = getattr(r, "original_router", None)  # FastAPI wraps each included router
        if inner is not None:
            yield from _flatten(inner.routes)
        else:
            yield r


def _api_routes(app):
    return [r for r in _flatten(app.routes) if isinstance(r, APIRoute) and r.path.startswith("/api/")]


def test_every_api_route_requires_a_session(app):
    """Unauthorised API access prevention: no /api route is reachable without a session, except login."""
    from app.api.deps import current_user

    open_routes = [f"{sorted(r.methods)} {r.path}" for r in _api_routes(app)
                   if r.path not in PUBLIC | TOKEN_ROUTES and not _depends_on(r.dependant, current_user)]
    assert open_routes == []
    assert len(_api_routes(app)) > 90


def test_unauthenticated_and_csrf_less_requests_are_refused_on_every_route(client, login):
    s = login("sales.exec@company.example")
    anon = TestClient(client.app)
    checked = 0
    for r in _api_routes(client.app):
        if r.path in PUBLIC | TOKEN_ROUTES:  # TOKEN_ROUTES: refusal without the token is tested with each route
            continue
        path = r.path
        for name in r.param_convertors:
            path = path.replace("{" + name + "}", "1")
        method = sorted(r.methods)[0]
        res = anon.request(method, path)
        assert res.status_code == 401, (method, path, res.status_code)
        if method in {"POST", "PUT", "PATCH", "DELETE"}:
            res = s.tc.request(method, path)  # signed in, no X-CSRF-Token
            assert res.status_code == 403 and res.json()["code"] == "CSRF_FAILED", (method, path, res.text)
        checked += 1
    assert checked > 90


def test_unknown_account_spends_a_password_check_and_lockout_is_audited(client, monkeypatch):
    from app.api import auth as auth_api
    from app.db import SessionLocal
    from app.models.platform import AuditLog, User

    burned = []
    monkeypatch.setattr(auth_api, "burn_password_check", lambda pw: burned.append(pw))
    r = client.post("/api/v1/auth/login", json={"email": "nobody@company.example", "password": "x" * 12})
    assert r.status_code == 401 and burned == ["x" * 12]
    for _ in range(5):
        assert client.post("/api/v1/auth/login", json={"email": "stores@company.example", "password": "wrong-password"}).status_code == 401
    assert client.post("/api/v1/auth/login", json={"email": "stores@company.example", "password": PW}).status_code == 423
    with SessionLocal() as db:
        actions = [a.action for a in db.execute(select(AuditLog).where(AuditLog.entity_id == "USR-ST-01").order_by(AuditLog.id)).scalars()]
        assert actions.count("auth.login_failed") == 5 and actions[-1] == "auth.account_locked"
        assert db.get(User, "USR-ST-01").locked_until is not None


def test_password_change_rules_and_session_revocation(client, login):
    a, b = login("finance@company.example"), login("finance@company.example")  # two sessions of one user
    r = a.post("/api/v1/auth/password", json={"current_password": "wrong", "new_password": "A-much-longer-passphrase-1"})
    assert r.status_code == 400 and r.json()["code"] == "INVALID_CURRENT_PASSWORD"
    r = a.post("/api/v1/auth/password", json={"current_password": PW, "new_password": "short"})
    assert r.status_code == 422 and r.json()["code"] == "PASSWORD_POLICY"
    r = a.post("/api/v1/auth/password", json={"current_password": PW, "new_password": "finance-is-my-password"})
    assert r.status_code == 422 and "e-mail name" in r.text
    r = a.post("/api/v1/auth/password", json={"current_password": PW, "new_password": "Tall-river-stone-31"})
    assert r.status_code == 200 and r.json()["other_sessions_revoked"] >= 1
    assert a.get("/api/v1/auth/me").status_code == 200          # this session stays signed in
    assert b.get("/api/v1/auth/me").status_code == 401          # the other one is revoked
    anon = TestClient(client.app)
    assert anon.post("/api/v1/auth/login", json={"email": "finance@company.example", "password": PW}).status_code == 401
    assert anon.post("/api/v1/auth/login", json={"email": "finance@company.example", "password": "Tall-river-stone-31"}).status_code == 200


def test_operator_and_auditor_hold_no_business_authority_and_admin_holds_all():
    """Operator and auditor stay separated from business permissions (ADR-022); the administrator holds every
    permission in every module (ADR-025), including any permission added to the matrix later."""
    from app.core.security import PERMISSIONS, has_perm

    for role in ("agent_operator", "auditor"):
        for perm in ("sales.write", "procurement.write", "procurement.select", "approvals.decide", "policies.financial_write",
                     "sales.cost_view", "finance.override", "procurement.grn"):
            assert not has_perm([role], perm), (role, perm)
    assert [p for p in PERMISSIONS if not has_perm(["platform_admin"], p)] == []
    assert has_perm(["agent_operator"], "emergency_stop")
    for role in ("sales_exec", "purchase_exec", "finance"):
        assert not has_perm([role], "agents.control") and not has_perm([role], "policies.write")


# ------------------------------------------------------------------ headers, limits, hidden surfaces
def test_security_headers_on_api_responses(client):
    r = client.get("/api/v1/auth/me")
    h = r.headers
    assert h["Cache-Control"] == "no-store" and h["X-Frame-Options"] == "DENY" and h["X-Content-Type-Options"] == "nosniff"
    assert "frame-ancestors 'none'" in h["Content-Security-Policy"]
    assert h["Permissions-Policy"].startswith("camera=()") and h["Cross-Origin-Opener-Policy"] == "same-origin"
    assert "Strict-Transport-Security" not in h  # only when served over HTTPS (COOKIE_SECURE=true)


def test_request_body_limits():
    import asyncio

    from app.main import BodyLimit

    async def ok_app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    def call(headers, method="POST"):
        sent = []

        async def send(m):
            sent.append(m)

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        asyncio.run(BodyLimit(ok_app, 1000)({"type": "http", "method": method, "headers": headers, "path": "/"}, receive, send))
        return sent[0]["status"]

    assert call([(b"content-length", b"1001")]) == 413
    assert call([(b"transfer-encoding", b"chunked")]) == 411
    assert call([(b"content-length", b"1000")]) == 200
    assert call([(b"content-length", b"999999")], method="GET") == 200


def test_openapi_and_docs_hidden_outside_development(monkeypatch):
    import app.main as main

    monkeypatch.setattr(main, "get_settings", lambda: live())
    prod = main.create_app()
    assert prod.openapi_url is None and prod.docs_url is None
    c = TestClient(prod)
    assert c.get("/api/openapi.json").status_code == 404 and c.get("/api/docs").status_code == 404
    r = c.get("/healthz")
    assert r.headers["Strict-Transport-Security"] == "max-age=31536000"


def test_metrics_need_the_token_when_set_and_report_operational_gauges(monkeypatch, fresh_db):
    import app.main as main

    monkeypatch.setattr(main, "get_settings", lambda: live(metrics_token="t" * 40))
    c = TestClient(main.create_app())
    assert c.get("/metrics").status_code == 401
    assert c.get("/metrics", headers={"Authorization": "Bearer wrong"}).status_code == 401
    r = c.get("/metrics", headers={"Authorization": "Bearer " + "t" * 40})
    assert r.status_code == 200
    for g in ("app_scheduler_heartbeat_age_seconds", "app_workers_alive", "app_executions_failed_24h", "app_llm_guardrail_blocks_24h",
              "app_audit_chain_last_verification", "app_approvals_oldest_pending_age_seconds", "app_emergency_stop"):
        assert g in r.text


def test_mail_simulator_eml_upload_is_disabled_outside_development(client, login, monkeypatch):
    import app.api.platform as plat
    from app.db import SessionLocal
    from app.models.platform import AuditLog

    s = login("sales.exec@company.example")
    eml = b"From: buyer@customer.example\r\nTo: sales@company.example\r\nSubject: RFQ\r\nMessage-ID: <t1@x>\r\n\r\nPlease quote 10 pcs.\r\n"
    r = s.tc.post("/api/v1/mail/inbound/eml", data={"mailbox": "sales"}, files={"file": ("m.eml", io.BytesIO(eml), "message/rfc822")},
                  headers={"X-CSRF-Token": s.csrf})
    assert r.status_code == 201
    with SessionLocal() as db:
        assert db.execute(select(AuditLog).where(AuditLog.action == "mail.simulated", AuditLog.entity_id == r.json()["message_id"])).first()
    monkeypatch.setattr(plat, "get_settings", lambda: live())
    r = s.tc.post("/api/v1/mail/inbound/eml", data={"mailbox": "sales"}, files={"file": ("m.eml", io.BytesIO(eml), "message/rfc822")},
                  headers={"X-CSRF-Token": s.csrf})
    assert r.status_code == 403
    r = s.post("/api/v1/mail/inbound", json={"mailbox": "sales", "from_addr": "a@b.example", "subject": "x", "body": "y"})
    assert r.status_code == 403


# ------------------------------------------------------------------ readiness, operations, audit verification
def test_readiness_reports_schema_drift_as_not_ready(client, monkeypatch):
    import app.main as main

    r = client.get("/readyz")
    assert r.status_code == 200 and r.json() == {"status": "ready", "checks": {"database": "ok", "schema": "ok"}}
    monkeypatch.setattr(main, "_head_revision", lambda: "9999_future")
    r = client.get("/readyz")
    assert r.status_code == 503 and r.json()["status"] == "not_ready" and "9999_future" in r.json()["checks"]["schema"]


def test_operational_alerts_and_daily_audit_verification(fresh_db, monkeypatch):
    from datetime import timedelta

    from app.core.timeutil import now
    from app.db import SessionLocal
    from app.models.platform import Execution, Notification, Task
    from app.platform import ops, scheduler

    with SessionLocal() as db:
        codes = {a["code"] for a in ops.evaluate(ops.snapshot(db))}
    assert {"SCHEDULER_DOWN", "AUDIT_NOT_VERIFIED"} <= codes  # nothing has run yet

    from app.platform import audit

    with SessionLocal() as db:
        for i in range(3):
            audit.record(db, "system", "test.ops", "x", str(i), {"i": i})
        db.commit()
    job = {j.id: j for j in scheduler.JOBS}
    scheduler.run_job(job["JOB-12"])
    assert scheduler.run_job(job["JOB-15"]) == "intact: 3 row(s)"
    with SessionLocal() as db:
        db.add(Task(id="TSK-OPS-1", agent_id="AG-02", capability="SALES.X", status="created", created_at=now() - timedelta(minutes=30), input={}))
        db.add(Task(id="TSK-OPS-2", agent_id="AG-04", capability="PRC.X", status="in_progress", lease_expires_at=now() - timedelta(minutes=1), input={}))
        db.add(Execution(id="EXE-OPS-1", execution_key="k-ops-1", action_type="mail.send", artifact_id="A", artifact_version=1,
                         recipient="x@y.example", status="failed"))
        db.commit()
        alerts = ops.evaluate(ops.snapshot(db))
    codes = {a["code"]: a["severity"] for a in alerts}
    assert "SCHEDULER_DOWN" not in codes and "AUDIT_NOT_VERIFIED" not in codes and "AUDIT_CHAIN_BROKEN" not in codes
    assert codes["QUEUE_STALLED"] == "critical" and codes["LEASES_EXPIRED"] == "warning" and codes["EXTERNAL_ACTION_FAILED"] == "critical"
    assert ops.main(["check", "--json"]) == 2
    # The scheduled ops-check job cannot reach the service's localhost gateway: --no-gateway skips only that probe.
    probed: list[bool] = []
    real = ops.snapshot
    monkeypatch.setattr(ops, "snapshot", lambda db, gateway=False: probed.append(gateway) or real(db, gateway=False))
    assert ops.main(["check", "--no-gateway"]) == 2 and ops.main(["check"]) == 2
    assert probed == [False, True]

    # Tampering that bypasses the append-only trigger is caught by JOB-15, which notifies auditors and administrators.
    with SessionLocal() as db:
        db.execute(text("ALTER TABLE audit.audit_log DISABLE TRIGGER trg_audit_log_immutable"))
        db.execute(text("UPDATE audit.audit_log SET actor = 'tampered' WHERE id = (SELECT min(id) FROM audit.audit_log)"))
        db.execute(text("ALTER TABLE audit.audit_log ENABLE TRIGGER trg_audit_log_immutable"))
        db.commit()
    assert scheduler.run_job(job["JOB-15"]).startswith("BROKEN")
    with SessionLocal() as db:
        alerts = {a["code"]: a["severity"] for a in ops.evaluate(ops.snapshot(db))}
        assert alerts["AUDIT_CHAIN_BROKEN"] == "critical"
        roles = {n.role for n in db.execute(select(Notification).where(Notification.kind == "audit_chain_broken")).scalars()}
        assert roles == {"auditor", "platform_admin"}


def test_least_privilege_check_of_the_database_role(fresh_db):
    from app.db import engine
    from app.platform import ops

    with engine().connect() as c:  # the test harness connects as the schema owner
        assert ops.db_role_problems(c)
        c.execute(text("SET ROLE agents_app"))
        try:
            assert ops.db_role_problems(c) == []
        finally:
            c.execute(text("RESET ROLE"))
            c.rollback()


def test_a_live_profile_refuses_to_start_as_the_schema_owner(monkeypatch, fresh_db):
    import app.main as main

    monkeypatch.setattr(main, "get_settings", lambda: live())
    with pytest.raises(RuntimeError, match="database role refused"):
        main.check_environment()


def test_worker_pool_graceful_shutdown(monkeypatch):
    from app.platform import runtime

    claimed = iter(["TSK-SLOW-1"])
    monkeypatch.setattr(runtime, "_claim", lambda wid: next(claimed, None))
    monkeypatch.setattr(runtime.events, "dispatch_pending", lambda factory: 0)
    monkeypatch.setattr(runtime, "run_task", lambda tid, wid: time.sleep(1.5))
    pool = runtime.WorkerPool(1, 0.05)
    pool.start()
    time.sleep(0.3)
    assert pool.alive() == 1 and pool.current
    assert pool.stop(0.2) == ["TSK-SLOW-1"]     # still running after the grace period: left to lease recovery
    time.sleep(1.5)
    assert pool.alive() == 0 and pool.stop(0) == []


def test_scheduler_stop_joins_its_thread(monkeypatch):
    from app.platform import scheduler

    monkeypatch.setattr(scheduler, "JOBS", [])
    sch = scheduler.Scheduler(tick_s=0.05)
    sch.start()
    assert sch.alive()
    sch.stop(2)
    assert not sch.alive()


# ------------------------------------------------------------------ user provisioning (scripts/manage_users.py)
def _users_cli(monkeypatch, *argv, stdin: str | None = None):
    import sys

    sys.path.insert(0, "scripts")
    import manage_users

    if stdin is not None:
        monkeypatch.setattr(sys, "stdin", io.StringIO(stdin))
    return manage_users.main(list(argv))


def test_user_provisioning_and_leaver_procedure(client, login, monkeypatch, capsys):
    from app.db import SessionLocal
    from app.models.platform import AuditLog, User

    op = ("--operator", "IT: test operator")
    with pytest.raises(SystemExit, match="password rules"):
        _users_cli(monkeypatch, "create", "--id", "USR-PM-09", "--email", "new.pm@company.example", "--name", "New PM",
                   "--roles", "purchase_manager", "--password-stdin", *op, stdin="short\n")
    with pytest.raises(SystemExit, match="separation of duties"):
        _users_cli(monkeypatch, "create", "--id", "USR-PM-09", "--email", "new.pm@company.example", "--name", "New PM",
                   "--roles", "purchase_manager,agent_operator", *op)
    # ADR-025: platform_admin holds every permission, so it is not a separation-of-duties conflict
    import manage_users  # on sys.path since the first _users_cli call
    assert manage_users.parse_roles("platform_admin", False) == ["platform_admin"]
    assert manage_users.parse_roles("purchase_manager,platform_admin", False) == ["platform_admin", "purchase_manager"]
    with pytest.raises(SystemExit, match="unknown"):
        _users_cli(monkeypatch, "create", "--id", "USR-PM-09", "--email", "new.pm@company.example", "--name", "New PM", "--roles", "superuser", *op)
    assert _users_cli(monkeypatch, "create", "--id", "USR-PM-09", "--email", "New.PM@company.example", "--name", "New PM",
                      "--roles", "purchase_manager", "--password-stdin", *op, stdin="Quiet-harbour-lantern-7\n") == 0
    anon = TestClient(client.app)
    r = anon.post("/api/v1/auth/login", json={"email": "new.pm@company.example", "password": "Quiet-harbour-lantern-7"})
    assert r.status_code == 200 and r.json()["user"]["roles"] == ["purchase_manager"]

    assert _users_cli(monkeypatch, "set-roles", "--id", "USR-PM-09", "--roles", "purchase_exec", *op) == 0
    assert anon.get("/api/v1/auth/me").status_code == 401  # role change revokes the session
    assert _users_cli(monkeypatch, "reset-password", "--id", "USR-PM-09", *op) == 0
    generated = capsys.readouterr().out.strip().splitlines()[-1].rsplit(": ", 1)[-1]
    assert anon.post("/api/v1/auth/login", json={"email": "new.pm@company.example", "password": generated}).status_code == 200

    with pytest.raises(SystemExit):
        _users_cli(monkeypatch, "deactivate", "--id", "USR-PM-09", *op)  # --reason is required
    assert _users_cli(monkeypatch, "deactivate", "--id", "USR-PM-09", "--reason", "left the company", *op) == 0
    assert anon.get("/api/v1/auth/me").status_code == 401
    assert anon.post("/api/v1/auth/login", json={"email": "new.pm@company.example", "password": generated}).status_code == 401
    with SessionLocal() as db:
        assert db.get(User, "USR-PM-09").active is False
        rows = db.execute(select(AuditLog).where(AuditLog.entity_id == "USR-PM-09").order_by(AuditLog.id)).scalars().all()
        acts = [r.action for r in rows]
        assert acts[:2] == ["user.created", "auth.login"] and {"user.roles_changed", "user.password_reset", "user.deactivated"} <= set(acts)
        assert all(r.actor == "cli:IT: test operator" and r.actor_type == "system" for r in rows if r.action.startswith("user."))
        assert generated not in json.dumps([r.details for r in rows])


def test_migration_downgrade_refuses_without_explicit_data_loss_confirmation(monkeypatch, capsys):
    """Destructive downgrades are never run by accident: rollback is restore-based (backup-and-restore.md §4)."""
    from app import migrate

    called = []
    monkeypatch.setattr(migrate.command, "downgrade", lambda cfg, rev: called.append(rev))
    assert migrate.main(["downgrade", "0016_sla_tracking"]) == 3 and called == []
    assert "restore the backup" in capsys.readouterr().err
    assert migrate.main(["downgrade", "0016_sla_tracking", "--confirm-data-loss"]) == 0 and called == ["0016_sla_tracking"]
