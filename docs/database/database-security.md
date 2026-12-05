# Database security

## Identities (least privilege)

| Role | Used by | Can | Cannot |
|---|---|---|---|
| `POSTGRES_ADMIN_USER` (default `agents_admin`, superuser) | DBA, container initialisation | everything | never configured in the app or the migrate job |
| `agents_migrator` | `migrate` service / `python -m app.migrate`; pytest on the `_test` database | owns `manufacturing_agents`, the nine schemas and all tables; DDL; may `SET ROLE` to the two roles below (tests) | superuser, create roles, create databases |
| `agents_app` | the application (`DATABASE_URL`) | USAGE on the nine schemas; SELECT/INSERT/UPDATE/DELETE on business tables; sequences; SELECT/INSERT on `audit.audit_log`; SELECT/INSERT on `governance.artifact_snapshots`; SELECT on `alembic_version` | any DDL (CREATE/ALTER/DROP), TRUNCATE, UPDATE/DELETE on the audit log or snapshots, changing `alembic_version`; connection limit 60 |
| `agents_readonly` | reporting, support, auditors | SELECT on all application tables | any write; connection limit 10 |

Each identity has its own password in `.env` (`POSTGRES_ADMIN_PASSWORD`, `DB_MIGRATOR_PASSWORD`, `DB_APP_PASSWORD`,
`DB_READONLY_PASSWORD`). `.env` is git-ignored. `.env.example` has empty values and no real or default secret. The
roles authenticate with SCRAM-SHA-256 (`POSTGRES_INITDB_ARGS=--auth-host=scram-sha-256`).

In pilot and production the API itself refuses to start when its role is a superuser, may create roles or databases, may
CREATE in an application schema, owns application tables or may UPDATE the audit log (`app/platform/ops.py`
`db_role_problems`, Stage 13). These privileges are tested: `tests/database/test_db_schema.py::test_runtime_role_privileges` runs 13 statements as
`agents_app` and expects each to be allowed or refused. `verify_database.py` checks the live database and fails
if `DATABASE_URL` connects as the schema owner or a superuser.

## Append-only audit and immutable snapshots

- Trigger `audit.reject_mutation()` raises on UPDATE or DELETE of `audit.audit_log` and
  `governance.artifact_snapshots`. It applies to every role, including the owner.
- Neither table grants UPDATE, DELETE or TRUNCATE to the runtime role.
- The audit log is hash-chained. `audit.verify_chain` recomputes the chain and reports the first broken row. A test
  disables the trigger as owner, alters a row and checks that the chain detects it.
- Only the schema owner can disable a trigger or TRUNCATE (used by the test reset on the `_test` database only).
  Production owner credentials belong to the DBA/deployment pipeline, not to the application.

## Application-level controls that rely on the database

- Approvals are bound to artifact id, version and SHA-256 content hash. The approved payload is snapshotted, and an
  approval request whose hash does not match the current content is refused (`APPROVAL_STALE`).
- Optimistic concurrency (`row_version`, `If-Match`) and row locks for every read-check-write that workers can race
  (ADR-013, `tests/test_postgres.py`).
- Cost and margin are masked on the server for roles without `sales.cost_view` (quotation API, approval package,
  approval snapshot endpoint, `app.schemas.QuotationDetail.for_user`).
- Agents have no SQL access: typed, allowlisted tools only.

## Network and transport

- Compose binds PostgreSQL to `127.0.0.1:${POSTGRES_PORT:-5433}` only. Inside compose, the app reaches it on the
  private network.
- For a remote server, use TLS (`?sslmode=verify-full` in the URLs) and restrict `pg_hba.conf` to the app hosts.
  Not configured here: local development only.

## Secrets handling

- Settings refuse a non-PostgreSQL `DATABASE_URL`. They also refuse `SECRET_KEY` missing outside development/test,
  and demo seeding in production.
- Rotate a role password with `ALTER ROLE agents_app PASSWORD '...'` as admin, then update `.env`/secret store and
  restart. No code change is needed.
