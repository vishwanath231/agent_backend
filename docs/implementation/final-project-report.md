# AG-02 Sales & CRM and AG-04 Procurement & Supplier agents: final project report

Date: 05-Dec-2026. This report closes Stages 14–16 and covers the whole project. It supersedes the verdict sections of the
earlier reports, which remain the detailed evidence. Those reports are listed in §2, and the evidence is in
`uat/evidence/`.

## 1. Executive summary

| Dimension | Status |
|---|---|
| **Technical implementation** | **Complete** for the approved scope: AG-02, AG-04, the platform, the console, the LiteLLM gateway, production hardening, standalone Master Data (no ERP) |
| **Technical testing** | **Complete**: backend 451 tests on each model runtime (0 failed) plus 1 targeted test added in Stage 14–16, gateway harness 48 on both, console 109 unit and 112 browser (mock), 2 real-backend browser tests against the production build, automated acceptance of the 115 UAT cases |
| **Pilot rehearsal (technical)** | **Complete**: isolated full-stack rehearsal with restart, kill, outage, backup/restore, rollback and production-profile checks |
| **Supervised live pilot** | **Pending**: prepared, not activated. It needs the owner's written authorisation and the external inputs in §13 |
| **Business acceptance** | **Pending**: manual UAT was waived by owner decision. It has **not** passed. 25 cases stay open for the pilot |
| **Production readiness** | **Not achieved**: blocked by owner decisions (hosting, identity, recovery targets, approvers, budgets, mailbox) and external dependencies (an independent business-data source, peer agents, quotation rules Q-1…Q-15). ERP integration is not required (owner decision 05-Dec-2026) |

**Final verdict:** technically ready for a supervised pilot once its prerequisites are supplied. Not ready for production.

## 1a. Standalone Master Data and production deployment preparation (05-Dec-2026, latest stage)

1. **Master-data functionality.**
   - 12 maintained types (§4): customers, customer contacts, customer credit (Finance, update and verification only),
     items, suppliers, approved supplier items, purchase price references, stock, sales price list, FX rates, BOMs,
     routings.
   - Each type has list/search/filter, detail and history, create, edit, active/inactive status, CSV/XLSX export, XLSX/CSV
     templates, validation, duplicate detection, referential checks, and a previewed, confirmed, all-or-nothing import.
   - Console: a new **Master data** sidebar section, one screen generated from the API's descriptors.
2. **Reused.**
   - Tables: `customers`, `customer_contacts`, `items`, `suppliers`, `supplier_items`, `purchase_history`,
     `stock_balances`, `price_list`, `fx_rates`, `bom_lines`, `routings`. Their `Projection` provenance columns
     (`data_mode`, `source_system`, `as_of`) mark maintained records as `live` / `standalone`.
   - Services and platform: existing RBAC, CSRF, `If-Match`, the audit hash chain, artifacts (import source files) and
     policies (`master_data` freshness limits). The agents' simulated stubs now read maintained data in standalone mode.
   - Console components: `DataTable`, `Panel`, `SideMenu`, `Sheet`, `Dialog` and the form primitives.
3. **Templates.** `deploy/master-data-templates/` holds 12 XLSX files, each with a `Template` sheet and a `Fields` rules
   sheet, plus the import order. They are also downloadable per type.
4. **Production business-data source.**
   - Application-maintained, verified records only (`data_mode=live`, active). Pilot/production refuse to start while
     synthetic master data exists, and the demo seed is refused in every live profile.
   - Simulated interfaces stay for development and testing only.
5. **Still unsupported (by scope, not built):**
   - capacity or production scheduling: production dates are always confirmed by a person;
   - warehouse transactions: stock is a maintained count snapshot;
   - a receivables ledger: credit is a Finance-maintained status;
   - ERP synchronisation.

   None is needed for the current AG-02/AG-04 workflows, which report "unavailable" and hand the decision to a person.
6. **Security and audit.**
   - New `masterdata.*_write` permissions for business owners only (role mapping A-MD-1, owner to confirm).
   - Reading follows existing data permissions; administrators, operators and auditors never write.
   - Every change and import is audited with user and source. Sensitive values are masked in audit views.
   - Import source files are restricted to maintainers. There is no delete endpoint, and CSRF and `If-Match` apply.
7. **Business workflows verified on maintained data only.** `tests/test_master_data.py`:
   - The synthetic fixtures are exported, **deleted**, then re-imported through the module by the authorised roles.
   - Enquiry → quotation: availability and price from maintained data; no invented delivery date.
   - Shortage → requisition (MOQ/lot) → RFQ to approved maintained suppliers.
   - Three supplier quotations → comparison under SQ-0.
   - Selection → PO preparation, with the audit chain intact.
   - Missing or stale data safeguards are covered by separate tests.
8. **Regression and build.** See §8a.
9. **Deployment preparation.** `docs/operations/production-deployment.md`, and `gcp-infra` branch
   `feat/production-readiness`:
   - production values template: dedicated DB with PITR and deletion protection, always-on CPU, restricted budgets;
   - demo password never mounted in live profiles (a defect that would have stopped a production release);
   - generated metrics token;
   - explicit simulated-integrations acceptance;
   - `terraform validate` passes.

   Nothing was provisioned.
10. **Migration.** `0018_master_data_status` adds `active` to 10 tables, plus `credit_verified_at/by` on customers.
    - Verified upgrade, plus `alembic check` with no drift, on the isolated test database.
    - **Not run against the development database by this work.** At 19:49 IST the development API was restarted
      outside this work and the development database is now at `0018`. The migration is additive (new columns default
      to active), so no records changed, and that API reports ready on this branch.
11. **Commits.** See §14.
12. **Rollback.**
    - Source: `git switch feat/production-hardening` (the previous closure).
    - Database: restore the pre-migration backup. Or run `python -m app.migrate downgrade 0017_agent_run_step_id
      --confirm-data-loss`, which loses only the new status and credit-verification values.
13. **Remaining production inputs.** See §13 and §17. The business must load its verified master data.
14. **Verdict.** See §18.

## 2. Completed project stages

| Stage | Outcome | Detailed record |
|---|---|---|
| Analysis and design | Requirements, traceability, ADRs, database design (9 schemas), HLD/LLD | `docs/analysis/`, `docs/architecture/` |
| Build | AG-02, AG-04, platform (tasks, workflows, events, approvals, execution, audit), React console, PostgreSQL | `implementation-progress.md` |
| Outlook mail, PostgreSQL switch, runtime skills | Outlook (delegated OAuth, off by default), 18 runtime skills, skill evaluation | `implementation-progress.md` |
| LiteLLM gateway (ADR-016) | All model calls through per-agent virtual keys; no direct provider path | `docs/infrastructure/`, `llm-gateway.md` |
| Review stages 1–3 | Requirements audit, governance follow-ups, policy versioning, SLA, dashboards, send window, UI consolidation | `docs/review/`, `next-steps.md` |
| LangChain runtime + guardrails (ADR-023/024) | Model step on LangChain, SDK rollback kept, gateway guardrails | `langchain-litellm-closure-report.md` |
| C2 / C2-R1 live validation | Small authorised live runs, exactly reconciled (USD 0.061 and C2-R1) | `c2-live-validation-report.md`, `c2r1-revalidation-report.md` |
| SQ-0, MA-1, C13 | Supplier-quote fail-safe guard, per-call attribution, live delay step (USD 0.000969) | `stage-sq0-ma1-c13-report.md` |
| UAT package → automated acceptance | Manual UAT waived by owner; 115 cases mapped to automated tests; SQ0/2 evidence-based review | `automated-acceptance-report.md` |
| Stage 13 production hardening | Fail-safe profiles, auth, provisioning, ops monitoring, backup/restore, rehearsed deployment | `production-hardening-report.md` |
| Stages 14–16 (this report) | Real-backend browser verification, fail-safe credential checks, limitation closure, pilot inputs, final assessment | this document |

## 3. Final system architecture

```
Browser ─HTTPS─▶ agent-frontend (nginx, React build) ──/api──▶ agent-backend (FastAPI)
                                                               ├─ workers + scheduler (in-process, or app.service)
                                                               ├─ workflow engine, events outbox, approvals, execution (sole external writer)
                                                               ├─ AG-02 Sales & CRM, AG-04 Procurement & Supplier, simulated AG-03/05/08
                                                               ├─ PostgreSQL 18 (manufacturing_agents: 9 schemas; roles migrator/app/readonly)
                                                               └─ LangChain model step ─agent virtual keys─▶ LiteLLM gateway ─▶ Claude (Haiku 5.5 / Sonnet 5.5)
                                                                                                  (guardrails, budgets, limits; schema litellm)
```

- **Deterministic logic in code.** The model only classifies and extracts from untrusted text into schemas, and numbers
  must be grounded in the source.
- **Approvals.** Bound to the artifact hash, with no self-approval.
- **External writes.** Only `platform/execution.py` performs them, with idempotent execution keys.

## 4. AG-02 and AG-04 implemented functionality

| Agent | Implemented (tested) |
|---|---|
| **AG-02 Sales & CRM** | Mail intake and classification; enquiry extraction with evidence; customer matching; feasibility through simulated AG-03/05; quotation drafting and pricing in code (margin floor, cost masking); approval-gated send; follow-ups; opportunities, pipeline, reports; SLA; daily summaries |
| **AG-04 Procurement & Supplier** | Shortage → requirement → requisition → RFQ (approval-gated); supplier-quotation extraction (e-mail, PDF, Excel) under the SQ-0 guard; comparison and recommendation only for clean quotes; supplier selection and PO approvals; PO issue (an internal record; the `SIM-ERP-…` reference is a simulated placeholder, no ERP needed); confirmations, ETA and delay workflow WF-04; supplier follow-ups and performance |
| **Cross-agent** | Chapter 13 scenario XWF-01 end to end; peer agents simulated and labelled |

### Standalone operation and business data (owner decisions 05-Dec-2026: no ERP; Master Data module authorised)

ERP integration is **not applicable**: AG-02 and AG-04 run standalone on business data maintained in this application. The
**Master Data** module (`docs/operations/master-data.md`) maintains every master record the workflows use:
- customers, contacts and Finance-controlled credit;
- items;
- suppliers, approved supplier items and purchase price references;
- stock;
- the sales price list and FX rates;
- BOMs and routings.

It reuses the existing tables (migration `0018` adds only status and credit-verification columns) and provides:
- list/search/filter, detail with audit history, create, edit and activate/deactivate (no delete);
- CSV/XLSX export, import templates, and a previewed, explicitly confirmed, all-or-nothing import with duplicate and
  referential checks.

In pilot/production the agents use only active, application-maintained records:
- missing or stale stock, FX, credit or cost basis gives an unavailable result for a person;
- production dates are never calculated (there is no capacity schedule);
- synthetic data is refused at start-up.

The simulated interfaces (fixture ERP reference, AG-03/05/08 stubs with their Chapter 13 data) stay for development and
testing. Simulated data is never production business data.

Out of scope by decision: AG-00, supplier quotation v3, multi-item RFQs, other departmental agents, live ERP (not applicable),
Q-1…Q-15 commercial rules.

## 5. LangChain and LiteLLM implementation

- **Model step.** LangChain `create_agent` with app middleware (`LLM_RUNTIME=langchain`). The original SDK loop is kept as
  the rollback (`LLM_RUNTIME=sdk`). Both runtimes pass the full suites.
- **Gateway.** LiteLLM v1.112.1 (pinned), one process, no Redis. Per-agent virtual keys carry budgets, rate and parallel
  limits and expiry.
- **Guardrails.** Credentials, payment data, prompt injection, tool allowlist. A block goes to human review: never retried,
  never rerouted.
- **Models.** Haiku 5.5 and Sonnet 5.5 only.
- **Safety rules.** No LangSmith, LangGraph persistence or LangChain retries. No provider key in the app.
- **Attribution.** Per call (MA-1), reconciled with the gateway spend log.

## 6. Security and operational safeguards

| Area | Safeguard |
|---|---|
| Configuration | 5 profiles. Pilot/production refuse demo data and passwords, mock model output, insecure cookies, weak secrets, CORS `*`/http, missing agent keys or Outlook credentials, unaccepted simulated integrations, external sends without written authorisation (and a recipient allowlist in the pilot), and a non-least-privilege DB role |
| Authentication | Argon2id; server sessions ≤ 12 h; CSRF; secure cookies; lockout (audited); no account enumeration; password rules; self-service change; audited provisioning/leaver CLI with separation of duties |
| Authorisation | 12 roles, server-side RBAC on every route (118 routes inventoried), row-level sales access, cost/margin masking, hash-bound approvals, no self-approval; administrators hold no business authority |
| Supplier quotations | SQ0/2: risky quotes held, never ranked; cleared only with the supplier's corrected evidence; bound to the commercial values |
| Data | Append-only, hash-chained audit with daily verification (JOB-15); least-privilege roles; backups with faithful-restore verification |
| Surface | Security headers; body limits; OpenAPI off outside development; `/metrics` behind a token and never proxied |
| Operations | Readiness/liveness, 21 alert conditions, emergency stop and pauses, graceful shutdown, lease recovery, gateway reconciliation |

## 7. Automated acceptance results

Manual UAT: **WAIVED by owner decision (not passed).**

| Result | Count |
|---|---|
| UAT cases | 115 |
| Pass, full coverage | 96 |
| Pass, partial coverage | 15 |
| Fail | 0 |
| Not automated | 3 (UAT-UI-06, -27, -29) |
| N/A (preparation step) | 1 |
| Still need human judgment | 20 |

Workbook: `uat/AG02-AG04_Automated_Acceptance_Report.xlsx`.

## 8. Final technical verification results

| Check | Result | Evidence |
|---|---|---|
| Backend regression, LangChain runtime / SDK runtime | 451 passed, 0 failed / 451 passed, 0 failed (75 skipped by design) | Stage 13 |
| Gateway harness (real LiteLLM, guardrails, mock upstream), both runtimes | 48 passed each | Stage 13 |
| Console unit / build / browser (mock) | 109/109 / OK / 112 passed, 0 failed, 0 flaky | Stage 13 |
| **Real-backend browser tests on the production build** (`vite preview` of `dist/`) with the latest backend on the isolated `_test` database | **2/2 passed** (59 s): *Chapter 13 live: enquiry → governed quotation send → RFQ → supplier reply*; *SQ-0 in the browser: a discount quote is held, the recommendation is withheld, only supplier evidence resolves it*. Covers sign-in and role switching, RBAC-dependent screens, the approval flow, the SQ-0 evidence review, axe on real data | `uat/evidence/stage13/pw-live.json` |
| **Production configuration fails safe** without credentials or integrations | refused, exit 1, in 3 cases: production with nothing set (SECRET_KEY, DATABASE_URL, cookies, mock mode, simulated integrations); credentials but no agent keys and Outlook without its secret; pilot sending without authorisation or allowlist | this stage (CLI) + Stage 13 production-profile check |
| Deployment, backup, restore, monitoring, rollback | reused Stage 13 evidence, still valid (no material change since): smoke 21/21 and 26/26, restores FAITHFUL 10/10 and 9/9, recovery drills, rollback 9 s / 11 s | `production-hardening-report.md` §6–§7 |
| Migration downgrade guard (new) | `downgrade` refused without `--confirm-data-loss`; targeted tests 24/24 | `tests/test_production_hardening.py` |
| Dependencies | pip-audit 0 known (backend 77, gateway 144 packages) | Stage 13 |

**Limitation reviews in this stage:**
- **Zod advisory** (GHSA-mrhx-c7xc-m3w5, zod < 4.6.6, high).
  - **Exposure:** zod validates only the signed-in user's own form input in the browser. The one collection schema (the
    quotation `lines` array) has no size constraint, and API responses are never parsed with zod.
  - **Verdict:** not reachable by an attacker.
  - **Fix:** no compatible 3.x patch exists; the fix is zod 4, a major migration. No change was made.
  - **Remaining risk:** a user can only exhaust their own browser tab. Upgrade at the next dependency cycle.
- **Gateway cost records.**
  - **Finding:** LiteLLM writes its spend log in batches and does not flush on restart. No minimal persistence setting
    exists without redesign.
  - **Mitigation (runbook):** stop the API, wait 30 s, then stop the gateway; reconcile after any gateway restart.
  - **Remaining risk:** the app ledger is complete, but the gateway's own log can miss entries written seconds before a
    restart.
- **Migration rollback.** The restore-based procedure is retained. The CLI now refuses a destructive downgrade without
  explicit confirmation, and the runbooks warn against downgrades.

## 8a. Master Data stage regression (05-Dec-2026)

| Check | Result |
|---|---|
| Backend full suite, LangChain runtime (isolated `_test` DB at 0018) | **462 passed, 0 failed**, 75 skipped by design (31 min). That is 451 earlier, plus the downgrade guard, plus 10 master-data tests including the end-to-end standalone workflow |
| `ruff`, skills check, `alembic check` (test DB at 0018) | clean / 18 skills, 0 errors / no drift |
| Gateway harness (real LiteLLM, guardrails, mock upstream, 0 tokens) | **48 passed**, 2 skipped |
| SDK-runtime full suite | **not repeated**: this stage changed no model-runtime code, and mock mode does not use the runtime (last run 451/0, Stage 13) |
| Console Vitest / lint / typecheck / build / `verify:dist` | all pass (3 new master-data tests) / clean / clean / OK / no mock code |
| Playwright mock (axe on 47 routes including Master data) | **112 passed**, 1 failed, 15 skipped. The failure was the sidebar item-count expectation (the new Master data item); after updating it, the navigation spec re-ran **32/32** |
| Playwright live on the production build (`vite preview` of `dist/`) with the latest backend on the isolated DB | **2/2** (Chapter 13 journey, SQ-0 review). Master data through the same console: types listed by role, create 201 (`data_mode=live`), template download OK |
| gcp-infra | `terraform fmt` + `validate` OK (local, no cloud call) |

Run incidents (not product defects):
- The previous session ended mid-run; both suites were re-run from the start.
- Docker restarted the gateway harness containers; they were brought back up before the gateway step.

## 9. Deployment, monitoring and recovery readiness

- **Deployment.** Reproducible images (Python 3.14 as tested, pinned dependencies and base digests). One-shot migrate job.
  Readiness-gated start. Isolated compose stack and smoke checks (`deploy/stack/`). Runbook in `docs/operations/`.
- **Monitoring.**
  - `/readyz`, `/metrics`;
  - `python -m app.platform.ops check` (exit 0/1/2);
  - JOB-15 audit verification;
  - gateway reconciliation for orphaned calls.
- **Recovery.** All rehearsed:
  - graceful shutdown;
  - hard-kill lease recovery;
  - self-recovery after a database outage;
  - backup and restore into a new database with verification;
  - application rollback;
  - emergency stop.

## 10. Pilot preparation and rehearsal results

- **Preparation:** `docs/operations/pilot-entry-checklist.md`.
  - **Configuration:** pilot profile, restricted keys (USD 5/day team, USD 2/day per agent, 30-day expiry), separate
    database, dedicated mailbox settings (disabled), external sending off in phase 1.
  - **Controls:** named-user provisioning, emergency stop, daily monitoring and human review routine.
  - **Gates:** 11 entry criteria, stop rules, exit criteria, and the remaining external inputs (§2a).
- **Technical rehearsal (complete):** the Stage 13 isolated stack plus this stage's real-backend browser tests on the
  production build.
- **Live pilot:** **pending**, not activated. No Outlook connection, no tokens spent, no external mail. ERP integration
  is not required for the pilot (standalone operation).

## 11. Final production-readiness matrix

| Area | Technical readiness | Operational / business readiness |
|---|---|---|
| AG-02 functionality | **READY FOR SUPERVISED PILOT** | business acceptance pending (pilot) |
| AG-04 functionality | **READY FOR SUPERVISED PILOT** (SQ-0 holds non-standard quotes) | Q-1…Q-15 **BLOCKED**; acceptance pending |
| LangChain and LiteLLM | **READY** | budget amounts **BLOCKED** (Finance) |
| Security and authentication | **READY** (local accounts) | SSO / IdP **BLOCKED** (DP-04) |
| Authorisation and approval controls | **READY** | named approvers **BLOCKED** |
| SQ-0 supplier-quotation safeguards | **READY** | commercial rules **BLOCKED** |
| Deployment readiness | **READY FOR SUPERVISED PILOT** (configuration and procedures rehearsed); production deployment **prepared** (gcp-infra production template, `terraform validate` OK, not applied) | hosting project, budget, domain **BLOCKED** (OQ-27) |
| Database backup and restoration | **READY** (procedure verified) | schedule and retention **NOT READY** / **BLOCKED** (OQ-28) |
| Monitoring and recovery | **READY** (signals, alerts, drills) | alert routing **NOT READY** (on-call recipient **BLOCKED**) |
| Automated acceptance | **READY** (complete, 0 failures) | n/a |
| Technical pilot rehearsal | **READY** (complete) | n/a |
| Supervised live pilot | prepared | **BLOCKED** (written authorisation + inputs §13) |
| Business acceptance | n/a | **NOT READY** (manual UAT waived, not passed; 25 cases open) |
| Production infrastructure | n/a | **BLOCKED** (hosting, TLS, DB tier, secret store) |
| ERP integration | not required: standalone operation; simulated interfaces kept for development and testing | **NOT APPLICABLE** (owner decision 05-Dec-2026) |
| Business master data (customer, material, supplier, inventory, pricing, credit, FX, BOM, routing) | **READY** (standalone Master Data module; standalone guard; §4) | **BLOCKED**: the business must load its verified data through the templates (owner input) |

The detailed row-level matrix (R-1a…R-21) is in `production-readiness-plan.md` §1.

## 12. Known limitations and outstanding risks

1. **Gateway spend log.** It can miss entries written just before a gateway restart. The app ledger is complete;
   reconcile after restarts.
2. **Zod 3 advisory.** Not attacker-reachable. Dev-only vitest advisories are never shipped. Upgrade at the next
   dependency cycle.
3. **Migration downgrades can drop data** (0017 drops attribution ids). Rollback is restore-based, and the CLI refuses
   without explicit confirmation.
4. **Rate limits are per process.** With several instances, each enforces its own; the gateway limits are the hard ceiling.
5. **Sessions.** No SSO and no idle timeout. The 12 h absolute limit meets OWASP ASVS L2.
6. **Transport security.** TLS and database TLS are not provisioned (hosting). HSTS and Secure cookies take effect only
   behind TLS.
7. **Model behaviour on real data is unvalidated.** Rehearsals used the mock upstream; real extraction quality and latency
   are validated only by the small authorised live runs (C2, C2-R1, C13) and must be watched in the pilot.
8. **Simulated agents, maintained data.** AG-03/05/08 remain simulated agents. In pilot/production they compute only from
   application-maintained master data, and synthetic fixture data is refused. A live profile must accept the simulated
   agents explicitly.
   - There is no capacity scheduling: production dates are always confirmed by a person.
   - Stock is a maintained count snapshot, not warehouse transactions.
   - Credit is a Finance-maintained status, not a receivables ledger.
   - Freshness limits (policy `master_data`) are PROPOSED defaults.
9. **Lockout response.** After 5 failures, the 423 response confirms that an account exists. Accepted for usability; the
   owner may change it.
10. **Master data role mapping (A-MD-1)** is an assumption for the owner to confirm. Import is capped at 5 MB and
    5,000 rows per file.
11. **The development database is at 0018** (migrated with the 19:49 API restart, outside this work). Running the
    `feat/production-hardening` code again needs the 0018 columns removed: restore a backup, or run a confirmed
    downgrade.

## 13. Remaining business decisions and external dependencies

| Item | Owner |
|---|---|
| Hosting platform, region, budget, domain/TLS (OQ-27) | Management, IT |
| RPO/RTO and retention (OQ-28) | Management, IT |
| Identity provider / SSO or local accounts (DP-04); named users and approvers | IT, Sales Head, Purchase Manager, Finance |
| Alert recipients / on-call | Management, IT |
| Pilot authorisation, scope, duration, exit criteria | Project owner |
| Pilot mailbox, registration and owner consent; send window (OQ-17); phase-2 send authorisation and recipients | IT, Operations, mailbox owner |
| Model key budgets and app cap amounts | Finance |
| Verified business data loaded through the Master Data templates; confirmation of role mapping A-MD-1 and freshness limits (policy `master_data`) | Master-data owner, Sales Head, Purchase Manager, Finance, Stores |
| Supplier-quotation rules Q-1…Q-15 (incl. Q-14), v3 | Finance Head, Purchase Manager |
| Real AG-03/05/08 (or keep the simulated peers for a limited scope) | Programme |
| Acceptance of the 25 deferred cases (in the pilot) | Owner, business users |

## 14. Repository branches and final commit IDs

All commits are local: nothing is pushed or merged.

| Repository | Branch chain | Final commit |
|---|---|---|
| agent-backend | `master` `a8e4025` → `feat/acceptance-readiness` (`3de5e3c`, `e0d8c6e`, `31223b8`) → `feat/production-hardening` (`9fcadb5`, `a8240c1`, `31110e1`, `5575ba7`) → `feat/master-data` (`c025178`, plus the commit that records these ids) | `git log -1 feat/master-data` |
| agent-frontend | `master` `cf8b6c9` → `feat/acceptance-readiness` (`c38ef7e`, `5c637eb`) → `feat/production-hardening` (`44bf709`) → `feat/master-data` (`67267c3`) | `67267c3` |
| litellm-gateway | `master` | `23407e3` (unchanged) |
| gcp-infra | `master` `4c3ecd0` → `feat/production-readiness` (`ce80de4`, not applied) | `ce80de4` |

## 15. Application startup instructions (development, safe defaults)

```bash
# agent-backend (PostgreSQL running; .env with DATABASE_URL etc.; LLM_MODE=mock, MAIL_MODE=simulator)
.venv/Scripts/python -m app.migrate                    # schema to head (0018; the development database is already at 0018)
.venv/Scripts/python -m app.core.config check          # profile accepted?
.venv/Scripts/python -X utf8 -m uvicorn app.main:app --port 8000
# agent-frontend
npm run dev                                            # console on :5173, proxies /api to :8000 (npm run dev:mock = no backend)
# optional gateway (only for LLM_MODE=gateway): ../litellm-gateway/run-local.sh, then ./provision-keys.sh
```

Tests:
- backend: `python -m pytest -q` (the `_test` DB);
- gateway harness: `tests/gateway` against `docker-compose.test.yml`;
- console: `npm run check` and `npm run test:e2e -- --project=mock`.

## 16. Deployment and rollback instructions

- **Deployment.** `docs/operations/deployment-runbook.md`:
  - component order: database → gateway (+ key provisioning) → migrate job → API → console;
  - the configuration check before every start;
  - health and readiness checks;
  - the gateway stop rule;
  - `--no-deps` for single-service operations.
  - The rehearsal recipe is `deploy/stack/` (`smoke.py env | check | flow | settle`).
- **Users.** `scripts/manage_users.py`.
- **Backups.** `scripts/db_backup.py` (backup-and-restore.md).
- **Rollback:**
  - **Application:** previous image tags with `--no-deps --no-build` (rehearsed 9 s).
  - **Schema change:** restore the pre-migration backup. Never downgrade without a backup; the CLI requires
    `--confirm-data-loss`.
  - **Model runtime:** `LLM_RUNTIME=sdk`.
  - **Source of this stage:** `git switch feat/acceptance-readiness`. There is no migration to undo.

## 17. Minimum remaining owner actions before production

1. Choose and provision hosting (with TLS, a secret store and a DB tier with PITR); set RPO/RTO and retention.
2. Decide identity (SSO or local accounts) and name the users, approvers and alert recipients.
3. Approve the supervised pilot. Supply the pilot mailbox and consent, and the budget amounts; then run the pilot, record
   the 25 deferred cases, and meet the exit criteria.
4. Load the verified business data (customers, contacts, credit, items, suppliers, approved items, purchase prices,
   stock counts, price list, FX, BOMs, routings) through the Master Data templates, by the owning roles; confirm the
   role mapping A-MD-1 and the freshness limits (policy `master_data`). ERP integration is not required.
5. Decide the supplier-quotation rules Q-1…Q-15, or keep the SQ-0 hold-for-review behaviour.
6. Give a written go/no-go based on the pilot report.

## 18. Final readiness verdict

- **Technical implementation:** complete.
- **Technical testing:** complete.
- **Technical pilot rehearsal:** complete.
- **Supervised live pilot:** pending (prepared; awaits written authorisation and external inputs).
- **Business acceptance:** pending (manual UAT waived, not passed).
- **Production readiness:** **not achieved**. The application is technically ready for a supervised pilot, and is not
  ready for production until the §17 owner actions and the pilot are completed.
