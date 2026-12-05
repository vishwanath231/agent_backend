# Stage 13: production-readiness engineering, completion report

Date: 05-Dec-2026.
Branches: `feat/production-hardening` in agent-backend and agent-frontend, local commits only. The gateway repository is
unchanged. The work was technical hardening within the accepted scope and architecture: LangChain, LiteLLM, the Python
workflow engine, PostgreSQL and the SDK rollback.

**Verdict: the application is NOT production-ready.**
- The technical hardening is done and verified.
- Production is blocked by owner decisions and external dependencies (§11, §12).
- Manual UAT was **waived by owner decision. It has not passed.** The remaining human-judgment and non-critical UI cases
  are in the pilot validation checklist.

Not done in this stage:
- no push or merge;
- no deployment to a server;
- no pilot activated;
- no mailbox connected;
- no paid model call (0 tokens);
- no real send;
- no ERP connection;
- the running API on :8000 was not restarted or modified;
- no development business record was changed. The development database was read once, by a snapshot `pg_dump`, for the
  restore drill.

## 1. Production-readiness gap analysis

The baseline review covered:
- the readiness plan and automated acceptance report;
- the security docs (database-security, llm-security, security-and-governance-review);
- the configuration, sign-in, session, RBAC, worker, scheduler and database code;
- the Dockerfiles and compose files of both repositories, the gateway project and `../gcp-infra`.

Gaps found:

| Area | Gap at the start of Stage 13 | Outcome |
|---|---|---|
| Configuration | An unknown `APP_ENV` (e.g. `prod`) skipped every production check. No pilot profile. Unsafe live settings accepted: mock model output, insecure cookies, a weak secret, a demo password, `CORS *`, `ERP_MODE=live` with no adapter, simulated integrations without acceptance | Fixed (§2, §5) |
| Identity | No way to create the first login in production, so gcp-infra had to stay on `demo`. No password rules. No self-service password change. Lockout not audited. Account enumeration by timing. CSRF compared non-constant-time | Fixed (§3) |
| Attack surface | OpenAPI schema public outside development. `.eml` simulator upload ungated in production and unaudited. `/metrics` unauthenticated. No request-size limit at the API. `X-Forwarded-For` trusted from any address (`--forwarded-allow-ips=*`), so the login rate limit could be bypassed and audit IPs forged | Fixed (§4) |
| Reproducibility | Python dependencies unpinned in the image. The image used Python 3.12 while the tests ran on 3.14. Base images unpinned | Fixed (§6) |
| Operations | `/readyz` checked only `SELECT 1`, returning 500 rather than 503. Worker stop waited 5 s, with no connection drain. No standalone worker/scheduler process. No backup tool, manifest or restore verification. No alert conditions, no audit-chain monitoring. An API running as the schema owner went unnoticed | Fixed (§6–§8) |
| Business / external | Hosting, SSO, RPO/RTO, mailbox, approvers, budgets, ERP, peer agents, master data, Q-1…Q-15 | Blocked; listed (§11) |

## 2. Technical hardening completed

| # | Change | Where |
|---|---|---|
| H-1 | Profile validation. `APP_ENV` must be development, test, demo, pilot or production. Live profiles refuse the unsafe settings above. CLI check prints no secrets | `app/core/config.py` (`validate_profile`, `summary`, `check`) |
| H-2 | Live API refuses a database role that is not least-privilege | `app/platform/ops.py` (`db_role_problems`), `app/main.py` (`check_environment`) |
| H-3 | User provisioning and leaver CLI. Audited, passwords never on the command line, separation of duties | `scripts/manage_users.py` |
| H-4 | Password rules; self-service change (`POST /api/v1/auth/password` + console dialog); lockout audit; equal-time unknown accounts; constant-time CSRF | `app/core/security.py`, `app/api/auth.py`, `app/api/deps.py`, agent-frontend `change-password-dialog.tsx`, `user-menu.tsx` |
| H-5 | Headers: Cache-Control no-store, Permissions-Policy, COOP, HSTS over HTTPS. Body limit 413/411. OpenAPI and docs only in development. `/metrics` bearer token | `app/main.py`, agent-frontend `deploy/nginx.conf.template` (HSTS, COOP, docs never proxied) |
| H-6 | `.eml` upload gated like the simulator and audited | `app/api/platform.py` |
| H-7 | Readiness: DB, schema at head, workers, scheduler → 503. 13 new gauges on `/metrics` | `app/main.py` |
| H-8 | Graceful shutdown: connection drain 15 s, task grace `WORKER_SHUTDOWN_GRACE_S`, scheduler join, pool disposal | `app/main.py`, `app/platform/runtime.py`, `app/platform/scheduler.py`, `Dockerfile` |
| H-9 | Standalone worker/scheduler process with a health port | `app/service.py` |
| H-10 | Operations snapshot, 21 alert conditions, daily check CLI, JOB-15 daily audit-chain verification with notification, gateway reachability alert | `app/platform/ops.py`, `app/platform/scheduler.py` |
| H-11 | Backup/restore/verify tool: snapshot-consistent dump plus manifest, restore only into a new database, faithful-restore verification | `scripts/db_backup.py` |
| H-12 | Reproducible images: `constraints.txt` (tested versions), Python 3.14, base images pinned by digest, `FORWARDED_ALLOW_IPS` | `Dockerfile`, `constraints.txt`, agent-frontend `Dockerfile` |
| H-13 | Environment profiles (no secrets) and the isolated rehearsal stack with its smoke checks | `deploy/profiles/`, `deploy/stack/` |
| H-14 | Small fixes: `export_attribution.py` importable from the image; compose `stop_grace_period`; the trusted-proxy setting | `scripts/`, `docker-compose.yml` |
| H-15 | Runbooks | `docs/operations/*.md` (6 documents) |

No business policy was invented and no functional scope was added. The password change is a credential-security
requirement (NIST SP 800-63B), not a business feature. SQ0/2 is unchanged. Unresolved commercial terms stay blocked from
ranking.

## 3. Authentication and authorisation verification

| Control | Verification |
|---|---|
| Every `/api` route requires a session (except login) | Static inventory of every route's dependency tree, plus a call to every route without a cookie → 401 (`test_every_api_route_requires_a_session`, `test_unauthenticated_and_csrf_less_requests_are_refused_on_every_route`) |
| CSRF on every mutation | every POST/PUT/PATCH/DELETE signed in without the token → 403 `CSRF_FAILED` (same test); rehearsal: 403 through nginx |
| Separation of duties | admin, operator and auditor hold no write, decide, cost, select, GRN or financial permission (`test_administrator_and_operator_hold_no_business_authority`); production check: admin → approval decision 403; business user → agent console and audit 403; mixed-duty account refused by the CLI |
| Sessions and cookies | live profiles: `Secure; HttpOnly; SameSite=Lax`, TTL ≤ 12 h (validation tests; production check: cookie flags include `secure`) |
| Password security | Argon2id; rules; change revokes other sessions; old password refused, new accepted (`test_password_change_rules_and_session_revocation`) |
| Lockout and enumeration | 5 failures lock the account, audited `auth.account_locked`; unknown accounts spend the same Argon2 time (`test_unknown_account_spends_a_password_check_and_lockout_is_audited`) |
| Provisioning and leaver | create, set-roles, reset-password and deactivate, each revoking sessions; refusals for weak passwords, unknown roles, mixed duties and a missing reason; audit actor `cli:<operator>`; no password in audit (`test_user_provisioning_and_leaver_procedure`; production check: provisioning through the image) |
| Rate limiting through the proxy | 6 failed logins with forged `X-Forwarded-For` values → 429 by the 3rd (production check) |
| Security-sensitive audit | `auth.login`, `auth.login_failed`, `auth.account_locked`, `auth.logout`, `auth.password_changed`, `auth.password_change_failed`, `user.*`, `mail.simulated` (incl. `.eml`), emergency stop, policy changes (existing) |

**Owner decisions:**
- the enterprise identity provider (DP-04): no SSO is assumed or purchased;
- the named users and approvers;
- the IT policy on idle timeout, if one is required beyond the 12 h absolute limit.

## 4. Security findings and corrections

| ID | Finding | Severity | Correction | Verified by |
|---|---|---|---|---|
| S-01 | An unknown `APP_ENV` skipped the production checks | High | Only five values accepted | config tests |
| S-02 | `X-Forwarded-For` trusted from any address: login rate-limit bypass, forged audit IPs | High | `FORWARDED_ALLOW_IPS` = the proxy only (image default 127.0.0.1) | production check (spoofed XFF → 429) |
| S-03 | `.eml` simulator upload available in production, unaudited | High | gated like `/mail/inbound`, audited | `test_mail_simulator_eml_upload_is_disabled_outside_development`, production check |
| S-04 | No first-login path in production (pressure to run production as `demo`) | High | `manage_users.py` | test + production check |
| S-05 | The API could run as the schema owner in production unnoticed | Medium | start-up refusal in live profiles | `test_a_live_profile_refuses_to_start_as_the_schema_owner`; production check message |
| S-06 | OpenAPI schema public outside development | Medium | off outside development; nginx never proxies it | test + both checks |
| S-07 | Account enumeration by login timing | Medium | equal-time check for unknown accounts | test |
| S-08 | No password rules and no self-service change | Medium | rules + endpoint + dialog | backend + frontend tests |
| S-09 | Lockout not audited | Low | `auth.account_locked` | test |
| S-10 | CSRF token compared non-constant-time | Low | `hmac.compare_digest` on bytes | route-wide CSRF test |
| S-11 | No API-side request size limit | Medium | 413 / 411 | unit test; rehearsal 413 |
| S-12 | API responses cacheable; HSTS, Permissions-Policy and COOP missing | Low | headers added (API and nginx) | test + rehearsal |
| S-13 | `/metrics` unauthenticated | Low | optional bearer token; live warning when empty | test + rehearsal 401/200 |
| S-14 | Unsafe live settings accepted (mock model, insecure cookie, weak secret, demo password, `CORS *`/http, `ERP_MODE=live`, unauthorised external send) | Medium | refused | 22 configuration tests (18 parametrised refusals); production check |
| S-15 | Image dependencies unpinned; Python 3.12 image vs 3.14 tests | Medium (supply chain / reproducibility) | `constraints.txt`, 3.14, digests | rehearsal builds |
| S-16 | Dependency advisories | see R-17 | pip-audit: 0 known (backend 77, gateway 144). npm production: zod 3 high (form validation of the user's own input in the browser, not attacker-reachable); npm dev: vitest/tinypool critical (never shipped) | **Open**: upgrade plan (zod 4, vitest 5) |

Secret handling:
- **Tracked files.** The secret scan of the three repositories found no credential. The only matches were synthetic
  passwords in tests.
- **`.env`.** Not tracked in any repository.
- **Templates.** No secret values.
- **Logs.** The rehearsal and production-check logs contain 0 occurrences of each of the 11 generated secrets. The
  start-up profile log prints `set`/`empty` only.
- **Provider and master key.** Still in the gateway only. The app holds agent keys only.

Earlier controls re-checked and unchanged:
- hash-bound approvals, no self-approval;
- the single external writer;
- untrusted-content wrapping, guardrails;
- file-upload limits (attachments 10 MB, `.eml` 20 MB, SQ evidence 10 MB with type checks).

## 5. Environment profiles

See `docs/operations/environment-profiles.md`.
- **Five profiles,** with templates in `deploy/profiles/`: development and test (unchanged behaviour); demo (synthetic
  trial); pilot (prepared, not active); production (template refuses to start until simulated integrations are accepted).
- **External sending** is disabled by default in every profile. In pilot and production, enabling it requires
  `EXTERNAL_SEND_AUTHORIZATION`, and in the pilot also a named-recipient allowlist.
- **The development environment is unchanged.** `python -m app.core.config check` on the developer `.env` reports
  ACCEPTED for development, with `LLM_MODE=mock`, `MAIL_MODE=simulator`, `OUTLOOK_ENABLED=false` and
  `ALLOW_EXTERNAL_SEND=false`.

## 6. Deployment configuration and isolated smoke-test results

The existing mechanisms were reused:
- both repositories' Dockerfiles;
- the pinned LiteLLM image with the gateway project's config, guardrails, keys and scripts;
- the deterministic mock upstream from the gateway test harness.

No cloud provider, Kubernetes or new platform was introduced. `deploy/stack/docker-compose.yml` is the isolated
rehearsal environment: everything on 127.0.0.1, throw-away volumes, random secrets outside the repository.

| Rehearsal step | Result |
|---|---|
| Build (backend and console) and start the full stack (db → gateway → key provisioning → migrate → api → web) | healthy in 2 min 19 s |
| Smoke checks through nginx (rehearsal profile) | **21/21** |
| Business flow: synthetic enquiry e-mails through the real gateway (guardrails on, mock upstream) | **5/5**; enquiries created and held as `needs_info` (the mock's synthetic answers leave gaps: correct fail-safe), 0 failed tasks, audit intact |
| Graceful restart under load | 8 s; `shutting down → shutdown complete`; in-flight tasks finished in the grace period |
| Hard kill (SIGKILL) with 2 model calls in flight | leases kept, JOB-12 re-queued both, completed on attempt 2, settled 187 s after restart; 0 duplicate executions; 0 failed |
| Database outage | `/readyz` 503 `database: unreachable` while `/healthz` stayed 200; recovered 2 s after the DB returned, without restarting the API |
| Separate worker/scheduler process (`app.service all`) with the API's workers off | flow processed by the worker; graceful stop in 5 s |
| Gateway reconciliation after the kill | found exactly the 2 orphaned gateway calls of the killed tasks; no mismatch; no prompt or response in the spend log |
| Application rollback to the previous accepted release (31223b8) and roll-forward | 9 s / 11 s; data intact; new work processed both ways; ops check clean |
| Production-profile check (fresh project, no demo data) | shipped template refused, by the migrate job as well as the API; schema-owner role refused; accepted profile healthy; users provisioned; **26/26** smoke checks; ops check clean (gateway probed) |

Defects found by the rehearsal and fixed:
- **D-R1.** The restored copy lost PUBLIC `USAGE` on schema `public`, so `agents_app` could not read `alembic_version`.
  The restore now re-applies it.
- **D-R2.** The restore failed on `CREATE SCHEMA public`.
- **D-R3.** The database health check probed the socket and raced first-time initialisation. It now probes TCP.
- **D-R4.** Docker Compose read inline comments after empty values as the values, which the validation caught. Templates
  now keep comments on their own lines.
- **D-R5.** No alert existed for a stopped gateway. Added `GATEWAY_DOWN`.
- **D-R6.** Smoke-script issues (test defects, fixed):
  - matching enquiries by subject;
  - a sign-in rate limit shared by all smoke clients (the rehearsal profile now allows 60 per minute);
  - the RBAC expectation for the platform admin.

## 7. Backup and restoration results

| Drill | Result |
|---|---|
| Rehearsal database: snapshot dump (641 rows, 57 tables), files archive, restore into a new database, verify as `agents_app` | **FAITHFUL 10/10**: revision, exact row counts, audit head, approval/workflow/task/execution digests, runtime privileges, full hash chain, artifact files |
| Development database (read-only snapshot dump, 398 rows) restored into the isolated stack | **FAITHFUL 9/9**, including the approval digest (APR-2026-0301) and the workflow and task digests |
| `verify_database.py` on the restored copy | **16/16** |
| Guards | restore over the source refused; over an existing database refused |
| Migration round trip on the restored copy (0017 → 0016 → 0017) and `migrate check` | schema round trip OK; **but the 0017 downgrade erased all model-call attribution ids (34 → 0)**. Rollback for revisions that carry data = restore the pre-migration backup (runbook updated) |

## 8. Monitoring and operational checklist

See `docs/operations/monitoring-and-alerts.md`:
- signals;
- 21 alert codes with severity and first response;
- routing without new infrastructure;
- the daily and weekly checklists;
- troubleshooting.

In the rehearsal the operations check reported "OK, no alert" after every drill. In tests it raised `SCHEDULER_DOWN`,
`QUEUE_STALLED`, `LEASES_EXPIRED`, `EXTERNAL_ACTION_FAILED` and `AUDIT_CHAIN_BROKEN` (after tampering) and returned
exit 2.

## 9. Supervised pilot entry checklist

See `docs/operations/pilot-entry-checklist.md`. The pilot is prepared, not activated.

What is prepared:
- separate database;
- dedicated pilot mailbox settings (disabled);
- restricted pilot keys (USD 5/day team, USD 2/day per agent, 30-day expiry);
- explicit app cap;
- named users via the CLI;
- external sending off in phase 1;
- emergency stop;
- daily monitoring;
- human review of business outputs.

It also holds:
- 11 entry criteria (6 open owner items);
- stop rules and exit criteria;
- the validation checklist: the **20 human-judgment cases (including the 3 without automation, UAT-UI-06/27/29)** and the
  **5 partial non-critical UI cases**, all marked open, none treated as passed.

## 10. Full regression results

| Suite | Result |
|---|---|
| `ruff check .`, `python -m app.migrate check` (test DB at 0017), `python -m app.platform.skills check` | clean / no drift / 18 skills, 0 errors |
| Backend, LangChain runtime | **451 passed, 0 failed**, 75 skipped (39 min 46 s); 412 earlier + 39 new hardening tests |
| Backend, SDK runtime | **451 passed, 0 failed**, 75 skipped (23 min 33 s) |
| Gateway harness (real LiteLLM, guardrails on, mock upstream, 0 tokens), SDK | **48 passed**, 2 skipped (6 min 07 s) |
| Gateway harness, LangChain | **48 passed**, 2 skipped (6 min 18 s, clean re-run). The first run was interrupted by Windows sleep (10:51 to 18:21, Kernel-Power events 42 / Power-Troubleshooter 1): one fixture HTTP call timed out on resume, giving 47 passed + 1 setup error. That run is not counted |
| Authentication/authorisation, configuration safety, ops, backup tooling | inside the suites above: `tests/test_production_hardening.py` 39/39 |
| Frontend `npm run lint` / `npm run typecheck` | clean / clean |
| Frontend Vitest | **109/109** (13 files; +2 change-password tests) |
| Frontend `npm run build` / `verify:dist` | OK, no warnings (27.9 s) / OK, no mock code |
| Playwright `mock` project (Chapter 13 fixtures, axe on 46 routes) | **112 passed, 0 failed, 0 flaky**, 15 skipped (23 min 21 s, run alongside the backend suite) |
| Playwright `live` project | **not re-run in this stage** (passed 2/2 in the previous stage). Skipped at the owner's request to finish quickly; the rehearsal covered the deployed stack through the console |
| Backup and restore test | §7: FAITHFUL 10/10 and 9/9; `verify_database.py` 16/16 |
| Restart and recovery test | §6: graceful restart, hard kill, database outage, separate worker process: all recovered, 0 failed tasks |
| Configuration safety | 22 tests; production template refused; schema-owner role refused |
| Deployment smoke (isolated) | rehearsal 21/21 + flow 5/5; production profile 26/26 |
| Dependency audit | pip-audit 0 known (backend 77, gateway 144); npm: see S-16 |

The 75 skips are by design:
- 48 gateway tests, run separately above;
- 25 paid live-validation tests and 2 paid live smoke tests (no spend authorised).

The 17 warnings are the third-party langsmith `DeprecationWarning`. 0 tokens were spent.

## 11. Remaining business and infrastructure decisions

The full list is in `production-readiness-plan.md` §3:
- hosting, region and budget (OQ-27);
- RPO/RTO and retention (OQ-28);
- IdP/SSO (DP-04) and named users and approvers;
- the on-call recipient;
- pilot approval, scope and exit criteria;
- the pilot mailbox and its owner's consent, the send window (OQ-17), and the external-send authorisation;
- budget amounts;
- the master-data source for production (new, R-18);
- supplier-quotation rules Q-1…Q-15 and v3;
- ERP (DP-02/OQ-03/OQ-08);
- acceptance of the deferred cases in the pilot.

## 12. Updated production-readiness matrix

See `production-readiness-plan.md` §1 (R-1a … R-21).
- **Ready:** R-1a, R-2a, R-3 (procedure), R-5 (signals), R-7a, R-9, R-10, R-11, R-13 (safety), R-20, R-21.
- **Not Ready:** R-2b, R-3 (schedule), R-5 (routing), R-6, R-16, R-17, R-19.
- **Blocked:** R-1b, R-4, R-7b, R-8, R-12, R-13 (computing), R-14, R-15, R-18.
- **N/A:** none.

## 13. Changed files and local commit IDs

| Repository | Branch (from) | Commits |
|---|---|---|
| agent-backend | `feat/production-hardening` (from `feat/acceptance-readiness` @ `31223b8`) | `9fcadb5` Stage 13 hardening (code, tests, deploy, docs); the next commit adds this table |
| agent-frontend | `feat/production-hardening` (from `feat/acceptance-readiness` @ `5c637eb`) | `44bf709` password change, nginx HSTS/COOP and docs never proxied, base digests |
| litellm-gateway | unchanged (`23407e3`) | none |
| gcp-infra | unchanged | none |

**Backend, new files:**
- `app/platform/ops.py`, `app/service.py`;
- `scripts/manage_users.py`, `scripts/db_backup.py`;
- `constraints.txt`;
- `deploy/profiles/*` (5), `deploy/stack/*` (compose, smoke, rehearsal profiles);
- `docs/operations/*` (6), `docs/implementation/production-hardening-report.md`;
- `tests/test_production_hardening.py`.

**Backend, changed:**
- `app/core/config.py`, `app/core/security.py`, `app/main.py`;
- `app/api/auth.py`, `app/api/deps.py`, `app/api/platform.py`;
- `app/platform/runtime.py`, `app/platform/scheduler.py`;
- `scripts/export_attribution.py`;
- `Dockerfile`, `docker-compose.yml`, `.env.example`, `CLAUDE.md`;
- `docs/database/backup-recovery.md`, `docs/database/database-security.md`;
- `docs/implementation/production-readiness-plan.md`, `docs/implementation/testing-status.md`.

**Frontend:**
- `src/features/auth/components/change-password-dialog.tsx` (+ test), `src/features/auth/api/auth-api.ts`;
- `src/components/layout/user-menu.tsx`, `src/mocks/handlers.ts`;
- `deploy/nginx.conf.template`, `Dockerfile`, `docs/implementation-notes.md`.

**Evidence, outside the repositories:** `uat/evidence/stage13/` (JUnit, Playwright, Vitest and audit JSON, rehearsal and
production-check logs, restore verifications, reconciliation output). No credentials.

## 14. Rollback procedures

- **Source.** Run `git switch feat/acceptance-readiness` in both repositories (the previous accepted state).
  - No migration was added: the schema stays at `0017`.
  - Development behaviour is unchanged: the same `.env` is accepted.
- **Deployment.** Follow `docs/operations/deployment-runbook.md` §8.
  - Image rollback with `--no-deps --no-build` was rehearsed (9 s).
  - With a schema change, restore the pre-migration backup (backup-and-restore.md §4).
  - Model runtime: `LLM_RUNTIME=sdk`.
  - Configuration: restore the profile, then the check runs at start-up.
- **Running API on :8000.** It still runs the code it started with. It will load this branch when you restart it; no
  migration is needed. The new live-profile checks apply only to `pilot` and `production`, so the development profile
  starts as before.

## 15. Known limitations, blockers and deviations

| ID | Item | Type |
|---|---|---|
| L-1 | A gateway restart can lose spend-log entries not yet flushed by LiteLLM's batch writer: 4 of 34 in the rehearsal, when compose recreated the gateway. The app ledger (`agent_runs`) is complete and the reconciliation flags the gap | limitation (gateway) |
| L-2 | `docker compose up <service>` without `--no-deps` can recreate dependencies. On Windows this was triggered by the drive-letter case of the working directory. The runbook mandates `--no-deps` | limitation (operations) |
| L-3 | zod 3 advisory (client-side only) and vitest/tinypool advisories (dev only) not yet upgraded | open (R-17) |
| L-4 | Rate limits and admission counters are per process (in memory). With several API instances each enforces its own; the gateway's per-key limits are the hard ceiling | limitation |
| L-5 | Readiness does not include the gateway, by design: the API stays usable for approvals while the gateway is down. The ops check raises `GATEWAY_DOWN` | design choice |
| L-6 | Downgrading 0017 loses attribution ids; rollback for data-bearing revisions is restore-based | limitation |
| L-7 | No SSO (DP-04); no idle-session timeout (12 h absolute meets ASVS L2; background polling would defeat an idle timer without activity tracking) | blocked / owner policy |
| L-8 | HSTS and Secure cookies are effective only behind TLS, which is not provisioned (R-19). The rehearsal ran over plain http on 127.0.0.1 | blocked by hosting |
| L-9 | After 5 failures, the 423 "account locked" response confirms that an account exists. Kept for usability and noted | accepted risk (owner may change) |
| L-10 | The rehearsal used the mock upstream: extraction quality and real latency were not exercised (paid calls not authorised) | deviation by constraint |
| L-11 | The rehearsal produced no approvals or sends (enquiries stopped at `needs_info`). Approval preservation was verified on the development-database copy instead | coverage note |
| L-12 | Database TLS not configured in the rehearsal (the check warns) | blocked by hosting |
| L-13 | gcp-infra was not changed or applied. It can now use `app_env = "production"` with `manage_users.py`, but its trial sizing remains (R-1b) | blocked |
