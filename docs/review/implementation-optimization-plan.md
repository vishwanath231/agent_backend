# Implementation optimisation plan

_Review date: 04-Dec-2026. Nothing here has been started. Work begins stage by stage after the scope in `final-validated-scope.md` is approved. Estimates are developer-days (dd) for one developer familiar with the code, including tests and doc updates; they are estimates, not commitments._

**Rules for every stage:** one change per commit; run `npm run check` in the affected repository (backend: ruff, `app.migrate check`, `skills check`, pytest on PostgreSQL; frontend: lint, typecheck, unit, build, `verify:dist`, mock E2E + axe); update the RTM, `implementation-progress.md` and `testing-status.md` with what was actually run. No table is dropped and no data deleted in any stage.

## Stage 0 — Decisions (no code)

Obtain answers to S-1…S-10 (`final-validated-scope.md` §6). Stages 1–2 items marked "decision" wait for the named answer; the rest can start immediately.

## Stage 1 — Critical gaps, defects and governance (backend, P1)

| # | Current | Problem | Improvement | Business justification | Affected files | Dependencies | Risk | Effort | Verification |
|---|---|---|---|---|---|---|---|---|---|
| 1.1 | `confirm_demand` refers to `pr` from a previous loop | Crash or wrong link when an order is confirmed | Resolve the PR per requirement | Order confirmation must unlock PO (OQ-12) | `agents/subscriptions.py` | — | Low | 0.5 | New test in `test_xwf01_scenario.py` / `test_failure_paths.py` for 0 and 2 PRs |
| 1.2 | Follow-up send records no approval or hash | Unproven external commitment (F-01) | Store body SHA-256 + template version on execution and audit; if S-2 says so, route through an approval row | P-04 §1, §8 | `api/sales.py`, `platform/execution.py`, `policies` | S-2 | Low (additive) | 1 | Test: send → execution has hash; edited retry → no second email |
| 1.3 | SLA never set or checked | No breach alerts; KPI unmeasurable (M-01) | Policy `sla`; set `sla_due_at` on enqueue/workflow wait; JOB-05 notifies owner then supervisor | P-02 §5, WF-01 §2.4 | `platform/runtime.py`, `workflow.py`, `scheduler.py`, `policies.py` | — | Medium (notification volume) — dedupe keys | 3 | Time-travel tests for enquiry and approval SLAs; one notification per breach |
| 1.4 | Supplier reminders/delay follow-ups unsendable | Suppliers chased off-system (M-02, M-03, F-02) | Migration 0011 `procurement.supplier_followups`; capabilities write drafts; list/edit/send endpoints via execution service in the RFQ/PO thread | PR-BR-07, WF-04 step 5 | `models/procurement.py`, `migrations/versions/0011_*`, `agents/procurement/capabilities.py`, `api/procurement.py`, `db.py` | S-3 | Medium (new table; additive) | 4 | Migration up/down test; send once per key; thread `in_reply_to`; `verify_database.py` 16/16 |
| 1.5 | UAT controls untested | Unproven gates (M-12) | Tests for AP-DISC, credit hold, AP-DEL-COMMIT, unapproved supplier selection, FX, approval expiry, delegation, scheduler jobs | P-04 §11, UAT tables | `tests/` | — | None | 3 | All listed IDs green; RTM rows updated to TESTED |
| 1.6 | Finance cannot read audit | P-04 §8 (M-09, F-04) | Add `finance` to `audit.read` (backend and `roles.ts` mirror) | P-04 §8 | `core/security.py`, frontend `constants` | — | Low | 0.25 | `fail::rbac` case |

**Stage 1 total ≈ 12 dd.** Items 1.1, 1.5, 1.6 are safe and reversible; 1.3 and 1.4 change behaviour visible to users (notifications, new send path) and need Sales Head / Purchase Manager UAT.

## Stage 2 — Correctness at volume and missing reports (backend, P2)

| # | Current | Problem | Improvement | Justification | Affected files | Deps | Risk | Effort | Verification |
|---|---|---|---|---|---|---|---|---|---|
| 2.1 | Dashboards count capped lists in the browser | Wrong KPIs above 50/100 rows (M-10) | `GET /sales/summary`, `GET /procurement/summary` (SQL counts + `as_of`) | P-05 §4 | `api/sales.py`, `api/procurement.py`, reports modules | — | Low | 1.5 | Counts equal SQL with 500 seeded rows |
| 2.2 | List endpoints load all rows, N+1, page in Python | Slow at volume (D-1) | SQL filters, joins, `LIMIT/OFFSET`; same visibility predicate | P-09 §2 | `api/sales.py`, `api/procurement.py`, `api/deps.py` | — | Medium: row-visibility regressions | 3 | Existing RBAC tests + new paging tests; p95 timing with 5k rows |
| 2.3 | Daily summary incomplete; no AG-04 evening summary | P-02 §10 not met (M-05) | Shared builder; artifact per agent per day; JOB-08 for both | P-02 §10, §16 | `platform/` new module, both report capabilities, `scheduler.py` | — | Low | 2 | Artifact has six sections; job test |
| 2.4 | No OUT-SA-09 / cycle time | Missing outputs (M-06) | Report kinds `order_summary`, `performance` | AG-02 §10 | `agents/sales/reports.py`, `api/sales.py` | — | Low | 1 | API tests |
| 2.5 | Agent status lacks health/24 h failures/last exception | D-AGT incomplete (M-07) | Extend `/agents` | P-05 §7 | `api/platform.py` | — | Low | 1 | Induced failure → degraded |
| 2.6 | JOB-10 expires drafts/pending quotes leaving approval/workflow untouched | Inconsistent states | Expire sent/approved; expire pending approvals via the approval engine | SA-BR-03 | `platform/scheduler.py` | — | Low | 0.5 | Job test |
| 2.7 | JOB-03 drafts reminders daily | Notification noise (P-01 §9) | Cadence from policy | AG-04 §7.3 | `scheduler.py`, `policies.py` | S-4 | Low | 0.5 | Job test |
| 2.8 | `/procurement/items` duplicates `/items` | Duplicate API | Alias + deprecation note | — | `api/procurement.py`, frontend hook | — | Low | 0.25 | Frontend uses `/items` |
| 2.9 | Sales RFQ attachments not parsed | Retyping (M-11) | Reuse `documents.py` for sales attachments | SA-BR-08 | `agents/sales/capabilities.py`, `extraction.py` | — | Medium (extraction quality) | 2 | Golden RFQ PDF → lines; fixture eval |
| 2.10 | Policy edits by one admin | F-03 | Restrict approval-related keys; add `If-Match`; optional second approver | P-04 §5.1 | `api/platform.py`, `security.py` | S-5 | Low | 1 | RBAC tests |

**Stage 2 total ≈ 13 dd.**

## Stage 3 — Frontend information architecture (P2)

Do in three releasable steps so each can be reverted alone. Every removed route becomes a redirect with its filter for one release.

| Step | Changes | Affected (agent-frontend) | Risk | Effort | Verification |
|---|---|---|---|---|---|
| 3a Low-risk merges | Execution history → Agent monitor `?agent=AG-04`; Operations & cost → Agent monitor "AI usage" tab; Notifications out of sidebar (bell "View all"); Mail simulator hidden outside dev; Approvals first in sidebar; Admin group | `constants/screens.ts`, `router.tsx`, agent-monitor and operations pages | Low | 2 | a11y spec; redirects; role sidebar snapshot tests |
| 3b Sales | RFQ management → Enquiries view; Inventory page removed (panel stays); Communications → Quotations "Follow-ups due" view + quotation Follow-ups tab; Activity → tabs on Enquiry/Quotation/Customer 360; dashboards use `/sales/summary` | `features/sales/**` | Medium (salesperson workflow) | 4 | Chapter 13 E2E; follow-up send from quotation; UAT with Sales Head |
| 3c Procurement | Shortages → Requisitions tab; Supplier quotations list → RFQ views/tab; Comparisons list → RFQ "Ready to select"; Selection → dialog on Comparison; PO tracking → PO views; Communications → Emails tabs; reminders/delay follow-up UI (from 1.4); dashboard uses `/procurement/summary` | `features/procurement/**` | Medium (purchase workflow) | 5 | Chapter 13 E2E (selection via dialog); UAT with Purchase Manager |

Also: replace capability codes and approval-action codes in business headings with plain words (keep codes in Agent monitor and tooltips). Update `docs/screen-coverage.md` to map each screen ID → route + tab. **Stage 3 total ≈ 11 dd.**

## Stage 4 — Clean-up and technical debt (P3)

| # | Change | Affected | Risk | Effort | Verification |
|---|---|---|---|---|---|
| 4.1 | Remove 9 unused tool registrations; move 3 test-used ones to test-local registrations; re-label TL-SA-05 as CODE | `agents/tool_registry.py`, tests | Low | 0.5 | pytest; Agent monitor allowlist shows 2 read tools |
| 4.2 | Merge runtime skills 18 → 13 (guardrails, sales templates, procurement templates, lost-reasons into reply intent) with major version bumps | `skills/`, callers' `major=` pins | Low–medium | 2 | `skills check` 0 errors; fixture `skill_eval` 100 %; pytest |
| 4.3 | Merge `/llm/stats` + `/usage/*` | `api/llm.py`, `api/usage.py`, frontend AI usage tab | Low | 1 | API + UI tests |
| 4.4 | `response_model` on approval, quotation, PO routes first | `app/api`, `app/schemas` | Medium (contract drift) | 3 | OpenAPI diff; frontend types regenerated |
| 4.5 | Trace retention (after OQ-28) | `scheduler.py` | Low | 0.5 | Job test |
| 4.6 | Label master-data projections in `data-ownership.md` | docs | None | 0.25 | Review |

**Stage 4 total ≈ 7 dd.**

## Stage 5 — Deferred / future (not planned)

MCP read-only server; Master Agent chat; WF-03, WF-05; Marketing handover; parallel peer calls in WF-01 (after live-latency measurement); XLSX export (if S-6 requires); assign-human-follow-up from alerts (P-05 §8, if confirmed); supplier capability model; similarity search; live adapters as dependencies arrive (DP-01…04, DP-16).

## Safe vs business-critical changes

| Safe, reversible (no data or behaviour change for users) | Business-critical (behaviour visible to users or external parties; needs owner UAT) |
|---|---|
| 1.1, 1.5, 1.6, 2.1, 2.4, 2.5, 2.8, 4.1, 4.3, 4.5, 4.6, step 3a | 1.2 (follow-up governance), 1.3 (SLA notifications), 1.4 (new supplier emails + migration), 2.2 (row visibility), 2.3, 2.6, 2.7, 2.9 (extraction), 2.10 (who edits policies), steps 3b and 3c (users' daily screens), 4.2 (prompt packaging), 4.4 (API contracts) |

**Overall ≈ 43 developer-days** across stages 1–4.

## Progress and re-estimate (04-Dec-2026, after Stage 1)

**Stage 1 delivered** (branch `feat/stage1-governance`, not yet committed):
- 1.1, 1.2 and 1.6 are done as specified.
- 1.4 is done with migration **0013**, not 0011: 0011 is the Outlook branch's `mail_connections`, and 0012 is the follow-up content version.
- 1.2 grew to an approval through the existing engine (S-2) rather than only a hash.

Test evidence is in `docs/implementation/testing-status.md`.

| Item | Planned | Actual / remaining | Note |
|---|---|---|---|
| 1.1 | 0.5 | done | |
| 1.2 | 1 | done (≈2) | S-2 asked for a full approval record, not only a hash |
| 1.4 | 4 | done (≈4) | backend only; the supplier follow-up UI moves to Stage 3c |
| 1.6 | 0.25 | done | |
| 1.3 SLA | 3 | moved to Stage 2 | needs the SLA policy assumptions recorded first |
| 1.5 UAT control tests | 3 | moved to Stage 2 | |
| 2.10 policy governance (S-5) | 1 | **2.5**, moved to the start of Stage 2 | S-5 adds versioning, history, effective date and role separation from platform admin; no agent write path |
| New: send-window enforcement (S-8, P-01 §11) | — | 1 | the rule is definitive; the window is an ASSUMPTION (OQ-17) |
| New: supplier follow-up UI (RFQ Reminders tab, delay pack send) | — | 1.5 (Stage 3c) | the API exists |
| New: UI test for the follow-up approval flow | — | 0.5 (Stage 3b) | MSW fixtures need follow-up rows |

**Revised remaining effort:**
- Stage 2 ≈ 21.5 dd: 13 + 3 + 3 + 1.5 extra for S-5 + 1 for S-8.
- Stage 3 ≈ 13 dd.
- Stage 4 ≈ 7 dd.

That is **≈ 41.5 dd remaining**, or about 48 dd overall including the ≈ 6.75 dd of Stage 1 work already done, up from the earlier 43.

**Stage 2 order:**
1. 2.10 / S-5 policy governance.
2. SLA (1.3).
3. Aggregate KPIs (2.1).
4. Daily summaries (2.3).
5. Send window (S-8).
6. UAT control tests (1.5).
7. The remaining 2.x items.

## Progress and re-estimate (04-Dec-2026, after Stage 2 part 1)

**Delivered** on branch `feat/stage2-operations` (both repositories, not merged or pushed). Evidence is in `testing-status.md`; decisions are ADR-018 to ADR-021.

| Item | Planned | Actual | Note |
|---|---|---|---|
| 2.10 / S-5 policy governance | 2.5 | ≈ 2.5 | migration 0015, history UI |
| 1.3 SLA | 3 | ≈ 3.5 | migration 0016 on three tables; UI badges and banners added |
| 2.1 dashboard aggregates | 1.5 | ≈ 1.5 | both dashboards switched to the endpoints (part of 3b/3c done early) |
| 2.3 daily summaries | 2 | ≈ 2.5 | includes the Agent monitor tab |
| S-8 send window | 1 | ≈ 2 | deferral, resend, override and UI were more than the estimate |
| 1.5 UAT control tests | 3 | ≈ 1.5 | many controls were already covered; 12 new tests and the matrix |
| **Total** | **13** | **≈ 13.5** | |

**Remaining effort:**
- **Stage 2, rest ≈ 8.25 dd:** 2.2 (3), 2.4 (1), 2.5 (1), 2.6 (0.5), 2.7 (0.5, needs S-4), 2.8 (0.25), 2.9 (2).
- **Stage 2 follow-ups ≈ 1.5 dd:** partial UAT rows (UAT-SA-03 history, UAT-PR-03 tax line) and per-job tests for the jobs without one.
- **Stage 3 ≈ 12.5 dd:** 13 less 0.5, because both dashboards already read the summary endpoints.
- **Stage 4 ≈ 7 dd.**

That is **≈ 29.25 dd remaining**, down from 41.5. Overall it is ≈ 49.5 dd: 6.75 for Stage 1, 13.5 for Stage 2 so far, and 29.25 remaining. The increase of ≈ 1.5 dd over the previous 48 comes from SLA UI and the send-window work.

Business-owner UAT effort is not in these figures. It is the owners' time, not developer time.

## Stage 2 reconciliation and Stage 3 result (04-Dec-2026)

Branch `feat/stage3-ui-consolidation` in both repositories. Not merged or pushed.

**What the remaining 8.25 dd of Stage 2 actually is.** Business-owner UAT is not developer effort, so it does not count
toward the total. Non-blocking UAT does not block development.

| Category | Items | dd | Status / note |
|---|---|---|---|
| Mandatory, not implemented | 2.2 SQL paging of lists (3); 2.4 order summary + performance reports, OUT-SA-09 (1); 2.5 agent health on `/agents` (1); 2.9 sales RFQ attachment parsing, SA-BR-08 (2) | 7 | Not started. 2.2 matters at volume. Until it is done, the console says when a list is capped and computes no totals from a capped list (dashboards use the summary endpoints) |
| Implemented, untested | Scheduler jobs JOB-02/04/06/07/10/11/13 | 0 | Done: `tests/test_jobs.py` |
| Partially verified → verified | UAT-SA-03 history; UAT-PR-01 350 kg; UAT-PR-03 Excel tax line | 0 | Automated (`tests/test_stage2_gaps.py`). UAT-PR-03 found a fixture-extractor defect, now fixed |
| Implemented in this pass | 2.6 JOB-10 expiry consistency | 0.5 (done) | Pending approvals now expire with the quotation |
| Pending business decision | 2.7 reminder cadence (S-4); Finance/Management financial-policy rights (A-S5-1, still PROPOSED); send-window enforcement (S-8, off); P1–P4 alert classification (A-S2-SUM-1, reported unavailable) | 0.5 | 2.7 waits for S-4. The others need no code until decided |
| Pending live integration | Real Outlook send (needs explicit authorisation of recipient and message); LiteLLM gateway harness (17 skipped tests); paid live smoke (2 skipped) | — | Kept PENDING. Simulator mode only |
| Formal UAT | Owner sign-off on every UAT row (Sales Head, Purchase Manager, IT) | owners' time | All PENDING; none marked approved |
| Optional | 2.8 `/procurement/items` alias (0.25) | 0.25 | Duplicate endpoint, harmless |
| Out of scope | UAT-SA-08 Master Agent figure (AG-00) | 0 | Reported unavailable (OQ-23, ADR-003) |
| Incorrect estimates | Stage 2 follow-ups 1.5 → ≈ 1; JOB-10 0.5 as planned; Stage 3 12 (net of the carry-over) → ≈ 11 | −1.5 | |

**Stage 3 (frontend consolidation): delivered ≈ 11 dd against 12.5 planned.** The details are in agent-frontend
`docs/route-migration.md` and `docs/screen-coverage.md`.
- The sidebar went from 29 items to 16 in production, plus the Mail simulator in development for admins and operators.
- Screen routes went from 49 to 36. 21 redirects keep old links working with ids and parameters, and every screen ID is still reachable.
- One backend change: the JOB-02 notification link now opens the follow-up (`/sales/followups/{id}`). No schema or API contract change.
- Not done: replacing capability and approval-action codes in business headings with plain words (≈ 0.5). It moves to Stage 4.

**Remaining effort ≈ 15.25 dd:**
- Stage 2 mandatory: 7.
- Stage 2 blocked on S-4: 0.5.
- Stage 2 optional: 0.25.
- Stage 3 carry-over: 0.5.
- Stage 4: 7.

That is down from 29.25. Overall the estimate is ≈ 48 dd: 6.75 for Stage 1, 15 for Stage 2 so far (13.5 + 0.5 for JOB-10 + ≈ 1 for the follow-ups), 11 for Stage 3, and 15.25 remaining. That is 1.5 dd under the previous 49.5, because the follow-ups took ≈ 0.5 less and Stage 3 ≈ 1 less than estimated. Owner UAT is extra and is the owners' time.
