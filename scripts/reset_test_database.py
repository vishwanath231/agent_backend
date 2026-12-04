"""Reset the PostgreSQL TEST database for an automated acceptance run against a live API (Playwright `live` project).

Empties every application table of the database in TEST_DATABASE_URL and loads the system + demo seed, exactly like the
pytest harness (tests/conftest.py::reset_database). It refuses any database whose name does not end in `_test`, so the
development database (manufacturing_agents) can never be touched.

    DEMO_PASSWORD=<throwaway password> .venv/Scripts/python scripts/reset_test_database.py

Then start an API on the test database (see docs/implementation/automated-acceptance-report.md, "How to re-run").
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _test_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL", "")
    env = ROOT / ".env"
    if not url and env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.startswith("TEST_DATABASE_URL="):
                url = line.split("=", 1)[1].strip()
    if not url.startswith("postgresql"):
        raise SystemExit("TEST_DATABASE_URL must point at the PostgreSQL test database")
    if not urlparse(url).path.rstrip("/").endswith("_test"):
        raise SystemExit(f"refusing: the database name must end in _test ({urlparse(url).path})")
    return url


def main() -> None:
    url = _test_url()
    if not os.environ.get("DEMO_PASSWORD"):
        raise SystemExit("set DEMO_PASSWORD (a throwaway password for the seeded demo users of the test database)")
    os.environ.update({"DATABASE_URL": url, "MIGRATION_DATABASE_URL": url, "APP_ENV": "test", "SEED_DEMO_DATA": "true",
                       "LLM_MODE": "mock", "MAIL_MODE": "simulator", "ALLOW_EXTERNAL_SEND": "false", "OUTLOOK_ENABLED": "false"})
    from sqlalchemy import text

    from app import migrate

    migrate.upgrade("head", url)
    import app.models  # noqa: F401
    from app.db import Base, SessionLocal, engine
    from app.seed import seed

    tables = ", ".join(t.fullname for t in Base.metadata.sorted_tables)
    with engine().begin() as c:
        db_name = c.execute(text("select current_database()")).scalar()
        if not str(db_name).endswith("_test"):
            raise SystemExit(f"refusing: connected to {db_name}")
        c.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    with SessionLocal() as db:
        seed(db)
        db.commit()
    print(f"reset and seeded {db_name}")


if __name__ == "__main__":
    main()
