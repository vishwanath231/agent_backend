"""Insert demo users and the Chapter 13 fixture masters (development/demo only; refused when APP_ENV=production).
Idempotent: rows whose natural key exists are left untouched. Usage (from backend/): python scripts/seed_demo.py"""
import _bootstrap  # noqa: F401

from app.db import session_scope
from app.migrate import assert_at_head
from app.seed import seed_demo


def main() -> int:
    from app.db import engine

    assert_at_head(engine())
    with session_scope() as db:
        n = seed_demo(db)
    print(f"seed_demo: {n} row(s) inserted ({'already present' if n == 0 else 'new'}); all rows data_mode=simulated")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
