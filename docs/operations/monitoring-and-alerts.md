# Monitoring, alert conditions and troubleshooting

Status: implemented and tested 05-Dec-2026 (Stage 13). It uses only what already exists: health endpoints, `/metrics`, the
database, structured JSON logs, in-app notifications and the gateway's own health endpoints and spend log. No paid
service and no new monitoring infrastructure. Prometheus remains optional: `../litellm-gateway/monitoring/prometheus.yml`
is an example.

## 1. Signals

| Signal | Where | Notes |
|---|---|---|
| API alive | `GET /healthz` | process and event loop |
| API ready | `GET /readyz` → 200 / **503** | DB reachable, schema at the code's head, this process's workers and scheduler threads running. JSON `checks` |
| Worker / scheduler process | `python -m app.service ... --health-port N` → `GET /healthz` on 127.0.0.1 | separate process option |
| Metrics | `GET /metrics` (Prometheus text; `METRICS_TOKEN` bearer) | never proxied by the console (nginx serves only `/api/`) |
| Daily check | `python -m app.platform.ops check [--json] [--no-gateway]` | exit 0 ok / 1 warning / 2 critical; read-only. `--no-gateway` skips only the gateway readiness probe (for a job that cannot reach a gateway on the service's localhost) |
| Audit integrity | JOB-15 daily 03:00 IST; `GET /api/v1/audit/verify` on demand | a break notifies auditors and administrators |
| Gateway | `GET <gateway>/health/liveliness`, `/health/readiness`; spend log; `c2_reconcile.py --steps` | gateway administrator (master key), outside the app |
| Logs | stdout JSON lines: `ts, level, logger, msg, trace_id[, task_id, workflow_id, agent_id, capability]` | secrets redacted; prompts and responses never logged |

`/metrics` gauges added this stage:
- `app_workers_alive`, `app_scheduler_alive`, `app_scheduler_heartbeat_age_seconds`, `app_jobs_in_error`;
- `app_tasks_expired_leases`;
- `app_approvals_oldest_pending_age_seconds`;
- `app_executions_failed_24h`, `app_executions_pending_too_long`;
- `app_llm_guardrail_blocks_24h`, `app_llm_budget_used_ratio`;
- `app_sla_breaches_open`;
- `app_emergency_stop`;
- `app_audit_chain_last_verification` (1 ok, 0 broken, -1 not yet run).

These are added to the existing task, queue, approval, cost, tool-error, dead-letter and per-model call/token/error series.

## 2. Alert conditions (`app/platform/ops.py`; thresholds are operational defaults, `--set name=value` per run)

| Code | Severity | Condition | First response |
|---|---|---|---|
| `SCHEDULER_DOWN` | critical | JOB-12 (every 60 s) not run for 300 s | Check `/readyz` `scheduler`; restart the API (or the scheduler process). Leases, approval expiry and SLA checks stop meanwhile |
| `QUEUE_STALLED` | critical | a runnable task waits > 900 s (not during emergency stop) | `/readyz` workers; agent pauses (Agent monitor); gateway admission/back-pressure in logs; restart the workers |
| `LEASES_EXPIRED` | warning | tasks in progress past their lease (a worker died) | JOB-12 re-queues them; if it persists, see `SCHEDULER_DOWN` |
| `TASKS_FAILED` | warning | failed tasks in 24 h | Agent monitor → task → error; in-app `agent_exception` notification; fix the cause, retry from the UI |
| `TASKS_BLOCKED` | warning | blocked tasks (guardrail or rule) | human review: these wait for a person by design |
| `DEAD_LETTERS` | warning | events in the dead letter | Agent monitor → events; the subscriber error is in the logs by trace id |
| `APPROVAL_DELAY` | warning | a pending approval older than 24 h | remind the approver; delegation if absent |
| `APPROVALS_EXPIRING` | info | approvals that expire within 24 h | JOB-05 expires them as designed |
| `GUARDRAIL_BLOCKS` | warning | gateway guardrail blocks in 24 h | review the task (never retried or rerouted, ADR-024); suspected injection → security contact |
| `LLM_ERRORS` | warning | model errors by category in 24 h | `rate_limited` / `backpressure`: load; `upstream_*`: provider status; `auth`: agent key expired (keys.yaml TTL) |
| `LLM_BUDGET_HIGH` / `LLM_BUDGET_EXHAUSTED` | warning / critical | today's cost ≥ 80 % / ≥ 100 % of the effective daily cap | calls are refused at 100 %; raising the cap is a policy change (audited); the gateway's USD budgets apply on top |
| `EXTERNAL_ACTION_FAILED` | critical | a failed execution (send) in 24 h | Approvals → execution status; the execution key makes a retry safe; never resend by hand outside the app |
| `EXTERNAL_ACTION_STUCK` | warning | an approved send pending > 900 s | emergency stop / pause? send window? mail adapter logs |
| `SLA_BREACHES` | warning | open items past their SLA | SLA notifications already went to the owners |
| `AUDIT_CHAIN_BROKEN` | critical | JOB-15 found a broken hash chain | **incident**: change nothing; engage the emergency stop if writes are suspect; preserve a backup; report the first broken id |
| `AUDIT_NOT_VERIFIED` | warning | no successful verification in 26 h | check JOB-15 in the job list (scheduler down?) |
| `EMERGENCY_STOP` | warning | the emergency stop is on | intended? release with a reason (audited) |

Outside the app, the gateway administrator also checks daily:
- gateway `/health/readiness`;
- spend per key against its budget (LiteLLM spend log);
- **orphaned model calls**: gateway calls with no `agent_runs` row, for example after a process was killed mid-call.
  Run `python scripts/export_attribution.py` (app), then `python ../litellm-gateway/scripts/c2_reconcile.py --steps
  <export> --date <day>` with the master key. It lists orphaned calls, runs without calls and mismatches.

## 3. Routing without new infrastructure

- **In-app.** Task failures, SLA breaches, dead letters and audit-chain breaks already create notifications for the
  responsible roles.
- **Scheduled check.** Run `python -m app.platform.ops check` from the host scheduler (cron, Windows Task Scheduler, or a
  Cloud Scheduler job in gcp-infra). On exit code 2, mail or page the on-call person. Who is on call is a business decision.
  In gcp-infra (from branch `feat/15-day-minimum-cost`), the Cloud Run job `<prefix>-ops-check` runs
  `ops check --no-gateway` daily at 08:30 IST, started by Cloud Scheduler. A failed execution (exit 1 or 2) raises the
  optional e-mail alert (`alert_email`). Without an alert e-mail, read the job's execution history; `make ops-check` runs
  it on demand. Gateway health is still covered by the service's probes and by the API's `GATEWAY_DOWN` check.
- **Uptime.** Probe `/readyz` from the platform: Docker `HEALTHCHECK` (built into the image), compose `depends_on`, or a
  Cloud Run startup probe on `/readyz` with a liveness probe on `/healthz` (already in gcp-infra).
- **Optional.** Scrape `/metrics` with Prometheus (token) and alert on the same conditions. Not required.

## 4. Daily operational checklist (pilot and production)

1. Run `python -m app.platform.ops check`; expect no critical alert. File the JSON output as the day's evidence.
2. Read the approval queue: pending items, the oldest, items expiring within 24 h.
3. Look at failed and blocked tasks and dead letters: each has an owner or is resolved.
4. Compare model cost today against the cap; check gateway spend per key and orphaned calls (gateway administrator).
5. Review external actions: every send is `sent` and traceable to its approval; no `failed`.
6. Confirm JOB-15 last ran `ok` (`intact: N row(s)`).
7. Confirm the emergency stop is off, unless it was engaged on purpose.
8. During the pilot, a person reviews the business outputs: extractions, drafts, comparisons, recommendations (pilot
   entry checklist §4).

Weekly:
- backup restore test (sample);
- access review of new, changed and deactivated users (`manage_users.py list` against the audit log).

## 5. Troubleshooting quick reference

| Symptom | Look at | Typical cause |
|---|---|---|
| `/readyz` 503 `schema: at X, code needs Y` | `python -m app.migrate current` | deployment skipped the migrate job, or rolled back the code without the schema |
| `/readyz` 503 `database: unreachable` | DB health, credentials, `pg_hba`, connection limit (`agents_app` 60) | DB down, password rotated without a restart |
| API exits at start: `configuration refused` | `python -m app.core.config check` | a live-profile rule (see environment-profiles.md) |
| API exits: `database role refused` | `DATABASE_URL` user | the API was given the migrator or admin URL |
| Everyone gets `RATE_LIMITED` at sign-in | `FORWARDED_ALLOW_IPS` | the proxy is not trusted, so every user shares the proxy's address |
| Tasks stay `created` | `/readyz` workers, emergency stop, pauses, `WORKER_MAX_INFLIGHT_PER_AGENT` | workers stopped or paused |
| Model calls fail `auth` | gateway key TTL (`LLM_AGENT_KEY_TTL`) | agent key expired; re-provision |
