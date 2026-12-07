# Testing status

Only results that were actually executed are recorded here.

## Request-based CPU: Outlook poll only while a console is open, tick for everything else (deployed 07-Dec-2026 ~20:55 IST, revision agents-00021-9qw, images 20261207-205213)
Owner request (cost): Cloud Run request-based CPU; Outlook polled only while someone has the application open; nothing
else affected. `MAIL_POLL_REQUIRES_PRESENCE` gates JOB-01 on open notification streams (`platform/presence.py`);
`POST /api/v1/internal/tick` (header `X-Tick-Token`, Cloud Scheduler every minute) wakes the scheduler and holds CPU
until a full pass ran and the workers are idle (max `TICK_MAX_S` = 240 s). Infra: gcp-infra-prod `app.tf`/`secrets.tf`/
`terraform.tfvars` (`cpu_always_on = false`, Cloud Scheduler `agents-tick`, secret `agents-tick-token`).
```
tests/test_request_based_cpu.py → 11 passed (gate on/off, last console closes, other jobs never gated, scheduler pass
  skips the gated poll and runs the rest, poke/pass marks, SSE stream counts presence, tick 404/401/holds/gives up,
  config warnings)
tests/test_production_hardening.py → passes after adding TOKEN_ROUTES (tick exempt from the session rule only because
  its token refusal is tested); without it the two route-guard tests failed, as intended
production_hardening + request_based_cpu + stream_pool → 56 passed; ruff → All checks passed
Full suite (excl. gateway/live): 113 failed, 426 passed, 24 errors. Rerun of those 137 on the code WITHOUT this change:
  135 fail identically (pre-existing, not investigated here); the other 2 were the route-guard tests fixed above.
terraform validate → valid; terraform plan (current image tag) → 5 add, 3 change, 0 destroy: tick secret + IAM +
  scheduler job; service cpu_idle=true on 3 containers + 2 backend env; MAIL_POLL_REQUIRES_PRESENCE on migrate and
  ops-check jobs (shared profile). The /cloudsql volume re-ordering in the service diff also appears in earlier plans.
Release: make release → agents-migrate-f4vxt completed; apply 4+1 added, 2+2 changed, 0 destroyed; agents-00021-9qw
  ready, cpu-throttling=true; agents-tick ticks → 200 in ~3.0 s; tick without token → 401; no ERROR on the revision.
Ops check agents-ops-check-zq7r6 (manual, after deploy): no SCHEDULER_DOWN / JOB_ERROR, queue runnable 0, expired
  leases 0. Exit 2 from 24-h alerts: TASKS_FAILED 18, TASKS_BLOCKED 4, LLM_ERRORS (gateway_unavailable 5,
  rate_limited 59), EXTERNAL_ACTION_FAILED 7 (not investigated here).
```

## SSE stream held a DB connection per open tab (deployed 07-Dec-2026 15:33 IST, revision agents-00020-ggh, images 20261207-153021)
Production symptom: after sign-in pages stayed empty until a reload. Logs: `QueuePool limit of size 4 overflow 2 reached,
connection timed out, timeout 30.00`, 503s, liveness probe failures and instance restarts (10:46 and 15:13 IST).
pg_stat_activity: 4 `agents_app` connections "idle in transaction" for 3-12 min, last query the users lookup of
`current_user`. Cause: `/api/v1/stream` authenticated through `get_db`; FastAPI 0.165 closes a yield dependency only
after a StreamingResponse ends, so every open console tab held one of the 6 pooled connections. Fix: the stream closes
the request session before streaming (`db.close()`; `Depends(current_user)` kept); `/healthz` is `async` so liveness no
longer waits behind requests blocked on the pool.
```
tests/test_stream_pool.py → 4 passed; test_stream_releases_the_request_session_before_streaming fails without the fix
test_production_hardening route checks (every /api route requires a session; 401/CSRF on every route) → passed
16 auth/health/notification test files (first variant of the fix) → 288 passed, 2 failed: the known time-of-day master
  data import test, and test_every_api_route_requires_a_session (first variant dropped Depends(current_user); replaced
  by the db.close() variant, which passes it)
ruff → clean. Release: plan 0 add / 4 change / 0 destroy (image tags only); agents-migrate-gsgz2 run; /readyz 200;
  no ERROR / QueuePool / probe failure on agents-00020-ggh
```

## SQ-0: replies quoting our own RFQ no longer blocked (deployed 07-Dec-2026 10:20 IST, revision agents-00019-j6f, images 20261207-101910)
Production defect: every supplier reply to an RFQ was set to `conflict` with CHARGE_UNCLASSIFIED on the RFQ's own quoted
line ("> Please state unit price, freight, taxes, other charges, delivery lead"), SQ-2026-0002…0007. Fix in
`quote_guard._assess_sq`: lines that repeat text of a message we sent in the same thread (whitespace-normalised, so
re-wrapped quotes match; unprefixed lines only when at least 25 characters) are not assessed. Every line the supplier
wrote, inline answers under the quote included, is still assessed. Existing guard reasons stay sticky (no change).
```
ruff check app tests → All checks passed
tests/test_sq0_guard.py (MASTER_DATA_STANDALONE=false) → 28 passed; new test_reply_quoting_our_rfq_is_not_blocked_by_our_own_words
  fails without the fix, passes with it; new test_supplier_inline_charge_in_a_quoting_reply_still_blocks passes
production reply MSG-2026-000024 (read-only copy) through assess: before [CHARGE_UNCLASSIFIED on the quoted line], after []
full suite --ignore=tests/gateway (MASTER_DATA_STANDALONE=false) → 546 passed, 25 skipped, 2 failed (16 min 45 s)
  failed: test_admin_exports_imports_and_maintains_all_twelve_master_data_types,
  test_workflows_run_on_application_maintained_master_data_only: stock import "as_of (counted at) cannot be in the future"
  (time-of-day dependent; one of the two also fails on the unchanged code). Not related to this change.
```
Test environment note: the local `.env` has `MASTER_DATA_STANDALONE=true` since 06-Dec-2026 18:55; with it, pytest ignores
the simulated fixture masters and every scenario test fails at item matching. Run pytest with `MASTER_DATA_STANDALONE=false`.

## Demo sign-in (PROPOSED) and the public demo deployment: 06-Dec-2026
`DEMO_LOGIN_EMAIL` (development/test/demo only): `GET /api/v1/auth/demo`, `POST /api/v1/auth/demo-login`, the same
session flow as `/login` (`_open_session`). The console fills the email field and signs in automatically, pausing after Sign out. Sign-in page:
no Stores, Quality, Agent Operator or Auditor card (those users sign in with the form). No migration. 0 tokens.
```
backend: ruff clean; tests/test_demo_login.py 15 passed (off by default; account and name from the database, no
  secret in the response; ordinary session: /me, CSRF on mutations, logout; audit auth.login {"method": "demo"};
  only the configured account; case-insensitive; missing / inactive / locked account refused; expired lock ignored;
  refused per request in pilot and production; text/plain, form and missing content types refused (login CSRF);
  rate-limited; password login unchanged); test_production_hardening.py: DEMO_LOGIN_EMAIL refused in live profiles,
  the two routes listed as PUBLIC (every other route still needs a session and CSRF)
full suite: 546 passed, 0 failed (22 min 34 s)
frontend: npm run check pass (lint, typecheck, vitest 21 files / 250 passed, build, verify:dist); new
  login-page.test.tsx (6) and login-page.cards.test.tsx (2); e2e auth.mock.spec.ts 22/22 and axe on /login 2/2
  (Chrome, E2E_MOCK_URL :5182)
local, real database (second API on :8010 with DEMO_LOGIN_EMAIL, workers off): automatic sign-in as
  admin@company.example; after Sign out + reload no sign-in, email filled, password form + demo button; wrong
  password for another account refused by /login; demo button signs in again
release: tag 20261206-161057 (built from the working trees). Production: plan = image tags + the known volume
  ordering diff; migrate agents-migrate-v6c4j succeeded (no-op); revision agents-00013-58l 100 %, startup complete,
  no ERROR lines; /readyz 200; /api/v1/auth/demo {"enabled":false}; POST /auth/demo-login 404 DEMO_LOGIN_UNAVAILABLE
public demo (gcp-infra-prod demo.tf, owner decision 06-Dec-2026): 48 demo-only resources added, 0 production resources
  changed or destroyed by it (own Cloud SQL agents-demo-pg db-f1-micro, bucket, service accounts, agents-demo-*
  secrets); agents-demo-dbinit-h7xsp and agents-demo-migrate-d2kvl succeeded; revision agents-demo-00001-v6z,
  seeded 178 rows, no ERROR lines. Browser: https://agents-demo-hcnt2ze6ia-el.a.run.app opens /approvals signed in as
  admin@company.example (env demo, mail simulator, LLM mock, HttpOnly session cookie); after Sign out: /login, 7 cards,
  email filled, demo button, no automatic sign-in
public demo removed the same day (owner decision: production only): demo_enabled = false, saved plan = 48 demo
  resources destroyed + the known production volume ordering diff, applied as reviewed (0 added, 1 changed,
  48 destroyed). Afterwards: Cloud Run services = agents only; jobs = agents-dbinit/-migrate/-ops-check; Cloud SQL =
  agents-pg only; no agents-demo-* secret, service account or bucket; demo URL 404; production /readyz 200,
  revision agents-00013-58l 100 %. The app's demo sign-in code stays (off in production; development only)
```

## Agent Flow visualisation (PROPOSED-AGENT-FLOW): 06-Dec-2026
Read-only `GET /api/v1/flow/catalog` and `GET /api/v1/flow/execution` plus the console's Agent Flow screen. No migration,
no business-behaviour change. 0 tokens (LLM_MODE=mock).
```
backend: ruff clean; tests/test_flow_catalog.py 15 passed (registries complete, assistants vs restricted interfaces,
  related agents both directions, every reference exists, WF-01 / WF-02 branches and resume sources incl. the po.revised
  gap, events and subscriptions, no false enqueues, tool classification, labels current, cross-agent handoffs real,
  agents.read required, roles hidden without policies.read, Chapter 13 execution without forbidden keys, validation)
full suite after the last change: 529 passed, 75 skipped, 0 failed (25 min 34 s)
frontend: npm run check pass (lint, typecheck, vitest 18 files / 240 passed, build, verify:dist); axe 2/2 on the new screen;
  sign-in path +0.45 KiB gzip vs a control build without the change; diagram library only in lazy chunks
terraform plan before release: 0 add / 1 change / 0 destroy = the known Cloud Run volume ordering diff only
images: tag 20261206-135209 (built from the working trees, pushed); apply = image tags only (dbinit, migrate, ops-check jobs;
  frontend, backend, litellm containers) + the known volume ordering diff; migrate job agents-migrate-9s2nk succeeded (no-op)
production: revision agents-00010-2wf, 100 % traffic, all three containers on 20261206-135209; start-up complete, no ERROR
  lines; /readyz 200; signed out: /api/v1/flow/catalog 401, /api/v1/flow/execution 401, /platform/agent-flow 200 (SPA);
  live entry chunk references the lazy agent-flow-page chunk and contains no diagram-library code. Signed-in views in
  production not exercised (needs the owner's sign-in).
note: the earlier image 20261206-131010 (revision agents-00009, 13:14 IST) was built from the working trees mid-change and
  carried an unverified intermediate Agent Flow; agents-00010 replaces it.
follow-up (frontend only): a tab still running agents-00009 failed on /login with "Failed to fetch dynamically imported
  module" (its login chunk is not in the new image; reload fixed it). Added src/app/errors/stale-chunk.ts: on Vite's
  vite:preloadError the console reloads once (at most once a minute, no loop) and the router error screen says a new
  version is available. vitest 19 files / 242 passed, build + verify:dist pass; browser check on a production build:
  missing chunk -> exactly one automatic reload, then the new-version screen; chunk present -> sign-in, no reload.
  Released: tag 20261206-141024, plan = image tags + the known volume ordering diff, migrate agents-migrate-7z9m8
  succeeded (no-op), revision agents-00011-pt4 100 %, startup complete, no ERROR lines, /readyz 200, flow catalog
  signed out 401, live entry contains the recovery code. Protects tabs opened from this revision on.
```

## Sign-in page and Approvals start page (frontend only): 06-Dec-2026
Owner request: approval queue at `/approvals` is the start page after sign-in and for `/`; sign-in page with account-type
cards (administrator first, selected, "Full Access"), password-manager autofill. No backend or schema change. 0 tokens.
```
frontend: lint clean; typecheck clean; vitest 17 files / 219 passed (new src/constants/roles.test.ts: start page per role,
  ?next= allow-list, account types = configured roles, no emails/passwords)
build + verify:dist: pass, no mock code; login chunk 15.9 kB (5.7 kB gzip); no demo emails or password literals in dist
playwright mock (installed Chrome): auth + a11y + sla + navigation + page-help: 129 passed / 1 skipped / 6 failed on the
  first run (new test locator matched the breadcrumb as well as the sidebar; fixed); re-run of auth + login/approvals a11y
  on the final code: 22 passed / 0 failed. Covers: every role with approvals.read lands on /approvals with Approvals
  highlighted; Stores lands on /procurement; / and /platform/approvals?tab=pending -> /approvals; detail deep link kept;
  a deep link the role cannot open and //evil.example are not followed; autofilled values without input events sign in
  with one click and with Enter (both fail without the fix); masked password + toggle; wrong password error; remembered
  email only (no password), forgotten on untick; axe WCAG 2.1 AA on the sign-in page in light and dark
images: tag 20261206-122837 (built from the working tree, pushed); terraform plan 0 add / 4 change / 0 destroy (image tags
  + the known volume ordering diff); migrate job agents-migrate-jjxkx succeeded (no-op)
production: revision agents-00008-599, 100 % traffic; start-up clean (production profile, workers=2, scheduler on, /readyz
  200); no ERROR lines; signed-out checks on the live URL 15/15 pass (11 account types, administrator first and selected,
  Full Access, autocomplete username/current-password, masked + toggle, no demo content, scripts free of credentials,
  / -> /login, /approvals -> /login?next=%2Fapprovals, /api/v1/auth/me = 401). Signed-in redirect in production not
  exercised (needs the owner's sign-in).
follow-up 13:14 IST (owner report: choosing Administrator filled nothing): a card now fills on click, tap, Enter or Space,
  also when it is already selected; it asks the browser's password manager (Credential Management API) for the saved
  sign-in and fills email + masked password (one click signs in); else the email remembered for that account type on this
  device (opt-in), else (demo builds only) the demo email; with nothing saved it says how to save one. No password is held
  by the page. Built from a clean snapshot (git HEAD + this change only) because another session was editing the same
  working tree (agent-flow feature, new dependencies, app/api/flow.py, app/main.py); that work is NOT deployed. Snapshot:
  lint, typecheck clean; vitest 17 files / 219 passed; build + verify:dist pass; playwright auth 23 passed / 0 failed,
  auth + login/approvals a11y 26 passed / 1 failed before the focus fix (focus taken back by the card click), then 23/23.
  Images 20261206-131010 (backend from git HEAD, which also drops two unused flow modules that the 122837 image had
  picked up from the working tree, never imported; litellm/dbinit re-tagged unchanged); plan 0/4/0; migrate
  agents-migrate-fgt86 succeeded (no-op); revision agents-00009-gqh 100 %; start-up clean; live signed-out checks 16/16.
```

## Administrator full access (ADR-025): 06-Dec-2026
Project-owner decision: `platform_admin` holds every permission and decides every approval type, at every stage, also on its
own requests. Uncommitted working tree on `master` (backend + frontend). 0 tokens, test DB, mail simulator.
```
backend targeted (17 files, _test DB at 0018): 278 passed / 0 failed (18.5 min)
  new tests/test_admin_authority.py 51: every approval type x band (AP-QUO-SEND, AP-DISC, AP-DEL-COMMIT, AP-RFQ-SEND,
  AP-SUP-SELECT, AP-PO-ISSUE incl. two-stage B3, AP-FUP-SEND, AP-SUP-FUP-SEND) approved by the admin at every stage on its
  own request, one audit event per stage, basis "admin"; reject at a later stage; nothing auto-approved; other roles keep
  NOT_APPROVER / SELF_APPROVAL / one-person-one-stage; API: admin edits, requests, approves and sends its own follow-up
  (sent once), approves and sends a supplier reminder, approves an RFQ send; SQ-0 still refuses the admin
  (QUOTE_NEEDS_REVIEW); supplier review needs evidence for the admin too (EVIDENCE_REQUIRED); all 12 master-data types
  exported, purged and re-imported by the admin, create/edit/deactivate with history; Finance fields visible; /auth/me
  lists every permission; unauthenticated 401, operator/auditor/sales 403
  re-run: admin_authority, audit_access, failure_paths, followup_authorisation, master_data, operations_and_admin, outlook,
  policy_management, production_hardening, send_window, sla, supplier_followups, uat_acceptance, sq0_guard,
  sq0_resolution, xwf01_scenario, uat_controls
  (an earlier full-suite run on the first part of this change reached ~50 % with 0 failures before it was stopped)
ruff app tests scripts: clean
frontend: lint clean; typecheck clean; vitest 16 files / 213 passed
playwright mock (installed Chrome): navigation + followups + chapter13: 52 passed / 0 failed (admin approves a Sales Head
  approval and its own supplier reminder in the console); earlier run incl. a11y + page-help: 135 passed / 1 skipped
images built and tested locally: tag 20261206-113004; deployed by the owner as tag 20261206-113900 (same working tree)
production: revision agents-00007-lv2, 100 % traffic; migrate job succeeded (no-op at 0018); start-up clean (production
  profile, workers=2, scheduler on); /api/v1/auth/me signed out = 401; ops check WARNING TASKS_FAILED = the known
  budget-test task only. Live admin approval in production not exercised (needs the owner's sign-in).
```
Full backend suite not re-run in full (owner instruction: targeted tests only).

## 15-day production run preparation: 06-Dec-2026
Branch `feat/ops-check-job` (backend) + gcp-infra `feat/15-day-minimum-cost`. No cloud resource created, 0 tokens.
```
targeted: tests/test_production_hardening.py::test_operational_alerts_and_daily_audit_verification  1 passed
  (ops check --no-gateway skips only the gateway probe; the default still probes)
ruff (changed files): clean
ops-check job rehearsal (throw-away PostgreSQL 18.7, 0001 -> 0018_master_data_status with the migrate job's production
  env; then the job's exact env, as agents_app, no METRICS_TOKEN): configuration accepted, no gateway probe, no writes
  (audit rows 0 before and after), exit 2 = SCHEDULER_DOWN + AUDIT_NOT_VERIFIED (expected: no service running).
  Without --no-gateway the same run reports GATEWAY_DOWN, which is why the job uses the flag.
terraform fmt -check: clean; validate: Success
terraform plan (offline copy: local backend, placeholder project, -refresh=false, budget module excluded because it
  reads the billing account): 89 to add, 0 to change, 0 to destroy (+1 budget in the real plan)
```
Full backend suite not re-run: the change is the CLI flag plus its test; the rest of the code is unchanged since 54edabd.

## Standalone Master Data + production deployment preparation: 05-Dec-2026
Report: `final-project-report.md` §1a, §8a. Branch `feat/master-data`.
```
backend full (langchain, _test DB at 0018): 462 passed / 75 skipped / 0 failed (31 min)
  new: tests/test_master_data.py 10 (RBAC, create/validate/duplicates/edit/status/audit, referential rules, import
  preview/confirm/all-or-nothing/updates/column mapping, templates/export/formula injection, audit masking, standalone
  guards: no invented stock/dates/prices/FX/credit, live-profile refusal of synthetic data and demo seed, AG-02/AG-04
  workflow on application-maintained data only after deleting every fixture row); downgrade guard test
alembic check (test DB at 0018): no drift; ruff clean; skills check 18/0
gateway harness (langchain): 48 passed / 2 skipped; SDK full suite not repeated (no runtime change)
frontend: vitest all pass (+3), lint + typecheck clean, build OK, verify:dist OK;
  playwright mock 112 passed / 1 failed (sidebar count expectation; updated) / 15 skipped; navigation spec re-run 32/32;
  a11y PROPOSED-MDM /master-data/customers: 0 violations
playwright live on the production build + latest backend (isolated _test DB): 2/2; master data via the console OK
gcp-infra: terraform fmt + validate OK (init -backend=false; nothing planned or applied)
no migration run against the development database by this work (it is at 0018 after the 19:49 API restart outside
  this work; additive); :8000 API untouched by this work; 0 tokens
```

## Stages 14-16 closure checks: 05-Dec-2026
Report: `final-project-report.md`.
```
playwright live (production build: vite preview of dist/, latest backend on the isolated _test DB, API :8011): 2/2 passed
  (Chapter 13 live journey; SQ-0 evidence-based review in the browser)
config fail-safe CLI: production with nothing set, production without agent keys / Outlook secret, pilot sending without
  authorisation or allowlist -> REFUSED (exit 1) in all three
migration downgrade guard: refused without --confirm-data-loss; targeted tests 24/24 (test_production_hardening subset)
full suites not re-run: the only code change is the downgrade branch of the migrate CLI (no other caller)
0 tokens; no mailbox; no external send; :8000 API and development database untouched
```

## Stage 13 production hardening: 05-Dec-2026
Report: `production-hardening-report.md`; matrix: `production-readiness-plan.md`. Branch `feat/production-hardening`.
```
backend full: langchain 451 passed / 75 skipped / 0 failed (39 min 46 s); sdk 451 / 75 / 0 (23 min 33 s)
  new: test_production_hardening.py 39 (profiles, route inventory 118 routes / CSRF on 46 mutating, login, password,
  provisioning CLI, headers, body limit, readiness, metrics, ops alerts, JOB-15 tamper detection, role check, shutdown)
gateway harness (0 tokens): sdk 48 passed / 2 skipped; langchain 48 / 2 (clean re-run; first run interrupted by Windows
  sleep 10:51-18:21: 47 passed + 1 fixture ReadTimeout, not counted)
ruff clean; alembic check clean; skills check 18/0
frontend: lint + typecheck clean; vitest 109/109; build OK (no warnings); verify:dist OK;
  playwright mock 112 passed / 15 skipped / 0 failed / 0 flaky; playwright live NOT re-run this stage
isolated Docker rehearsal: smoke 21/21, flow 5/5, graceful restart, SIGKILL mid-model-call (2 tasks recovered on attempt
  2), DB outage (503 -> self-recovery), split worker process, rollback 9 s / roll-forward 11 s; production profile 26/26
backup/restore: rehearsal DB FAITHFUL 10/10 (incl. files), dev-DB read-only copy 9/9, verify_database 16/16
dependency audit: pip-audit 0 known (backend 77, gateway 144); npm prod 1 high (zod 3, client-only), dev 2 critical (vitest)
0 tokens; no mailbox; no external send; development database only read (snapshot dump); :8000 API untouched
```

## Automated acceptance (UAT waived by owner decision), SQ0/2, frontend stability: 05-Dec-2026
Report: `automated-acceptance-report.md`; readiness: `production-readiness-plan.md`. Branch `feat/acceptance-readiness`.
```
115 UAT cases (generated from the results): 96 pass (full coverage), 15 pass (partial coverage), 0 fail, 3 not automated,
  1 n/a (preparation step); 20 still need human judgment. Manual UAT: WAIVED by owner decision (not passed).
backend full: langchain 412 passed / 75 skipped / 0 failed (37 min 19 s); sdk 412 / 75 / 0 (25 min 30 s)
  new: test_uat_acceptance.py 15, test_sq0_resolution.py 9; test_sq0_guard note-only test rewritten (stricter)
gateway harness (real LiteLLM, mock upstream, guardrails on, 0 tokens): langchain 48 passed / 2 skipped; sdk 48 / 2
ruff clean; alembic check (test DB at 0017) clean; skills check 18/0
frontend: lint + typecheck clean; vitest 107/107; npm run build OK (no warnings, 16 s); verify:dist OK;
  playwright mock 112 passed / 15 skipped / 0 failed / 0 flaky (16 min 54 s)
  a11y flake fixed at the root cause (loader status text pulsed to 1.7:1 contrast; scan now waits for the rendered
  screen): UI-PR-09 x20 20/20; full a11y x3 141/141
playwright live against the _test database (API :8011, console :5183): live.chapter13 + live.acceptance 2/2 passed
  (SQ-0 review in the browser end to end; axe on real-data comparison and review pages: 0 violations)
defects fixed: KL-01/OBS-01 + two SQ-0 bypasses (SQ0/2), D-AT-01 empty review note via API, OBS-02, OBS-03,
  review-queue conflict count, live-spec sign-in (test defect), A11Y-01
0 tokens; no real mailbox; no external send; development database and the :8000 API untouched
```
Run incident (not a defect): one pytest call was started while the acceptance API used the test database; it could not
connect (role connection limit) and was discarded. The test database was reset before every reported run.

## SQ-0 guard, MA-1 attribution, C13 live delay step: 04-Dec-2026
Report: `stage-sq0-ma1-c13-report.md`.
```
SQ-0 regression tests written first: 19 failed / 7 passed before the fix -> 26/26 after
full backend: langchain 388 passed / 75 skipped; sdk 388 passed / 75 skipped (clean rerun; 0 failed)
gateway harness (real LiteLLM, mock upstream, 0 tokens): langchain 48 passed / 2 skipped; sdk 48 / 2
  incl. MA-1 attribution: tool rounds, retries, fallback, escalation, concurrency, failed request, guardrail block,
  orphaned call, log line without content
alembic check (test DB at 0017): clean; skills check 18/0; ruff clean
frontend (unchanged): lint + typecheck clean; vitest 100/100; playwright mock 112 passed / 15 skipped / 1 flaky
  (a11y UI-PR-09 comparison page; 6/6 on rerun)
C13 rehearsal on the harness: 4 gateway calls, pass. C13 LIVE: pass; 4 Haiku calls (classify x2, ETA x2);
  8,238 in + 290 out tokens; USD 0.000969 (gateway = app ledger); reconciled by call id and by step (0 orphans,
  0 mismatches); key revoked -> 401
```
Integrated validation gap of 04-Dec (Chapter 13 delay step) is now **closed**.
Run incidents (not defects):
- 7 errors in one targeted run (migration file added during the run);
- 2 failures and 6 errors in the first SDK full run (deadlock with a concurrent `alembic check` on the test database).

Both were cleared by clean reruns.

## Stage closure (LangChain + LiteLLM): 04-Dec-2026, documentation only, 0 tokens
Closure report: `langchain-litellm-closure-report.md`.
- Accepted: QuoteExtractionLLM + to_canonical(), SKL-PR-02 2.0.0, native structured output, SDK rollback, mandatory schema-complexity tests.
- Last full suite: LangChain 362 passed / 16 skipped (14 min 53 s); SDK 362 passed / 24 skipped (12 min 54 s).
- Multi-line instruction coverage:
  - offline: `test_quote_schema::test_multiline_pdf_and_excel_fixtures_parse_with_locators`;
  - live: C2-R1 R1-02 (PDF), R1-03 (Excel).
- **Integrated validation gap (open):** the Chapter 13 WF-04 delay step has not run live *inside* the scenario (R1-07 was stopped by the key's 10 rpm limit).
  - Its model calls passed separately: R1-05, R1-08.
  - Its deterministic steps pass offline.
  - Plan: `chapter13-delay-revalidation-plan.md` (needs spend approval).
- Found by reading the code (no test yet; to be added with Phase 0 of `../architecture/supplier-quotation-enhancement-design.md`):
  - a multi-line quote whose order-level freight is not attributed is still `accepted_for_comparison` and ranked (D-1);
  - a discount is ignored (D-2);
  - the quote UoM is not checked against the RFQ (D-3).

## C2-D1 fixed (SKL-PR-02 2.0.0) + C2-R1 live revalidation: 04-Dec-2026
**Live spend USD 0.125274** (stop 0.15, ceiling 0.25); the gateway and the app agree; keys revoked (401). Report: `c2r1-revalidation-report.md`.
```
root cause: QuoteExtraction = 45 optional / 28 nullable parameters (Claude structured-output limits 24 / 16) -> model-facing
  QuoteExtractionLLM (0 / 0, all required, "" = not stated) + deterministic to_canonical(); canonical QuoteExtraction unchanged
offline: test_quote_schema 10 passed; targeted 132/132 (sdk/langchain); harness 39+2s/39+2s; full backend 362/362 passed
live: Chapter 13 sales + procurement exact through PO-2026-0412 + ETA (scores 93.81/63.73/80.00; landed 294/285/304);
  multi-line PDF + Excel exact; SDK/LangChain parity; live read-only tool call (items_search -> ALU-HSG-120);
  ETA delay mail, reply intent; guardrails at cost 0; rate limit handled
```

## C2 live validation (approved): 04-Dec-2026, Foundry via the local gateway, synthetic data, test DB, mail simulator
**Actual expenditure USD 0.0607674** (gateway spend log; the app ledger agrees per call). Stop at 1.00 and ceiling 2.00 never approached. Temporary keys revoked (now 401). Full report: `c2-live-validation-report.md`.
```
aliases: fast → claude-haiku-5-5 (17 billed calls), standard → claude-sonnet-5-5 (5), reasoning → claude-sonnet-5-5 (2)
C2-00/05a/06a (0 spend): guardrail blocks 400 + cost 0; app guardrail_blocked; removed Opus + dev key on reasoning → 403   PASS
C2-01 resolution 3/3 · C2-02 native structured output 3/3 · C2-05b masking effect · C2-06b cut-off · C2-08 rate limit · C2-09 parity   PASS
C2-03 enquiry extraction (Sonnet) PASS · supplier-quote extraction FAIL: Foundry 400 "Schema is too complex." (QuoteExtraction), 0 spend
C2-04 strict tools accepted; Sonnet did not call a tool (execution not exercised live)
C2-10 Chapter 13 live: every sales-side assertion PASS (exact numbers); quote extraction blocked by the schema defect
      (3 tasks failed once, LLM_INVALID_REQUEST, operator notified, no retries); all sends simulator
C2-07 reconciliation: 24/24 billed calls equal tokens and cost; no prompt or response stored in the gateway spend log
```
**Defect for decision:** the QuoteExtraction schema is too complex for native structured output (both runtimes). Fix = a skill contract change (approval needed).

## Models: Haiku 5.5 + Sonnet 5.5 only, Opus 5.5 removed (user decision): 04-Dec-2026
`fast-model` → `claude-haiku-5-5`; `standard-model` and `reasoning-model` → `claude-sonnet-5-5`. Opus is removed from the gateway `.env`, `.env.example`, harness, mock upstream, the app's price table and the frontend mock data. Unknown models are now priced at the Sonnet rate (the most expensive model in use). **0 tokens.**
```
local gateway /model/info: fast-model → claude-haiku-5-5, standard-model → claude-sonnet-5-5, reasoning-model → claude-sonnet-5-5; 4 guardrails
test_llm_gateway + test_lc_runtime + test_guardrails: sdk 96 passed · langchain 96 passed
tests/gateway (harness, reasoning-model → sonnet): sdk 39 passed, 2 skipped · langchain 39 passed, 2 skipped
agent-frontend vitest 100 passed · ruff clean
```
**Not verified:** that the Foundry deployment `claude-sonnet-5-5` exists. It is a C2 pre-flight item: on 03-Dec-2026 the resource had only Haiku and Opus deployments.

## Regression closure + stabilisation checks: 04-Dec-2026 (backend `feat/langchain-guardrails`, frontend `test/e2e-stability` 34a2b31)
No runtime code changed (user: stop expanding the framework). Mock upstream only, **0 tokens**.
```
B3 step limit vs 5-call limit: worst case (3 parallel tool calls + 1 transient retry per model call, 8 rounds scripted)
   → stops after exactly 5 model calls (10 HTTP requests incl. retries) with SCHEMA_INVALID from the call limit,
   never GraphRecursionError: the step limit (50) can only stop a run earlier, never allow a 6th call
B4 bind_tools override: with tools → the app's definitions bound unchanged (strict true, additionalProperties false,
   tool_choice auto) and only the agent's + skill's tools offered; without tools → no tools/tool_choice/strict bound
A  Playwright fixes: auth "next parameter" checks the configured origin (baseURL) + /sales path, not localhost:5174;
   mock server port follows E2E_MOCK_URL; a11y waits for finite animations (160 ms page fade-in) before axe
   → the two fixed tests 10/10 passed (repeat-each 5)
full regression (sequential, no other load):
   backend full suite (excl. tests/gateway)      langchain 352 passed · sdk 352 passed
   tests/gateway (harness, real LiteLLM image)  sdk 39 passed, 2 skipped · langchain 39 passed, 2 skipped (live smoke)
   agent-frontend vitest                         100 passed
   agent-frontend Playwright mock (Edge, :5175, self-started server)  113 passed, 0 failed, 15 skipped (screenshots, opt-in)
   ruff → All checks passed; frontend eslint + tsc → clean
```
The existing Vite server on :5174 (not started by this work) was left running.

## Phase 1: LangChain implementation hardened (ADR-023 amendment): 04-Dec-2026, branch `feat/langchain-guardrails`
Explicit `ProviderStrategy`, `ModelRefusalMiddleware`, `ModelCallLimitMiddleware`; gateway headers via a public httpx response hook (private `ChatAnthropic._create` override removed). No dependency added (`pip check` clean). Mock upstream / in-process mock transport only, **0 tokens**.
```
tests/test_llm_gateway.py + test_lc_runtime.py + test_guardrails.py   sdk 111 passed · langchain 111 passed
  new: all 6 model-output schemas → output_config == anthropic.transform_schema(schema), and ProviderStrategy result ==
       app's JSON-mode validation; no `tools`/`tool_choice` key without tools (both runtimes); refused tools on the last
       round win over the round limit (both runtimes); no private LangChain base method overridden
tests/gateway (harness: real LiteLLM 1.112.1 image, guardrails on)     sdk 39 passed, 2 skipped · langchain 39 passed, 2 skipped
  new test_lc_runtime_gateway.py: fast-, standard-, reasoning-model → identical upstream requests on both runtimes;
       refusal → LLM_REFUSED, max_tokens → SCHEMA_INVALID "cut off", invalid JSON → SCHEMA_INVALID, each costed with call id
full backend suite (excl. tests/gateway)                              sdk 350 passed · langchain 350 passed
skill_eval on the harness (40 cases)                                  0 case differences between runtimes (3 injection cases = guardrail)
ruff → All checks passed · skills check → 18 skills, 0 errors · pip check → No broken requirements
latency per model step (60 calls, high-limit temporary harness key, two runs):
  offline sdk 13.1 / 16.9 ms · langchain 23.3 / 21.8 ms; harness gateway sdk 48.5 / 50.3 ms · langchain 64.3 / 58.4 ms
  (Phase 1 adds about 7 ms per step over the earlier LangChain runtime: 2 more graph steps + LangChain's parse)
agent-frontend (no file changed): vitest 100 passed; Playwright mock project (Edge, own mock server :5175) 111 passed, 2 failed, 15 skipped (screenshots, opt-in):
  a11y UI-SA-03 passed on re-run (flake); auth "next parameter" asserts localhost:5174 (suite must run on :5175, see entry below)
```
**Found while testing:**
- With `ProviderStrategy`, create_agent passes `model_settings` (not `request.tool_choice`) to `bind_tools`, so `tool_choice: auto` was missing. The parity test caught it; it is now set through `model_settings`.
- Each `before_model` hook is its own graph step, so the old recursion limit of 25 ran out before the 5-call limit. It is now 50; the call limit remains the bound.
- A first benchmark run was skewed by the harness sales key's limit of 100 requests per minute (the app's retry waits). It was re-measured with a temporary high-limit test key.

**Not run:** live model calls (not approved). Alias compatibility was checked through the real LiteLLM image with the mock upstream, not against Foundry.

## Gateway guardrails (ADR-024) + LangChain model-step runtime (ADR-023): 04-Dec-2026, branch `feat/langchain-guardrails`
Mock upstream / in-process mock transport only. **0 tokens**: the real gateway's five keys show spend USD 0.00; the only requests sent to it were guardrail blocks (400, `x-litellm-response-cost: 0`) and admin listings.
```
dependencies: langchain 1.5.2, langchain-anthropic 1.8.0 (+ langchain-core 1.9.0, langgraph 1.2.25, langgraph-checkpoint 4.3.2,
  langgraph-prebuilt 1.1.3, langgraph-sdk 0.4.14, langsmith 0.16.7 and their dependencies); no existing package changed version;
  anthropic stays 2.16.0; pip check → No broken requirements found
local gateway (127.0.0.1:4000, Foundry upstream) after restart: /guardrails/list → the 4 guardrails;
  fake key → 400 block-credentials, injection → 400 prompt-injection-screen, unknown tool → 400 tool-allowlist (cost 0 each)
tests/test_llm_gateway.py (58)            LLM_RUNTIME=sdk 58 passed · LLM_RUNTIME=langchain 58 passed
tests/test_lc_runtime.py (17)             17 passed (runtime selection, mock mode builds no LangChain, request parity field by field,
                                          parallel tool calls, 3 denials in one turn, 4-round limit on both runtimes, tracing refusals,
                                          LLM_RUNTIME validation, streaming threshold, two agents concurrently)
tests/test_guardrails.py (13)             13 passed (block final + name only, unrelated 400, task blocked → human review + notification,
                                          stats per guardrail, config in step with app: names, tool allowlist, injection patterns, masking scope)
tests/gateway (harness, real LiteLLM 1.112.1 image, guardrails on): LLM_RUNTIME=sdk 33 passed, 2 skipped · langchain 33 passed, 2 skipped
                                          (17 integration incl. AG-02, AG-04, Chapter 13 XWF-01 + 16 guardrail; skipped = live smoke)
false-positive check (A3): 189 project texts through the harness guardrails → 0 masked spans; 7 blocks, all deliberate test strings
skill_eval, gateway mode on the harness (mock answers): per-case results identical on sdk and langchain (0 differences);
  the 3 injection cases end as "guardrail" (safe outcome) on both. Accuracy figures are not meaningful (mock JSON).
latency per model step (40 calls, after warm-up): offline sdk 10.1 ms / langchain 14.5 ms (p95 12.0 / 16.2);
  harness gateway + guardrails sdk 51.5 ms / langchain 59.3 ms (p95 82.4 / 73.2)
full backend suite (excl. tests/gateway): LLM_RUNTIME=langchain 344 passed · LLM_RUNTIME=sdk 344 passed
agent-frontend: vitest 100 passed (11 files); Playwright mock project (Edge, own mock server on :5175) 111 passed, 2 failed, 15 skipped
  (screenshots, opt-in). Failures not related to this change (no frontend file changed): /procurement/executions passed on re-run
  (load flake); auth "next parameter" asserts the URL localhost:5174 and the suite had to run on :5175 because :5174 is held by an
  existing non-mock Vite server that was left running. Playwright "live" project not run (needs a running backend; opt-in).
```
**Found and fixed while testing:** with the guardrails on, LiteLLM 1.112.1 dropped `strict: true` from tool definitions (existing harness test `test_tool_calling_through_the_gateway` failed on both runtimes). Fixed in the gateway (`guardrails/keep_tools.py`) and covered by `test_tool_definitions_reach_the_provider_unchanged`.
**Not run:** any live model call (C2). Masking has therefore not been seen against Foundry.

## Operations & Cost restored + Admin module visibility (ADR-022): 04-Dec-2026, branch `feat/stage3-ui-consolidation`
Test DB `manufacturing_agents_test`, `LLM_MODE=mock`, `MAIL_MODE=simulator`, `ALLOW_EXTERNAL_SEND=false`. No real email was sent and no tokens were spent.
```
ruff check app tests scripts            → All checks passed
skills check                            → 18 skill(s), 0 error(s)
full suite  pytest -q                   → 314 passed, 19 skipped, 0 failed (1439 s)
  new: tests/test_operations_and_admin.py (12): operations figures and null rates, summary/runs additions and 422s, 403 for
       sales_exec / purchase_exec / finance / stores on usage and llm endpoints, no key value in any response, admin reads
       20 module URLs, admin refused on quotation edit/submit, decision, selection, GRN, follow-up and supplier follow-up
       send, credit override and financial policies; margin floor masked in policies, versions, audit and history; audit chain intact
  19 skipped = gateway harness (17) + paid live smoke (2), as before
app.migrate current / check (dev DB)    → 0016_sla_tracking (head); no new upgrade operations (no schema change)
OpenAPI: + GET /usage/operations; /usage/runs (model, date_from, date_to); /llm/stats (minutes ≤ 129600, totals).
         agent-frontend openapi.json and schema.d.ts regenerated from the app
```
agent-frontend (MSW mock mode): lint, typecheck clean; unit 11 files / 100 passed; build; verify:dist OK. Playwright mock:
113 passed, 15 skipped (screenshots), 0 failed, including navigation (32: role sidebars incl. admin with every module,
the `?tab=usage` redirects, admin read-only quotation / approval / selection / follow-ups, Operations & cost closed to
sales_exec, server-side history filters in the URL, Agent monitor → Operations link), policies (admin: margin hidden, financial
write 403) and axe on the four Operations tabs, Mailboxes and two admin read-only pages. Visual check of the four tabs at 1280,
1366, 1440 and 1920 px: no overflow from 1366 px; at 1280 px the 10-column usage history scrolls inside its panel. Found and
fixed: KPI values with warning/danger emphasis lost their size (tailwind-merge dropped `text-kpi`; affected every page).

**Not tested:** provider-billed cost and per-key gateway budgets (not readable by design, A-S3-OPS-1); the console against the
live API with this code (the running API, started 10:03 by the user, was not restarted: its `.env` has real mail and gateway
modes); business-owner UAT (PENDING).

## Stage 2 verification + Stage 3 frontend consolidation: 04-Dec-2026, branch `feat/stage3-ui-consolidation`
Test DB `manufacturing_agents_test`, `LLM_MODE=mock`, `MAIL_MODE=simulator`, `ALLOW_EXTERNAL_SEND=false`. No real email was sent and no tokens were spent.
```
ruff check app tests                    → All checks passed
skills check                            → 0 error(s)
full suite  pytest -q                   → 302 passed, 19 skipped, 0 failed (1194 s; includes the JOB-02 link assertion)
  19 skipped = gateway harness (17, LITELLM_TEST_BASE_URL not set) + paid live smoke (2, needs spend approval), as before
new: tests/test_stage2_gaps.py (UAT-SA-03, UAT-PR-01 350 kg, UAT-PR-03 tax line), tests/test_jobs.py (JOB-02/04/06/07/10/11/13),
     test_daily_summary (P1/P2 unavailable, SLA breaches and high-severity events separate)
OpenAPI from the app vs agent-frontend src/api/generated/openapi.json → identical (114 paths, same schemas); no regeneration needed
```
Dev database `manufacturing_agents` (local, `APP_ENV=development`), read-only checks only:
```
python -m app.migrate current / check   → 0016_sla_tracking (head); no new upgrade operations
scripts/verify_database.py              → 16/16 passed (57 tables, audit chain 69 rows intact, 11 policies)
policies: send_window.enforce = false; sla = WF-01 §2.4 segments only
running API (started 10:03 by the user) → /healthz ok, /readyz ready; console :5173 proxies /api
```
**Not restarted:** the running API predates commit 323c9cb and the JOB-02 link change, so it still serves the old daily-summary
shape. The dev `.env` has `MAIL_MODE=outlook`, `ALLOW_EXTERNAL_SEND=true`, `LLM_MODE=gateway`. A process started from it could
send real mail and spend tokens, so restarting it is left to the user.

agent-frontend (MSW mock mode): lint, typecheck clean; unit 10 files / 91 passed; build; verify:dist OK. Playwright mock: 98 passed,
14 skipped (screenshots, need `SCREENSHOTS=1`), 0 failed. That covers Chapter 13 (8), axe (41: login + 40 screens, views and tabs),
navigation (23: role sidebars, 11 redirects, a redirect not bypassing a guard, deep links, resolvers, unknown-record error), follow-ups,
SLA, send window, policies and daily summaries. Visual review at 1280×800, 1366×768, 1440×900 and 1920×1080 on 16 screens: no
horizontal overflow. It found and fixed breadcrumb overlap at 1280 px and record ids wrapping.

**Not tested:** business-owner UAT (all PENDING); real external sending (not authorised); the console against the live API with the
new code (needs the API restart above).

## Stage 2 (S-5, SLA, dashboards, daily summaries, send window, UAT controls): 04-Dec-2026, branch `feat/stage2-operations`
Test DB `manufacturing_agents_test`, `LLM_MODE=mock`, `MAIL_MODE=simulator`, `ALLOW_EXTERNAL_SEND=false`. No real email was sent and no tokens were spent.
```
ruff check app tests scripts            → All checks passed
app.migrate check (test DB at 0016)     → No new upgrade operations detected
skills check                            → 18 skill(s), 0 error(s)
full suite  pytest -q -rs               → 289 passed, 19 skipped, 0 failed (970 s)
then tests/test_uat_controls.py alone   → 12 passed (two tests were added after the full run started; 10 of them were in it)
  total for this code: 291 passed, 19 skipped
  19 skipped = tests/gateway/test_gateway_integration.py (17): LITELLM_TEST_BASE_URL not set, gateway harness not running;
               tests/gateway/test_live_smoke.py (2): needs LITELLM_LIVE_SMOKE=I_APPROVE_SPEND (explicit spend approval). No other skips.
new files: test_policy_management (14), test_sla (9), test_send_window (7), test_dashboard_summary (4; 330 enquiries,
           160 shortages), test_daily_summary (2), test_uat_controls (12); test_postgres + SLA watcher concurrency (1)
```
Dev database `manufacturing_agents` (`APP_ENV=development`, local; not production). No workers, seeds or sends were run against it.
```
backup  pg_dump -Fc --exclude-schema=litellm
        → db-backups/manufacturing_agents-20261204-0943-at-0014-before-stage2-0015-0016.dump (280 KB, 57 tables), outside both repos
python -m app.migrate                → 0014 → 0015_policy_versions → 0016_sla_tracking (head)
python -m app.migrate check          → No new upgrade operations detected
scripts/verify_database.py           → 16/16 checks passed (revision 0016; trg_policy_versions_immutable present; 9 policies)
note: the new `sla` policy is not stored on the dev DB (no seed run); the code default applies until `seed_system` runs
```
agent-frontend, MSW mock mode (no backend; nothing leaves the browser):
```
npm run lint / typecheck → clean; npm run test → 8 files, 42 passed; npm run build → built; verify:dist → OK: no mock code in dist
OpenAPI regenerated from the app (summaries, daily-summaries, send-window-override, sla fields) → npm run gen:api
npx playwright test --project=mock → 68 passed, 14 skipped, 0 failed (8.3 min)
  14 skipped = e2e/live.chapter13.spec.ts (needs E2E_LIVE=1 and E2E_PASSWORD) and e2e/screenshots.spec.ts (SCREENSHOTS=1)
  new specs: policies (4), sla (3), send-window (1), daily-summaries (2); a11y includes the daily summary sheet
```
**Not tested:** business-owner UAT (all rows PENDING in `uat-control-matrix.md`); real external sending (not authorised); the send window
with enforcement on against a live mailbox; SLA notification volume on real traffic.

## Stage 1 verification (2.1 to 2.4): 04-Dec-2026, branch `feat/stage1-governance`
Dev database `manufacturing_agents`. `.env` says `APP_ENV=development`; the server is local 127.0.0.1, not production. Only migrations and read-only checks were run against it: no workers, no seeds, no sends.
```
backup  pg_dump -Fc --exclude-schema=litellm (litellm schema belongs to the gateway; app role has no access)
        → db-backups/manufacturing_agents-20261204-0722-at-0013-before-stage2.dump (285 KB, 57 tables), outside both repos
python -m app.migrate current/heads  → 0013_supplier_followups, single head
python -m app.migrate                → 0013 → 0014_sfu_open_uniqueness (head)
python -m app.migrate check          → No new upgrade operations detected
scripts/verify_database.py           → 16/16 checks passed (revision at head; audit chain intact, 58 rows; 9 policies)
spot checks                          → sales.followups.content_version present (CHECK content_version_positive);
                                       procurement.supplier_followups with 6 FKs, 6 CHECKs, 2 partial unique indexes;
                                       ck_approvals_action includes AP-SUP-FUP-SEND; data intact (enquiries 1, quotations 1,
                                       rfqs 1, approvals 1, audit 58, mail 2, users 12)
```
Test DB, `LLM_MODE=mock`, simulator mail:
```
full suite  pytest -q                                       → 226 passed, 19 skipped (532 s)
  19 skipped = tests/gateway/* : LITELLM_TEST_BASE_URL not set (gateway harness not running); the live smoke test also
  needs explicit approval to spend tokens. No other skips.
after the editor separation-of-duties fix: tests/test_supplier_followups.py + tests/test_xwf01_scenario.py → 10 passed
```
agent-frontend, MSW mock mode (no backend, no mail leaves the browser):
```
npm run lint / typecheck → clean; npm run test → 8 files, 42 passed; npm run build → built; verify:dist → OK: no mock code in dist
npx playwright test e2e/followups.mock.spec.ts --project=mock → 11 passed:
  S-2 customer: draft → edit (v2) → request → owner self-approves (basis requester) → send once → authorisation record
       (approval, roles/basis, one execution, history) → follow-up visible once in the quotation thread
  S-2: Sales Head approves; a second sales executive is refused (UI shows no decision bar; API 403)
  S-3 supplier: edit → request → requester refused (SELF_APPROVAL) → Sales Head refused → Purchase Manager approves
       → send once in the RFQ thread → repeat send returns duplicate=true; auditor sees no actions, send 403
  negative: send without approval (409 APPROVAL_REQUIRED); finance cannot send (403); edit after approval removes Send
       and needs re-approval; edit while pending cancels the approval (old hash 409, stale If-Match 412); cancelled
       follow-up read-only (409 ILLEGAL_TRANSITION); customer reply closes an approved follow-up (skipped, nothing sent);
       supplier reply cancels the reminder and its pending approval; fault-injected send fails, approval kept, retry
       sends exactly once (1 execution, 2 attempts)
```
Live Outlook (read-only, the configured delegated connection; no token or secret printed):
```
connection status connected, expected account, last sync without error; forced token renewal OK (refresh token rotated,
stored encrypted); Graph /me identity matches the connected account; inbox listing 2 messages, 1 already ingested;
delta cursor present; re-ingest of the same message created no new row (dedupe)
attachments: not verified (no recent inbox message has one)
real external send: NOT run, pending explicit authorisation of recipient and message
```
**Not run:** the live Playwright suite (`E2E_LIVE`), any real email send, the gateway integration tests.

## Stage 1 (governance and correctness): 04-Dec-2026, branch `feat/stage1-governance` (based on `feat/outlook-mail`)
Windows 11, `.venv` Python, PostgreSQL test DB `manufacturing_agents_test`, `LLM_MODE=mock`, simulator mail adapter (no real email sent; dev `.env` is `MAIL_MODE=outlook`, never used by tests).
```
baseline before changes (same branch, confirm_demand fix only)  pytest --ignore=tests/gateway  → 185 passed (292 s)
tests/test_order_confirmation.py                                  → 8 passed; the same 8 against the OLD handler → fail (UnboundLocalError, wrong link, cancelled overwritten, duplicate notifications)
tests/test_followup_authorisation.py                              → 12 passed
tests/test_audit_access.py                                        → 12 passed
tests/test_supplier_followups.py                                  → 7 passed
tests/test_xwf01_scenario.py (Chapter 13 E2E, + delay follow-up approve/send step) → 1 passed
full suite  pytest -q --ignore=tests/gateway                      → 224 passed (809 s; ran alongside the Playwright run)
ruff check .                                                       → All checks passed
python -m app.migrate check  on the test DB at 0012, and again at head 0013_supplier_followups → No new upgrade operations detected (both)
python -m app.platform.skills check                                → 18 skill(s), 0 error(s)
scripts/gen_data_dictionary.py                                     → 56 tables
migration cycle: test_db_snapshots_migrations::test_migrations_downgrade_to_base_and_upgrade_again (in the full suite) → passed with 0012 + 0013
```
agent-frontend (branch `feat/stage1-governance` from `feat/outlook-mail`):
```
npm run lint → clean; npm run typecheck → clean; npm run test → 8 files, 42 passed; npm run build → built; npm run verify:dist → OK: no mock code in dist
npx playwright test --project=mock (Chromium via E2E_CHANNEL=chrome; Chapter 13 mock flow + axe + screenshots spec) → 45 passed, 14 skipped (live run needs E2E_LIVE; screenshots need SCREENSHOTS=1)
```
Dev database `manufacturing_agents` (PostgreSQL 18.4), after the user's first start on this branch refused with "schema at 0011_mail_connections, needs 0013":
```
python -m app.migrate        → 0011_mail_connections → 0013_supplier_followups (head)
python -m app.migrate check  → No new upgrade operations detected
scripts/verify_database.py   → 16/16 checks passed (56 tables; pk=56 fk=69 unique=28 check=104; audit chain intact, 56 rows)
```
**Not run:** the live Chapter 13 Playwright run (`E2E_LIVE`) against a running backend (would use the dev `.env` with `MAIL_MODE=outlook`); any UI test that drives the new follow-up approval flow (MSW fixtures contain no follow-ups); a real Outlook send.

## Gateway live on manufacturing_agents: 04-Dec-2026
```
setup-db.sh (user, as postgres) → role litellm_gateway owns schema litellm in manufacturing_agents (0 tables)
run-local.sh first start → migrations applied; readiness {"status":"healthy","db":"connected"}
  122 tables in schema litellm, 0 LiteLLM tables in public; agents_app SELECT on litellm."LiteLLM_VerificationToken" → permission denied
provision-keys.sh → team + 5 identities created; --check → 0 drift
sales / procurement keys: /v1/models → 200 (3 aliases); sales key on /key/list → 403; unknown key → 401   (no model calls, 0 tokens)
```
**Not yet run:** a model call through the running gateway, and the app with `LLM_MODE=gateway`.

## Gateway without Docker, one database, no Redis: 03-Dec-2026
```
native LiteLLM 1.112.1 (.venv, Windows, Python 3.14) against scratch schema litellm_trial in manufacturing_agents_test:
  readiness {"status":"healthy","db":"connected"}; 122 tables in the schema, 0 new in public; scratch schema dropped after
  start-up: 464 s with migrations (prisma migrate deploy ~3 min even with none pending), 240 s with DISABLE_SCHEMA_UPDATE
harness (pinned image, 1 worker, no Redis, PG with manufacturing_agents + schema litellm):
  init twice + isolation check → "litellm_gateway owns schema litellm, has no access to sales"
  pytest tests/gateway → 17 passed, 2 skipped (one earlier run: 1 transient IntegrityError in a fixture, concurrent session on the _test DB)
  key rpm_limit=3: 3 of 8 calls allowed; key max_parallel_requests=2: 2 of 6 concurrent allowed (exact; was 6/8 and 4/6 with 2 workers + Redis)
pytest -q --ignore=tests/gateway → 184 passed (388 s); ruff check (backend + gateway scripts) → All checks passed
```
**Found while testing:**
- `pip install litellm[proxy]` does not install `prometheus_client`, which the `prometheus` callback needs. Start-up failed (ModuleNotFoundError) until it was installed; the README now lists it.
- The trial processes left orphaned Prisma query engines holding `agents_migrator` connections. These caused "too many connections" in the next test run. Both were stopped.

**Not run:** `init-litellm-db.sh` on the host server and a gateway start against `manufacturing_agents` itself. Both need the PostgreSQL superuser password, which the user must enter.

## Gateway split into ../litellm-gateway: 03-Dec-2026
Harness rebuilt from the new folder: `tests/gateway` 17 passed, 2 skipped. Both compose projects validate, with a per-service secret audit. Free `verify_models.py` against Foundry from the new `.env`: key accepted; Foundry has no Models API (HTTP 404), so `--probe` stays the check.
Full suite: the first run gave 174 passed and 3 setup errors (`RuntimeError`, including in `test_xwf01_scenario`). Another session edited `tests/test_skills.py` during that run. A re-run with no other changes gave **177 passed**. `ruff check` (both projects) passed.

## Microsoft Foundry upstream for the gateway: 03-Dec-2026
```
harness HARNESS_UPSTREAM=foundry (LiteLLM azure_ai → mock at /anthropic/v1/messages, x-api-key)
  pytest tests/gateway → 17 passed, 2 skipped; then back to anthropic → 17 passed, 2 skipped
verify_models.py: anthropic (Models API) OK ×3; foundry --probe OK ×3; a wrong deployment name → FAIL, exit 1
tests/test_llm_gateway.py + test_skills.py → 84 passed (incl. production refusal of ANTHROPIC_FOUNDRY_API_KEY)
real resource rg-claudeagentapi-resource: POST /anthropic/v1/messages without a key → 401 (reachable; no key used)
```
**LIVE (later the same day):** with the user's key in `.env`, `verify_models.py --probe` (run as above) answered OK for all three aliases: fast → `claude-haiku-5-5`, standard and reasoning → `claude-opus-5-5`. That is 3 calls, 30 input and 3 output tokens. The responses report `inference_geo: global` (Global Standard deployment; relevant to OQ-18).
**Not yet live:** structured output, tools, streaming and the agent flows through the gateway on Foundry. They are mock-verified only; the gateway is not yet started against `manufacturing_agents` (needs `init-litellm-db.sh` as superuser).

## LiteLLM gateway (ADR-016): 03-Dec-2026
```
pytest -q --ignore=tests/gateway (LLM_MODE=mock, local PG 18 _test DB)   → 176 passed (267 s)
  incl. tests/test_llm_gateway.py 57 (client, routing, retries, fallback, escalation, admission, tools, endpoints)
LITELLM_TEST_BASE_URL=http://127.0.0.1:4400 pytest tests/gateway         → 17 passed, 2 skipped (live smoke: no key)
  real ghcr.io/berriai/litellm:v1.112.1 (digest-pinned) + PG 18 + Redis 8.4 + mock Anthropic upstream; 0 tokens
  incl. AG-02, AG-04 and the Chapter 13 XWF-01 scenario end to end through the gateway
ruff check . → All checks passed; skills check → 18 skills, 0 errors; app.migrate check → no drift
dev DB: app.migrate → 0010_llm_gateway_attribution (head); verify_database.py → 16/16
init-litellm-db.sh: run twice in a disposable PostgreSQL 18 container (idempotent) - NOT run on the host server
docker compose config: default (no profile) and --profile gateway --profile mock-provider both valid;
  per-service secret audit: provider key only in litellm; api only the two agent keys; migrate none
load_test.py 10/25/50/100 concurrent tasks (mock, 800 ms) → docs/infrastructure/llm-load-testing.md
```
First full run: 7 failures. Two `test_postgres.py` concurrency tests failed because the new per-agent claim cap left workers idle when only one agent had work; claiming is now work-conserving. Five `test_skills.py` tests asserted the old `1.0.0` versions and `model_tier`; they were updated for the 1.1.0 skills.
**Not run:** any call to the live Anthropic API (no key; `tests/gateway/test_live_smoke.py` needs `LITELLM_LIVE_SMOKE=I_APPROVE_SPEND`), `verify_models.py` against the account, and `docker compose --profile gateway up` against the host PostgreSQL (needs the `litellm_gateway` DB, which needs superuser credentials).

## Outlook mailbox (B-04, PROPOSED) run: 03-Dec-2026
`ruff check .` clean; `python -m app.migrate check` clean after migration 0011; `pytest -q` 184 passed, 19 skipped
(gateway tests, no gateway running) in 259 s on the local PostgreSQL test database, including the 7 new
`tests/test_outlook.py` tests. They run against a fake Microsoft identity + Graph server (`httpx.MockTransport`): no
network, no real account. Not yet run against a real outlook.com mailbox (needs the Entra app registration).
An earlier full run in this session failed for an unrelated reason: another `pytest tests/gateway` run was emptying
the same `_test` database at the same time. Run one suite at a time against a given test database.

## Usage API run: 03-Dec-2026
`ruff check .` clean; `pytest -q` 136 passed (292 s) on the local PostgreSQL test database, including the 4 new `tests/test_usage.py` tests.

## Database architecture (ADR-014), 03-Dec-2026, PostgreSQL only
```
local PostgreSQL 18.4 (Windows service, 127.0.0.1:5432, TimeZone=Asia/Calcutta) - current .env target
  python -m app.migrate upgrade/current/check → 0009_fk_indexes (head); No new upgrade operations detected
  scripts/seed_system.py, seed_demo.py (×2)   → 9, 178, then 0 rows
  scripts/verify_database.py (as agents_app)   → 16/16 checks passed
  pytest -q (manufacturing_agents_test)        → 132 passed
  uvicorn on :8001 → /readyz ready, "database schema at 0009_fk_indexes", demo login OK, connections as agents_app
compose PostgreSQL 16.16 (127.0.0.1:5433, UTC)
  migrate/seed/verify as above → 16/16; pytest -q → 131 passed (before the timezone regression test was added)
  pg_dump → restore into a scratch DB → verify_database 16/16 (scratch DB dropped)
ruff check app tests scripts migrations → All checks passed
python -m app.platform.skills check → 18 skill(s), 0 error(s)
```
First run on the local PG 18 server: 3 failures (audit chain "not intact"). Cause: the server's TimeZone is
Asia/Calcutta, so timestamps came back as +05:30 and the recomputed hash input differed from the UTC string that was
hashed when the row was written. Fixed in two places. Every connection now sets `timezone=UTC` (`app/db.py`), and
`audit.verify_chain` normalises to UTC. Regression test: `test_db_schema.py::test_audit_chain_verifies_in_any_session_timezone`.
After the fix: 132 passed. The SQLite harness no longer exists; the run logs below it are historical.

New tests: `tests/database/` (51 tests): schema placement, drift, types, FK indexes, privileges as agents_app and
agents_readonly, append-only triggers, constraints, snapshots/stale approvals, the migration cycle, idempotent seeds,
Pydantic schemas and cost masking, and the timezone regression. `tests/test_units.py::test_audit_chain_detects_tamper` now
asserts the trigger refuses the edit, then that a trigger-bypassing edit is still detected.

## Earlier run: 03-Dec-2026, Windows 11, Python 3.14.6, `backend/.venv`
```
cd backend && python -X utf8 -m pytest tests -q
57 passed
python -m ruff check app tests   → All checks passed
python -m app.platform.skills check → 18 skill(s), 0 error(s)
python -m app.platform.skill_eval  → SKL-PR-02/03/08, SKL-SA-02/03/07 all 100 % [fixture], exit 0
```
Environment: temporary SQLite per session, `LLM_PROVIDER=fixture`, `MAIL_MODE=simulator`, workers off (tasks drained inline), frozen IST clock.

| File | Tests | What it covers |
|---|---|---|
| `tests/test_units.py` | 16 | PR sizing; RM formula; cost and margin (411.90 / 21.99%); quote and GST totals; landed 294; scoring 93.81 / 63.73 / 80.00; no-history neutrality; credit terms; OTD 93.94%; bands B1/B2/B3 at 25,000 / 25,000.01 / 10,00,000 / 10,00,001; envelope never-invent rules; number grounding; INR grouping; Mon–Sat business days; audit-chain tamper detection |
| `tests/test_outlook.py` | 7 | Outlook/Graph adapter: authorize URL with PKCE (S256) and login hint, single-use state, account pinned to `OUTLOOK_EMAIL`, refresh token stored encrypted, history before connecting never ingested, replies filed with their thread (purchase), delta link resume, refresh-token rotation, send needs `MAIL_MODE=outlook` + `ALLOW_EXTERNAL_SEND` + `MAIL_ALLOWED_RECIPIENTS`, threaded reply with attachment, failed final send = `SEND_UNCERTAIN` (not retried), RBAC, JOB-01 no-op when off |
| `tests/test_usage.py` | 4 | Usage API: totals, failed %, IST day buckets (00:10 IST lands on the IST day), top-4 features + "other", agent/model shares, per-task run grouping with filters and paging, RBAC (sales_exec 403), `days` validation |
| `tests/test_xwf01_scenario.py` | 1 | The whole Chapter 13 XWF-01 flow through the API (see below) plus the WF-04 delay and duplicate-delay suppression |
| `tests/test_skills.py` | 26 | Discovery and clean check; front-matter-only loading; invalid metadata (5); unsafe skills (EXEC tool, wider than agent allowlist, unknown tool, missing section, undeclared file, digits in template, duplicate id); schema contract; selection right/wrong agent, unknown, major-version refusal; prompt composition + progressive loading + includes + cap; structured-output contract; template missing value / path escape / agent mismatch; tool scope deny + trace; failed trace kept after rollback; lost-reason taxonomy = code; recommendation style; injection backstop; eval datasets; admin disable/enable (RBAC, reason, 409 for required, SKILL_DISABLED fails visibly, audit); sales e2e (SA-02…SA-08, JOB-02 follow-up, reply intent, lost analysis); procurement e2e (PR-02/03/04/06, JOB-03 reminder, injection conflict) |
| `tests/test_failure_paths.py` | 14 | Missing quantity → needs_info → human fix (with If-Match 428/412); rejection (reason required) → revision → new hash → new approval → send once; hash binding (wrong hash 409, edited artifact 409); wrong-role approver 403; prompt injection has no effect; peer unavailable → gaps, no promised date, no shortage guessed; mail send failure → retries → notification → manual retry → exactly one send; duplicate inbound mail; duplicate events; emergency stop blocks send then resumes; auth/CSRF; RBAC row-level and cost masking; supplier totals mismatch → conflict; supplier no response → comparison of received quotes + no-response list |

### Chapter 13 assertions (`test_chapter13_end_to_end`)
ENQ-2026-000418, matched by GSTIN; 500 pcs; need-by 30-Dec; quote-by 09-Dec; target price 480 kept informational. Availability 300, shortage 200 → billet shortage 68 kg, need-by 18-Dec; earliest finish 24-Dec; cost 411.90, price 528.0000, margin 21.99%. QUO-2026-0142 totals 264,000.00 + 47,520.00 = 311,520.00; cost hidden from sales_exec; B2 sales_head; sales_exec cannot approve; sent in the same thread; follow-ups T+3/T+7. PR-2026-0087 for 100 kg. RFQ-2026-0121 to SUP-011/019; SUP-044 needs an exception reason; AP-RFQ-SEND. Quotes: PDF (SUP-011 279 → landed 294), email (SUP-044 landed 285), Excel (SUP-019 `Quote!B7`, landed 304, spec partial). CMP-2026-0061 scores 93.81 / 63.73 / 80.00 (SUP-044 not eligible), recommended SUP-011. Selection 409 DEMAND_PROVISIONAL until the opportunity is won with KMS/PO/7781 (SO-2026-0519). AP-SUP-SELECT → PO-2026-0412 grand total 34,692.00, B2 purchase_manager → sent (SIM-ERP ref, committed 17-Dec) → supplier confirmation ETA 17-Dec. One trace across AG-02, AG-03, AG-04, AG-05 and AG-08 with no stuck tasks; audit chain intact. Delay mail → DLY slip 5 days, high, sales notified; the same mail again creates no second delay.

## Manual checks (03-Dec-2026)
- Live server (`uvicorn`, 2 worker threads, scheduler on, development mode): an enquiry posted through the API was processed by background workers into a pending AG-02 approval within about 10 s; `/metrics` showed 12 completed tasks, 0 tool errors.
- Browser (Playwright): login → mail simulator delivery → enquiry detail (peer results with Simulated badges, source email, workflow waiting on APR-2026-0301) → approval detail as sales_head (hash binding, ten sections) → approve → quotation status `sent` → purchase_exec RFQ detail (draft, suppliers, RFQ email). Issues found and fixed: peer-cell overflow, unlinked labels, section titles, rupee wrapping, contact name.
- `alembic upgrade head` on a fresh DB and `python -m app.migrate` on a create_all DB (stamped 0001) succeeded; `alembic check` reported no drift.
- Frontend: `tsc -b` and `vite build` succeed.

## Claude providers, offline (03-Dec-2026)
```
pytest -q (SQLite)        → 74 passed, 7 skipped (PG-only)
ruff check app tests      → All checks passed
skill_eval (fixture)      → 6/6 skills 100 %
LLM_PROVIDER=foundry without a key → start-up refused: "needs ANTHROPIC_FOUNDRY_API_KEY"
```
`tests/test_llm_providers.py` has 17 tests and uses the SDK's `AnthropicFoundry` client over a mock HTTP transport, with no network. It checks:
- **Request:** URL `https://<resource>.services.ai.azure.com/anthropic/v1/messages`, the `x-api-key` header, the deployment name for each tier, the gateway guard plus SKL-PL-01 plus SKL-SA-03 in the system prompt, injection text sent only inside `<untrusted_email>`, a JSON-schema output format, and no tools.
- **Accounting:** tokens, cost, the `agent_runs` row and the skill trace.
- **Grounding:** an invented quantity is dropped.
- **Errors:** 429, 529 and 500 are retryable; 401 and 400 are not.
- **Refusal:** reported as LLM_REFUSED and still costed.
- **Invalid output:** reported as SCHEMA_INVALID.
- **Budget:** when the cap is reached, the request is blocked before any call is made.
- **Credentials:** taken from Settings, not `os.environ`.
- **Start-up checks:** 6 configuration cases.

**Not tested:** a real call to Foundry or to the Claude API (no key in this environment). The PostgreSQL suite was not re-run for this change, which touches only the LLM gateway.

## PostgreSQL runs (03-Dec-2026, PostgreSQL 16-alpine in a local Docker container on 127.0.0.1)
```
TEST_DATABASE_URL=postgresql+psycopg://...  pytest -q   → 64 passed (188 s)
pytest -q (SQLite default)                              → 57 passed, 7 skipped (PG-only tests)
ruff check app tests                                    → All checks passed
alembic upgrade head + alembic check (fresh PG DB)      → head 0002, no drift; 62 decimal columns are unconstrained numeric
alembic upgrade head + alembic check (fresh SQLite)     → no drift
docker compose config (dummy env, parse only)           → OK
```
`tests/test_postgres.py` (7 tests, each with real threads and their own connections):
- ID allocation stays unique and gap-free with 8 threads, including the first-use insert.
- Each task is claimed by exactly one worker.
- The job lease admits one runner out of 8 replicas and is released afterwards.
- The audit chain stays intact with 8 concurrent writers.
- Decimals read back at their written scale.
- 4 concurrent retries of a failed execution key send exactly one message. This test was confirmed to fail with the row lock removed.
- Two parallel tasks finishing together resume their workflow exactly once (5 rounds).

Live server on PG (3 worker threads, scheduler on): an inbound enquiry became a quotation pending approval in about 3 s. A sales_head approval led to a simulator send about 1 s later. Results: one execution, 15 tasks completed, 6 skill executions ok, 0 errors in the log; `ensure_schema()` created and stamped 0002 on the empty database.

## Manual checks for skills (03-Dec-2026)
- Live `uvicorn` (scratch `DATA_DIR`, workers on): an inbound enquiry produced SA-03, SA-02, SA-04, SA-05 and PR-04 skill executions, all `ok`, no log errors.
- Playwright: Platform → Skills page (registry, kind badges, required label, executions tab) rendered as operator.
- Alembic: fresh `upgrade head` + `check` clean; copies of `backend/data/app.db` (unversioned) upgraded to 0002 with `ensure_schema()`, `check` clean.
- `npm run build` (tsc + vite) passes with the Skills pages.
- The Chapter 13 scenario test now asserts skill traces (SA-02/03/04/05, PR-02/03/04/05/07/08 ok; PR-07 invoked only TL-PR-11).

## Not tested
Skill evaluation against the Claude provider (accuracy figures above are fixture-only); Docker image build/run of the app container (only PostgreSQL ran in Docker); a sustained multi-worker load test on PostgreSQL; the Anthropic provider against the live API; SMTP sending; scheduler jobs on a timer; .eml upload; the frontend under automated tests; the items listed as untested in the RTM (B-06).
