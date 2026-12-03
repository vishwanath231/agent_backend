# Database verification report

Date: 03-Dec-2026. Machine: Windows 11, Docker 29.5.3, Python 3.14.6 (`backend/.venv`). Everything below was
executed. The quoted lines are the actual output.

## Environment found before the work

- A **PostgreSQL 18 Windows service with pgAdmin** was already listening on `127.0.0.1:5432`. It was not touched, and
  its credentials were neither needed nor requested. The project database therefore publishes on host port **5433**.
- No project database container or volume existed. Unrelated containers (`itrack-sqltest`, `claude-cli-server`)
  and their volumes were left as they were.
- No `.env` existed. One was generated with random secrets (git-ignored: `git check-ignore .env` → `.gitignore:1`).

## Local PostgreSQL 18 (current target, at the user's request)

The `.env` URLs now point at the locally installed PostgreSQL 18.4 on `127.0.0.1:5432`. The user put the
`postgres` password in `.env` (`LOCAL_PG_ADMIN_PASSWORD`). It was used once to create the same three roles and
two databases as the init script; the app and migrations never use it.
```
CREATE ROLE ×3, GRANT ROLE, CREATE DATABASE ×2 (manufacturing_agents, manufacturing_agents_test), REVOKE/GRANT CONNECT,
REVOKE CREATE ON SCHEMA public, ALTER SCHEMA public OWNER TO agents_migrator
python -m app.migrate upgrade → current 0009_fk_indexes (head); check → No new upgrade operations detected
seed_system 9 / seed_demo 178 / seed_demo again 0
verify_database.py → 16/16 passed ("PostgreSQL server - version 18.4, database manufacturing_agents")
pytest -q → 132 passed
uvicorn :8001 → /readyz ready; login sales.head OK; pg_stat_activity shows agents_app connections
```
This server's `TimeZone` is `Asia/Calcutta`, which exposed an audit-chain verification bug. It is fixed by forcing
UTC sessions and normalising in `verify_chain`, and covered by a regression test.

## Docker container and roles (verified on 03-Dec-2026; container and image later removed at the user's request, volume kept)

```
docker compose up -d db
 Volume agent_pg-data Created / Container agent-db-1 Started
docker compose ps db → postgres:16-alpine  Up (healthy)  127.0.0.1:5433->5432/tcp
init log: running /docker-entrypoint-initdb.d/01-roles-and-databases.sh
          CREATE ROLE ×3, CREATE DATABASE ×2 (manufacturing_agents, manufacturing_agents_test)
docker compose config -q → valid (db → migrate [service_completed_successfully] → app)
```

## Migrations (as `agents_migrator`)

```
python -m app.migrate upgrade   (0001_schemas … 0009_fk_indexes)
python -m app.migrate current   → 0009_fk_indexes (head)
python -m app.migrate heads     → 0009_fk_indexes (head)
python -m app.migrate check     → No new upgrade operations detected.
```
`tests/database/test_db_snapshots_migrations.py::test_migrations_downgrade_to_base_and_upgrade_again` downgrades the
`_test` database to `0007` (triggers gone), then to `base` (only `public.alembic_version` left, schemas dropped), and
upgrades back to head. It passed.

## Seeds (as `agents_app`)

```
seed_system: 9 row(s) inserted (new)
seed_demo: 178 row(s) inserted (new); all rows data_mode=simulated
seed_demo: 0 row(s) inserted (already present)      ← second run
seed_system: 0 row(s) inserted (already present)    ← after revision 0009
```

## verify_database.py (as `agents_app`, app database)

```
[PASS] alembic revision at head - current=0009_fk_indexes head=0009_fk_indexes
[PASS] runtime role is not a superuser / role or db creator - user=agents_app
[PASS] PostgreSQL server - version 16.16, database manufacturing_agents
[PASS] logical schemas exist - missing=[]
[PASS] all mapped tables exist in their schema - 54 tables; missing=[]
[PASS] no application tables in public - stray=[]
[PASS] no float/money/json/naive-timestamp columns
[PASS] JSONB payload columns / NUMERIC money and quantity columns - jsonb=52 numeric=63
[PASS] constraints present (p/f/u/c) - pk=54 fk=63 unique=27 check=94
[PASS] cross-schema foreign keys - 29 FK(s) cross schemas
[PASS] append-only triggers - trg_artifact_snapshots_immutable, trg_audit_log_immutable
[PASS] runtime privileges (least privilege) - audit_log insert=True update=False delete=False truncate=False; CREATE in sales=False; quotations update=True
[PASS] audit hash chain - 0 rows; first broken id=None
[PASS] system seed (policies) - 9 policies
[PASS] fixture masters labelled simulated - items=4, non-simulated=0
[PASS] row estimate per schema - agent_runtime=0, audit=0, governance=9, identity=12, integration=0, master_data=166, platform=10, procurement=0, sales=0
16/16 checks passed
```

## Backup and restore drill

`pg_dump -Fc` of `manufacturing_agents` → restore into `manufacturing_agents_restore` → `verify_database.py` against
the copy: **16/16 passed**. The scratch database and dump file were then removed.

## Automated tests (PostgreSQL `manufacturing_agents_test`)

See `docs/implementation/testing-status.md` for the run log. Database-specific tests in `tests/database/`:

| File | Covers |
|---|---|
| `test_db_schema.py` | schema placement of all 54 tables; `public` holds only alembic_version; model↔migration drift (= `alembic check`); no float/json/naive timestamps; jsonb/numeric/timestamptz types; Decimal scale round-trip; seeds idempotent + labelled simulated; demo seed refused in production; 13 privilege probes as `agents_app`; read-only role cannot write; audit append-only even for the owner; every FK column indexed |
| `test_db_constraints.py` | 10 master-data CHECK/FK/unique violations; quotation totals foot, scale, version, FK, currency; approval status/action/hash/amount/band; task status; open-requirement partial unique; PO checks installed; one enquiry per source e-mail; requirement created → converted on PR intake |
| `test_db_snapshots_migrations.py` | approval stores an exact snapshot whose payload re-hashes to the approval; a revision supersedes the approval and keeps the old snapshot; approval refused for non-current content (`APPROVAL_STALE`); snapshots immutable; full downgrade/upgrade cycle |
| `test_db_pydantic_schemas.py` | input schemas reject negative/zero/over-precise quantities, client-supplied totals, bad hashes and decisions; read schemas built from ORM rows; cost/margin masked on the server (schema and `/approvals/{id}/snapshot` API) |

## Not verified here

- The app container image was not built (`docker compose up --build` of `migrate` + `app`). Only `docker compose
  config` was validated, and the db service run. The same `python -m app.migrate` ran from the host.
- No load test of the pool settings, and no PITR/WAL archiving (documented as a production recommendation only).
- The roles were not added to the locally installed PostgreSQL 18 on port 5432; it was deliberately left alone.
