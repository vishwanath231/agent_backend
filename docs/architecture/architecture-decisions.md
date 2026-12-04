# Architecture decision records

## ADR-001 Follow the specified stack (Python/FastAPI, SQLAlchemy, React/Vite/Tailwind)
**Status:** accepted. **Context:** the implementation document specifies this stack. **Decision:** use it, with Pydantic v2 for every schema boundary. **Consequence:** one language for agents and API; typed contracts end to end.

## ADR-002 Database task table with leases instead of Redis/Celery
**Status:** accepted. **Context:** single-site deployment, modest volume, and a need for transactional consistency between state changes and queued work. **Decision:** a `tasks` table claimed with leases, priorities and backoff; in-process worker threads; `JobLock` for scheduled jobs. **Consequence:** no extra infrastructure, and the enqueue is atomic with business writes. Throughput is bounded by the DB; move to PostgreSQL for multi-user production.

## ADR-003 Minimal workflow engine in place of AG-00
**Status:** accepted (OQ-23 still to confirm). **Decision:** checkpointed step functions with explicit waits for tasks, approvals, events and humans, plus timeouts. **Consequence:** deterministic and inspectable orchestration (Workflows UI). AG-00 business features are not built.

## ADR-004 Deterministic business logic, narrow LLM extraction
**Status:** accepted. **Decision:** every number, date, score, band and policy decision is computed in code; the LLM only maps untrusted text to schemas; extracted numbers must be grounded. **Consequence:** results can be reproduced (Chapter 13 numbers are asserted in tests), and prompt injection cannot change commercial outcomes.

## ADR-005 Fixture LLM provider as default
**Status:** accepted; amended by ADR-016 (the fixture is now `LLM_MODE=mock`; Claude is reached only through the gateway). **Decision:** a rule-based provider implements the same output schemas and is labelled `provider=fixture`. The Claude provider is opt-in with a budget cap. **Consequence:** tests and demos are free and deterministic. Quality on real mail must still be measured with the Claude provider.

## ADR-006 Hash-bound approvals
**Status:** accepted. **Decision:** an approval stores artifact type, id, version and the SHA-256 of a canonical content projection. Decisions and executions re-verify the hash. Edits supersede pending approvals. **Consequence:** an approval can never authorise content other than what the approver saw.

## ADR-007 Execution service as the sole external writer
**Status:** accepted. **Decision:** mail sends and ERP writes go only through `execution.execute_send` with a unique `execution_key`, approval verification and control checks. The simulator is the default; real SMTP needs two explicit settings. **Consequence:** no duplicate sends, retries are safe, and dev/test cannot email anyone.

## ADR-008 Events outbox with dedupe keys
**Status:** accepted. **Decision:** events are written in the same transaction as the state change, with a unique `dedupe_key` and dispatch retries leading to dead letter. **Consequence:** duplicates are suppressed by construction (tested).

## ADR-009 Session cookie + CSRF header, local accounts
**Status:** accepted until DP-04. **Decision:** HttpOnly SameSite=Lax session cookie, a CSRF token header on writes, argon2 hashing, lockout and rate limits. **Consequence:** simple and secure for a same-origin SPA. Swap in OIDC later.

## ADR-010 Single-container deployment, SQLite default
**Status:** superseded by ADR-013 for the database (single app image still applies). **Decision:** one image serves the API, workers, scheduler and the built SPA; SQLite on a volume; optional PostgreSQL. **Consequence:** easy local and on-premise runs. Horizontal scaling needs PostgreSQL plus separate worker processes (the lease design already allows several workers).

## ADR-011 ETA basis and dispatch buffer (scenario reconciliation)
**Status:** PROPOSED. **Decision:** ETA = comparison date + lead time; RM need-by = FG need-by − 10 business days (5 production + 5 buffer). **Consequence:** reproduces the documented 18-Dec / 24-Dec dates and scores. Business must confirm.

## ADR-012 Provider-independent runtime skills; native Claude API Skills not adopted
**Status:** accepted. **Decision:** AG-02/AG-04 prompts, templates and reference data are stored as versioned `SKILL.md` packages under `backend/skills/`. Our own registry (`app/platform/skills.py`) discovers them and handles validation, selection by agent, purpose and major version, progressive prompt composition, per-skill tool narrowing, admin disable and per-execution tracing. Native Claude API Agent Skills are not used, because they are vendor-specific, run in a code-execution container and require uploading content (OQ-18), and the fixture provider must keep working offline. **Consequence:** skills work with any LLM provider and in tests. We own the loader and evaluation runner (about 860 lines, 26 tests). The `SKILL.md` front-matter convention is kept, so a later move to native skills would be a packaging change. Details: `skills-architecture.md`.

## ADR-013 PostgreSQL as the application database (SQLite fallback removed by ADR-014)
**Status:** accepted (user decision, 03-Dec-2026). **Decision:** PostgreSQL 16 is the database for every run beyond a quick local start. Docker compose runs it with the app; `APP_ENV=production` refuses any other database. SQLite remains only as a no-Docker fallback for development, tests and demos. Several workers or replicas may share one database, so correctness relies on PostgreSQL row locks, not on SQLite's single writer:
- task claims use `FOR UPDATE SKIP LOCKED`;
- events are dispatched under a row lock (`SKIP LOCKED`);
- every workflow resume path (task done, approval decided, signal, timeout) locks the workflow row and re-reads the task status;
- approval decisions lock the approval row;
- a retry of an execution key locks its execution row, so a send happens once;
- the scheduler job lease is a row lock and is honoured for every owner;
- the first ID of a year is allocated with an atomic upsert;
- the audit chain uses an advisory transaction lock.

Decimals use unconstrained `numeric`, so the stored scale, and therefore approval content hashes, are the same as written. **Consequence:** the suite runs on both databases (`TEST_DATABASE_URL`), and 7 PostgreSQL-only tests use real threads to cover these guarantees. The audit advisory lock serialises every audited transaction, which is fine at this volume; revisit it under a load test (B-13).

## ADR-014 Schema-per-domain PostgreSQL layout, least-privilege roles, Alembic-only schema, PostgreSQL only
**Status:** accepted (user request "Implement complete database architecture", 03-Dec-2026). Amends ADR-013: the SQLite fallback is removed. **Decision:**
- One database `manufacturing_agents` with nine logical schemas: identity, master_data, sales, procurement, governance, agent_runtime, integration, platform, audit. `app.db.TABLE_SCHEMAS` is the single map; cross-schema foreign keys are ordinary FKs.
- JSONB for flexible payloads, `numeric` for money and quantities, `timestamptz` for time, and a naming convention for constraints. CHECK constraints cover documented rules: non-negative amounts, totals that foot, scale ≤ 2/4, ISO currency, GSTIN format, the 16.5 enums that are fixed, and data_mode. Every FK column is indexed (16.4). Master-data projections carry source_system, external_ref, as_of and data_mode.
- Added tables: `procurement.procurement_requirements` (16.3.18, previously missing) and `governance.artifact_snapshots`. The second stores the immutable payload of each approved artifact, re-verified against `artifact_hash` at request time.
- Separate identities: admin (server only), `agents_migrator` (owner; runs Alembic), `agents_app` (DML only; audit log and snapshots SELECT/INSERT only) and `agents_readonly`. Trigger-enforced append-only audit log and snapshots.
- Tables are created only by Alembic. A new per-domain baseline (0001_schemas … 0008_audit_protection_privileges) replaces the SQLite-era revisions; none of those existed on PostgreSQL outside test containers. Compose runs a one-shot `migrate` job before the app. The app checks the revision is head at start-up and refuses otherwise. `create_all` is removed.
- Tests run only on PostgreSQL (`TEST_DATABASE_URL`, database name must end in `_test`).

**Not adopted, with reasons:** UUID primary keys (16.4 specifies readable business IDs, which are used across mail subjects, PDFs and the UI); async SQLAlchemy/asyncpg (the established stack is sync SQLAlchemy 2 with thread workers, and a rewrite adds risk with no requirement behind it); uv (not installed; pip and requirements files stay); the larger candidate table list in the request (no source requirement; see docs/database/database-architecture.md). **Consequence:** a database stamped with the old revision ids is refused, not altered. Old SQLite files are not migrated; development data was fixture-only. Details: `docs/database/`.

## ADR-015 Separate frontend and backend services and repositories
**Status:** accepted (user decision, 03-Dec-2026). Amends ADR-010, which had one image serving the API and the SPA. **Decision:**
- The code is split into two repositories and two deployables:
  - **agent-backend:** FastAPI API, in-process workers and scheduler, Alembic, runtime skills, docs, PostgreSQL compose.
  - **agent-frontend:** React console, built into an nginx image.
- The backend no longer serves static files.
- The frontend service reverse-proxies `/api`, `/healthz` and `/readyz` to the backend: Vite in development, nginx in containers. The browser therefore sees one origin, and the existing security model is unchanged: `HttpOnly` session cookie, CSRF header, `SameSite` cookies, strict CSP (now set by nginx for UI responses; the backend still sets its own headers on API responses).
- Each repository has its own Husky hooks, lint and test commands, Dockerfile and GitHub Actions workflow.

**Not adopted:**
- **Splitting the backend into per-agent microservices.** AG-02 and AG-04 share approvals, the audit hash chain, the outbox, the single external writer and transactional state changes across the XWF-01 chain. Splitting them would need distributed transactions or sagas and a new approval/audit design, with no requirement driving it. The agent boundaries stay explicit inside the backend (capabilities, events, a typed tool allowlist), so a later extraction remains possible.
- **A cross-origin SPA calling the API directly.** That needs CORS with credentials and `SameSite=None` cookies, which weakens CSRF protection.

**Consequence:** two release pipelines. API contract changes must stay backward compatible for one frontend release; the OpenAPI document at `/api/openapi.json` is the contract. The original combined repository is left unchanged.

## ADR-016 Self-hosted LiteLLM gateway for all Claude calls
**Status:** accepted (user request "Implement Production-Ready LiteLLM Gateway for AG-02 and AG-04", 03-Dec-2026). Amends ADR-005 and replaces the direct Anthropic/Foundry providers. **Decision:**
- Every model call goes from the app through a self-hosted LiteLLM Proxy (pinned `v1.112.1` by digest) on an internal-only network. The Anthropic-native `/v1/messages` API is used through the official SDK.
- The provider key exists only in the gateway. AG-02 and AG-04 each have a virtual key with allowed aliases, rpm/tpm/parallel limits, a daily budget and an expiry; dev, eval and a read-only ops key are separate. Keys are provisioned idempotently from `../litellm-gateway/keys.yaml`.
- Skills route by alias (`fast-model`, `standard-model`, `reasoning-model`); the mapping to model ids is gateway configuration. Fallback only to a stronger declared alias, only on overload/provider errors; escalation only by declared confidence threshold, off by default.
- One retrying layer: the app client (bounded, jittered, honours retry-after); SDK and gateway retries are 0; long waits go back to the task queue. App-side per-agent admission control is the precise limiter; the gateway's limits (approximate across workers, measured) are the safety net.
- Gateway state lives in schema `litellm` of the app's own database `manufacturing_agents`. The schema is owned by role `litellm_gateway`, which has no rights on the business schemas. There is no Redis: the gateway runs natively, without Docker, as exactly one process, which keeps exact in-memory rate counters that reset on restart (user decision, 03-Dec-2026). Prompts are not stored.
- No silent fallback: `LLM_MODE` is `mock` or `gateway`; a gateway failure is a retryable error.
- The upstream is a gateway setting, `LLM_UPSTREAM=anthropic|foundry`. Microsoft Foundry is reached through LiteLLM's `azure_ai` provider at `<resource>.services.ai.azure.com/anthropic`. The previous in-app Foundry provider was removed, and Foundry stays available through the gateway.

**Not adopted:** keeping the direct provider path as a fallback (it would bypass limits, budgets and attribution, and needs the provider key in the app); LiteLLM's OpenAI-compatible `/chat/completions` (translation loses Anthropic-native structured output and tool fields); LiteLLM's own retries and fallbacks (they would multiply retries and could downgrade a model); duplicate same-key deployments for "capacity" (one account has one quota).

**Consequence:** one more process to operate, with no extra database server and no Redis. App and gateway are backed up and restored together, and the gateway must not be scaled to several processes without adding a shared counter store; model changes and key rotation need no app deploy; per-agent usage is attributable end to end (`agent_runs.gateway_call_id` = gateway `request_id`). Live upstream: Foundry deployments answered a `max_tokens=1` probe per alias. The agent flows through the gateway are verified with the mock upstream only. Details: `llm-gateway.md`, `model-routing.md`, `docs/infrastructure/`.

## ADR-017 Approval-gated customer and supplier follow-up sends
**Status:** accepted (stakeholder decisions S-2 and S-3, "Approve Validated Scope and Begin Application Optimization", 04-Dec-2026). Replaces the OQ-16 assumption "the salesperson's Send is the approval". **Decision:**
- Every customer follow-up (AP-FUP-SEND) and every supplier RFQ reminder or WF-04 delay follow-up (AP-SUP-FUP-SEND) is sent only after an approval made in the existing approval engine. The approval is bound to the message's content version and to the SHA-256 of an immutable snapshot of the exact message: recipient, cc, subject, body, attachments, thread and in-reply-to. No separate approval system was built.
- The recipient is never request input. It comes from the quotation contact or the supplier master, and it is part of the hash. Changing it after approval makes the approval unusable.
- An edit is a new content version. A pending request for the old text is cancelled, and an approved one no longer matches. The send endpoint reads only the stored, approved message, and the execution service re-verifies the approval, version and hash (P-04 §7.7).
- P-04 §5.2 ("the requester may still approve if matrix allows") is modelled as an explicit matrix flag, `requester_may_approve`.
  - **AP-FUP-SEND:** set to true, so the owning salesperson can authorise their own follow-up (AG-02 §7.4 "Salesperson approves send"). The band role is Sales Head. Another salesperson cannot approve.
  - **AP-SUP-FUP-SEND:** no flag. An agent draft can be approved by any purchase executive or manager, but a person who edits a message cannot approve their own edit.
- Every decision records `roles` (the acting band role) and `basis` (role, delegation or requester).
- One execution key per follow-up (`FUP_SEND|id`, `SUP_FUP_SEND|id`). A repeat returns the earlier execution. A failed send keeps its approval and can be retried, and still sends at most once.
- A follow-up that is no longer needed is closed and refused at send time: the customer replied, the quotation closed, the supplier replied, the RFQ or delay closed, or the PO was received. JOB-03 reconciles open supplier follow-ups.
- Supplier follow-ups are drafted automatically (L2). No source authorises automatic sending: P-04 §3 calls that "a written policy change and a new matrix row".

**Amendment (Stage 1 verification, 04-Dec-2026):**
- Communication approvals are **not** financial bands. They moved from `approval_matrix` (B1 rows) to a dedicated policy key `communication_approvals` (roles per action, `requester_may_approve`), read by `policies.communication_rule`. Their approvals have `band = NULL`. `seed_system` removes the two Stage 1 matrix rows only when they are unchanged and audits it (`policy.matrix_actions_moved`); edited rows are left for an administrator.
- Separation of duties for supplier messages also covers the editor. The person whose edit produced the current content version is stored as the approval's `requested_for_user`, so neither the editor nor the requester can approve.
- Uniqueness of active supplier follow-ups is per business reference: one active reminder per (RFQ, supplier) and one active follow-up per delay record. Partial unique indexes enforce it (migration 0014), and the insert is race-safe (savepoint + IntegrityError).
- Automatic sending stays out. It would need a written L4 row in `communication_approvals` (P-04 §3), and none exists.

**Not adopted:** a separate approval table for follow-ups (S-3: reuse the framework); storing only a body hash on the execution (it records nothing about who authorised it); sending automatically on approval (a mail failure would roll back the decision; send remains an explicit, retryable step); reusing `sales.followups`, `rfq_suppliers` or `delay_records.followup_draft` for supplier messages (none can hold a versioned, approval-bound message per send).

**Consequence:**
- New table `procurement.supplier_followups` (migration 0013, additive).
- `sales.followups.content_version` (migration 0012, additive, default 1).
- `approval_matrix` gains two rows. `seed_system` adds missing matrix actions to databases seeded earlier, never touching edited rows, and audits the addition.
- The UI flow is: save → request approval → approve on the approval screen → send.
- Authorisation records: `GET /sales/followups/{id}/authorisation`, `GET /procurement/supplier-followups/{id}/authorisation`.
- Remaining at-least-once window: if the process dies after the provider accepted a message but before the commit, a retry can send again. This was already true of every execution-service send and needs provider-side idempotency (for example, an Outlook internet-message-id check).
