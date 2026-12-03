# System high-level design

## Context
```
 Customers ──mail──► [sales mailbox] ─┐                    ┌─► Sales users (exec, head)
 Suppliers ──mail──► [purchase mbox] ─┤                    ├─► Purchase users (exec, manager), stores
                                      ▼                    │   Finance, management, operator, admin, auditor
                       ┌────────────────────────────────────────┐
                       │  Single application (one container)    │
                       │  React SPA  ◄──►  FastAPI /api/v1       │
                       │  Workers (task queue)  Scheduler (jobs) │
                       │  AG-02 Sales · AG-04 Procurement        │
                       │  Stubs: AG-03 · AG-05 · AG-08           │
                       │  Execution service ──► mail (simulator │
                       │                        | SMTP opt-in)    │
                       │                    └──► ERP (fixture)    │
                       │  LLM gateway ──► fixture | Claude API    │
                       └──────────────┬─────────────────────────┘
                                      ▼
                          PostgreSQL 16 (SQLite only for no-Docker development) + artifact store (DATA_DIR)
```

## Building blocks
| Block | Responsibility |
|---|---|
| API (FastAPI) | Auth (session cookie + CSRF), RBAC, validation, optimistic concurrency, idempotency keys, problem+json errors, SSE notifications, Prometheus metrics, SPA serving |
| Task runtime | DB task table with leases, priorities, retry/backoff, deadlines, pause and emergency-stop checks; N worker threads in-process |
| Workflow engine | Checkpointed step functions (WF-01, WF-02, WF-04); waits on tasks, approvals, events, human signals and timeouts |
| Events outbox | Deduplicated domain events (`dedupe_key`), retried dispatch to subscribers, dead letter |
| Approvals | Band and matrix resolution, sequential stages, delegation, expiry, ten-section package, artifact hash binding |
| Execution service | The only external writer; checks approval, hash and controls; idempotent on `execution_key` |
| Agents | AG-02 and AG-04 capabilities (deterministic code plus narrow LLM extraction); peer stubs |
| LLM gateway | Structured-output calls with schema validation, untrusted-content wrapping, budget cap, call logging |
| Runtime skills | Versioned `SKILL.md` packages (`backend/skills/`, 18) with prompts, templates and reference data; registry validates them, composes prompts progressively, narrows tools per skill, traces every execution, admin disable (see `skills-architecture.md`, ADR-012) |
| Scheduler | Follow-ups, RFQ due/reminders, ETA checks, approval expiry, reports, supplier performance, lease recovery, retention |
| UI | Work queues, detail screens, approval decision screen, agent monitor, mail simulator, policies, audit |

## Key flows
- **WF-01 (AG-02):** extract → identify → check info (wait for human if missing) → availability → shortage → supply options → lead time → price → draft → policy → approval → send → wait for won/lost.
- **XWF-01:** `INV.SHORTAGE_CALC` publishes `shortage.identified`, which triggers `PRC.HANDLE_PR` (provisional demand) and WF-02. `order.confirmed` (won with PO ref) marks the demand confirmed and unblocks selection.
- **WF-02 (AG-04):** suppliers → RFQ draft → human confirms list → AP-RFQ-SEND → send → collect quotes until due date or all replied → compare → human selection → AP-SUP-SELECT → PO draft → AP-PO-ISSUE → send → track until GRN.
- **WF-04:** ETA later than committed → delay record, impact on customer orders, notify sales owner, supplier follow-up draft.

## Deployment
One container image (multi-stage build: Node builds the UI, Python 3.12 slim runs as non-root uid 10001) with a `/data` volume, healthcheck on `/readyz`, and migrations on start. Compose runs PostgreSQL 16 (health-checked, `pg-data` volume) and the app; both are bound to 127.0.0.1. Nothing deploys automatically.
