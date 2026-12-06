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

## ADR-018 Versioned policies with financial authority separated from platform administration
**Status:** accepted (stakeholder decision S-5, "Complete Stage 1 Verification and Proceed with Stage 2", 04-Dec-2026). Resolves review finding F-03. **Decision:**
- Every policy change writes a new row to the append-only `governance.policy_versions` (migration 0015; trigger + grants as for the audit log). The row holds the old and new value, the reason, the actor and the effective time. `governance.policies` keeps the current value for reads.
- Approval and commercial keys (`policies.FINANCIAL`: bands, matrix, communication approvals, approval expiry, quotation rules, …) need `policies.financial_write` (Finance and Management, ASSUMPTION A-S5-1), a sign-off reference and `If-Match`. `platform_admin` keeps `policies.write` for operational keys only. No agent, tool or system actor has a write path to financial keys.
- Values are validated per key before they are stored. A future `effective_from` is applied by JOB-14. When bands or the matrix change, pending approvals are re-derived; a decision against a stale requirement is refused.

**Not adopted:** a second-approver workflow for policy changes (not required by S-5; the sign-off reference records the off-system signature); letting platform administrators edit financial keys "for emergencies" (P-04 §5.1).

## ADR-019 SLA clocks on existing rows, watched by the existing scheduler
**Status:** accepted (Stage 2, 04-Dec-2026; review M-01). **Decision:**
- Deadlines are columns on the rows that already exist: `sla_due_at` and `sla_breached_at` on `agent_runtime.tasks`, `agent_runtime.workflows` and `governance.approvals` (migration 0016, additive, partial indexes on open clocks). No SLA table.
- Values come only from the sources: WF-01 §2.4 (enquiry structured 15 min, quote pack 4 h, approval 4 h, send after approval 15 min; the clock pauses while customer-owned information is missing). They live in the operational, versioned policy `sla`. With no documented working-hours calendar, every clock runs on elapsed time (A-S2-SLA-1); a calendar can be set in the policy without code changes.
- Times are stored in UTC and shown in IST. The API returns a computed clock (`open`, `overdue`, `paused`, `met`, `missed`, `stopped`) with due time, age and remaining or overdue seconds. Clocks end when the work completes or is cancelled; a superseded approval stops its clock.
- JOB-05 (the existing "approval expiry and SLA watcher") claims overdue rows with `FOR UPDATE SKIP LOCKED`, stamps `sla_breached_at` once and notifies the owner, then the supervisor role (A-S2-SLA-3), with dedupe keys. One notification per breach, even with concurrent runners (`tests/test_postgres.py`).

**Not adopted:** Celery, Redis or a timer service (the scheduler already holds a DB lock per job); business-hour arithmetic on invented hours.

## ADR-020 Send-window enforcement at the execution service, by deferral
**Status:** accepted (S-8; P-01 §11 "External emails send only in configured send windows unless approver overrides"), **enforcement off by default** (OQ-17 hours unapproved). **Decision:**
- `execution.execute_send` (the only external writer) checks the window after verifying the approval. Outside it raises `SendDeferred`: nothing is sent, the approval is marked `execution_status = deferred`, the send task waits in `retry_wait` until the window opens, and the send-after-approval SLA moves to the opening.
- The resend goes through the same capability and the same execution key, so it re-verifies the approval (expiry, hash, status) and sends at most once. A follow-up whose customer or supplier replied meanwhile is cancelled, not sent.
- An approver of that approval (never the requester) can release a deferred send with a reason (`POST /approvals/{id}/send-window-override`); the override is stored on the approval and audited.
- Deferral state lives on existing rows (task status, `not_before` and `error`; approval `execution_status` and `related`). No new table.

## ADR-021 Dashboard figures and daily summaries computed on the server
**Status:** accepted (Stage 2, 04-Dec-2026; review M-10, M-05). **Decision:**
- `GET /sales/summary` and `GET /procurement/summary` return SQL aggregates with the same row visibility as the lists, `Decimal` money as strings, `as_of`, and an `unavailable` map. A figure the role may not see, or that no policy defines, is `null` with a reason, never `0`. Dashboards no longer count capped lists in the browser.
- The P-02 §10 Daily Activity Summary is built by one deterministic builder for both agents (`platform/daily_summary.py`): exactly the six sections, no narrative. JOB-08 (19:00 IST) produces one artifact per agent and day (kind `daily_summary`, idempotent by file name, SHA-256 kept) and notifies the business owner once (`dsum|agent|date`). It is read in the Agent monitor ("Daily summaries" tab), not a new screen.

## ADR-022 Platform administrator sees every module, read-only; Operations & Cost restored as its own screen
**Status:** accepted (user decision "Restore Operations & Cost Page and Admin Module Visibility", 04-Dec-2026). Extends ADR-018. **Superseded in part by ADR-025 (06-Dec-2026): the administrator now holds every permission; the read-only rules for `platform_admin` below no longer apply. The margin-floor masking and the Operations & Cost decisions stand.** **Decision:**
- `platform_admin` gains the read permissions only: `sales.read`, `sales.all_rows`, `procurement.read`, `approvals.read` (the pattern already used for `auditor` and `agent_operator`). It gets **no** `sales.write`, `sales.cost_view`, `procurement.write`, `procurement.select`, `procurement.grn`, `approvals.decide`, `policies.financial_write` or `credit.override`. Every write endpoint keeps its existing permission check; nothing is bypassed. `policies.py` still refuses `platform_admin` as an approver (separation of duties).
- New permission `policies.margin_view` (Sales Head, Finance, Management, Auditor): the quotation margin floor (`min_margin_pct`) is masked in `/policies`, `/policies/{key}/versions`, and in policy/quotation entries of `/audit` and `/audit/{id}/history` (`masked: true`). This also closes an earlier leak: any `sales.read` holder could read the floor from the quotation history. The audit hash chain is unaffected (masking is on the response only).
- Operations & Cost (PROPOSED-OPS-COST, originally frontend b700c33 / backend 60d607a; folded into the Agent monitor in Stage 3) is again its own screen under Admin, behind `agents.read`. It shows aggregates only; single executions, traces and retries stay on the Agent monitor and are linked from it.
- `GET /usage/operations` (new): execution counts and rates from `agent_runtime.tasks`, SLA breaches from tasks/workflows/approvals, per-agent comparison (AG-02, AG-04), cost basis, and component health. All SQL aggregates; rates are `null` when there is nothing to divide by. `GET /usage/summary` adds month-to-date, monthly and per-skill breakdowns and cost per execution; `GET /usage/runs` adds model and date-range filters (≤ 90 days, else 422). `GET /llm/stats` returns server totals and accepts up to 90 days.
- Cost is labelled by kind: **estimated** (tokens × list price at call time, `platform/llm.py`), **provider-reported** (not available: the gateway's spend log is in the `litellm` schema, which the app roles cannot read, by design), **configured budget** (`LLM_DAILY_BUDGET_INR`). Per-key gateway budgets are not shown.
- Health reports only what this API process can observe (DB round trip, workers and scheduler in this process, `JobLock` last runs, gateway readiness without a model call, Outlook status). Anything else is "not available" with a reason. No key value (master, virtual or provider) is returned; gateway identities are booleans.

**Not adopted:** a super-user role or an RBAC bypass for administrators; reading the `litellm` schema from the app; a metrics store or a new monitoring service; any table or migration (none was needed).

## ADR-023 LangChain runtime for the model step; SDK runtime kept for comparison and rollback
**Status:** accepted (user request "use litellm gateway guardrails and agent use langchain framework", plan approved 04-Dec-2026, decision D1 "model step only"). Amends ADR-016. **Decision:**
- Only the model step uses LangChain: one skill's tool loop plus its structured answer, today's `llm._call`. With `LLM_RUNTIME=langchain` (default), it runs as a LangChain `create_agent` (`langchain==1.5.2`, `langchain-anthropic==1.8.0`, pinned) in `app/platform/lc_runtime.py`. Workflows, capabilities, prices, policies, approvals and `execution.py` are unchanged, and so is everything `llm.structured` does around the step: pause, budget, routing, fallback, escalation and `agent_runs`.
- The model is `ChatAnthropic` built on the **same SDK client** as before: the gateway URL, the calling agent's virtual key and SDK retries 0. There is no direct provider path. A subclass keeps LiteLLM's response headers (call id, model, cost), because LangChain exposes only LangSmith headers.
- App middleware wraps every call:
  - `GatewayCallMiddleware` keeps the app's admission slot, retry policy, deadline, accounting and stop-reason mapping. It also enforces the limits of 4 tool rounds and 2 tool denials.
  - `ToolGuardMiddleware` validates the arguments of every tool call, re-authorises the call through `tools.call` and wraps results as `<untrusted_data>`. It serialises the parallel tool calls that LangGraph runs in threads, because there is one DB session.
- Structured output is sent as `output_config.format` built from `anthropic.transform_schema`, and tools as the app's own strict definitions, exactly as the SDK runtime sends them (a test compares the requests field by field). The final text is validated by the same Pydantic schema.
- `LLM_RUNTIME=sdk` keeps the original SDK loop (`llm._call_sdk`) for comparison and rollback. Both runtimes run the same test suites.
- No LangSmith or LangGraph persistence:
  - tracing variables are forced off when `lc_runtime` loads, and start-up refuses them when set to true;
  - production refuses `LANGSMITH_API_KEY` and `LANGCHAIN_API_KEY`;
  - `run_step` refuses to run if tracing is enabled in code;
  - LangSmith's pytest plugin is disabled;
  - no checkpointer, no store.
- Mock mode (`LLM_MODE=mock`) never imports or builds LangChain objects.

**Not adopted:**
- Running the workflows themselves as LangGraph agents (D1). Business decisions would move into a model loop, against rule 1.
- ~~LangChain `ProviderStrategy` / `response_format`~~ (withdrawn by the Phase 1 amendment below: the reasoning was wrong).
- LangChain retry, fallback and PII middleware. Retries must stay in one layer (ADR-016), fallbacks are routing policy, and PII is a gateway guardrail (ADR-024). The call-limit and refusal middleware were adopted by the Phase 1 amendment.
- Streaming on the LangChain runtime. No skill needs more than 16,000 output tokens; a larger request is refused with a pointer to `LLM_RUNTIME=sdk`.

**Amendment, Phase 1 (user architecture decision, 04-Dec-2026; `langchain-langgraph-assessment.md` §0):**
- **Standard framework:** LangChain is the standard agent framework for model interaction, structured output, middleware and tool orchestration. LangGraph stays an underlying dependency only, with no explicit LangGraph workflow orchestration unless a concrete business requirement justifies it.
- **Structured output:** `response_format=ProviderStrategy(schema, strict=True)`, always set **explicitly**.
  - langchain-anthropic builds `output_config.format` with the same `anthropic.transform_schema`, so requests are byte-identical to the SDK runtime. This was verified for all six model-output schemas, and for all three aliases through the real LiteLLM image.
  - Auto-selection is never used: our aliases have no model profile, so LangChain would pick `ToolStrategy`, which adds a tool the gateway's allowlist rejects.
  - The validated object comes from `structured_response`.
  - Parse failures map to `SCHEMA_INVALID`; a cut-off (`stop_reason` `max_tokens`) is reported as such.
- **Built-in middleware adopted:**
  - `ModelRefusalMiddleware`: a refusal maps to `LLM_REFUSED`.
  - `ModelCallLimitMiddleware(run_limit=5, exit_behavior="error")`: 1 + 4 tool rounds, mapped to `SCHEMA_INVALID`.
  - Behaviour is identical to the SDK runtime, tested on both runtimes, including that refused tools on the last round still win over the round limit.
- **No private LangChain methods:**
  - Gateway headers (call id, model, cost) are captured by a public httpx response hook on the SDK client (`llm_client.http_client`).
  - The `ChatAnthropic._create` override was removed. The subclass overrides only the public `bind_tools`, so tool-less requests carry no `tools: []`.
  - A test fails if a private base method is overridden.
- **Custom middleware kept,** because no framework equivalent exists:
  - `GatewayCallMiddleware`: admission, retries with retry-after, deadline, accounting, and the no-tool-offered check;
  - `ToolGuardMiddleware`: argument validation, re-authorisation, untrusted wrapping, the lock for parallel calls, and the refused-tools limit.
- **Unchanged:** the SDK runtime (rollback) and the workflow engine, transactions, task queue, scheduler, approvals and execution controls.

**Consequence:** four more direct dependencies (langchain, langchain-core, langchain-anthropic, langgraph) and their transitive packages, including the `langsmith` client, which is installed but disabled. About 4 ms more per model step, measured; negligible next to a model call. Upgrades of LangChain must re-run the parity suite. Details: `llm-gateway.md` ("Model step"), `plan-langchain-guardrails.md`.

## ADR-024 Gateway guardrails: global, local, block or mask, never retried
**Status:** accepted (decisions D2/D3, 04-Dec-2026). Amends ADR-016. **Decision:**
- Four LiteLLM guardrails in `../litellm-gateway/config.yaml`, all `default_on` (global: guardrails per key or team are a LiteLLM Enterprise feature), all running inside the gateway process (regex and Python; no external service, no model call):
  - `block-credentials`: blocks API keys and tokens, request and response;
  - `mask-payment-data`: masks card numbers, IBANs and labelled bank-account numbers, request only;
  - `prompt-injection-screen`: blocks requests whose `<untrusted_*>` content matches the SKL-PL-01 patterns, or contains a tag breakout;
  - `tool-allowlist`: allows only the 8 kind=LLM read tools, request and response.
- Contacts, addresses, GSTIN and PAN are never masked: extraction needs them.
- A block is HTTP 400 naming the guardrail. The app maps it to `guardrail_blocked` / `LLM_GUARDRAIL_BLOCKED`:
  - not retried, no fallback model, only the guardrail's name kept (never the matched text);
  - the task ends `blocked` with a `human_review` next action and an operator notification;
  - `/llm/stats` counts blocks per guardrail.
- An injection e-mail is therefore no longer processed with an alert in gateway mode: it goes to human review.
- The two content filters and the injection screen hand their result back to LiteLLM without the `tools` entry (`guardrails/keep_tools.py`). LiteLLM 1.112.1 would otherwise convert tool definitions to OpenAI format and back, dropping `strict: true`.

**Not adopted:** Presidio, Lakera, Azure Content Safety and other external guardrails (data would leave the premises, or extra services would be needed); `llm_as_a_judge` (spends tokens on every call); masking responses (it would corrupt the structured JSON); per-key guardrails (Enterprise).

**Consequence:**
- False positives: 0 masked spans over 189 project texts. The 7 blocks in that set were all deliberate injection or credential test strings.
- In gateway mode, skill evals count an injection case as passed when the gateway blocks it **and** the app's own detector flags the text.
- The guardrail lists stay in step with the app through `tests/test_guardrails.py`: the guardrail names, the tool names and the injection patterns.

## ADR-025 Administrator holds every permission and decides every approval (super administrator)
**Status:** accepted (project-owner decision, 06-Dec-2026: "admin can do everything … every module", and the written
authorisation "Immediate Production Change — Admin Full Access and Approval Authority"). **Supersedes** the read-only
administrator of ADR-022 and its "Not adopted: a super-user role or an RBAC bypass". Amends P-04 §5.2 (no
self-approval) and the CLAUDE.md approval rule **for `platform_admin` only**. **Decision:**
- **One central rule.** `app/core/security.py` adds `platform_admin` (`ADMIN_ROLE`) to every row of `PERMISSIONS` in
  code, so every `require(...)`/`can(...)` check, every row-level filter (`sales.all_rows`), every field mask
  (`sales.cost_view`, `customer.ar_view`, `policies.margin_view`, sensitive master data) and every master-data write
  (all 12 types, including Finance-owned credit, prices, FX and routing costs) admits the administrator. A permission added
  later includes it automatically. `/auth/me` therefore lists every permission for existing admin accounts at once, and
  the console (which gates on that list) shows every page, action and button. No other role gains anything.
- **Approvals** (`platform/approvals.py`): the administrator may decide every approval type (AP-QUO-SEND, AP-DISC,
  AP-DEL-COMMIT, AP-RFQ-SEND, AP-SUP-SELECT, AP-PO-ISSUE, AP-FUP-SEND, AP-SUP-FUP-SEND) in every band, at every stage,
  whatever roles the matrix names, also on its own requests and at several stages in turn. This applies to pending and
  future approvals, because eligibility is evaluated at decision time. Each stage is still an explicit decision with its
  own audit event; nothing is approved automatically. The decision is recorded as the administrator: `by` = the admin
  user, `basis: "admin"`, `roles: ["platform_admin"]` (never as the band role), and the audit entry now also carries the
  status transition (`status: {from, to}`, `stage_after`). The send-window override follows the same rule.
- **Unchanged safeguards** (they apply to the administrator too): authentication, CSRF, input validation, hash binding
  of approvals (any edit supersedes), SQ-0 at selection and at the AP-SUP-SELECT/AP-PO-ISSUE approve step, evidence-based
  supplier review (a note alone never clears a reason), missing/stale master-data checks, workflow-state validation,
  idempotent execution keys, the model budget, external-send configuration, the emergency stop, the append-only audit
  hash chain, and secrets never returned by the API.
- **Other roles keep every limit:** the matrix, no self-approval, one person never approves two stages, operators and
  auditors never approve or write business data. The approval matrix still refuses `agent_operator` and `auditor`;
  naming `platform_admin` there is allowed but unnecessary.
- **User CLI** (`scripts/manage_users.py`): `platform_admin` is no longer an "oversight" role in the mixed-duties rule
  (it already holds everything); `agent_operator`/`auditor` + a business role is still refused without
  `--allow-mixed-duties`.

**Consequence:** separation of duties no longer holds for anyone with `platform_admin`: one admin account can request,
approve every stage and send. Give the role only to accountable people. The audit log shows every such action under the
administrator's own identity, with `basis: "admin"` on approvals.
**Not adopted:** impersonation or role switching; an approval bypass that skips the decision step; any change to
validation, SQ-0, budgets, external-send configuration or the audit chain; a user-management screen (users stay CLI-only).
