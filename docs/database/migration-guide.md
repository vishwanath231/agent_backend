# Migration guide

Alembic in `backend/migrations`. PostgreSQL only. Tables are never created by `create_all`.

## Revision chain (baseline, ADR-014)

| Revision | Content |
|---|---|
| `0001_schemas` | the nine schemas (+ comments); downgrade uses `DROP SCHEMA ... RESTRICT` (never cascades) |
| `0002_identity_platform` | users, sessions, sequences, artifacts, notifications |
| `0003_governance_audit` | policies, approvals, artifact snapshots, audit log |
| `0004_integration_runtime` | mail, threads, events, executions, idempotency keys, tasks, workflows, traces, controls, job locks |
| `0005_master_data` | ERP/CRM projections and shortages |
| `0006_sales` | AG-02 tables |
| `0007_procurement` | AG-04 tables |
| `0008_audit_protection_privileges` | append-only triggers, table comments, grants for `agents_app` / `agents_readonly`, default privileges |
| `0009_fk_indexes` | an index on every foreign key column that lacked one (16.4); the first revision made with `alembic revision --autogenerate` on top of the baseline |

Revisions 0002–0007 were generated from the models once, then frozen. They contain literal column definitions and
do not import `app.models`, so later model changes cannot rewrite history. Every revision has a working downgrade.
The full `base → head → base → head` cycle is exercised by `tests/database/test_db_snapshots_migrations.py`.

The earlier public-schema revisions `0001`/`0002` (SQLite-era) were replaced by this baseline before any PostgreSQL
database existed outside test containers. `python -m app.migrate` refuses a database stamped with an unknown
revision and changes nothing. Such a database (or an old SQLite `app.db`) is not migrated: create a fresh database
and re-seed. Development data was fixture-only.

## Commands (from `backend/`)

```bash
python -m app.migrate                 # upgrade head (advisory-locked; MIGRATION_DATABASE_URL)
python -m app.migrate current
python -m app.migrate heads
python -m app.migrate history
python -m app.migrate check           # fails if the models and the migrations differ
python -m app.migrate downgrade <rev> --confirm-data-loss  # refused without the flag; may drop data: backup first, restore is the preferred rollback
alembic revision --autogenerate -m "..."   # new revision (uses migrations/env.py: include_schemas, compare_type)
```

`migrations/env.py` connects with `MIGRATION_DATABASE_URL` (the schema owner, `agents_migrator`). It falls back to
`DATABASE_URL` only on single-role development servers. It compares only the nine application schemas, and the
version table is `public.alembic_version`.

## Making a schema change

1. Change the model in `app/models/*`. A new table goes in `app.db.TABLE_SCHEMAS`.
2. `alembic revision --autogenerate -m "<what>"`, then read the file. Autogenerate does not emit CHECK constraints
   on existing tables, renames, data backfills or `server_default`s for new NOT NULL columns, so add those by hand.
3. Grants: tables created by the migrator in the nine schemas receive the runtime grants automatically (default
   privileges from 0008). Tables in `audit` get SELECT/INSERT only. Revoke UPDATE/DELETE explicitly for any new
   append-only table.
4. `python -m app.migrate upgrade && python -m app.migrate check`, then the tests (the drift test compares
   models and database).
5. Regenerate `docs/database/data-dictionary.md` and `erd.md` (`python scripts/gen_data_dictionary.py`).

Rules: one logical change per revision; a NOT NULL column on a table with data needs a default or backfill in the
same revision; never edit a revision that has run anywhere shared; never drop a column in the same release that
stops using it (expand, then contract).

## Deployment order (compose)

`db` (healthy) → `migrate` (one-shot, `agents_migrator`, `python -m app.migrate`) → `app` (`agents_app`,
`MIGRATE_ON_START=false`). The app refuses to start if the revision is not head. The advisory lock makes concurrent
`migrate` runs safe.

## Existing servers without the init script

The roles are created by `deploy/postgres/initdb/01-roles-and-databases.sh`, which runs only on an empty volume.
For an existing server (for example the locally installed PostgreSQL 18 on port 5432), a DBA runs the same SQL by
hand: create the three roles, then the database owned by `agents_migrator`, then
`REVOKE CREATE ON SCHEMA public FROM PUBLIC`. Then run `python -m app.migrate`; revision 0008 applies the grants.
If the roles are created after 0008 has run, re-apply the grants with
`python -m app.migrate downgrade 0007_procurement && python -m app.migrate`. That revision only touches
privileges and triggers; no data is affected.
