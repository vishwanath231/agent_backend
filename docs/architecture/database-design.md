# Database design

**Superseded in detail by `docs/database/` (ADR-014).** 54 tables in nine PostgreSQL schemas of the database `manufacturing_agents` (identity, master_data, sales, procurement, governance, agent_runtime, integration, platform, audit), created only by Alembic revisions `0001_schemas` … `0009_fk_indexes`; `python -m app.migrate check` reports no drift. PostgreSQL only: the SQLite fallback was removed. Decimals are unconstrained `numeric` (written scale preserved); payloads are `jsonb`; time is `timestamptz`. Least-privilege roles (`agents_migrator` owner, `agents_app` runtime DML only, `agents_readonly`); `audit.audit_log` and `governance.artifact_snapshots` are append-only (trigger + grants). Concurrency relies on row locks: task claim and event dispatch use `SKIP LOCKED`; workflows, approvals, execution keys and job leases use `FOR UPDATE`; ID counters use an atomic upsert; the audit chain uses an advisory transaction lock. The table-by-table notes below predate the schema split; for the current columns see `docs/database/data-dictionary.md` (generated).

## Conventions
- Business IDs are strings (`ENQ-2026-000418`, `QUO-2026-0142`, …) from the `sequences` table.
- `Audited` mixin: `created_at/by`, `updated_at/by`, `row_version` (optimistic concurrency).
- Money and quantities are `Decimal` (exact). JSON columns hold evidence, packages and calculations.

## Platform tables
| Table | Purpose | Notable constraints |
|---|---|---|
| users, user_sessions | Accounts, roles, delegation; sessions store token hash and CSRF token | email unique |
| sequences | ID counters | |
| idempotency_records | API Idempotency-Key replay | key unique |
| policies | Business policy JSON (bands, matrix, weights, …) | key PK |
| agent_controls | Pause / emergency stop per scope | |
| workflows | Workflow state, step log, waits, trace | |
| tasks | Queue: status, priority, lease, attempts, deadline, input/result/error | idempotency_key unique |
| agent_runs, tool_calls | Execution and tool-call logs (LLM cost, tokens) | |
| events | Outbox | dedupe_key unique |
| approvals | Action, band, artifact ref/version/hash, package, stages, decisions, expiry | |
| executions | External writes | execution_key unique |
| artifacts | Content-addressed files (sha256) | |
| notifications, audit_log (hash chain), job_locks, mail_messages, conversation_threads | | provider_message_id unique |

## Master data
items, stock_balances, bom_lines, routings, price_list_entries, fx_rates, material_shortages (dedupe_key unique).

## Sales
customers, customer_contacts, enquiries, enquiry_lines (availability, supply, leadtime and pricing peer results as JSON), opportunities (stage history), quotations (content hash, internal cost JSON, revision history), quotation_lines, followups.

## Procurement
suppliers, supplier_items, purchase_history, quality_incidents, supplier_performance, purchase_requisitions (+ pr_lines), rfqs (+ rfq_suppliers), supplier_quotations (field_sources, conflicts, landed_components), comparisons (+ comparison_rows), purchase_orders (+ po_lines), po_confirmations, delay_records.

## Retention
JOB-13 removes expired sessions and old idempotency records. The business retention policy is open (OQ-28).
