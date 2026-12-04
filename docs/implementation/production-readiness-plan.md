# Production-readiness assessment and deployment plan (PROPOSED, nothing deployed)

Date: 05-Dec-2026. Context: the owner waived manual UAT and replaced it with automated acceptance
(`automated-acceptance-report.md`). **Passing automated tests does not make the application production-ready.** This
document classifies every production requirement, separates technical work from business decisions, and proposes a plan.
Nothing here has been executed: no deployment, no pilot, no external integration.

Classification: **Ready** = in place and verified; **Not Ready** = work needed, can be done technically; **Blocked** = waits on a
business decision or an external dependency; **N/A** = not applicable.

## 1. Readiness matrix

| # | Requirement | Status | What exists (evidence) | What is missing | Resolved by |
|---|---|---|---|---|---|
| R-1 | Production hosting and deployment architecture | **Not Ready** | `../gcp-infra` (Terraform + Make): one Cloud Run service with three containers (nginx, API with workers and scheduler, LiteLLM), Cloud SQL PostgreSQL, Cloud Storage for `DATA_DIR`, Secret Manager, Artifact Registry, budget alert. Frontend production build verified 05-Dec (`npm run build`, `verify:dist`). | The design is sized for a **trial**: shared-core database (`db-f1-micro`, not covered by the Cloud SQL SLA), single zone, no point-in-time recovery, no VPC, no custom domain, `min = max = 1` instance. Not applied or verified by this stage. | Technical (sizing, domain/TLS, network); business: confirm hosting (OQ-27), region and budget |
| R-2 | Environment configuration and secret management | **Not Ready** | Settings refuse unsafe combinations (demo seed in production, LangSmith tracing); secrets only from environment / Secret Manager; app holds only agent virtual keys; development and pilot profiles documented (`environment-safety-plan.md` §6). | No **production** profile (values for `APP_ENV=production`, `SEED_DEMO_DATA=false`, mail allowlist, send window, budgets). Secret rotation procedure not written. | Technical (profile, rotation runbook) + business (allowlist, send window OQ-17) |
| R-3 | Database backup and restoration | **Not Ready** | Logical `pg_dump` / `pg_restore` procedure executed once on the compose database (03-Dec), verified 16/16 (`docs/database/backup-recovery.md`); manual dumps in `db-backups/`. Artifacts verifiable by SHA-256. | No scheduled backup of `DATA_DIR` files; no point-in-time recovery; no restore drill on the target platform; no retention policy. | Technical; business: retention (OQ-28) |
| R-4 | Disaster recovery | **Not Ready** | Single region design; idempotent seeds; migrations reproducible from Alembic. | No RPO/RTO targets, no second zone/region, no documented failover or recovery runbook, no drill. | Business: RPO/RTO; then technical |
| R-5 | Application monitoring | **Not Ready** | `/healthz`, `/readyz` (DB at head), `/metrics`, Agent monitor (queue depth, failed tasks, dead letters, workflows), Operations & cost (model calls, tokens, cost, gateway status), daily activity summaries, SLA watcher. | No external uptime checks, no log-based alerts, no dashboard outside the app, no alert on gateway budget exhaustion or on the scheduler stopping. | Technical |
| R-6 | Error reporting and operational alerts | **Not Ready** | In-app notifications (task failures `agent.exception`, SLA breaches, dead-letter events), structured JSON logs with trace ids, append-only audit with chain verification. | No paging / on-call routing, no error-tracking service, no alert when the audit chain verification fails. | Technical + business (who is on call) |
| R-7 | Authentication and authorization | **Not Ready** | 12 roles, permission matrix enforced server-side, session cookie + CSRF, login lockout and rate limits, row-level access for sales, cost/margin masking (OQ-29), hash-bound approvals, no self-approval; all tested. | No single sign-on (DP-04), no user-administration screen (users are seeded), demo users share one password; a production user-provisioning and leaver procedure is missing. | Business: identity provider (DP-04), named approvers; technical: provisioning |
| R-8 | Live mailbox security | **Not Ready** | Outlook / Microsoft Graph integration (delegated OAuth, tokens encrypted at rest, never sent to the browser or agents), recipient allowlist, `ALLOW_EXTERNAL_SEND` switch, simulator isolation tested (P-04 §11 test 7). Currently off (safe configuration). | Security review checklist not executed for a live mailbox; mailbox-owner consent; pilot mailbox; send window decision. | Business (consent, allowlist, OQ-17) + technical (security review) |
| R-9 | Gateway budgets and rate limits | **Ready** (technical) | LiteLLM gateway: per-agent virtual keys, budgets (USD 10/day per agent key, USD 25/day team in the pilot profile), rpm limits, guardrails ADR-024, attribution per call (MA-1); verified live in C2, C2-R1 and C13 with exact reconciliation. | Production budget amounts are a business decision. | Business: amounts |
| R-10 | Worker and scheduler reliability | **Not Ready** | In-process workers with `SKIP LOCKED` claiming, leases and lease recovery (JOB-12), idempotent tasks and execution keys, job lock, concurrency tests (`test_postgres.py`). | Workers and scheduler run inside the API process: high availability needs either one instance (current design) or a separate worker/scheduler deployment; no alert if the scheduler stops. | Technical |
| R-11 | Emergency stop and rollback | **Ready** (application) / **Not Ready** (deployment) | Emergency stop and per-capability pause, tested (UAT-UI-16/17); `LLM_RUNTIME=sdk` model-runtime rollback; every migration has a downgrade; approvals bound to content hashes. | Deployment rollback (previous image revision + database migration rollback) not rehearsed on the target. | Technical |
| R-12 | Live ERP integration | **Blocked** | ERP is fixture-only (`SIM-ERP-…` references); the ERP tool refuses writes. | Decisions DP-02 / OQ-03 / OQ-08 and an ERP adapter. | Business / external |
| R-13 | Supplier quotation commercial policy | **Blocked** (computing) / **Ready** (safety) | SQ0/2 (05-Dec): quotations with discounts, shared or unclassified charges, other units or quantity bases are held for review and never ranked; a reason is cleared only with the supplier's corrected evidence. | Business rules Q-1 … Q-15 (incl. Q-14 authorised exclusion) and supplier quotation v3. | Business (Finance Head, Purchase Manager, master-data owner) |
| R-14 | Supervised pilot | **Not Ready** | Pilot profile and conditions documented (S-2): separate database, pilot mailbox, restricted keys, sending off at first. | Written approval, pilot entry checklist (security review, named approvers, mailbox consent, spend cap, daily review), exit criteria. | Business |
| R-15 | Peer agents AG-03, AG-05, AG-08 | **Blocked** | Simulated stand-ins with `data_mode=simulated`. | Real inventory, production and finance agents or systems. | Programme scope |
| R-16 | Business acceptance | **Not Ready** | Automated acceptance: see `automated-acceptance-report.md`. Manual UAT **waived by owner decision** (not passed). | Owner review of the 20 cases that still need human judgment and the open observations. | Business |

## 2. Technical work that can be done without a business decision

1. Production configuration profile (`APP_ENV=production`, demo seed off, allowlist empty until approved, send window value),
   validated at start-up like the existing safety checks.
2. Infrastructure sizing for production: dedicated database tier, point-in-time recovery, deletion protection, backups of
   `DATA_DIR` (bucket versioning / retention), custom domain with TLS, decide network exposure (identity-aware proxy or
   equivalent in front of the console).
3. Backup schedule and a restore drill on the target platform (restore into a new database, run
   `scripts/verify_database.py`, switch only after verification).
4. Monitoring and alerts: uptime check on `/readyz`, log-based alerts on task failures, dead letters, scheduler heartbeat,
   gateway budget thresholds and audit-chain verification failures; route alerts to a named channel.
5. Deployment pipeline with image provenance and a rehearsed rollback (previous revision + `alembic downgrade` steps).
6. User provisioning / leaver script (no UI exists) and removal of demo users in production.
7. Security review checklist (`.claude/skills/security-review-checklist`) for the live mailbox and the external send path.

## 3. Decisions that need a business owner

| Decision | Owner |
|---|---|
| Hosting confirmation, region, monthly budget (OQ-27) | Management, IT |
| RPO / RTO and data retention (OQ-28) | Management, IT |
| Identity provider / single sign-on (DP-04); named approvers per role | IT, Sales Head, Purchase Manager, Finance |
| Live mailbox: owner consent, pilot mailbox, recipient allowlist, send window (OQ-04 done: Outlook; OQ-17 open) | IT, Operations |
| Gateway budget amounts per agent | Finance |
| Supplier quotation rules Q-1 … Q-15 (incl. Q-14 exclusion) and v3 | Finance Head, Purchase Manager, master-data owner |
| ERP integration (DP-02 / OQ-03 / OQ-08) | IT, Finance |
| Supervised pilot approval, scope, duration, exit criteria | Project owner |
| Acceptance of the 20 UAT cases that still need human judgment and of the open observations | Project owner, business owners |

## 4. Proposed deployment and operational plan (not started)

| Phase | Content | Exit criterion |
|---|---|---|
| A. Technical hardening | §2 items 1–7 on a non-production project; restore drill; alert test | Readiness rows R-1…R-6, R-10, R-11 at Ready |
| B. Business decisions | §3 | Written decisions recorded in `open-questions.md` |
| C. Supervised pilot | Separate pilot database, pilot mailbox, restricted keys, sending off first, then allowlisted recipients only; daily review of approvals, sends, costs and audit; emergency stop drill | Pilot exit criteria met, no P0/P1 open |
| D. Production go / no-go | Review of A–C evidence by the project owner | Signed go decision |

Operational routine (once live): daily review of the approval queue, failed tasks, dead letters and model cost; weekly
audit-chain verification and restore test sample; monthly access review; incident procedure = emergency stop → diagnose →
release with a reason (all audited).
