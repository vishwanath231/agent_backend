# Implementation progress

_Last updated: 03-Dec-2026_

## Summary
The application runs end to end: backend API with workers and scheduler, AG-02 and AG-04, peer stubs, and the React UI. The full Chapter 13 cross-agent scenario and 14 failure/safety paths pass as automated tests. It is **not production-ready**: external integrations are fixtures or simulators, the Claude provider has not been evaluated on real data, there is no AV scanning, and the Docker image has not been built (see `next-steps.md`).

## Component status
| Component | Status | Notes |
|---|---|---|
| Core (config, money, time, errors, logging, security) | TESTED | |
| Database architecture (ADR-014): 54 tables in 9 schemas of `manufacturing_agents`, Alembic `0001_schemas`…`0009_fk_indexes` | TESTED | `app.migrate upgrade/current/heads/check` executed; drift test; base↔head cycle test; `verify_database.py` 16/16; docs in `docs/database/` |
| Least-privilege roles (`agents_migrator`, `agents_app`, `agents_readonly`), append-only audit log + snapshots | TESTED | Init script ran on a fresh volume; 13 privilege probes as `agents_app`; trigger blocks owner too; compose keeps other roles' secrets out of the app container |
| Approved-artifact snapshots (`governance.artifact_snapshots`), procurement requirements (16.3.18) | TESTED | Snapshot re-hash check (`APPROVAL_STALE`), revision keeps old snapshot; requirement open → converted, demand confirmed |
| Seeds split (system / demo / test), idempotent per natural key | TESTED | second run inserts 0 rows; demo refused in production |
| Pydantic v2 schemas (`app/schemas`), server-side cost masking | TESTED | Create/Update/Read/Detail for the main entities; used by `/approvals/{id}/snapshot`; existing routes still build dicts (not migrated) |
| PostgreSQL only (ADR-013 + ADR-014; SQLite removed) | TESTED | Full suite on PG 16 incl. 7 concurrency tests; live server with 3 workers on PG (earlier run) |
| Task runtime, leases, retries, pause/emergency stop | TESTED | |
| Workflow engine (WF-01, WF-02, WF-04) | TESTED | |
| Events outbox, dedupe, subscriptions (XWF-01) | TESTED | |
| Approvals (bands, matrix, stages, hash binding, self-approval, supersede) | TESTED | Delegation and expiry implemented; no dedicated test |
| Execution service (idempotent sends, simulator/SMTP gate) | TESTED | SMTP path not exercised (by design: no real sends) |
| Mail ingest/threading, .eml upload | TESTED (ingest) | .eml endpoint not tested |
| LLM gateway: fixture provider | TESTED | |
| LLM gateway: Claude providers (`anthropic`, `foundry`) | TESTED against a mocked HTTP endpoint | Request shape, auth header, deployment names, prompt composition, errors, refusal and budget tested offline; **no real call made** (needs the user's key) |
| Documents (PDF text, Excel cells) | TESTED | |
| AG-02 capabilities | TESTED | See RTM for per-requirement status |
| AG-04 capabilities | TESTED | See RTM |
| Peer stubs | TESTED | Simulated |
| Scheduler jobs | IMPLEMENTED | Run by hand via `/dev/run-job`; no automated job tests |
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
