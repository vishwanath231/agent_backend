# Development and live-pilot environment safety plan (PLAN, not applied)

Status: **PROPOSED. Nothing has been changed.** The running API was inspected read-only on 04-Dec-2026 at about 20:25 IST. Its
configuration, process and data are untouched, and so is the pending quotation of 03-Dec-2026.

## 1. Current state of the running API (read-only observations)

| Item | Observed |
|---|---|
| Process | `python -X utf8 -m uvicorn app.main:app --port 8000`, PIDs 5108 (parent) / 24520. Started 04-Dec-2026 18:01:40 from a VS Code terminal. No `--reload`: **a `.env` change takes effect only after a restart.** Listens on 127.0.0.1 only. |
| `.env` (keys relevant here) | `APP_ENV=development`, `MAIL_MODE=outlook`, `ALLOW_EXTERNAL_SEND=true`, `OUTLOOK_ENABLED=true`, `LLM_MODE=gateway`, `LLM_PROVIDER=fixture` (deprecated; `LLM_MODE` wins), `ERP_MODE=fixture`, `SEED_DEMO_DATA=true`, `MAIL_ALLOWED_RECIPIENTS` = one address |
| Scheduler and workers | On (defaults `RUN_SCHEDULER=true`, `RUN_WORKERS=true`) |
| JOB-01 (Outlook poll, every 60 s) | Last run 20:23 IST: "0 new message(s) from Outlook". **A real mailbox is being polled.** |
| Outbound mode | `outlook`: real sends are possible after an approval, limited to the one allowlisted recipient |
| Data | Counts below. 3 agent runs in total: 2 fixture runs on 03-Dec, and 1 live Haiku run on 03-Dec 19:17 UTC (MSG-2026-000002, INR 0.02). No model call since the 18:01 restart. |
| Pending item (do not touch) | `TSK-2026-0000015` `SALES.SUBMIT_APPROVAL` `waiting_approval`; approval **APR-2026-0301** `AP-QUO-SEND` for **QUO-2026-0142** (`pending_approval`, valid until 18-Dec-2026) |

Baseline counts:

| Table | Rows |
|---|---|
| `agent_runtime.tasks` | 21 |
| `governance.approvals` | 1 |
| `audit.audit_log` | 77 (max id 77) |
| `integration.executions` | 0 |
| `agent_runtime.agent_runs` | 3 |
| `integration.mail_messages` | 2 |

**Automatic change to watch:** APR-2026-0301 has `expires_at` = **10-Dec-2026 14:15 IST**. While a scheduler runs,
JOB-05 (approval expiry, every 5 min) will expire it then. That is designed behaviour (approvals expire), not an action by
us. See decision S-3.

## 2. Exact configuration change (to apply only after your approval)

Edit `agent-backend/.env`, changing four values. Nothing else changes: Outlook client settings, the stored Outlook
connection and token row, the LiteLLM URL and the agent keys all stay in place, unused.

```diff
-MAIL_MODE=outlook
+MAIL_MODE=simulator
-ALLOW_EXTERNAL_SEND=true
+ALLOW_EXTERNAL_SEND=false
-OUTLOOK_ENABLED=true
+OUTLOOK_ENABLED=false
-LLM_MODE=gateway
+LLM_MODE=mock
```

Effects (from the code):
- `outlook.configured()` becomes false, so JOB-01 returns "outlook not enabled" and the mailbox is not polled.
- `mail.outbound_mode()` becomes `simulator`, so no real send can happen even after an approval.
- `LLM_MODE=mock` means fixture extraction: no gateway call, no tokens.

No database change. No data deletion. Seeds are idempotent (`seed_demo` adds missing natural keys only).

## 3. Procedure (you run it; I do not restart anything)

1. **Pre-check: no in-flight work.**
   - Call `GET /api/v1/tasks?status=running` (or look at the Tasks page). Wait until it returns nothing.
   - Tasks waiting for an approval are not "running" and are unaffected.
2. **Pre-check: process environment overrides.** pydantic-settings lets process environment variables override `.env`.
   In the VS Code terminal that runs the API, list only variable names and values for these keys (no secrets among them):
   `Get-ChildItem Env: | Where-Object Name -match '^(LLM_MODE|MAIL_MODE|OUTLOOK_ENABLED|ALLOW_EXTERNAL_SEND|RUN_SCHEDULER|RUN_WORKERS)$'`.
   If any is set, change it there too, or start the API from a fresh terminal.
3. **Optional backup.** `pg_dump -Fc` of `manufacturing_agents` to a file outside the repository. This is read-only for the
   database.
4. **Edit `.env`** as in §2.
5. **Stop** the API with Ctrl+C in its terminal (graceful shutdown). Do not kill other processes: the LiteLLM gateway and
   PostgreSQL keep running.
6. **Start** it again: `.venv\Scripts\python -X utf8 -m uvicorn app.main:app --port 8000`, from `agent-backend`.

**Rollback:** restore the four lines and restart.

## 4. Verification (read-only, after the restart)

| # | Check | Expected |
|---|---|---|
| V-1 | `GET /healthz`, `GET /readyz` | 200 / ready (DB at head) |
| V-2 | `GET /api/v1/system/info` | `mail_mode: simulator`, `llm_mode: mock`, `llm_provider: fixture`, `emergency_stop: false` |
| V-3 | `GET /api/v1/llm/gateway` | `mode: mock` |
| V-4 | `GET /api/v1/agents` after ≥ 60 s | JOB-01 detail **"outlook not enabled"** |
| V-5 | Row counts (§1 baseline) | tasks ≥ 21; approvals = 1; audit_log ≥ 77 with no gap in ids; executions = 0; agent_runs = 3; mail_messages = 2. No row deleted. |
| V-6 | `TSK-2026-0000015`, `APR-2026-0301`, `QUO-2026-0142` | Still `waiting_approval` / `pending` / `pending_approval`; same `content_hash` and `row_version` as before |
| V-7 | `GET /api/v1/audit/verify` | Hash chain intact |
| V-8 | Gateway, administrator check | AG-02 and AG-04 key spend unchanged since the restart |

I can run V-5 to V-7 read-only on request, as I did for the baseline.

## 5. Alternatives without a restart (each is a state change and needs approval)

- **Emergency stop** (`POST /api/v1/emergency-stop`, audited). It pauses task execution and external writes at once.
  JOB-01 still polls Outlook and stores inbound mail, so it is a stop-gap only.
- **Do nothing until 10-Dec.** Live polling continues. A model call is spent only when mail arrives. A real send needs
  a human approval and is limited to the one allowlisted recipient.

## 6. Proposed profiles

| | Development (default) | Live pilot (only with written approval) |
|---|---|---|
| `LLM_MODE` | `mock` | `gateway` (agent virtual keys; gateway budgets USD 10/day per agent key, USD 25/day team) |
| `MAIL_MODE` / `OUTLOOK_ENABLED` | `simulator` / `false` | `outlook` / `true` |
| `ALLOW_EXTERNAL_SEND` | `false` | `true` **with** `MAIL_ALLOWED_RECIPIENTS` set to named pilot addresses only |
| `ERP_MODE` | `fixture` | `fixture` (live ERP is not built) |
| `SEED_DEMO_DATA` | `true` | `false` |
| Database | `manufacturing_agents` (dev) | **a separate pilot database**, so pilot mail and approvals never mix with demo data (decision S-2) |
| Entry checklist | none | Security review (`security-review-checklist`), named approvers, mailbox owner consent, pilot window, spend cap, daily review, rollback = §2 |

The profiles are documented settings, not a new mechanism. Each profile keeps its values in its own `.env` block. Only
the development block is active by default.

## 7. Decisions requested

- **S-1:** approve the §2 change and the §3 procedure (you restart).
- **S-2:** a separate database for any live pilot.
- **S-3:** whether APR-2026-0301 may expire on 10-Dec via JOB-05 as designed. The alternative is `RUN_SCHEDULER=false`,
  which also stops SLA, lease recovery and the other jobs, so it is not recommended. I will not approve, send, cancel
  or edit it.
