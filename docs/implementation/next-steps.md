# Next steps

In order:

00. **LangChain + LiteLLM stage closed (04-Dec-2026, `langchain-litellm-closure-report.md`).** No framework changes without a defect or business requirement. Awaiting approval:
   - S-1 running-API safety change (`environment-safety-plan.md`);
   - C13 delay revalidation (≈ USD 0.003);
   - SQ-0 Phase 0 supplier-quote fail-safe guard, then business answers Q-1…Q-15 (`supplier-quotation-enhancement-design.md`);
   - MA-1 call attribution.

   AG-00 stays blocked on its BRD.

0. **C2: live check of the LangChain runtime and guardrails on Foundry, after the user approves the spend.** Plan, budget (max USD 2.00) and stopping conditions: `c2-live-validation-plan.md` (ADR-023, ADR-024).
0c. **C2-D1 resolved, C2-R1 passed (USD 0.125):** AG-02 and AG-04 extraction ready for a supervised pilot. Open: discounts / multi-item contract (R-1); confirm the running API's live Outlook and send settings.
0b. **C2 done (USD 0.061):** fix the supplier-quote schema (C2-D1, needs approval), then re-run C2-03, C2-04 and C2-10 (≈ USD 0.05) before AG-04 goes live. AG-00 documents ready for approval: authorization design, BRD reconciliation (blocked on the BRD), P-10 amendment, implementation plan.
0a. **AG-00 Master Agent: design under review** (`docs/architecture/ag00-master-agent-design.md`). Decisions D-1…D-6 are needed, and the AG-00 BRD must be obtained, before any code.
   - One small call per alias through `LLM_RUNTIME=langchain`, plus one masked request, to confirm the guardrails on the live path.
   - Use `tests/gateway/test_live_smoke.py`, with `LITELLM_LIVE_SMOKE=I_APPROVE_SPEND` and the dev key.
   - Then a single Chapter 13 enquiry through the mail simulator with `LLM_MODE=gateway`.
1. **Build and run the container** (B-05). `.env` now needs `SECRET_KEY`, `POSTGRES_ADMIN_PASSWORD`, `DB_MIGRATOR_PASSWORD`, `DB_APP_PASSWORD`, `DB_READONLY_PASSWORD` (a generated local `.env` exists). `docker compose up --build` runs db → one-shot `migrate` → app. Check that the app refuses to start if `migrate` fails, then `/readyz`, sign in, and run the mail-simulator path. The db service and the migrations were verified from the host; the image build was not run.
2. **Decide OQ-18/OQ-19, then bring up the gateway and evaluate Claude** (B-01, B-02, ADR-016). Create role `litellm_gateway` and schema `litellm` in `manufacturing_agents` (`../litellm-gateway/scripts/init-litellm-db.sh`, superuser, once), set the upstream key, the model ids and the limits from the provider's quotas (in `../litellm-gateway/.env`) (`docs/infrastructure/litellm-setup.md`), `./run-local.sh` then `./provision-keys.sh` in `../litellm-gateway`, run `verify_models.py` and the approved live smoke test, then set `LLM_MODE=gateway`; first run a single enquiry through the mail simulator to confirm the connection, and keep `LLM_DAILY_BUDGET_INR` low. Run 20–50 anonymised enquiries and supplier quotes (email, PDF, Excel). Measure field accuracy and grounding drops, and red-team injection. The fixture provider stays the default for tests.
3. **Close the remaining test gaps** (B-06): AP-DEL-COMMIT, AP-DISC, credit hold, follow-up send, FX, lost stage, approval expiry and delegation are now tested (Stage 2, `uat-control-matrix.md`). Still open: scanned PDF, unapproved-supplier selection at B3, per-job tests for JOB-01/02/04/06/07/09–13, UAT-SA-03 history and the UAT-PR-03 tax line.
4. **Frontend e2e** (B-07): a Playwright script for the Chapter 13 path through the UI.
5. **Security before real mail**: AV scanning (DP-16), OIDC (DP-04), `COOKIE_SECURE=true` behind TLS, review CSP, rotate demo users out (`SEED_DEMO_DATA=false`).
6. **Integrations** as dependencies arrive: mailbox (DP-03), ERP (DP-02), CRM (DP-01), real peer agents (DP-10…12). Each replaces a fixture behind the same contract and keeps `data_mode` honest.
7. **Runtime skills follow-ups**: run `python -m app.platform.skill_eval --yes` with `LLM_MODE=gateway` and `LITELLM_EVAL_API_KEY` after OQ-18 (decides whether Sonnet extraction holds and whether to enable escalation) (scratch `DATA_DIR`, low budget) and add anonymised real cases; owners (Sales Head / Purchase Manager) sign off the skill wording and templates (DP-13, OQ-02); write SKL-PR-09 when free-text PR intake exists and SKL-PR-10 if PR-FR-33 is approved.
8. **Get business sign-off** on the PROPOSED defaults: approval matrix (DP-06), weights, dispatch buffer, ETA basis, unapproved-supplier approver, templates (OQ-02).
9. **Database follow-ups** (ADR-014): migrate the remaining API routes from hand-built dicts to the `app/schemas` response models; a `supplier_quotation_lines` table if multi-item RFQs are approved (16.3.22 "+ lines"); TLS (`sslmode=verify-full`) and `pg_hba` restrictions for any non-local server; scheduled backups with WAL archiving and a restore drill (procedure in `docs/database/backup-recovery.md`); add the three roles to any existing server by hand (migration-guide.md).
10. **LLM console screen** (agent-frontend): show `/api/v1/llm/gateway` and `/api/v1/llm/stats` (gateway health, limits, in-flight, rate-limit/back-pressure events, model per task) on Agent Monitor; the API exists and is tested.
11. **PostgreSQL load test** (B-13): the suite and the concurrency tests pass on PG 16; still to do is a sustained multi-worker / multi-replica load test (watch the audit-chain advisory lock, which serialises audited transactions).

## How to resume work
- Read `CLAUDE.md`, then this file and `implementation-progress.md`.
- `docker compose up -d db` (port 5433), then `cd backend && .venv/Scripts/python -X utf8 -m pytest -q` should report the count in `testing-status.md` (PostgreSQL only; needs `TEST_DATABASE_URL`, read from `../.env`); `python -m app.migrate check` → no drift; `python scripts/verify_database.py` → 16/16; `python -m app.platform.skills check` should report 18 skills, 0 errors.
- Use `tests/conftest.py::dump()` to print recent tasks and workflows when debugging a flow.

## Review of 04-Dec-2026
A requirements, architecture and UI review is in `docs/review/` (start with `README.md`). It proposes a staged plan (`docs/review/implementation-optimization-plan.md`) and lists stakeholder decisions S-1…S-10 that should be answered before the items above are re-prioritised. No code was changed by the review.

## After Stage 1 (04-Dec-2026)
Stage 1 is on branches `feat/stage1-governance` (agent-backend, agent-frontend), both based on the unmerged `feat/outlook-mail` branches. Nothing is committed yet. Next:
1. Review and commit Stage 1. (Dev database migrated to 0013 and verified 16/16 on 04-Dec-2026.)
2. UAT with the Sales Head (follow-up approval flow, A-S2-1) and the Purchase Manager (A-S3-1, A-S3-2).
3. Stage 2 (`docs/review/implementation-optimization-plan.md`): S-5 policy governance (moved first), SLA (M-01), aggregate dashboard KPIs (M-10), daily summaries (M-05), send-window enforcement (S-8 / P-01 §11), UAT control tests (M-12).
4. Stage 3c must add the supplier follow-up UI (RFQ "Reminders" tab, delay pack "Send follow-up"). The API exists and is tested.


## After Stage 2 (04-Dec-2026)
Stage 2 is on branches `feat/stage2-operations` (both repositories). Next:
1. Review and merge Stages 1 and 2 (no merge or push without authorisation).
2. Business-owner UAT on `uat-control-matrix.md`: every row is PENDING. Sales Head and Purchase Manager also confirm A-S2-SLA-1/2/3 and A-S2-SUM-1; Finance and Management confirm A-S5-1.
3. Operations decides OQ-17 (send-window hours) and whether to switch `send_window.enforce` on; a working-hours calendar, if one exists, goes into `sla.business_calendar`.
4. Remaining Stage 2 items: 2.2 SQL paging, 2.4 reports, 2.5 agent health, 2.6, 2.7 (S-4), 2.8, 2.9.
5. Then Stage 3 (frontend information architecture). Not started.
