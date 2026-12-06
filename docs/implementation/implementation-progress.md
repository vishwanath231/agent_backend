# Implementation progress

_Last updated: 04-Dec-2026 (Stage 2 of the review plan, branch `feat/stage2-operations`)_

## Summary
The application runs end to end: backend API with workers and scheduler, AG-02 and AG-04, peer stubs, and the React UI. The full Chapter 13 cross-agent scenario and 14 failure/safety paths pass as automated tests. It is **not production-ready**: external integrations are fixtures or simulators, Claude (now reached only through the LiteLLM gateway, ADR-016) has not been called live or evaluated on real data, there is no AV scanning, and the Docker image has not been built (see `next-steps.md`).

## Component status
| Component | Status | Notes |
|---|---|---|
| Demo sign-in `DEMO_LOGIN_EMAIL` (PROPOSED, 06-Dec-2026): passwordless sign-in to one configured account, non-live profiles only; public demo service (gcp-infra-prod `demo.tf`, APP_ENV=demo, own database) | TESTED | Refused at start-up and per request in pilot/production; `docs/operations/environment-profiles.md`; results in testing-status.md |
| Core (config, money, time, errors, logging, security) | TESTED | |
| Database architecture (ADR-014): 54 tables in 9 schemas of `manufacturing_agents`, Alembic `0001_schemas`…`0010_llm_gateway_attribution` | TESTED | `app.migrate upgrade/current/heads/check` executed; drift test; base↔head cycle test; `verify_database.py` 16/16; docs in `docs/database/` |
| Least-privilege roles (`agents_migrator`, `agents_app`, `agents_readonly`), append-only audit log + snapshots | TESTED | Init script ran on a fresh volume; 13 privilege probes as `agents_app`; trigger blocks owner too; compose keeps other roles' secrets out of the app container |
| Approved-artifact snapshots (`governance.artifact_snapshots`), procurement requirements (16.3.18) | TESTED | Snapshot re-hash check (`APPROVAL_STALE`), revision keeps old snapshot; requirement open → converted, demand confirmed |
| Seeds split (system / demo / test), idempotent per natural key | TESTED | second run inserts 0 rows; demo refused in production |
| Pydantic v2 schemas (`app/schemas`), server-side cost masking | TESTED | Create/Update/Read/Detail for the main entities; used by `/approvals/{id}/snapshot`; existing routes still build dicts (not migrated) |
| PostgreSQL only (ADR-013 + ADR-014; SQLite removed) | TESTED | Full suite on PG 16 incl. 7 concurrency tests; live server with 3 workers on PG (earlier run) |
| Task runtime, leases, retries, pause/emergency stop | TESTED | |
| Workflow engine (WF-01, WF-02, WF-04) | TESTED | |
| Events outbox, dedupe, subscriptions (XWF-01) | TESTED | |
| Approvals (bands, matrix, stages, hash binding, self-approval, supersede, delegation, expiry) | TESTED | Delegation and expiry tested in Stage 2 (`tests/test_uat_controls.py`) |
| Execution service (idempotent sends, simulator/SMTP gate) | TESTED | SMTP path not exercised (by design: no real sends) |
| Mail ingest/threading, .eml upload | TESTED (ingest) | .eml endpoint not tested |
| LLM: mock mode (`LLM_MODE=mock`, deterministic fixture extractors) | TESTED | default; all unit tests |
| LLM gateway: LiteLLM v1.112.1 (ADR-016) — config, keys, DB init (schema `litellm` in `manufacturing_agents`), native launcher, provisioner; no Redis | TESTED against the pinned image (harness) with a mock upstream; native start verified on a test DB schema; Foundry probe live | `tests/gateway` 17 passed; agent flows not yet run live |
| LLM client (`llm_client.py`): per-agent keys, admission control, bounded retries, retry-after, error taxonomy, streaming, tools | TESTED (unit, 57 + gateway, 17) | |
| Model routing (`model_routing.py`, skill front matter): aliases, fallback (stronger only), escalation (off) | TESTED | Extraction on Sonnet 5.5; Opus 5.5 removed (user decision 04-Dec-2026): only Haiku 5.5 and Sonnet 5.5 are used. Live eval pending (C2) |
| LLM observability: `agent_runs` attribution (0010), `/api/v1/llm/gateway`, `/api/v1/llm/stats`, `/metrics` | TESTED | Console screen for these: not yet built (frontend repository) |
| LLM load test (10/25/50/100 concurrent tasks) | EXECUTED against the mock upstream | `docs/infrastructure/llm-load-testing.md`; live run pending |
| Gateway guardrails (ADR-024): block-credentials, mask-payment-data, prompt-injection-screen, tool-allowlist; block → human review | TESTED (harness, mock upstream) | `tests/gateway/test_guardrails_gateway.py` 16, `tests/test_guardrails.py` 13; blocking checked on the local gateway at cost 0; masking not yet seen live |
| LangChain model-step runtime (ADR-023), `LLM_RUNTIME=langchain` default, `sdk` kept for rollback | TESTED on both runtimes (mock upstream) | `tests/test_lc_runtime.py` 17; parity of requests, results, limits and skill evals; live run = C2, needs approval |
| Direct Claude providers (`anthropic`, `foundry`) | REMOVED | replaced by the gateway; start-up refuses them with a pointer |
| Documents (PDF text, Excel cells) | TESTED | |
| AG-02 capabilities | TESTED | See RTM for per-requirement status |
| AG-04 capabilities | TESTED | See RTM |
| Peer stubs | TESTED | Simulated |
| Scheduler jobs | PARTLY TESTED | JOB-03, JOB-05 (expiry + SLA watcher), JOB-08 (daily summaries) and JOB-14 (policy activation) have tests; the others run by hand via `/dev/run-job` |
| REST API | TESTED (through scenario and failure tests) | |
| React UI | IMPLEMENTED | Typecheck and build pass; checked by hand in a browser: login, mail simulator, enquiry, approval decision, quotation (sent), RFQ |
| Runtime skills (`platform/skills.py`, `backend/skills/`, 18 skills) | TESTED | Registry, check, selection, prompt composition, tool scope, traces, admin toggles; all six model-backed skills migrated from inline prompts; templates/references used by AG-02/AG-04 capabilities |
| Skill evaluation (`platform/skill_eval.py`) | TESTED (fixture) | 6 datasets, 40 cases, 100 % on the rule-based fixture provider; this says nothing about Claude accuracy |
| Skills API + UI (`/api/v1/skills`, Platform → Skills) | TESTED (API) / checked in browser (UI) | |
| Development skills (`.claude/skills`, 12) | IMPLEMENTED | Documentation for engineers / Claude Code; not loaded by the app |
| Docker / compose | IMPLEMENTED | Not built (Docker daemon not running) |
| Documentation | IMPLEMENTED | analysis, architecture, implementation |

## Fixes made during testing (03-Dec-2026)
- `Retry` dataclass default made safe (`default_factory`).
- Fixture classifier read "send your quotation by" as a reply → tightened.
- Model defaults applied at construction (new objects had `None` counters).
- Decimal-safe JSON serializer for JSON columns.
- Dispatch buffer set to 5 business days to reproduce the documented 18-Dec / 24-Dec (C-02).
- **Peer-unavailable bug:** when the availability peer failed, the quote treated the item as in stock and promised a date. Now no lead-time request is made, no date is promised, and a gap is shown.
- Comparison view lists suppliers with no response.
- Supplier delay mails with "will now be on … breakdown" were not recognised → rule broadened.
- JSON `contains` queries replaced (deprecated on SQLite).
- DB URL derived from `DATA_DIR`; data directory created at start.
- Contact name no longer runs onto the next signature line.

## Agent skills work (03-Dec-2026)
- Added the runtime skills architecture (see `docs/architecture/skills-architecture.md`). Inline prompts in `agents/*/extraction.py` were removed; prompts now come from SKL-SA-02/03/07 and SKL-PR-02/03/08 plus guardrails SKL-PL-01/02 and rules SKL-SA-01/SKL-PR-01.
- New deterministic injection backstop: `grounding.suspected_instructions` (patterns from SKL-PL-01). A hit on an enquiry or supplier quote raises a conflict and an audit entry; it never changes prices, approvals or sends.
- Recommendation text is checked against SKL-PR-07 (banned phrases, every cited number must come from the comparison or weights).
- Migration 0002 (`skill_controls`, `skill_executions`, `agent_runs.skills`), idempotent; start-up now runs `app.migrate.ensure_schema()` (empty DB → create_all + stamp; existing DB → stamp 0001 if unversioned, then upgrade).
- Fixes found on the way: `/dev/run-job` deadlocked on SQLite (request session held `BEGIN IMMEDIATE`) → commit before running the job; a Chapter 13 assertion read list snippets and could never fail → reads message bodies; `skill_eval` CLI used the application DB → now runs on a throwaway temp DB.
- Side effect to know about: one early `skill_eval` run (before that fix) created the two empty tables `skill_controls` and `skill_executions` in `backend/data/app.db`. No rows were written. A copy of that DB was upgraded to 0002 with `ensure_schema()` and `alembic check` was clean.

## PostgreSQL switch (03-Dec-2026)
- PostgreSQL 16 is the application database. `docker-compose.yml` runs `db` always (health check, 127.0.0.1 only), and the app waits for it; `APP_ENV=production` refuses SQLite; `.env.example` has `POSTGRES_PASSWORD`/`DATABASE_URL`/`TEST_DATABASE_URL`.
- Bugs found by running on PostgreSQL, all fixed:
  - **Approval hash mismatch:** `NUMERIC(20,6)` read `528.0000` back as `528.000000`, so every approval failed with ARTIFACT_CHANGED. Fixed by making decimals unconstrained `numeric`, which keeps the written scale.
  - **Event double dispatch:** two workers dispatched the same event; the second hit the task idempotency key and went into retries. Each event is now dispatched under a row lock with `SKIP LOCKED`.
  - **Double send on retry:** two retries of a failed execution key could both send. The execution row is now locked; a test confirmed it fails without the lock.
  - **Unlocked workflow resumes:** workflow resume paths read the workflow without a lock and could miss or double-take a wake-up; they had been serialised only by chance through the audit advisory lock. They now lock the workflow row and re-read task status.
  - **Unlocked approval decisions:** decisions are now made under a row lock.
  - **Ineffective scheduler lock:** every runner used the owner "scheduler" and the check let the same owner through, so the lock was a no-op across replicas. Leases are now honoured for all owners and taken under a row lock.
  - **First-ID race:** the first ID of a year could race. It is now allocated with an atomic upsert.
- Existing SQLite data in `backend/data/app.db` was **not** migrated to PostgreSQL. It is demo/seed data, and a fresh PostgreSQL database is seeded on first start.

## Microsoft Foundry provider (03-Dec-2026)
- `LLM_PROVIDER=foundry` uses Claude deployed on Microsoft Foundry through the SDK's `AnthropicFoundry` client. It needs `ANTHROPIC_FOUNDRY_API_KEY` and `ANTHROPIC_FOUNDRY_RESOURCE` (or `_BASE_URL`), and the model settings hold the deployment names. Everything downstream is unchanged: skills, guard, grounding, budget cap, approvals.
- Start-up refuses an unknown provider, or a real provider without its settings.
- Fixed while testing:
  - **Keys in `.env` never reached the SDK during local runs.** The SDK read `os.environ`, but pydantic settings does not export `.env` values there. Credentials are now passed from Settings.
  - **Refusals were reported as schema errors.** `messages.parse()` validated the empty text before `stop_reason` could be checked, so a refusal came back as `SCHEMA_INVALID` instead of `LLM_REFUSED`. The gateway now uses `create()` with a JSON-schema `output_config`, checks `stop_reason`, then validates.
  - **Refused or invalid answers were not costed.** They now count their tokens against the daily budget.

## LiteLLM gateway (03-Dec-2026, ADR-016)
- **What changed:**
  - All Claude calls go through a self-hosted LiteLLM Proxy. The provider key lives only there; the app holds the AG-02 and AG-04 virtual keys.
  - `LLM_MODE=mock|gateway` replaces `LLM_PROVIDER`; the `anthropic` and `foundry` paths were removed (with `tests/test_llm_providers.py`).
  - Skills route by alias (`fast-model`, `standard-model`, `reasoning-model`); six model-backed skills were bumped to 1.1.0.
- **New:**
  - `../litellm-gateway/`: config, `keys.yaml`, the idempotent DB init script, provisioner, secret generator, model check, start script, load test and mock upstream.
  - `../litellm-gateway/docker-compose.test.yml` (test harness).
  - The gateway is a separate project, `../litellm-gateway`. It was split out of this repository on 03-Dec-2026 at the user's request, and later the same day changed at the user's request:
    - it runs natively (`run-local.sh`, no Docker);
    - it shares `manufacturing_agents` (schema `litellm`, role `litellm_gateway`);
    - it has no Redis: one process, with key limits measured exact.
  - `app/platform/llm_client.py`, `model_routing.py`, `app/api/llm.py`.
  - Migration `0010_llm_gateway_attribution`, applied to the dev DB.
  - Docs: `docs/architecture/llm-gateway.md`, `model-routing.md`, `docs/infrastructure/*`.
- **Behaviour change in the task queue:**
  - `LLM_RATE_LIMITED` and `LLM_BACKPRESSURE` are retryable, and the re-queue delay honours the gateway's `retry-after`.
  - Claiming prefers agents below `WORKER_MAX_INFLIGHT_PER_AGENT` running tasks (work-conserving).
- **Fixed while testing:**
  - The fairness cap first idled workers when only one agent had work, and the two concurrency tests in `test_postgres.py` caught it. Claiming now falls back to any runnable task.
  - Provisioner key rotation deleted the new key (it compared the raw key with the stored hash). It also trusted `/key/info`, which LiteLLM answers from a stale cache for deleted keys. It now uses the SHA-256 token and `/key/list`.
- **Not verified (blocked):**
  - live Anthropic calls and model availability (no API key);
  - role `litellm_gateway` and schema `litellm` on the host server: they need the PostgreSQL superuser, which is not available here. The script was verified in the harness PostgreSQL 18, twice, together with the isolation check.
  - a gateway start against `manufacturing_agents` itself, for the same reason. The native start was verified against a scratch schema in `manufacturing_agents_test`: 122 tables in the schema, none in `public`, readiness healthy. The scratch schema was then dropped.


## Stage 1 of the review plan (04-Dec-2026)
| Item | Status | Notes |
|---|---|---|
| 1.1 order confirmation defect (M-04) | TESTED | `confirm_demand` rewritten; 8 regression tests |
| 1.2 customer follow-up governance (S-2, F-01) | TESTED | AP-FUP-SEND, content version + hash, authorisation record (ADR-017); migration 0012; UI-SA-08 editor updated (not UI-tested) |
| 1.4 supplier reminders and delay follow-ups (S-3, F-02, M-02, M-03) | TESTED | `procurement.supplier_followups` (migration 0013), AP-SUP-FUP-SEND, JOB-03 reconciliation; no UI yet (Stage 3c) |
| 1.6 finance audit read (F-04, M-09) | TESTED | backend + mock mirror |
| Approval engine: matrix `requester_may_approve`, decision `roles`/`basis`, shared `can_decide` | TESTED | P-04 §5.2 |
| 1.3 SLA (M-01) and 1.5 UAT control tests (M-12) | NOT STARTED | moved to Stage 2 with the other "correctness at volume" items |
Database: 56 tables in 9 schemas (54 + `integration.mail_connections` from the Outlook branch + `procurement.supplier_followups`), Alembic head `0013_supplier_followups`. The dev database must be migrated (`python -m app.migrate`) before the API starts on this branch.


## Stage 2 of the review plan (04-Dec-2026)
Branch `feat/stage2-operations` in both repositories, based on Stage 1. Not merged or pushed. Migrations 0015 and 0016 are additive.

| Item | Status | What exists |
|---|---|---|
| 3.1 S-5 policy management (F-03, ADR-018) | TESTED | `governance.policy_versions` (0015), financial keys only for Finance/Management (A-S5-1), sign-off + reason + `If-Match`, effective time (JOB-14), re-derivation of pending approvals, Admin → Policies UI with history |
| 3.2 SLA (M-01, ADR-019) | TESTED | `sla_due_at` / `sla_breached_at` on tasks, workflows, approvals (0016); WF-01 §2.4 segments in the `sla` policy; pause on missing customer info; JOB-05 watcher with owner + supervisor notification once per breach; SLA column/badge on approvals, enquiries, tasks, workflows; escalation banners |
| 3.3 Server-side dashboard figures (M-10, ADR-021) | TESTED | `GET /sales/summary`, `GET /procurement/summary`: SQL aggregates, row scoping, `Decimal`, `as_of`, `unavailable` vs zero; both dashboards use them |
| 3.4 Daily Activity Summary (M-05, ADR-021) | TESTED | `platform/daily_summary.py`, six P-02 §10 sections, AG-02 and AG-04, JOB-08 19:00 IST, artifact per agent per day, owner notified once; Agent monitor "Daily summaries" tab |
| 3.5 Send window (S-8, F-07, ADR-020) | TESTED, **off by default** | Deferral at the execution service, scheduled resend with re-validation, cancel on reply, approver override with reason; UI banner and override dialog |
| 3.6 UAT control matrix (M-12) | TESTED (automation) / **owner UAT PENDING** | `docs/implementation/uat-control-matrix.md`; 12 new tests in `tests/test_uat_controls.py` |

Not done in Stage 2 (planned items left for later): 2.2 SQL paging of lists, 2.4 order summary/performance reports, 2.5 agent health, 2.6 JOB-10 expiry consistency, 2.7 reminder cadence (S-4), 2.8 items alias, 2.9 sales attachment parsing.


## Stage 2 verification and Stage 3 frontend consolidation (04-Dec-2026)
Branch `feat/stage3-ui-consolidation` in both repositories, based on the merged Stage 2 (PR #3). Not merged or pushed. No migration: Alembic head is still `0016`.

| Item | Status | Notes |
|---|---|---|
| 2.6 JOB-10 expiry consistency (SA-BR-03) | TESTED | Pending approvals expire with the quotation, with audit entries (`approvals.expire`) |
| Daily summary critical alerts (A-S2-SUM-1 revised) | TESTED | P1/P2 is reported unavailable. Open SLA breaches and high-severity events are listed separately; nothing is summed into one "critical" figure |
| UAT-SA-03, UAT-PR-01 (350 kg), UAT-PR-03 (tax line) | TESTED (automation) / owner UAT PENDING | `tests/test_stage2_gaps.py`. UAT-PR-03 found and fixed a fixture-extractor defect |
| UAT-SA-08 | Partial by scope | The Master Agent (AG-00) figure is reported unavailable. No AG-00 is built (OQ-23) |
| Scheduler job tests | TESTED | `tests/test_jobs.py` |
| JOB-02 notification link | TESTED | Now opens `/sales/followups/{id}`, which the console resolves to the quotation's Follow-ups tab |
| Stage 3 frontend consolidation | TESTED (unit, Playwright mock, axe) / owner UAT PENDING | agent-frontend: 16 sidebar items (+ dev-only Mail simulator), 36 screen routes, 21 redirects, every screen ID kept. See agent-frontend `docs/route-migration.md` |
| Operations & Cost restored (PROPOSED-OPS-COST, ADR-022) | TESTED (pytest, unit, Playwright mock, axe) / owner UAT PENDING | Own screen again under Admin (`/platform/operations`): overview, cost & usage, gateway, usage history. New `GET /usage/operations`; `/usage/summary`, `/usage/runs`, `/llm/stats` extended. Provider-billed cost and per-key gateway budgets shown as not available (A-S3-OPS-1). No migration |
| Admin module visibility (S3-ADM-1, ADR-022) | TESTED | `platform_admin` reads every sales, procurement and approval module; no write, decision, selection, GRN, credit override, cost/margin or financial-policy permission. Margin floor masked by the new `policies.margin_view` |

Still not done:
- 2.2 SQL paging;
- 2.4 order summary and performance reports;
- 2.5 agent health;
- 2.7 reminder cadence (needs S-4);
- 2.8 items alias (optional);
- 2.9 sales attachment parsing.

The revised estimate is in `docs/review/implementation-optimization-plan.md`.

Interim policies are unchanged:
- Finance/Management financial-policy rights stay PROPOSED.
- SLA uses only the WF-01 §2.4 targets.
- Send-window enforcement is off.
- All owner UAT is PENDING.

## Agent Flow visualisation (PROPOSED-AGENT-FLOW, 06-Dec-2026)
Read-only observability of the agents, restricted interfaces, skills, tools and workflows as implemented. No migration, no
business-behaviour change, no new framework (no LangGraph, no graph database, no second workflow engine).

| Item | Status | Notes |
|---|---|---|
| `GET /api/v1/flow/catalog` (`agents.read`) | TESTED | Derived from the code: agent / capability / workflow / tool / skill registries plus a static reading (AST) of each capability and workflow step (enqueues through `runtime.enqueue`, events, workflow starts, signals, approvals, external sends, notifications). Labels in `app/platform/flow_labels.py`. Approval roles only with `policies.read`. Per-request stats and availability; TL-PR-14 (ERP) not available: ERP not applicable |
| `GET /api/v1/flow/execution?workflow_id= \| task_id=` (`agents.read`) | TESTED | Persisted records only: step log, tasks with tool calls, skill executions and LLM usage (tokens, cost as recorded, models), approvals (no amounts, package or decisions), events (no payload). Trace capped at 300 tasks |
| Console screen `/platform/agent-flow` + Flow / Execution flow tabs | TESTED (unit, axe) / owner UAT PENDING | agent-frontend; diagram library lazy-loaded |

Gaps the catalog shows as they are (not fixed here, no behaviour change requested):
- WF-02 `po_revise` waits for `po.revised`, but no code path signals it: a rejected PO can only resume through a console action that does not exist yet.
- The `order.confirmed` subscriber sends the signal `demand.confirmed`, but no workflow waits on that signal.
- Several allowlisted tools have no caller (shown as "allowlisted only").
