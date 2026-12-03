---
name: code-review-checklist
description: Repo-specific review checklist for changes to the AG-02/AG-04 app - correctness of money/dates, envelope honesty, idempotency, approvals, skills and tests. Use when reviewing a diff in this repository (complements the generic code-review command).
---
# Code review checklist (this repo)

Correctness
- Money via `core/money.py` Decimals (2 dp amounts, 4 dp unit prices); no float. INR grouping only in the UI.
- Dates: stored UTC, business dates IST, Mon–Sat business days (`timeutil.add_business_days`).
- Envelopes: gaps in `missing_fields`, conflicts with both values; nothing guessed when a peer or model is unavailable.
- Chapter 13 numbers still reproduce (`tests/test_xwf01_scenario.py`).

Safety
- No new external-write path outside `platform/execution.py`; approval verified with hash; execution key unique.
- Model output is schema-validated and grounded; untrusted text wrapped; `suspected_instructions` reported.
- Runtime skills: prompt text comes from `backend/skills`, not new string constants; `skills check` clean; content change → version bump.
- RBAC on every route; cost/margin masked for sales_exec; audit on state change.

Quality
- Tests added for the behaviour and its failure path; tests assert outcomes that can actually fail (e.g. list endpoints do not return `body_text`).
- `pytest -q`, `ruff check app tests`, `npm run build` actually run; results recorded in `docs/implementation/testing-status.md`.
- Tracking docs updated when status changes.

Report findings most-severe first with file:line and a concrete fix.
