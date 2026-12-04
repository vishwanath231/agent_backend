# Database and API review

_Review date: 04-Dec-2026. Files read: `app/db.py` (`TABLE_SCHEMAS`), `app/models/*.py`, `migrations/versions/0001…0010`, `app/api/*.py` (all 96 router endpoints + 3 app endpoints), `app/api/deps.py`, `docs/database/data-ownership.md`. Usage of every model class was checked with `grep` outside `app/models/`. **No table is dropped and no data is changed by this review.**_

## 1. Database

### 1.1 Inventory: 54 tables, 9 schemas, 10 migrations (PostgreSQL only)

Every one of the 54 mapped classes is referenced by at least one module outside `app/models/`. **There are no dead tables.**

| Schema | Tables | Owner / nature | Decision |
|---|---|---|---|
| `identity` (2) | users, user_sessions | Platform (local accounts until OIDC, DP-04) | KEEP. With OIDC, `users` becomes an IdP projection (roles, delegation) |
| `master_data` (13) | customers, customer_contacts, items, bom_lines, routings, stock_balances, price_list, fx_rates, suppliers, supplier_items, purchase_history, quality_incidents, material_shortages | **Projections of external systems** (CRM, ERP, QMS) and AG-03 stub data (P-03 §1 "agents do not own master data") | KEEP as read projections/fixtures. Label each table "projection of INT-xxx; replaced by adapter" in `data-ownership.md`; no UI or API may write them except the documented credit override and manual PR paths. `bom_lines`, `routings`, `stock_balances`, `material_shortages` exist only for the stubs: do not build features on them |
| `sales` (6) | enquiries, enquiry_lines, opportunities, quotations, quotation_lines, followups | AG-02 records (platform is system of record for Enquiry; Quotation/Opportunity mirror CRM/ERP per P-03 §2.1) | KEEP |
| `procurement` (13) | procurement_requirements, purchase_requisitions, pr_lines, rfqs, rfq_suppliers, supplier_quotations, comparisons, comparison_rows, purchase_orders, po_lines, po_confirmations, delay_records, supplier_performance | AG-04 records; PO/PR mirror ERP (P-03 §2.3) | KEEP. See 1.3 for one addition |
| `governance` (3) | approvals, artifact_snapshots, policies | Approval engine; snapshots are append-only | KEEP |
| `agent_runtime` (8) | tasks, workflows, agent_runs, tool_calls, agent_controls, skill_controls, skill_executions, job_locks | Runtime trace (P-02 §15) | KEEP. `tool_calls` will be small once unused tools are removed |
| `integration` (5) | mail_messages, conversation_threads, events, executions, idempotency_keys | Mail, outbox, exactly-once sends, API idempotency | KEEP |
| `platform` (3) | notifications, artifacts, sequences | — | KEEP |
| `audit` (1) | audit_log | Append-only hash chain | KEEP |

### 1.2 Persist vs compute

| Data | Today | Assessment |
|---|---|---|
| Supplier performance (OTD, incidents) | Stored by JOB-11 nightly + computed on demand | Fine: P-03 §2.3 calls it "platform computed"; the stored row gives an as-of snapshot for comparisons |
| Comparison rows and scores | Stored, frozen at selection | Must persist: the approval is bound to them (P-04 §8) |
| Dashboard counts | Computed in the browser from lists | Move to SQL aggregates (see 2.3) — do not store |
| Reports (pipeline, pending, lost…) | Computed on request | Fine; daily summaries should be **stored as artifacts** (P-02 §10 says "artifact") |
| Temporary agent outputs | Kept in `tasks.output` (envelope JSON) | Correct; no per-output tables |
| Supplier reminder drafts | Only in `tasks.output` | **Must persist** (they need review, edit and send) — see 1.3 |

### 1.3 Proposed schema change (one table; safe, additive)

| Change | Why | Migration |
|---|---|---|
| **ADD** `procurement.supplier_followups` (id, kind `rfq_reminder`\|`delay_followup`, rfq_id?, po_id?, delay_id?, supplier_id, thread_id, draft_subject, draft_body, status `drafted`\|`sent`\|`cancelled`, execution_id, approval_id?, row_version, audit fields) | PR-FR-23 and WF-04 step 5 need a stored, editable, sendable draft; mirrors `sales.followups` | `0011_supplier_followups`: create table + FK indexes + CHECK on `kind`/`status`; no backfill; downgrade drops only this new table. Regenerate data dictionary |
| No change | `delay_records.followup_draft` stays for history; new drafts write to `supplier_followups` | — |

Considered and **rejected**: a generic `drafts` table for all outbound mail (mixes two agents' records and permissions); a `risk_register` table (PR-FR-25 register is PROPOSED); a vector table for SA-FR-31.

### 1.4 Other database observations

| # | Observation | Evidence | Recommendation |
|---|---|---|---|
| D-1 | List endpoints load the whole table, run per-row lookups (N+1), filter and page **in Python** | `api/sales.py:38-52` (`list_enquiries`), `api/deps.py:113` `page()` | Filter, join and `LIMIT/OFFSET` in SQL. Required before real volumes (P-09 §2: overview p95 < 3 s) |
| D-2 | `sla_due_at` column exists on tasks but is never written | grep: no use outside `models/` | Use it (missing-requirements.md M-01); no schema change |
| D-3 | Retention job only purges idempotency keys and sessions | `scheduler.py:j_retention` | P-02 §15 (24 months commercial, 90 days raw traces) → purge `agent_runs`/`tool_calls` payloads after 90 days once OQ-28 is answered |
| D-4 | Seed demo data refused in production | test exists | KEEP |

## 2. API

### 2.1 Inventory: 99 endpoints

| Router | Count | Assessment |
|---|---|---|
| `/api/v1/auth` | 3 | Required |
| `/api/v1/sales` | 19 | Required. Every endpoint backs a documented action |
| `/api/v1/procurement` | 30 | Required, one duplicate (`/procurement/items`) |
| `/api/v1/approvals` | 5 | Required (list, get, snapshot, decide, delegate) |
| `/api/v1` platform | 29 | Mostly required; see 2.2 |
| `/api/v1/skills` | 6 | Admin only; keep |
| `/api/v1/llm` | 2 | PROPOSED; overlaps `/usage` |
| `/api/v1/usage` | 2 | PROPOSED; overlaps `/llm/stats` |
| App: `/healthz`, `/readyz`, `/metrics` | 3 | Required for operations |

No endpoint exists only for an unnecessary screen: the screens proposed for removal read existing list endpoints. Removing those screens removes **no** API.

### 2.2 Duplicates and boundaries

| Endpoint(s) | Finding | Decision |
|---|---|---|
| `GET /api/v1/items` and `GET /api/v1/procurement/items` | Same item master read | MERGE: keep `/api/v1/items`; make the procurement one a deprecated alias for one release |
| `GET /api/v1/llm/stats`, `GET /api/v1/usage/summary`, `GET /api/v1/usage/runs` | Three views of `agent_runs` for one "AI usage" tab | NEEDS VALIDATION, then MERGE into `/api/v1/llm/usage` + `/api/v1/llm/runs`; keep `/llm/gateway`. **Not merged (ADR-022):** each feeds a different Operations & Cost tab; `/usage/operations` added, `/llm/stats` returns totals |
| `GET /api/v1/metrics` and `/metrics` | JSON for UI, Prometheus text for scraping, same collector | KEEP both |
| `POST /mail/inbound`, `/mail/inbound/eml`, `POST /dev/run-job/{id}` | Development/demo only (server refuses outside dev) | KEEP; already gated |
| `PUT /policies/{key}` | Edits approval bands and matrix; `policies.write` = platform_admin only, no second approver, no `If-Match` | See security review F-04 |
| 0 of 99 routes declare `response_model` | Contracts are hand-built dicts (already next-steps item 9) | Migrate to `app/schemas` models, starting with approvals, quotations, POs — the routes whose output is hashed or shown to approvers |

### 2.3 Missing APIs (each backs a documented requirement)

| Proposed endpoint | Requirement | Notes |
|---|---|---|
| `GET /api/v1/sales/summary` | D-SAL (P-05 §3), SA-FR-29 | SQL counts + `as_of`; replaces browser counting |
| `GET /api/v1/procurement/summary` | D-PRC, PR-FR-32 | Same |
| `GET /api/v1/procurement/supplier-followups` (filter by rfq/po/delay), `PATCH …/{id}` (edit draft, `If-Match`), `POST …/{id}/send` | PR-FR-23, PR-BR-07, WF-04 step 5 | Send through the execution service; approval per OQ-10/OQ-16 decision |
| New `kind` values on existing `GET /sales/reports/{kind}`: `order_summary`, `performance`; on both report endpoints: `daily_summary` | OUT-SA-09, OUT-SA-11, P-02 §10 | No new routes |

**Net:** 99 → 102 endpoints (+5 new, −1 duplicate items route, −1 usage route after the merge). A higher count here is correct: each addition closes a documented gap.

### 2.4 Validation, authorisation and transactions

- Every router endpoint depends on `require(<permission>)` or `current_user`; mutations require CSRF and `If-Match` where a `row_version` exists (tests `fail::csrf`, `fail::rbac`). No unauthenticated business endpoint was found.
- Row-level visibility (`_visible`, `sales.all_rows`) is applied in Python after loading (D-1). It is correct but slow; when moving filters into SQL keep the same predicate and its tests.
- Decision, send and event-dispatch paths use row locks (`implementation-progress.md`, PostgreSQL switch). No incorrect transaction boundary was found in the endpoints read.
- Breaking changes proposed: none until the frontend is switched to the new summary endpoints; the items alias and usage merge are announced deprecations.
