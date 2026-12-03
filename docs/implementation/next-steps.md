# Next steps

In order:

1. **Build and run the container** (B-05). `.env` now needs `SECRET_KEY`, `POSTGRES_ADMIN_PASSWORD`, `DB_MIGRATOR_PASSWORD`, `DB_APP_PASSWORD`, `DB_READONLY_PASSWORD` (a generated local `.env` exists). `docker compose up --build` runs db → one-shot `migrate` → app. Check that the app refuses to start if `migrate` fails, then `/readyz`, sign in, and run the mail-simulator path. The db service and the migrations were verified from the host; the image build was not run.
2. **Decide OQ-18/OQ-19, then evaluate Claude** (B-01, B-02). Set `LLM_PROVIDER=foundry` (Microsoft Foundry deployments + key + resource) or `anthropic` (`ANTHROPIC_API_KEY`); first run a single enquiry through the mail simulator to confirm the connection, and keep `LLM_DAILY_BUDGET_INR` low. Run 20–50 anonymised enquiries and supplier quotes (email, PDF, Excel). Measure field accuracy and grounding drops, and red-team injection. The fixture provider stays the default for tests.
3. **Close the test gaps in the RTM** (B-06): AP-DEL-COMMIT, AP-DISC, credit hold, follow-up send, unapproved-supplier selection (B3), FX, scanned PDF, reminders, lost stage, approval expiry/delegation, scheduler jobs.
4. **Frontend e2e** (B-07): a Playwright script for the Chapter 13 path through the UI.
5. **Security before real mail**: AV scanning (DP-16), OIDC (DP-04), `COOKIE_SECURE=true` behind TLS, review CSP, rotate demo users out (`SEED_DEMO_DATA=false`).
6. **Integrations** as dependencies arrive: mailbox (DP-03), ERP (DP-02), CRM (DP-01), real peer agents (DP-10…12). Each replaces a fixture behind the same contract and keeps `data_mode` honest.
7. **Runtime skills follow-ups**: run `python -m app.platform.skill_eval --yes` with `LLM_PROVIDER=anthropic` after OQ-18 (scratch `DATA_DIR`, low budget) and add anonymised real cases; owners (Sales Head / Purchase Manager) sign off the skill wording and templates (DP-13, OQ-02); write SKL-PR-09 when free-text PR intake exists and SKL-PR-10 if PR-FR-33 is approved.
8. **Get business sign-off** on the PROPOSED defaults: approval matrix (DP-06), weights, dispatch buffer, ETA basis, unapproved-supplier approver, templates (OQ-02).
9. **Database follow-ups** (ADR-014): migrate the remaining API routes from hand-built dicts to the `app/schemas` response models; a `supplier_quotation_lines` table if multi-item RFQs are approved (16.3.22 "+ lines"); TLS (`sslmode=verify-full`) and `pg_hba` restrictions for any non-local server; scheduled backups with WAL archiving and a restore drill (procedure in `docs/database/backup-recovery.md`); add the three roles to any existing server by hand (migration-guide.md).
10. **PostgreSQL load test** (B-13): the suite and the concurrency tests pass on PG 16; still to do is a sustained multi-worker / multi-replica load test (watch the audit-chain advisory lock, which serialises audited transactions).

## How to resume work
- Read `CLAUDE.md`, then this file and `implementation-progress.md`.
- `docker compose up -d db` (port 5433), then `cd backend && .venv/Scripts/python -X utf8 -m pytest -q` should report the count in `testing-status.md` (PostgreSQL only; needs `TEST_DATABASE_URL`, read from `../.env`); `python -m app.migrate check` → no drift; `python scripts/verify_database.py` → 16/16; `python -m app.platform.skills check` should report 18 skills, 0 errors.
- Use `tests/conftest.py::dump()` to print recent tasks and workflows when debugging a flow.
