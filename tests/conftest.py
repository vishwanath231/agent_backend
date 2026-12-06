"""Test harness: PostgreSQL test database (migrated to head once per session, emptied and re-seeded per test), no
background workers (tasks drained inline), deterministic mock LLM mode (fixture extractors), simulator mail adapter, frozen clock
(Chapter 13 dates).

The database comes from TEST_DATABASE_URL (environment, or the repository's .env). Its name must end in `_test`:
every table is truncated between tests, so the harness refuses to run against any other database.
"""
from __future__ import annotations

import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse


def _test_database_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL", "")
    env_file = Path(__file__).resolve().parents[1] / ".env"
    if not url and env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line.startswith("TEST_DATABASE_URL="):
                url = line.split("=", 1)[1].strip()
    if not url.startswith("postgresql"):
        raise SystemExit("TEST_DATABASE_URL must point at a PostgreSQL test database "
                         "(e.g. postgresql+psycopg://agents_migrator:...@127.0.0.1:5433/manufacturing_agents_test); "
                         "start it with `docker compose up -d db`")
    if not urlparse(url).path.rstrip("/").endswith("_test"):
        raise SystemExit(f"refusing to run tests: database name in TEST_DATABASE_URL must end in _test ({urlparse(url).path})")
    return url


TEST_DB_URL = _test_database_url()
_TMP = tempfile.mkdtemp(prefix="agtest-")
os.environ.update({
    "APP_ENV": "test", "DATA_DIR": _TMP, "DATABASE_URL": TEST_DB_URL, "MIGRATION_DATABASE_URL": TEST_DB_URL,
    "MIGRATE_ON_START": "false", "RUN_WORKERS": "false",
    "RUN_SCHEDULER": "false", "LLM_MODE": "mock", "LLM_PROVIDER": "", "MAIL_MODE": "simulator", "ALLOW_EXTERNAL_SEND": "false",
    "DEMO_PASSWORD": "test-only-password", "DEMO_LOGIN_EMAIL": "", "SEED_DEMO_DATA": "true", "API_RATE_PER_MIN": "100000", "LOGIN_RATE_PER_MIN": "1000", "SESSION_TTL_HOURS": "720",
    "ANTHROPIC_API_KEY": "", "ANTHROPIC_FOUNDRY_API_KEY": "", "SMTP_PASSWORD": "",
    # gateway credentials from a developer .env never reach the unit tests (gateway tests set their own)
    "LITELLM_SALES_API_KEY": "", "LITELLM_PROCUREMENT_API_KEY": "", "LITELLM_EVAL_API_KEY": "", "LITELLM_DEV_API_KEY": "",
    "LITELLM_MASTER_KEY": "",
    # no LangSmith tracing or telemetry from a developer environment (LLM_RUNTIME itself is left to the caller,
    # so the suite can run on both runtimes: LLM_RUNTIME=sdk|langchain)
    "LANGSMITH_API_KEY": "", "LANGCHAIN_API_KEY": "", "LANGSMITH_ENDPOINT": "", "LANGCHAIN_ENDPOINT": "",
    "LANGSMITH_TRACING": "false", "LANGCHAIN_TRACING_V2": "false",
    # a developer's Outlook connection never reaches the unit tests (test_outlook.py sets its own fake one)
    "OUTLOOK_ENABLED": "false", "OUTLOOK_CLIENT_ID": "", "OUTLOOK_CLIENT_SECRET": "", "OUTLOOK_EMAIL": "", "MAIL_ALLOWED_RECIPIENTS": "",
})

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core import timeutil  # noqa: E402

PW = "test-only-password"


def at(y, m, d, hh=10, mm=0):
    """Freeze the clock at IST wall time."""
    timeutil.freeze(datetime(y, m, d, hh, mm, tzinfo=timeutil.IST).astimezone(timezone.utc))


@pytest.fixture(scope="session")
def migrated():
    """Bring the test database to the head revision with Alembic (the production path; no create_all)."""
    from app import migrate

    migrate.upgrade("head", TEST_DB_URL)
    return TEST_DB_URL


@pytest.fixture(scope="session")
def app(migrated):
    at(2026, 12, 7, 9, 30)
    from app.main import app as _app

    return _app


def reset_database() -> None:
    """Empty every application table (TRUNCATE ... RESTART IDENTITY; the schema owner may truncate the audit log, the
    runtime role may not) and load the system + demo seed."""
    from sqlalchemy import text

    from app.db import Base, SessionLocal, engine
    from app.seed import seed

    import app.models  # noqa: F401

    tables = ", ".join(t.fullname for t in Base.metadata.sorted_tables)
    with engine().begin() as c:
        c.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    with SessionLocal() as db:
        seed(db)
        db.commit()


@pytest.fixture()
def fresh_db(app):
    """Empty all tables and re-seed, for tests that need a clean Chapter 13 scenario."""
    from app.core.security import limiter

    reset_database()
    limiter.reset()
    at(2026, 12, 7, 9, 30)
    yield
    timeutil.freeze(None)


@pytest.fixture()
def client(app, fresh_db):
    with TestClient(app) as c:
        yield c


class Session:
    """A logged-in API client for one demo user."""

    def __init__(self, tc: TestClient, email: str):
        self.tc = TestClient(tc.app)
        r = self.tc.post("/api/v1/auth/login", json={"email": email, "password": PW})
        assert r.status_code == 200, r.text
        self.csrf = r.json()["csrf_token"]
        self.user = r.json()["user"]

    def _h(self, extra=None):
        h = {"X-CSRF-Token": self.csrf}
        h.update(extra or {})
        return h

    def get(self, url, **kw):
        return self.tc.get(url, **kw)

    def post(self, url, json=None, headers=None, **kw):
        return self.tc.post(url, json=json, headers=self._h(headers), **kw)

    def patch(self, url, json=None, headers=None):
        return self.tc.patch(url, json=json, headers=self._h(headers))

    def put(self, url, json=None, headers=None):
        return self.tc.put(url, json=json, headers=self._h(headers))

    def delete(self, url):
        return self.tc.delete(url, headers=self._h())


@pytest.fixture()
def login(client):
    return lambda email: Session(client, email)


def drain():
    from app.platform.runtime import drain as _drain

    return _drain()


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(_TMP, ignore_errors=True)


def dump(last: int = 8) -> None:
    """Debug helper: print the most recent tasks and all workflows."""
    from app.db import SessionLocal
    from app.models.platform import Task, Workflow

    with SessionLocal() as db:
        for t in db.query(Task).order_by(Task.id.desc()).limit(last).all()[::-1]:
            print("TSK", t.id, t.capability, t.status, (t.result or {}).get("summary"), t.error)
        for w in db.query(Workflow).all():
            print("WF", w.id, w.definition, w.status, w.current_step, w.wait_kind, w.wait_key, (w.steps or [])[-2:])
