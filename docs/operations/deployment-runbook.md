# Deployment runbook (prepared, rehearsed in an isolated environment, NOT deployed)

Status: 05-Dec-2026, Stage 13. Nothing has been deployed to a server. The hosting choice is open (OQ-27, see §9). The
procedures below were rehearsed end to end in the isolated Docker stack (`deploy/stack/`) with synthetic data and the mock
model upstream. Results are in `docs/implementation/production-hardening-report.md` §6.

## 1. Components and dependencies

| # | Component | Built from | Runs as | Needs |
|---|---|---|---|---|
| 1 | PostgreSQL 18 | managed service or `postgres:18-alpine` | roles `agents_migrator` (owner), `agents_app` (DML), `agents_readonly`, `litellm_gateway` | `deploy/postgres/initdb/01-roles-and-databases.sh` once; `../litellm-gateway/scripts/init-litellm-db.sh` once |
| 2 | LiteLLM gateway | pinned `ghcr.io/berriai/litellm:v1.112.1@sha256:2a76…` + `../litellm-gateway` config, guardrails, keys.yaml | one process, `--num_workers 1`, no Redis | DB schema `litellm`; provider key + master key (gateway only); then `provision_keys.py` |
| 3 | Migrate job (one-shot) | `agent-backend/Dockerfile` | `python -m app.migrate` as `agents_migrator` | DB; takes an advisory lock; never drops anything |
| 4 | API (FastAPI + workers + scheduler) | `agent-backend/Dockerfile` (Python 3.14, `constraints.txt`) | uvicorn, user `app` (uid 10001), as `agents_app` | DB at head; gateway (LLM_MODE=gateway); `DATA_DIR` volume |
| 4b | Optional worker/scheduler process | same image | `python -m app.service worker\|scheduler\|all --health-port 8099` | as the API; set `RUN_WORKERS/RUN_SCHEDULER=false` on the API |
| 5 | Console (nginx) | `agent-frontend/Dockerfile` (`npm ci` + `vite build`, nginx 1.27) | nginx :8080, the only public port | `API_UPSTREAM` = the API |

Start order: 1 → 2 (then key provisioning) → 3 → 4 (→ 4b) → 5. Stop in the reverse order.

**Gateway stop rule (cost records).** LiteLLM writes its spend log in batches (about every 12 s in the rehearsal log) and
does not flush on restart. Stop or pause the API and any worker process first, so no new model call starts. Wait at least
30 s before stopping, restarting or recreating the gateway. After any gateway restart, run the reconciliation
(monitoring-and-alerts.md §2). The app's `agent_runs` ledger is complete in every case; only the gateway's own log can
miss entries (4 of 34 in the rehearsal, when the gateway was recreated a few seconds after the calls).

## 2. Configuration validation (before every start)

```bash
docker compose run --rm --no-deps api python -m app.core.config check      # or: python -m app.core.config check
```
Exit 1 means start-up would be refused; the output names every problem (environment-profiles.md). The API, migrate job and
worker process run the same validation themselves and exit on a refused profile. In pilot and production, the API also
refuses a database role that is not least-privilege.

## 3. Database migration procedure

1. **Backup first.** Take a backup (`scripts/db_backup.py backup`, see backup-and-restore.md) and keep the manifest.
2. **Check.** `python -m app.migrate check` (no model drift) and `python -m app.migrate current`.
3. **Upgrade.** Run the migrate job: `python -m app.migrate` as `agents_migrator`. The advisory lock makes two concurrent
   runs safe.
4. **Start or restart.** Start the API. It refuses to serve unless the schema equals the code's head (`/readyz` reports
   `schema: at X, code needs Y`).
5. **Verify.** `python scripts/verify_database.py` (16 checks: revision, schemas, types, constraints, triggers,
   least-privilege grants, audit chain).

Every revision has a downgrade. A downgrade runs only with an explicit target and an explicit confirmation
(`python -m app.migrate downgrade <rev> --confirm-data-loss`; without it the command refuses),
only after a backup, and only on a database whose data loss for that revision has been reviewed. Baseline downgrades drop
tables.

## 4. Startup (single host, compose; the rehearsal uses exactly this)

```bash
python deploy/stack/smoke.py env --out <secure dir>         # rehearsal only: random secrets; production: the secret store
docker compose -p <project> --env-file <dir>/stack.env -f deploy/stack/docker-compose.yml up -d --build --wait
```
`depends_on` enforces the order:
db (healthy) → gateway-db-init → mock/real upstream → gateway (healthy) → gateway-provision → migrate (completed) → api
(healthy = `/readyz` 200) → web.

Then:
- provision users (user-provisioning.md);
- run `deploy/stack/smoke.py check`, or the manual checks in §7.

**Single-service operations: always add `--no-deps`.** For example `docker compose up -d --no-deps api`, or `restart api`.
Without it, compose re-checks every dependency and recreates any whose configuration it sees as changed. In the rehearsal,
the Windows drive-letter case of the working directory changed the resolved bind paths, so the database, gateway and mock
upstream were recreated. Recreating the gateway lost spend-log entries still queued in its memory. LiteLLM writes its spend
log in batches, so 4 of 34 calls were lost from the gateway log; the app's own `agent_runs` ledger kept all of them.

## 5. Shutdown and graceful stop

```bash
docker compose -p <project> -f deploy/stack/docker-compose.yml stop      # SIGTERM, then the grace period
```
On SIGTERM the API:
1. stops accepting connections and closes open ones after 15 s (`--timeout-graceful-shutdown 15`), which ends the
   notification stream;
2. stops the scheduler after its current job;
3. lets workers claim nothing new and waits up to `WORKER_SHUTDOWN_GRACE_S` (20 s) for tasks in progress;
4. disposes the database pool and logs `shutdown complete`.

A task still running after the grace keeps its lease. JOB-12 re-queues it when the lease expires (2 × the task timeout),
and execution keys make a retried external write a no-op. Give the container at least 45 s to stop: compose uses
`stop_grace_period: 45s`. Cloud Run's default is 10 s, after which the lease recovery handles the remainder.

## 6. Restart and recovery behaviour (rehearsed)

| Event | What happens | Evidence in the rehearsal |
|---|---|---|
| Graceful restart (`restart api`) | in-flight tasks finish or keep their lease; no task lost | report §6 |
| Hard kill (`kill -s SIGKILL api`) mid-task | tasks stay `in_progress` until their lease expires; JOB-12 re-queues them; the workflow continues; no duplicate execution | report §6 |
| Database restart | `/readyz` 503 while down; pool reconnects (`pool_pre_ping`); tasks resume | report §6 |
| Gateway down | model calls fail as `upstream`/`gateway` errors and the task retries with back-off; never a silent route to Anthropic; the ops check raises `GATEWAY_DOWN` | tests/gateway; the production-profile check |
| Gateway restart | spend-log entries not yet flushed by LiteLLM's batch writer can be lost from the gateway's log (not from the app ledger); reconciliation shows them as "runs without gateway calls" | rehearsal: 4 entries |
| First start of a fresh database volume | the database health check probes TCP: the entrypoint's temporary init server answers only on the socket | fixed after the production-profile check |
| Scheduler stopped | `SCHEDULER_DOWN` alert after 5 min | ops check test |

## 7. Health and readiness checks after any deployment

| Check | Expect |
|---|---|
| `GET /healthz` (API port, internal) | 200 |
| `GET /readyz` | 200, `checks` = database ok, schema ok, workers n/n, scheduler running |
| console `/` | 200, security headers present, `/mockServiceWorker.js` → 404 |
| console `/api/openapi.json` (pilot/production) | 404 |
| sign in as a provisioned user | 200; cookie `HttpOnly; SameSite=Lax; Secure` |
| `python -m app.platform.ops check` | no critical alert |
| `GET /api/v1/llm/gateway` (operator) | `mode: gateway`, health ok |

## 8. Rollback procedure

1. **Decide.** Engage the emergency stop if writes are suspect (Agent console or `POST /api/v1/emergency-stop`).
2. **Application rollback without a schema change** (the case for this stage: the schema stays at `0017`). Redeploy the
   previous image tags for the API and the console:
   `BACKEND_TAG=<previous> docker compose up -d --no-deps --no-build api web`.
   Rehearsed: rollback to the previous accepted release took 9 s and roll-forward 11 s, with the same data, new work
   processed in both directions and the ops check clean.
   Workflows, approvals and tasks continue, because the state is in the database.
3. **With a schema change.**
   - Stop the API.
   - Restore the backup taken before the migration (backup-and-restore.md). This is the default for any revision that
     carries data. `python -m app.migrate downgrade <previous head> --confirm-data-loss` is only for revisions whose downgrade loses
     nothing needed: the rehearsed `0017` downgrade dropped all model-call attribution ids. **Never downgrade a production
     database without a fresh backup.** Without `--confirm-data-loss` the command refuses and points to the restore procedure.
   - Start the previous image. It refuses to start until the schema equals its own head, so a half rollback cannot serve.
4. **Model runtime only.** `LLM_RUNTIME=sdk` and restart (ADR-023 rollback).
5. **Configuration only.** Restore the previous profile values and restart. The configuration check runs at start-up.
6. **Verify.** Run §7, then release the emergency stop with a reason.

**Git rollback of this stage (source):** `git switch feat/acceptance-readiness`, the previous accepted state, in both
repositories. There is no migration to undo.

## 9. Hosting decision (open, OQ-27)

| Option | What exists | Gaps before production |
|---|---|---|
| Google Cloud Run (`../gcp-infra`, Terraform + Make) | one service with nginx + API + LiteLLM, Cloud SQL, Secret Manager, budget alert | sized for a trial (`db-f1-micro`, one zone, no PITR, no VPC, no custom domain); `app_env` can now be `production` (user provisioning exists); not applied in this stage |
| One company server with Docker (`deploy/stack/docker-compose.yml` minus the mock upstream) | rehearsed in this stage | TLS terminator (reverse proxy with a certificate), host backups, monitoring host, OS patching |
| Other | n/a | to be evaluated; no Kubernetes or new platform is assumed |

Choosing the hosting, region, budget, domain and TLS is a business/IT decision. This stage provisions nothing.
