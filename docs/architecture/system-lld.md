# System low-level design

## Backend modules (`backend/app`)
| Module | Key contents |
|---|---|
| `core/config.py` | `Settings` (env vars), `get_settings()`; PostgreSQL via `DATABASE_URL` (SQLite fallback in `DATA_DIR` for development/test/demo, refused in production); `SECRET_KEY` required outside development/test |
| `core/money.py` | `D`, `money` (2 dp, half-up), `unit_price` (4 dp), `pct`, `inr` Indian grouping |
| `core/timeutil.py` | IST, `now()` with test freeze, `add_business_days` (Mon–Sat), send window |
| `core/security.py` | argon2 hashing, session tokens (stored as SHA-256), `RateLimiter`, `PERMISSIONS` map |
| `db.py` | `DecimalType` (unconstrained NUMERIC on PostgreSQL, keeps written scale; exact TEXT on SQLite); `Base` applies column defaults at construction; Decimal-safe JSON serializer; SQLite WAL + `BEGIN IMMEDIATE` |
| `platform/runtime.py` | `@capability`, `enqueue(idempotency_key, deadline)`, `_claim` with lease, `run_task` (envelope validation, retry codes, exception events), `drain()` for tests, `WorkerPool` |
| `platform/workflow.py` | `define(name, first, steps)`, step results `Goto`/`WaitTasks`/`WaitApproval`/`WaitEvent`/`WaitHuman`/`Finish`, `signal(key)`, `on_task_done`, `on_approval_decided`, `wake_timeouts` |
| `platform/events.py` | `publish(type, producer, dedupe_key)` returns None on duplicate; `dispatch_pending` with schedule 1m, 5m, 15m, 1h, 4h → dead letter |
| `platform/approvals.py` | `band_for`, `required_roles`, `create` (supersedes pending), `decide` (hash check, self-approval, stage roles, delegation), `verify_for_execution`, `ARTIFACT_HASHERS`, `ON_DECIDED` |
| `platform/execution.py` | `execute_send(...)` returns `SendResult(execution, message, duplicate)` |
| `platform/mail.py` | `ingest` (dedupe, threading by In-Reply-To or subject + correspondent), `send` (simulator or SMTP only when allowed), fault injection in dev |
| `platform/llm.py` | `structured(schema, system, untrusted, provider)`; providers `fixture`, `anthropic` (Claude API) and `foundry` (Claude on Microsoft Foundry, SDK `AnthropicFoundry`); credentials passed from Settings; `messages.create` with a JSON-schema `output_config`, `stop_reason` checked (refusal, max_tokens) before Pydantic validation; refused/invalid answers still count tokens against the budget, budget check, `wrap()` tags |
| `platform/grounding.py` | Numbers in extracted fields must occur in the source text |
| `platform/documents.py` | `pdf_text` (pypdf; NO_TEXT_LAYER / PARSE_FAILED), `xlsx_cells` with `Sheet!B7` locators |
| `platform/tools.py` | Typed tool registry; kinds LLM, CODE and EXEC; per-agent allowlist; EXEC refused outside the execution service; call logging |
| `platform/skills.py` | `SkillRegistry` (front-matter discovery, `check()`), `select` (agent/purpose/major/enabled), `build_prompt` (guardrails → agent rules → includes → skill, 24,000-char cap), `execute` scope (tool allowlist, `skill_executions` trace), `structured`, `render`, `set_enabled`; CLI `check|export-schemas|list` |
| `platform/skill_eval.py` | Replays `examples/eval.jsonl` per instruction skill through production code; thresholds and critical cases |
| `platform/scheduler.py` | `JOBS`, `run_job` with `JobLock` (single runner) |
| `agents/sales/*` | extraction schemas and fixtures, service (recompute, hash, policy checks, package, revise, stages), capabilities, WF-01, reports |
| `agents/procurement/*` | extraction (quote fields with locators, ETA), service (PR sizing, performance, landed, footing, scoring, comparison, hashes), capabilities, WF-02/WF-04, reports |
| `agents/stubs/peers.py` | INV/PRD/FIN stubs, `DISPATCH_BUFFER_BD=5` (PROPOSED), dev fault injection |
| `api/*` | Routers: auth, sales, procurement, approvals, platform, skills |

## Deterministic formulas (code, not prompts)
- Availability = on hand − reserved − blocked − rejected; shortage = max(0, required − available − incoming by need-by).
- RM required = FG shortage × usage × (1 + scrap %).
- PR qty = ceil(max(shortage, MOQ) / lot) × lot.
- Landed per unit = (unit price × qty + freight + other charges) / qty, converted to INR at a dated FX rate; recoverable GST excluded.
- Footing: |price × qty + freight + other + tax − total| ≤ ₹1, otherwise status `conflict`.
- Score = Σ weight × criterion / 100. Price = 100 × lowest landed / landed. Delivery = max(0, 100 − 20 × days late), where ETA = comparison date + lead time. Quality = 100 − 15 × incidents in 12 months (50 with no history). Spec: Y 100, partial 50, N 0. Reliability = OTD % (50 with no history). Payment = min(100, credit days × 100 / 45), or 0 if advance.
- Band: B1 ≤ ₹25,000, B2 ≤ ₹10,00,000, B3 above (grand total including GST).

## Error model
Each error carries `AppError(code, status)` and is returned as problem+json with `code` and `trace_id`. Codes include `ARTIFACT_CHANGED`, `SELF_APPROVAL`, `NOT_APPROVER`, `DEMAND_PROVISIONAL`, `PRECONDITION_REQUIRED` (428), `PRECONDITION_FAILED` (412), `ILLEGAL_TRANSITION`, `REASON_REQUIRED`, `EXCEPTION_REASON_REQUIRED` and `RATE_LIMITED`. Tool errors carry `retryable`.

## Frontend (`frontend/src`)
`api.ts` (CSRF, If-Match, Idempotency-Key, problem+json), `auth.tsx`, `ui.tsx` (Page, Section, DataTable with filter, SearchSelect with max-height list, Badge/Sim, Modal, Field, formatters), and `pages/` for Dashboard, sales, procurement, approvals and platform. Navigation is filtered by permission. A banner shows environment, mail, ERP and LLM modes and the emergency stop.
