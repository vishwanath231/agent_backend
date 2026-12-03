"""Insert the reference configuration every environment needs (policies). Idempotent; safe in production.
Usage (from backend/): python scripts/seed_system.py"""
import _bootstrap  # noqa: F401

from app.db import session_scope
from app.migrate import assert_at_head
from app.seed import seed_system


def main() -> int:
    from app.db import engine

    assert_at_head(engine())
    with session_scope() as db:
        n = seed_system(db)
    print(f"seed_system: {n} row(s) inserted ({'already present' if n == 0 else 'new'})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
