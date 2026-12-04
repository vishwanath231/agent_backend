# Architecture and infrastructure review

_Review date: 04-Dec-2026. Files read: `app/main.py`, `app/core/config.py`, `app/platform/{runtime,scheduler,workflow,events,execution,llm_client}.py`, `agent-backend/docker-compose.yml`, `agent-frontend/docker-compose.yml`, `agent-frontend/deploy/nginx.conf.template`, `litellm-gateway/README.md`, `config.yaml`, `gcp-infra/terraform/environments/prod/*.tf` (module list)._

## 1. Verdict

The runtime architecture is already close to the simplest design that meets the documented reliability and security requirements: **one API process** that also runs the worker pool and scheduler as threads, **one PostgreSQL database** (queue, outbox, locks and business data), **one frontend container** (nginx, same-origin proxy), and **one LLM gateway** process. There are no microservices, no message broker, no Redis in the app, no vector store and no MCP server. Do not add any of them for the current scope.

Complexity sits elsewhere: documentation volume, three repositories plus a fourth for infrastructure, and the gateway's own setup. Those are reviewed below.

## 2. Component by component

| Component | Why it is required | Depends on it | Duplicates? | Configuration | Complexity | Now or later |
|---|---|---|---|---|---|---|
| FastAPI app (`agent-backend`) | Serves the API, runs agents | Everything | — | Refuses to start unless DB at head; settings validated | Low | Now |
| Worker pool (threads, `RUN_WORKERS`, DB queue with leases, `SKIP LOCKED`) | P-02 §5 retries, P-09 §1 "no lost tasks", async extraction | All capabilities | No separate broker | Lease recovery JOB-12; per-agent fairness | Low–medium | Now. Split workers into their own Cloud Run service only if API latency suffers under load (measure first, B-13) |
| Scheduler (threads, DB job locks) | Follow-ups, reminders, ETA checks, expiry, reports | JOB-02…13 | — | One runner per job across replicas | Low | Now |
| PostgreSQL 16 (one DB, 9 schemas, 3 roles) | System of record for platform entities, audit, queue | Everything | — | Least-privilege roles, append-only audit/snapshots | Medium (justified) | Now |
| Workflow engine (no LLM) | Replaces AG-00 plumbing (OQ-23) | WF-01/02/04 | — | — | Low | Now |
| Runtime skills (`skills/`, loader, checker, eval) | P-02 §12 "policy and templates in markdown skills", P-10 §2 | 6 model calls, 5 templates, references | Some skill packages overlap (see inventory) | `skills check` at start-up | Medium | Now; trim to 13 |
| LLM client + model routing (aliases, fallback stronger-only) | One retrying layer, budget cap, per-agent keys | 6 model skills | — | `LLM_MODE=mock` by default | Medium | Now |
| **LiteLLM gateway** (separate project, one process, schema `litellm` in the same DB) | Holds the only provider key; per-agent rate limits and budgets; spend logs (ADR-016) | LLM client in `gateway` mode | Partly overlaps the app's own budget cap and `agent_runs` cost records | Single process, in-memory limits ("never run a second gateway") | **Medium–high**: own venv, Prisma, DB role, key provisioner, secrets generator, mock upstream, Prometheus example | Now for production (keeps the provider key out of the app). For local development keep `LLM_MODE=mock`; do not require the gateway to run tests |
| Mail adapter (simulator, .eml, SMTP gate) | INT-MAIL Phase 1 | WF-01, WF-02 | — | `MAIL_MODE`, `ALLOW_EXTERNAL_SEND` double gate | Low | Now; Microsoft Graph/Gmail adapter when DP-03 is answered (OQ-04). Do not build both: one mailbox provider |
| Outlook / Microsoft Graph | Mentioned in the review brief; P-03 A-01 says "Gmail or equivalent" | Live mailbox | — | Not built | — | **NEEDS VALIDATION**: which provider the company uses (OQ-04). Build one adapter behind `platform/mail.py` |
| ERP / CRM adapters | INT-ERP-*, INT-CRM | PR-FR-26, SA-FR-21 sync | — | Fixtures; EXEC tool refuses | — | Later (DP-01/02) |
| Frontend (React 19, nginx, same-origin `/api` proxy) | Operator console | Users | — | CSP, security headers; no mocks in dist | Medium (see screen audit) | Now |
| GCP (Cloud Run service with 3 containers: web, backend, litellm; jobs: db-init, migrate; Cloud SQL; GCS; Secret Manager; Artifact Registry; budget) | Production hosting (OQ-27) | Deployment | — | Gateway as a localhost sidecar; DB roles via job | Medium | Later, after OQ-27 hosting decision. The 3-container service means API, workers and scheduler scale together: acceptable at P-09 §2 "50 internal users" |
| Monitoring | P-09 §5 | Ops | `/metrics` (app) + gateway metrics | Prometheus scrape example only; no alerting to IT on adapter error rates | — | Add one alert rule set when hosting is chosen |
| Logging | P-09 §5 (task_id, workflow_id, agent_id) | Ops, audit | — | Structured logs with trace id | Low | Now |
| MCP server | PROPOSED only | No consumer | Would duplicate REST | Not built | — | Defer |

## 3. Service boundaries

- **Keep** agents as Python packages inside one service. P-01 §2 forbids an unmanaged agent mesh; the event outbox already provides the only cross-agent coupling, so separate services would add network failure modes and no isolation benefit.
- **Keep** the execution service as a module (`platform/execution.py`), not a service: it must share the transaction that verifies the approval and writes the execution row.
- **Keep** the gateway separate: it is the secret boundary for the provider key.
- **Consider merging repositories?** Four repositories (backend, frontend, gateway, infra) for a two-developer team (ID §21.3) add coordination cost (versions, CLAUDE.md files, CI). This review does **not** recommend merging now — the split was an explicit decision (ADR-015, 03-Dec-2026) and each piece deploys separately — but release them under one version tag.

## 4. Simplifications worth making

| # | Change | Gain | Risk |
|---|---|---|---|
| A-1 | Remove 9 unused tool registrations | Smaller allowlist surface; less misleading Agent Monitor | Tests that use them as fixtures must move to local registrations |
| A-2 | SQL-side filtering/paging in list endpoints | Meets P-09 §2 at volume | Must keep row-level visibility predicates identical |
| A-3 | Merge `/llm/stats` and `/usage/*` | One AI-usage contract | Frontend change |
| A-4 | Document `LLM_MODE=mock` as the default developer path and keep the gateway optional locally | Lower onboarding cost | None |
| A-5 | Trim runtime skills 18 → 13 | Fewer packages for owners to sign | Version bumps, re-run evals |

## 5. Not recommended

- Splitting workers/scheduler into separate deployables before a load test shows the need.
- Adding Redis, Celery, Kafka or a workflow product (Temporal, Airflow): the DB queue meets "no lost tasks" with idempotency and is tested under concurrency.
- Adding a vector database, MCP server or agent framework (LangGraph, CrewAI): no documented requirement needs them and the deterministic workflow engine is easier to audit.
