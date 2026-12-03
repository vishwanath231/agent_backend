---
name: database-migration
description: Change the SQLAlchemy models in backend/app/models and ship the matching Alembic revision for the PostgreSQL schema-per-domain database (ADR-014), keeping alembic check clean, grants and append-only rules intact, and the data dictionary current.
---
# Database migration (PostgreSQL only)

Context: one database `manufacturing_agents`, nine schemas, roles `agents_migrator` (owner, runs Alembic) /
`agents_app` (runtime DML) / `agents_readonly`. Docs: `docs/database/` (migration-guide.md is the long form).

Steps (from `backend/`, venv python, Git Bash: add `-X utf8`; `set -a; . ../.env; set +a` for the URLs)
1. Edit models (`app/models/*.py`). A new table goes in `app.db.TABLE_SCHEMAS`. Use schema-qualified FKs
   (`ForeignKey("sales.quotations.id")`) and `index=True` on every FK column (16.4). Business tables use `Audited`
   (row_version for If-Match); money/qty as `Decimal` (numeric), payloads `dict`/`list` (jsonb), timestamps tz-aware.
   Name CHECKs (`CheckConstraint(..., name="x")` → `ck_<table>_x`).
2. `alembic revision --autogenerate --rev-id 00NN_<short> -m "<what>"`, rename the file to `00NN_<short>.py`, read it.
   Autogenerate misses: CHECKs on existing tables, renames, backfills, server defaults for new NOT NULL columns,
   triggers and grants. Add those by hand. Never edit an applied revision.
3. Append-only tables: add the `audit.reject_mutation()` trigger and revoke UPDATE/DELETE from `agents_app`.
   Ordinary new tables get runtime grants from the default privileges set in 0008.
4. `python -m app.migrate upgrade && python -m app.migrate check` (expect "No new upgrade operations detected"),
   `python scripts/verify_database.py` (16 checks), then `pytest -q` (PostgreSQL `_test` database; includes the drift
   test, the FK-index test and the base↔head migration cycle).
5. `python scripts/gen_data_dictionary.py`; update `docs/database/schema-inventory.md` counts if they changed.

Rules
- No `create_all`, no dropping databases or volumes, no destructive downgrade of business data without explicit
  authorisation and a backup (backup-recovery.md).
- The app refuses to start unless the database is at head, so ship the revision with the code that needs it.
- Expand then contract: add columns/tables first, remove old ones in a later release.
