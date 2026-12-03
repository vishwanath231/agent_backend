---
name: integration-testing
description: Write and run end-to-end tests for the AG-02/AG-04 flows (Chapter 13 XWF-01, WF-04 delay, failure paths, skills) with the isolated pytest harness - PostgreSQL _test database (TEST_DATABASE_URL, truncated + re-seeded per test), inline task draining, frozen IST clock, simulator mail, fixture LLM.
---
# Integration testing

Harness (`backend/tests/conftest.py`)
- PostgreSQL `_test` database migrated to head once per session (Alembic); `fresh_db` truncates all tables and reseeds per test; workers off — call `drain()` to run queued tasks and events.
- `at(y, m, d, hh, mm)` freezes the IST clock; `login(email)` gives a CSRF-aware client; demo users: sales.exec / sales.head / purchase.exec / purchase.manager / operator / admin / auditor `@company.example`.
- Helpers: `send_mail`, `decide` (approve with the artifact hash) in `test_xwf01_scenario.py`; `_enquiry` in `test_failure_paths.py`; fixtures (email, PDF, Excel quotes) in `tests/fixtures.py`; `dump()` prints recent tasks/workflows when debugging.
- Scheduled jobs: `POST /api/v1/dev/run-job/JOB-0N` as operator, then `drain()`.

Rules
- Assert business outcomes (ids, totals, statuses, sends) and that failure paths do not guess, send or approve.
- Read message bodies from `/mail/messages/{id}` (lists only carry a snippet).
- Assert skill traces where relevant (`/api/v1/skills/executions`).
- No real network: mail simulator, ERP fixture, fixture LLM.

Run: `cd backend && .venv/Scripts/python -X utf8 -m pytest -q` (all), `-k name` for one; then `ruff check app tests`. Record results in `testing-status.md`.
