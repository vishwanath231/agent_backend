"""Database migrations: `python -m app.migrate [upgrade|current|heads|check|downgrade <rev> --confirm-data-loss]`.

* Uses MIGRATION_DATABASE_URL (schema owner) - falls back to DATABASE_URL only for single-role development setups.
* `upgrade` takes a PostgreSQL advisory lock first, so two containers starting together never migrate concurrently.
* Never creates tables with create_all and never drops a database. A database stamped with a revision that is not in
  this repository's history (e.g. a pre-ADR-014 development database) is refused with instructions, not altered.
"""
from __future__ import annotations

import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, pool, text

from app.core.config import get_settings

BACKEND = Path(__file__).resolve().parents[1]
MIGRATION_LOCK = 0x41470204  # pg_advisory_lock key ("AG" 02 04)


def config(url: str | None = None) -> Config:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    if url:
        cfg.attributes["url"] = url
    return cfg


def migration_url() -> str:
    s = get_settings()
    return s.migration_database_url or s.database_url


def head_revision() -> str:
    return ScriptDirectory.from_config(config()).get_current_head()


def current_revision(conn) -> str | None:
    return MigrationContext.configure(conn, opts={"version_table_schema": "public"}).get_current_revision()


def _check_known(conn) -> None:
    rev = current_revision(conn)
    if rev is not None:
        try:
            ScriptDirectory.from_config(config()).get_revision(rev)
        except Exception as exc:  # noqa: BLE001
            raise SystemExit(
                f"database is at revision {rev!r}, which is not in this repository's migration history. It was created "
                "before the schema-per-domain baseline (ADR-014). Nothing was changed. Create a new empty database "
                "(see docs/database/migration-guide.md) - this tool never drops or rewrites an existing one.") from exc


def upgrade(target: str = "head", url: str | None = None) -> None:
    url = url or migration_url()
    eng = create_engine(url, poolclass=pool.NullPool, future=True)
    try:
        with eng.connect() as conn:
            conn.execute(text("SELECT pg_advisory_lock(:k)"), {"k": MIGRATION_LOCK})
            conn.commit()
            try:
                _check_known(conn)
                cfg = config(url)
                cfg.attributes["connection"] = conn
                command.upgrade(cfg, target)
                conn.commit()
            finally:
                conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": MIGRATION_LOCK})
                conn.commit()
    finally:
        eng.dispose()


def assert_at_head(engine) -> str:
    """Start-up check for the runtime role: refuse to serve on a database that is behind (or ahead of) the code."""
    head = head_revision()
    with engine.connect() as conn:
        rev = current_revision(conn)
    if rev != head:
        raise RuntimeError(f"database schema is at revision {rev!r} but the application needs {head!r}: "
                           "run `python -m app.migrate` (or the compose `migrate` service) first")
    return rev


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd = argv[0] if argv else "upgrade"
    url = migration_url()
    cfg = config(url)
    if cmd == "upgrade":
        upgrade(argv[1] if len(argv) > 1 else "head", url)
    elif cmd == "current":
        command.current(cfg, verbose=False)
    elif cmd == "heads":
        command.heads(cfg)
    elif cmd == "history":
        command.history(cfg)
    elif cmd == "check":
        command.check(cfg)
    elif cmd == "downgrade" and len(argv) > 1:
        # Downgrades can drop columns and tables with their data (0017 drops every model-call attribution id). Rollback
        # of a data-bearing revision is a restore of the pre-migration backup (docs/operations/backup-and-restore.md §4).
        if "--confirm-data-loss" not in argv[2:]:
            print(f"refused: `downgrade {argv[1]}` may DROP columns or tables and their data, and it cannot be undone.\n"
                  "Preferred rollback: restore the backup taken before the migration (docs/operations/backup-and-restore.md).\n"
                  "Only after a fresh backup and a review of each revision's downgrade() step, add --confirm-data-loss.",
                  file=sys.stderr)
            return 3
        command.downgrade(cfg, argv[1])  # explicit target required; never implied
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
