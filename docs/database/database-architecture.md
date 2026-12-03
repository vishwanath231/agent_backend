# Database architecture

Status: implemented and verified on PostgreSQL 16 (see verification-report.md). Decision record: ADR-013 (PostgreSQL)
and ADR-014 (schemas, roles, migration baseline) in `docs/architecture/architecture-decisions.md`.

## Shape

One PostgreSQL database, `manufacturing_agents`, with nine logical schemas. A schema groups tables by owner and
purpose. Foreign keys cross schemas freely: it is one database, so one transaction covers a whole state change.

| Schema | Tables | Owner / writer | Purpose |
|---|---|---|---|
| `identity` | 2 | platform (auth) | users, sessions (projection of the identity provider, DP-04) |
| `master_data` | 13 | fixture ERP/CRM adapters, AG-03 stub | read projections of masters: items, stock, BOM, routings, prices, FX, customers, contacts, suppliers, supplier items, purchase history, quality incidents; material shortages (AG-03 stub record) |
| `sales` | 6 | AG-02 | enquiries, enquiry lines, opportunities, quotations, quotation lines, follow-ups |
| `procurement` | 13 | AG-04 | procurement requirements, PRs, PR lines, RFQs, RFQ suppliers, supplier quotations, comparisons, comparison rows, POs, PO lines, PO confirmations, delay records, supplier performance |
| `governance` | 3 | platform (approval engine, admin) | approvals, approved-artifact snapshots, versioned policies |
| `agent_runtime` | 8 | platform runtime | tasks, workflows, agent runs (model calls), tool calls, agent/skill controls, skill executions, job leases |
| `integration` | 5 | platform (mail, outbox, execution service) | mail messages, conversation threads, outbox events, external executions, API idempotency keys |
| `platform` | 3 | platform | notifications, artifact (document) metadata, business-ID sequences |
| `audit` | 1 | platform (audit service) | append-only hash-chained audit log |

`public` holds only `alembic_version`. 54 tables in total. Every table is in `app.db.TABLE_SCHEMAS`, which is the
single source of truth: a model whose table is not listed there fails at import.

## Why these tables and not more

Chapter 16 of the implementation document defines the logical entities (16.3.1 to 16.3.33) and the ID formats
(16.4). Each entity maps to a table here; the mapping is in data-ownership.md. The request listed a much larger
candidate set (separate role/permission tables, tables per document type, analytics tables). Those were left out on
purpose, because the source documents do not define them and an unused table is a liability:

- Roles and permissions: the document keeps roles on the user (`users.roles`) and permissions in code
  (`app/core/security.py` PERMISSIONS). A role table would duplicate that with no reader.
- Attachments, PDFs and spreadsheets share one `platform.artifacts` table (16.3.31), keyed by SHA-256.
- Supplier performance history: `procurement.supplier_performance` holds the current computed figures; the inputs
  (`master_data.purchase_history`, `master_data.quality_incidents`) are the history.

One real gap was closed by adding a table: `procurement.procurement_requirements` (16.3.18). The request also asked
that approved versions be preserved, which needed `governance.artifact_snapshots`.

## Key conventions

| Topic | Rule |
|---|---|
| Primary keys | Business text IDs `PREFIX-YYYY-NNNN` from `platform.sequences` (16.4: ENQ, QUO, PR, RFQ, SQ, CMP, PO, APR, REQ ...). Child and line tables use integer identity keys. UUIDs were not introduced; see ADR-014. |
| Money and quantities | `numeric` (unconstrained) mapped to Python `Decimal`. It keeps the scale that was written, so approval content hashes are stable after reload. Precision (2 dp amounts, 4 dp unit prices) is applied by `app.core.money` and enforced by `scale(x) <= n` CHECKs on the financial totals. No float columns anywhere (verified). |
| Time | `timestamp with time zone` (UTC). Business dates are `date` in IST. No naive timestamps (verified). |
| Flexible payloads | `jsonb` only for genuinely variable content: envelopes, calculations, approval packages, snapshots, tool I/O, aliases. Business fields that are filtered or joined are real columns. |
| Concurrency | `row_version` on every audited table (optimistic, `If-Match`). Row locks where workers race: task claim `FOR UPDATE SKIP LOCKED`, outbox dispatch, workflow resume, approval decide, execution retry, job lease, ID allocation by upsert, audit chain by advisory lock (ADR-013). |
| Provenance | Every master-data projection carries `source_system`, `external_ref`, `as_of`, `data_mode` (`live` or `simulated`), and `unique(source_system, external_ref)` where a master can be re-imported. Fixture rows are `simulated` and the UI shows a "Simulated" badge. |
| Constraint names | Naming convention in `app.db.NAMING_CONVENTION` (`pk_`, `fk_`, `uq_`, `ck_`, `ix_`), so Alembic diffs and error messages are stable. |
| Audit | `audit.audit_log` is append-only. A trigger rejects UPDATE and DELETE for every role, including the schema owner, and the runtime role has only SELECT and INSERT. Rows are hash-chained (`prev_hash` to `hash`), and `audit.verify_chain` detects tampering that bypasses the trigger. |
| Approved content | `approvals.create` stores the canonical payload of the artifact in `governance.artifact_snapshots`. It first checks that the payload re-hashes to `artifact_hash` and refuses with `APPROVAL_STALE` if not. The table is immutable (same trigger, no UPDATE/DELETE grant). Revising a quotation in place therefore never loses what an approver saw. |

## Access path

```
FastAPI routes / capabilities / workers
        |  (SQLAlchemy 2 sessions: one per request or per task; session_scope() = unit of work)
        v
 app/agents/*/service.py, app/platform/*  (repositories/services: typed functions, no raw SQL from agents)
        |
        v
 PostgreSQL manufacturing_agents  (role agents_app: DML only)
```

Agents never get a database tool. The tool registry (`agents/tool_registry.py`) exposes typed, allowlisted
functions. Raw SQL exists only in platform code: advisory locks, upserts and the verification script.

## Engine and sessions (`app/db.py`)

- `make_engine(url)` accepts PostgreSQL URLs only. `pool_pre_ping`; pool size, overflow, timeout and recycle come
  from settings (`DATABASE_POOL_*`).
- `SessionLocal()` gives a request or worker session; `get_db()` is the FastAPI dependency; `session_scope()`
  commits on success, rolls back on any error and always closes.
- Start-up (`app.main.init_data`) runs Alembic only when `MIGRATE_ON_START=true`. It then refuses to serve if the
  database revision is not the code's head (`app.migrate.assert_at_head`), and finally runs the idempotent seeds.
  Tables are only ever created by Alembic revisions; there is no `create_all` path.
