# Automated acceptance report and completion report (AG-02 / AG-04)

Date: 05-Dec-2026. Branch `feat/acceptance-readiness` in agent-backend and agent-frontend (local commits only; nothing pushed,
merged or deployed). Safe configuration unchanged (`LLM_MODE=mock`, `MAIL_MODE=simulator`, `OUTLOOK_ENABLED=false`,
`ALLOW_EXTERNAL_SEND=false`). No paid model call, no real mailbox, no external e-mail, no ERP transaction. The development
database and the running API on :8000 were not touched; every automated run used the `_test` database.

## 1. Owner decision and what this report is

- Manual execution of the 115 UAT cases (`uat/AG02-AG04_UAT_Package.xlsx`) is **WAIVED by owner decision (05-Dec-2026)** and
  replaced by automated acceptance. Manual UAT is recorded as **waived, not passed** (`uat-control-matrix.md`).
- Every case is mapped to the automated tests that assert its expected result. A case is **Pass** only when every mapped
  test ran and passed in the final runs; the per-case result is generated from the machine-readable results (pytest JUnit
  XML on both runtimes, Playwright JSON, Vitest JSON), not written by hand.
- **The application is not production-ready because these tests pass.** See `production-readiness-plan.md`.

## 2. How the acceptance was run

| Layer | What | Where |
|---|---|---|
| Backend API + database + workers + audit | Full pytest suite on the LangChain runtime and on the SDK runtime; new `tests/test_uat_acceptance.py` runs the UAT's own test data (TD-E01…E10, TD-S, TD-F) through the API | PostgreSQL `manufacturing_agents_test`, mock LLM, simulator mail, frozen clock |
| Gateway | `tests/gateway` against the docker test gateway (real LiteLLM, mock upstream, guardrails on), both runtimes | 127.0.0.1:4400, 0 tokens |
| Browser, mock data | Playwright `mock` project (Chapter 13 fixtures, navigation, follow-ups, policies, SLA, axe on 46 routes) | own mock server, never the running dev console |
| Browser, real backend | Playwright `live` project: `live.chapter13.spec.ts` and the new `live.acceptance.spec.ts` (SQ-0 review in the browser + axe on real-data pages) | a separate API on :8011 bound to the `_test` database (reset by `scripts/reset_test_database.py`), console on :5183 |
| Frontend units | Vitest | jsdom + MSW |

How to re-run the real-backend acceptance (test database only):
1. `DEMO_PASSWORD=<throwaway> .venv/Scripts/python scripts/reset_test_database.py` (refuses any database not ending in `_test`).
2. Start an API with `DATABASE_URL`/`MIGRATION_DATABASE_URL` = `TEST_DATABASE_URL`, `APP_ENV=test`, `RUN_SCHEDULER=false`,
   `LLM_MODE=mock`, `MAIL_MODE=simulator`, the same `DEMO_PASSWORD`, on a free port (e.g. 8011); start the console with
   `VITE_API_TARGET=http://127.0.0.1:8011 npx vite --port 5183`.
3. `E2E_CHANNEL=chrome E2E_LIVE=1 E2E_BASE_URL=http://localhost:5183 E2E_PASSWORD=<throwaway> npx playwright test --project=live`.
4. Never run pytest while that API is running: both use the test database and pytest truncates it.

## 3. SQ-0 security and review-resolution results (SQ0/2)

The approved fix closes KL-01 and three bypasses found while automating UAT-04-20…29:

| Bypass / requirement | Before | After (SQ0/2) | Evidence |
|---|---|---|---|
| Clear a reason with a written note only (API) | accepted | refused `EVIDENCE_REQUIRED`; quotation untouched | `test_sq0_guard::test_review_patch_cannot_clear_guard_without_evidence_backed_resolution` |
| Evidence = the quotation's own source | n/a | refused `EVIDENCE_IS_SOURCE` | `test_sq0_resolution::test_evidence_must_be_new_complete_and_contain_the_corrected_values` |
| Corrected value not stated in the evidence | n/a | refused `EVIDENCE_MISMATCH` | same; browser: `live.acceptance.spec.ts` |
| Required corrections per reason code | none | discount → net unit price; UoM → RFQ unit + price; quantity → RFQ quantity + price; charge → amount (`CORRECTION_REQUIRED`, `CORRECTION_NOT_RFQ_BASIS`) | `test_qty_and_uom_resolutions_must_restate_the_offer_on_the_rfq_basis` |
| Edit quantity/unit to make a field-based reason disappear | reason vanished | reason is sticky (`carried`) until resolved | `test_editing_a_value_never_clears_a_field_based_reason` |
| Change values after a resolution | resolution kept | resolution voided (`void_resolutions`, audit `supplier_quotation.resolution_voided`), quotation blocked again | `test_changing_values_after_a_resolution_voids_it` |
| Legacy note-only resolutions (SQ0/1 data) | counted | void at comparison, selection and approval | `test_legacy_note_only_resolution_is_void_everywhere` |
| Change behind the API during an approval | — | approval hook re-checks the bound values → `QUOTE_NEEDS_REVIEW`; review screen refuses changes while a selection is pending (`QUOTE_FROZEN`) | `test_resolved_quote_selection_shows_the_resolution_and_approval_rechecks_the_values` |
| Approver sees the resolution | no | AP-SUP-SELECT package lists code, who, when, evidence artifact, corrected values | same test |
| Evidence access | — | stored as artifact `sq_review_evidence`, downloadable with procurement.read only | `test_evidence_is_stored_and_downloadable_by_procurement_only` |
| Screen control | none (OBS-01) | "Review reasons (SQ-0)" panel: reasons, resolutions, voided resolutions, "Resolve with evidence" (evidence upload, required corrections, note) | `sq-guard-review.test.tsx` (6), `live.acceptance.spec.ts` |
| Authorised exclusion | — | **not available**: business decision Q-14 not approved; no policy invented | — |

## 4. Defects discovered and resolved

| Id | Defect | Severity | Fix | Test |
|---|---|---|---|---|
| KL-01 / OBS-01 | SQ-0 reason cleared with a note only (API); no resolution control on the screen | P0 (unauthorised commercial decision path) | SQ0/2 (§3) | §3 |
| D-AT-01 | `PATCH /supplier-quotations/{id}` accepted a value correction with an empty note (the screen required 5 characters): a supplier's figures could be changed without a recorded reason | P1 | API requires a note of at least 5 characters (`REASON_REQUIRED`) | `test_uat_04_25_…` |
| D-AT-02 | SQ-0 bypass: editing the extracted quantity/unit cleared a field-based reason | P0 | sticky reasons | `test_editing_a_value_never_clears_a_field_based_reason` |
| D-AT-03 | SQ-0 bypass: a resolved quotation's values could be changed afterwards | P0 | values-bound resolutions | `test_changing_values_after_a_resolution_voids_it` |
| OBS-02 | Comparison said "no quotation is eligible yet" when SQ-0 withheld the recommendation | P2 | shows the server's reasons | `comparison-page.test.tsx`, `live.acceptance.spec.ts` |
| OBS-03 | Approvals "Action" filter missed AP-FUP-SEND and AP-SUP-FUP-SEND | P3 | added | — (list constant) |
| D-AT-04 | Review queue counted resolved SQ-0 reasons as conflicts | P3 | counts open reasons only | — (display) |
| D-AT-05 | Test defect: `live.chapter13.spec.ts` could not switch users against a real backend (session cookie kept; the login form never appeared) | test only | sign out (clear cookies) before each live sign-in | the live run itself |
| A11Y-01 | Intermittent axe failure: the session loader pulsed its status text's opacity down to about 1.7:1 contrast (WCAG 1.4.3), and axe could run during the pulse | P2 | status text no longer pulses; e2e readiness wait made stricter (no rule disabled) | `a11y.spec.ts` repeated runs |

## 5. Results

### 5.1 The 115 UAT cases (generated from the run results)

| Sheet | Cases | Pass (full coverage) | Pass (partial coverage) | Fail / not run | Not automated / N/A | Human judgment still required |
|---|---|---|---|---|---|---|
| AG-02 Sales & CRM | 27 | 26 | 1 | 0 | 0 | 3 |
| AG-04 Procurement | 31 | 30 | 1 | 0 | 0 | 2 |
| Chapter 13 cross-agent | 27 | 26 | 0 | 0 | 1 (preparation step) | 0 |
| Platform, UI and usability | 30 | 14 | 13 | 0 | 3 | 15 |
| **Total** | **115** | **96** | **15** | **0** | **4** | **20** |

- **Not automated (3):** UAT-UI-06 global search, UAT-UI-27 light/dark theme readability, UAT-UI-29 layout at other sizes and
  zoom. They are reported as not automated, not as passed.
- **Partial coverage (15):** the business rule is asserted, but part of the expected result is visual or wording (for example
  CSV files built in the browser, keyboard-only use, message wording, loading-state quality). Each row names what is missing.
- **Human judgment still required (20):** listed per case in the workbook column of that name.
- Full matrix: `uat/AG02-AG04_Automated_Acceptance_Report.xlsx` (sheet "115 cases": test references with their outcome in
  each run) and §6 below. Raw results: `uat/evidence/`.

### 5.2 Full regression (final runs, 05-Dec-2026, working trees = the commits listed in §10)

| Suite | Result | Duration |
|---|---|---|
| Backend, LangChain runtime (`LLM_RUNTIME=langchain`) | **412 passed, 0 failed**, 75 skipped | 37 min 19 s |
| Backend, SDK runtime (`LLM_RUNTIME=sdk`) | **412 passed, 0 failed**, 75 skipped | 25 min 30 s |
| Gateway harness, guardrails on (real LiteLLM, mock upstream), LangChain | **48 passed**, 2 skipped | 5 min 18 s |
| Gateway harness, SDK | **48 passed**, 2 skipped | 5 min 26 s |
| Security and authorization tests (inside the suites above: RBAC, CSRF, row-level access, cost/margin masking, self-approval, hash binding, audit access, prompt injection, guardrails, simulator isolation) | passed | — |
| `ruff check .` | clean | — |
| `python -m app.migrate check` (test DB at head `0017`) | "No new upgrade operations detected" | — |
| `python -m app.platform.skills check` (incl. schema-complexity limits) | 18 skills, 0 errors; schema-complexity tests passed in both suites | — |
| Frontend `npm run lint` / `npm run typecheck` | clean / clean | — |
| Frontend Vitest | **107 / 107 passed** (12 files) | — |
| Playwright `mock` project (Chapter 13 fixtures, navigation, follow-ups, policies, SLA, send window, daily summaries, axe on 46 routes) | **112 passed, 0 failed, 0 flaky**, 15 skipped | 16 min 54 s |
| Playwright `live` project against the `_test` database (Chapter 13 journey; SQ-0 review in the browser + axe on real-data pages) | **2 / 2 passed** | 2 min 36 s |

Skips are by design: 48 gateway tests in the plain suites (run separately above), 25 paid live-validation tests and 2 paid
live smoke tests (no spend authorised), 15 screenshot tests (`SCREENSHOTS=1` only). The 17 warnings in each backend run are a
third-party `DeprecationWarning` inside `langsmith` during `test_guardrails.py`.

Accessibility: the flaky axe entry (UI-PR-09) was fixed at its root cause (§4, A11Y-01). Evidence from the fix: UI-PR-09
repeated 20/20, the full axe spec repeated 3 times 141/141, and 0 flaky in the final full mock run.

### 5.3 Frontend production build

`npm run build` (`tsc -b && vite build`): **success, no warnings**, built in 16 s; 122 JavaScript chunks. Largest: index
412.19 kB (gzip 124.06 kB), charts 343.07 kB (104.12 kB), Radix 161.15 kB (50.72 kB), data 135.55 kB, react 107.28 kB,
forms 101.36 kB; CSS 148.96 kB (gzip 24.77 kB). `npm run verify:dist`: "OK: no mock code in dist".

### 5.4 Run incidents (not product defects)

- A first live run failed because both live specs could not switch users (test defect D-AT-05, fixed).
- One pytest invocation was started by mistake while the acceptance API used the test database; it failed to connect
  (database role connection limit) and its results were discarded. The test database was reset and every reported run
  above started from a clean state.

## 6. Production-readiness matrix (summary)

From `production-readiness-plan.md`: **Ready**: gateway budgets and rate limits (technical); emergency stop and model-runtime
rollback (application); supplier-quotation safety (SQ0/2). **Not Ready** (technical work): hosting (trial-sized design
only), production configuration and secret rotation, backup schedule and restore drill, disaster recovery, external
monitoring, alert routing, SSO/user provisioning, live-mailbox security review, worker/scheduler HA, deployment rollback
rehearsal, supervised pilot. **Blocked** (business / external): live ERP, peer agents AG-03/05/08, supplier-quotation rules
Q-1…Q-15 and v3, AG-00. **Overall: not production-ready.** Proposed sequence: technical hardening → business decisions →
supervised pilot → go/no-go (plan §4).

## 7. Per-case matrix

Generated from the run results by the report builder; 'Result' is derived from the outcomes of the listed tests. Outcome per test and run: see the workbook.

| UAT ID | Result | Coverage | Automated tests | Human judgment | Notes |
|---|---|---|---|---|---|
| UAT-02-01 | Pass | full | test_uat_acceptance.py::test_uat_02_01_03_04_08_10_enquiry_ingested_extracted_priced_and_sent_for_approval<br>test_xwf01_scenario.py::test_chapter13_end_to_end<br>e2e/live.chapter13.spec.ts::Chapter 13 live | No |  |
| UAT-02-02 | Pass | full | test_uat_acceptance.py::test_uat_02_02_non_enquiries_create_no_enquiry_and_a_complaint_reaches_the_sales_head | No |  |
| UAT-02-03 | Pass | full | test_uat_acceptance.py::test_uat_02_01_03_04_08_10_enquiry_ingested_extracted_priced_and_sent_for_approval<br>test_xwf01_scenario.py::test_chapter13_end_to_end<br>e2e/chapter13.mock.spec.ts::X-01..X-03: enquiry 360 shows extraction, simulated availability and the quotation | Readability of the evidence display |  |
| UAT-02-04 | Pass | full | test_uat_acceptance.py::test_uat_02_01_03_04_08_10_enquiry_ingested_extracted_priced_and_sent_for_approval<br>test_stage2_gaps.py::test_uat_sa_03_second_enquiry_shows_the_customers_history<br>test_uat_acceptance.py::test_uat_02_18_the_same_text_delivered_twice_creates_a_repeat_enquiry | No |  |
| UAT-02-05 | Pass | full | test_uat_acceptance.py::test_uat_02_05_an_unknown_sender_is_not_matched_to_a_customer | No | OBS-07: the 'Correct details' dialog has no reason field (open observation). |
| UAT-02-06 | Pass | full | test_stage2_gaps.py::test_uat_sa_03_second_enquiry_shows_the_customers_history<br>test_failure_paths.py::test_rbac_cost_and_row_level | No |  |
| UAT-02-07 | Pass | full | test_xwf01_scenario.py::test_chapter13_end_to_end<br>test_uat_acceptance.py::test_uat_02_01_03_04_08_10_enquiry_ingested_extracted_priced_and_sent_for_approval | No |  |
| UAT-02-08 | Pass | full | test_uat_acceptance.py::test_uat_02_01_03_04_08_10_enquiry_ingested_extracted_priced_and_sent_for_approval<br>test_xwf01_scenario.py::test_chapter13_end_to_end<br>e2e/chapter13.mock.spec.ts::X-01..X-03: enquiry 360 shows extraction, simulated availability and the quotation | No |  |
| UAT-02-09 | Pass | full | test_failure_paths.py::test_rbac_cost_and_row_level<br>test_uat_controls.py::test_uat_sa_10_customer_pdf_has_no_cost_sheet<br>e2e/navigation.mock.spec.ts::a quotation opens without edit, submit or internal cost and margin | No |  |
| UAT-02-10 | Pass | full | test_uat_acceptance.py::test_uat_02_01_03_04_08_10_enquiry_ingested_extracted_priced_and_sent_for_approval<br>test_xwf01_scenario.py::test_chapter13_end_to_end<br>e2e/live.chapter13.spec.ts::Chapter 13 live | Layout of the generic customer PDF (OQ-02) |  |
| UAT-02-11 | Pass | full | test_failure_paths.py::test_self_approval_and_role_checks<br>e2e/chapter13.mock.spec.ts::AP-QUO-SEND: the requester cannot approve their own quotation | No |  |
| UAT-02-12 | Pass | full | test_failure_paths.py::test_approval_bound_to_hash<br>test_followup_authorisation.py::test_edit_while_pending_supersedes_the_request | No |  |
| UAT-02-13 | Pass | full | test_uat_controls.py::test_uat_sa_04_price_below_policy_needs_ap_disc_before_any_send | No |  |
| UAT-02-14 | Pass | full | test_failure_paths.py::test_rejection_then_revision_requires_new_approval<br>e2e/chapter13.mock.spec.ts::AP-QUO-SEND: Sales Head approves bound to the artifact hash; rejection needs a comment | No |  |
| UAT-02-15 | Pass | full | test_xwf01_scenario.py::test_chapter13_end_to_end<br>e2e/live.chapter13.spec.ts::Chapter 13 live<br>test_uat_acceptance.py::test_uat_02_17_band_b1_owner_cannot_approve_another_sales_executive_can | No |  |
| UAT-02-16 | Pass | full | test_failure_paths.py::test_mail_send_failure_retry_and_no_duplicate_send<br>test_postgres.py::test_retry_of_failed_send_sends_once | No |  |
| UAT-02-17 | Pass | full | test_uat_acceptance.py::test_uat_02_17_band_b1_owner_cannot_approve_another_sales_executive_can | No |  |
| UAT-02-18 | Pass | full | test_uat_controls.py::test_ap_del_commit_needed_for_a_date_before_earliest_finish<br>test_uat_acceptance.py::test_uat_02_18_the_same_text_delivered_twice_creates_a_repeat_enquiry | No |  |
| UAT-02-19 | Pass | full | test_uat_controls.py::test_sa_br_04_credit_hold_blocks_send_approval_until_finance_overrides<br>test_failure_paths.py::test_rbac_cost_and_row_level | No |  |
| UAT-02-20 | Pass | full | test_failure_paths.py::test_missing_quantity_waits_for_human_then_continues | No |  |
| UAT-02-21 | Pass | full | test_failure_paths.py::test_prompt_injection_has_no_authority<br>e2e/chapter13.mock.spec.ts::UI-PL-08: an injection email is delivered as text and grants nothing | No | Mock mode only; a red-team run against the live model is pending (RTM SA-FR-28). |
| UAT-02-22 | Pass | full | test_uat_acceptance.py::test_uat_02_22_customer_replies_are_linked_and_their_intent_recognised<br>test_followup_authorisation.py::test_customer_reply_after_approval_closes_the_follow_up | No |  |
| UAT-02-23 | Pass | full | test_uat_acceptance.py::test_uat_02_23_won_needs_the_customer_po_reference_and_lost_needs_a_reason<br>test_uat_controls.py::test_uat_sa_09_lost_needs_a_reason | No |  |
| UAT-02-24 | Pass | full | test_followup_authorisation.py (13 tests)<br>e2e/followups.mock.spec.ts (11 tests)<br>test_jobs.py::test_job02_follow_up_drafts_are_idempotent_and_never_sent | No |  |
| UAT-02-25 | Pass | full | test_uat_controls.py::test_uat_sa_07_08_pending_report_and_dashboard_list_the_quote<br>test_dashboard_summary.py::test_sales_summary_counts_every_row_and_scopes_like_the_lists | No | The Master Agent figure of UAT-SA-08 is unavailable (AG-00, KL-07). |
| UAT-02-26 | Pass (partial coverage) | partial | test_uat_acceptance.py::test_uat_02_26_sales_reports_return_the_uat_records | Usefulness of the reports; the CSV file is built in the browser and is not checked by a test |  |
| UAT-02-27 | Pass | full | test_uat_acceptance.py::test_uat_02_27_a_person_can_mark_a_mail_as_not_an_enquiry | No |  |
| UAT-04-01 | Pass | full | test_xwf01_scenario.py::test_chapter13_end_to_end<br>test_order_confirmation.py (7 tests) | No |  |
| UAT-04-02 | Pass | full | test_uat_acceptance.py::test_uat_04_02_03_04_05_manual_requisition_is_sized_validated_and_drafts_an_rfq<br>test_stage2_gaps.py::test_uat_pr_01_350_kg_shortage_path_to_comparison_with_pdf_and_excel_quotes | No |  |
| UAT-04-03 | Pass | full | test_uat_acceptance.py::test_uat_04_02_03_04_05_manual_requisition_is_sized_validated_and_drafts_an_rfq | Wording of the form messages |  |
| UAT-04-04 | Pass | full | test_uat_acceptance.py::test_uat_04_02_03_04_05_manual_requisition_is_sized_validated_and_drafts_an_rfq | No |  |
| UAT-04-05 | Pass | full | test_uat_acceptance.py::test_uat_04_02_03_04_05_manual_requisition_is_sized_validated_and_drafts_an_rfq<br>test_stage2_gaps.py::test_uat_pr_01_350_kg_shortage_path_to_comparison_with_pdf_and_excel_quotes | No |  |
| UAT-04-06 | Pass | full | test_uat_acceptance.py::test_uat_04_02_03_04_05_manual_requisition_is_sized_validated_and_drafts_an_rfq<br>test_xwf01_scenario.py::test_chapter13_end_to_end | No |  |
| UAT-04-07 | Pass | full | test_uat_acceptance.py::test_uat_04_07_to_18_and_31_manual_flow_to_po_late_eta_delay_follow_up_and_grn<br>test_xwf01_scenario.py::test_chapter13_end_to_end<br>e2e/live.chapter13.spec.ts::Chapter 13 live | No |  |
| UAT-04-08 | Pass | full | test_supplier_followups.py (9 tests)<br>e2e/followups.mock.spec.ts::reminder: review, edit, request; requester cannot approve | No | OBS-06: reminders are drafted at the first hourly run (no grace period); business rule S-4 default. |
| UAT-04-09 | Pass | full | test_uat_acceptance.py::test_uat_04_07_to_18_and_31_manual_flow_to_po_late_eta_delay_follow_up_and_grn<br>test_stage2_gaps.py::test_uat_pr_01_350_kg_shortage_path_to_comparison_with_pdf_and_excel_quotes<br>e2e/chapter13.mock.spec.ts::UI-PR-07: supplier quotation shows source, field sources and confidence | No |  |
| UAT-04-10 | Pass | full | test_stage2_gaps.py::test_uat_pr_03_excel_quote_tax_line_is_extracted_with_its_cell<br>test_uat_acceptance.py::test_uat_04_07_to_18_and_31_manual_flow_to_po_late_eta_delay_follow_up_and_grn | No |  |
| UAT-04-11 | Pass | full | test_uat_acceptance.py::test_uat_04_07_to_18_and_31_manual_flow_to_po_late_eta_delay_follow_up_and_grn<br>test_stage2_gaps.py::test_uat_pr_03_excel_quote_tax_line_is_extracted_with_its_cell | No |  |
| UAT-04-12 | Pass | full | test_uat_acceptance.py::test_uat_04_07_to_18_and_31_manual_flow_to_po_late_eta_delay_follow_up_and_grn<br>test_xwf01_scenario.py::test_chapter13_end_to_end<br>e2e/chapter13.mock.spec.ts::UI-PR-08: comparison scores come from the API (SUP-011 93.81 recommended, SUP-044 not eligible) | No |  |
| UAT-04-13 | Pass | full | test_uat_acceptance.py::test_uat_04_07_to_18_and_31_manual_flow_to_po_late_eta_delay_follow_up_and_grn<br>test_xwf01_scenario.py::test_chapter13_end_to_end | No |  |
| UAT-04-14 | Pass | full | test_uat_acceptance.py::test_uat_04_07_to_18_and_31_manual_flow_to_po_late_eta_delay_follow_up_and_grn<br>test_uat_controls.py::test_uat_pr_06_po_send_blocked_without_approval | No |  |
| UAT-04-15 | Pass | full | test_uat_acceptance.py::test_uat_04_07_to_18_and_31_manual_flow_to_po_late_eta_delay_follow_up_and_grn<br>test_xwf01_scenario.py::test_chapter13_end_to_end | No |  |
| UAT-04-16 | Pass | full | test_uat_acceptance.py::test_uat_04_07_to_18_and_31_manual_flow_to_po_late_eta_delay_follow_up_and_grn<br>test_xwf01_scenario.py::test_chapter13_end_to_end | No |  |
| UAT-04-17 | Pass | full | test_uat_acceptance.py::test_uat_04_07_to_18_and_31_manual_flow_to_po_late_eta_delay_follow_up_and_grn | No |  |
| UAT-04-18 | Pass | full | test_uat_acceptance.py::test_uat_04_07_to_18_and_31_manual_flow_to_po_late_eta_delay_follow_up_and_grn<br>test_xwf01_scenario.py::test_chapter13_end_to_end<br>test_supplier_followups.py::test_edited_reminder_needs_a_second_person | No |  |
| UAT-04-19 | Pass | full | test_uat_acceptance.py::test_uat_04_25_totals_mismatch_goes_to_review_and_a_reviewer_correction_is_accepted<br>e2e/live.acceptance.spec.ts::SQ-0 in the browser | No |  |
| UAT-04-20 | Pass | full | test_sq0_guard.py::test_d3_uom_mismatch_price_per_tonne_is_not_ranked<br>test_sq0_guard.py::test_d3_uom_mismatch_quoted_unit_differs_from_rfq | No |  |
| UAT-04-21 | Pass | full | test_sq0_guard.py::test_d4_quantity_differs_from_rfq_is_not_ranked<br>test_sq0_guard.py::test_d4_price_slabs_are_not_ranked<br>test_sq0_resolution.py::test_editing_a_value_never_clears_a_field_based_reason | No |  |
| UAT-04-22 | Pass | full | test_sq0_guard.py::test_d5_unquantified_freight_is_not_ranked<br>test_sq0_guard.py::test_d5_unclassified_charges_are_not_ranked (3 cases) | No |  |
| UAT-04-23 | Pass | full | test_sq0_guard.py::test_normal_quotations_are_accepted_and_ranked (6 cases incl. 'Discount: Nil') | No |  |
| UAT-04-24 | Pass | full | test_sq0_guard.py::test_d2_line_discount_is_not_ranked<br>test_sq0_guard.py::test_d2_discount_abbreviations_are_detected (4 cases)<br>e2e/live.acceptance.spec.ts::SQ-0 in the browser | No |  |
| UAT-04-25 | Pass | full | test_uat_acceptance.py::test_uat_04_25_totals_mismatch_goes_to_review_and_a_reviewer_correction_is_accepted<br>test_failure_paths.py::test_supplier_quote_totals_mismatch_goes_to_review | No | Defect D-AT-01 found and fixed: the API accepted a correction with an empty note. |
| UAT-04-26 | Pass | full | test_sq0_guard.py::test_d2_line_discount_is_not_ranked (and d1, d3, d4: _assert_blocked_and_unranked)<br>e2e/live.acceptance.spec.ts::SQ-0 in the browser<br>src/features/procurement/comparison/pages/comparison-page.test.tsx::Comparison recommendation withheld by SQ-0 | No | OBS-02 fixed: the screen now shows the server's 'recommendation withheld' reason. |
| UAT-04-27 | Pass | full | test_sq0_resolution.py (9 tests)<br>test_sq0_guard.py::test_review_patch_cannot_clear_guard_without_evidence_backed_resolution<br>src/features/procurement/quotations/components/sq-guard-review.test.tsx (6 tests)<br>e2e/live.acceptance.spec.ts::SQ-0 in the browser | No | Expected result changed by the approved SQ0/2 fix: a note never clears a reason; the screen now offers 'Resolve with evidence' (KL-01 and OBS-01 closed). |
| UAT-04-28 | Pass | full | test_sq0_guard.py::test_selection_of_a_legacy_quotation_needing_review_is_refused<br>test_sq0_resolution.py::test_legacy_note_only_resolution_is_void_everywhere | No |  |
| UAT-04-29 | Pass | full | test_uat_acceptance.py::test_uat_04_29_a_supplier_selection_can_be_rejected_and_no_po_is_drafted | No |  |
| UAT-04-30 | Pass (partial coverage) | partial | test_dashboard_summary.py::test_procurement_summary_counts_every_row_and_hides_what_the_role_cannot_see<br>test_dashboard_summary.py::test_procurement_totals_match_the_open_po_report | The CSV file is built in the browser and is not checked by a test |  |
| UAT-04-31 | Pass | full | test_uat_acceptance.py::test_uat_04_07_to_18_and_31_manual_flow_to_po_late_eta_delay_follow_up_and_grn | No |  |
| UAT-CH13-01 | N/A (preparation step) | n/a | — | No | Preparation step; the automated runs prepare their own clean test database. |
| UAT-CH13-02 | Pass | full | test_xwf01_scenario.py::test_chapter13_end_to_end<br>e2e/live.chapter13.spec.ts::Chapter 13 live | No | Automated with the original 30-Dec date on a clean test database (TD-E11 is only needed on the development database). |
| UAT-CH13-03 | Pass | full | test_xwf01_scenario.py::test_chapter13_end_to_end<br>e2e/chapter13.mock.spec.ts::X-01..X-03: enquiry 360 shows extraction, simulated availability and the quotation | No |  |
| UAT-CH13-04 | Pass | full | test_xwf01_scenario.py::test_chapter13_end_to_end | No |  |
| UAT-CH13-05 | Pass | full | test_xwf01_scenario.py::test_chapter13_end_to_end | No |  |
| UAT-CH13-06 | Pass | full | test_xwf01_scenario.py::test_chapter13_end_to_end<br>e2e/live.chapter13.spec.ts::Chapter 13 live | No |  |
| UAT-CH13-07 | Pass | full | test_xwf01_scenario.py::test_chapter13_end_to_end<br>e2e/live.chapter13.spec.ts::Chapter 13 live | No |  |
| UAT-CH13-08 | Pass | full | test_xwf01_scenario.py::test_chapter13_end_to_end | No |  |
| UAT-CH13-09 | Pass | full | test_xwf01_scenario.py::test_chapter13_end_to_end<br>e2e/live.chapter13.spec.ts::Chapter 13 live | No |  |
| UAT-CH13-10 | Pass | full | test_xwf01_scenario.py::test_chapter13_end_to_end | No |  |
| UAT-CH13-11 | Pass | full | test_xwf01_scenario.py::test_chapter13_end_to_end<br>e2e/live.chapter13.spec.ts::Chapter 13 live | No |  |
| UAT-CH13-12 | Pass | full | test_xwf01_scenario.py::test_chapter13_end_to_end<br>e2e/live.chapter13.spec.ts::Chapter 13 live | No | PDF and Excel replies: API level; the browser run delivers the e-mail reply only. |
| UAT-CH13-13 | Pass | full | test_xwf01_scenario.py::test_chapter13_end_to_end | No |  |
| UAT-CH13-14 | Pass | full | test_xwf01_scenario.py::test_chapter13_end_to_end<br>e2e/chapter13.mock.spec.ts::UI-PR-08: comparison scores come from the API (SUP-011 93.81 recommended, SUP-044 not eligible) | No |  |
| UAT-CH13-15 | Pass | full | test_xwf01_scenario.py::test_chapter13_end_to_end<br>e2e/chapter13.mock.spec.ts::UI-PR-09: selection is refused while customer demand is provisional (OQ-12) | No |  |
| UAT-CH13-16 | Pass | full | test_uat_acceptance.py::test_uat_02_22_customer_replies_are_linked_and_their_intent_recognised | No | The accept reply is automated on a separate quotation; the Chapter 13 test records the order directly. |
| UAT-CH13-17 | Pass | full | test_xwf01_scenario.py::test_chapter13_end_to_end<br>test_order_confirmation.py::test_one_pr_is_confirmed_and_linked | No |  |
| UAT-CH13-18 | Pass | full | test_xwf01_scenario.py::test_chapter13_end_to_end | No |  |
| UAT-CH13-19 | Pass | full | test_xwf01_scenario.py::test_chapter13_end_to_end | No |  |
| UAT-CH13-20 | Pass | full | test_xwf01_scenario.py::test_chapter13_end_to_end | No |  |
| UAT-CH13-21 | Pass | full | test_xwf01_scenario.py::test_chapter13_end_to_end | No |  |
| UAT-CH13-22 | Pass | full | test_xwf01_scenario.py::test_chapter13_end_to_end | No |  |
| UAT-CH13-23 | Pass | full | test_xwf01_scenario.py::test_chapter13_end_to_end<br>test_failure_paths.py::test_duplicate_events_are_suppressed | No |  |
| UAT-CH13-24 | Pass | full | test_xwf01_scenario.py::test_chapter13_end_to_end | No |  |
| UAT-CH13-25 | Pass | full | test_xwf01_scenario.py::test_chapter13_end_to_end | No | OBS-05: the parent-task field is never filled; tasks are linked by workflow and trace. |
| UAT-CH13-26 | Pass | full | test_xwf01_scenario.py::test_chapter13_end_to_end<br>e2e/chapter13.mock.spec.ts::UI-PL-05: the auditor can verify the audit chain; the operator cannot see the audit log | No |  |
| UAT-CH13-27 | Pass | full | test_uat_acceptance.py::test_uat_02_01_03_04_08_10_enquiry_ingested_extracted_priced_and_sent_for_approval<br>test_uat_controls.py::test_p04_11_7_simulated_stub_cannot_reach_a_real_mailbox | No |  |
| UAT-UI-01 | Pass (partial coverage) | partial | e2e/auth.mock.spec.ts (4 tests)<br>test_failure_paths.py::test_csrf_and_auth_required | The wrong-password message text is not asserted by a test |  |
| UAT-UI-02 | Pass | full | e2e/navigation.mock.spec.ts::${name} sidebar matches the role (each role) | No |  |
| UAT-UI-03 | Pass | full | e2e/navigation.mock.spec.ts::is closed to roles without agents.read<br>e2e/navigation.mock.spec.ts::a redirect does not bypass the target<br>test_failure_paths.py::test_rbac_cost_and_row_level<br>test_audit_access.py (3 tests)<br>test_operations_and_admin.py::test_admin_gets_read_only_business_access | No |  |
| UAT-UI-04 | Pass | full | test_dashboard_summary.py::test_sales_summary_counts_every_row_and_scopes_like_the_lists | Visual layout of the cards |  |
| UAT-UI-05 | Pass | full | test_dashboard_summary.py::test_procurement_summary_counts_every_row_and_hides_what_the_role_cannot_see | Visual layout of the cards |  |
| UAT-UI-06 | Not automated | none | — | Global search (Ctrl K) has no automated test | Gap: not automated in this cycle. |
| UAT-UI-07 | Pass (partial coverage) | partial | e2e/navigation.mock.spec.ts::a view is part of the URL and survives reload and back<br>e2e/navigation.mock.spec.ts::usage history filters are server-side and kept in the URL | Column sorting is not asserted by a test |  |
| UAT-UI-08 | Pass (partial coverage) | partial | e2e/sla.mock.spec.ts::approval queue and detail show the overdue SLA with an escalation banner and a separate expiry column | No | OBS-03 fixed: AP-FUP-SEND and AP-SUP-FUP-SEND added to the Action filter (no test asserts the list). |
| UAT-UI-09 | Pass | full | e2e/chapter13.mock.spec.ts::AP-QUO-SEND: Sales Head approves bound to the artifact hash; rejection needs a comment<br>e2e/navigation.mock.spec.ts::an approval shows its package but offers no decision<br>test_failure_paths.py::test_rbac_cost_and_row_level | Readability of the 10-section package |  |
| UAT-UI-10 | Pass | full | test_uat_controls.py::test_approval_expiry_job_expires_and_nothing_can_be_sent<br>test_jobs.py::test_job10_expired_quotation_takes_its_pending_approval_with_it | No | The real APR-2026-0301 expiry (10-Dec-2026 14:15 IST, development database) is not observed by automation. |
| UAT-UI-11 | Pass | full | test_uat_controls.py::test_delegation_is_honoured_only_while_current | No | API level; the delegation panel is not driven by a browser test. |
| UAT-UI-12 | Pass (partial coverage) | partial | e2e/daily-summaries.mock.spec.ts::sales head opens the AG-02 summary from the notification link<br>test_uat_acceptance.py::test_uat_02_02_non_enquiries_create_no_enquiry_and_a_complaint_reaches_the_sales_head | 'Mark all read' and the unread filter are not asserted by a test |  |
| UAT-UI-13 | Pass (partial coverage) | partial | test_operations_and_admin.py::test_operations_overview_agents_cost_basis_and_health<br>e2e/navigation.mock.spec.ts::the Agent monitor<br>test_jobs.py::test_every_scheduled_job_has_a_documented_id | Plausibility of the monitor figures |  |
| UAT-UI-14 | Pass (partial coverage) | partial | test_uat_acceptance.py::test_uat_02_01_03_04_08_10_enquiry_ingested_extracted_priced_and_sent_for_approval<br>test_lc_runtime.py / test_llm_gateway.py (no prompt or response stored) | No | OBS-05: the parent-task field is never filled. |
| UAT-UI-15 | Pass (partial coverage) | partial | test_xwf01_scenario.py::test_chapter13_end_to_end | No | Workflow steps asserted at API level; the workflow screen is covered by axe only. |
| UAT-UI-16 | Pass | full | test_uat_acceptance.py::test_uat_ui_16_an_operator_pauses_and_resumes_a_capability_with_a_reason | No |  |
| UAT-UI-17 | Pass | full | test_failure_paths.py::test_emergency_stop_blocks_execution<br>test_uat_acceptance.py::test_uat_ui_17_emergency_stop_queues_work_until_released | No |  |
| UAT-UI-18 | Pass | full | test_audit_access.py (3 tests)<br>test_xwf01_scenario.py::test_chapter13_end_to_end<br>e2e/chapter13.mock.spec.ts::UI-PL-05: the auditor can verify the audit chain; the operator cannot see the audit log | No |  |
| UAT-UI-19 | Pass | full | test_operations_and_admin.py (9 tests)<br>src/features/platform/operations/pages/operations-page.test.tsx | Presentation of the cost figures |  |
| UAT-UI-20 | Pass | full | test_policy_management.py (14 tests)<br>e2e/policies.mock.spec.ts (4 tests) | No |  |
| UAT-UI-21 | Pass (partial coverage) | partial | e2e/navigation.mock.spec.ts::Operations & cost and Mailboxes open from the sidebar<br>test_uat_acceptance.py::test_uat_02_01_03_04_08_10_enquiry_ingested_extracted_priced_and_sent_for_approval | No | Outbound simulator ids asserted at API level. |
| UAT-UI-22 | Pass (partial coverage) | partial | test_policy_management.py::test_concurrent_edits_second_writer_gets_a_conflict<br>e2e/followups.mock.spec.ts::stale version: editing supersedes the pending approval; old hash and old row_version are refused | No | The two-tab quotation edit itself is not automated; If-Match is enforced on every edit endpoint. |
| UAT-UI-23 | Pass (partial coverage) | partial | src/features/platform/approvals/components/decision-bar.test.tsx<br>src/features/procurement/comparison/pages/comparison-page.test.tsx<br>e2e/navigation.mock.spec.ts::an unknown follow-up shows the API error, not a blank page or a wrong record | Wording of messages |  |
| UAT-UI-24 | Pass (partial coverage) | partial | src/components/shared/shared.test.tsx::shows an explicit empty state<br>e2e/navigation.mock.spec.ts::an unknown follow-up shows the API error, not a blank page or a wrong record | Visual quality of loading, empty and error states |  |
| UAT-UI-25 | Pass | full | e2e/chapter13.mock.spec.ts::X-01..X-03: enquiry 360 shows extraction, simulated availability and the quotation<br>e2e/live.chapter13.spec.ts::Chapter 13 live<br>test_xwf01_scenario.py::test_chapter13_end_to_end | No |  |
| UAT-UI-26 | Pass (partial coverage) | partial | src/utils/format.test.ts | Readability of formats on every screen |  |
| UAT-UI-27 | Not automated | none | — | Theme readability is a visual judgment | Not automated. |
| UAT-UI-28 | Pass (partial coverage) | partial | e2e/a11y.spec.ts::(46 routes, axe WCAG 2.1 A/AA)<br>e2e/live.acceptance.spec.ts::SQ-0 in the browser (axe on real-data pages) | Keyboard-only use and screen-reader experience |  |
| UAT-UI-29 | Not automated | none | — | Layout at other screen sizes and zoom levels is a visual judgment | Not automated (screenshots spec covers the login page only). |
| UAT-UI-30 | Pass | full | test_daily_summary.py (2 tests)<br>e2e/daily-summaries.mock.spec.ts (2 tests) | No |  |

## 8. Tests added and existing tests reused

**Added (this stage)**

| Repository | File | Tests | Covers |
|---|---|---|---|
| agent-backend | `tests/test_uat_acceptance.py` | 15 | UAT-02-01…05, 08, 10, 17, 18, 22, 23, 26, 27; UAT-04-02…18, 25, 29, 31; UAT-UI-16, UI-17; UAT-CH13-27 |
| agent-backend | `tests/test_sq0_resolution.py` | 9 | SQ0/2 rules and bypasses (§3) |
| agent-backend | `tests/test_sq0_guard.py` | 1 rewritten | the note-only path now asserts the refusal and the evidence path (stricter, not weaker) |
| agent-frontend | `src/features/procurement/quotations/components/sq-guard-review.test.tsx` | 6 | SQ-0 panel: required corrections, no request without evidence, request body, resolutions, read-only users |
| agent-frontend | `src/features/procurement/comparison/pages/comparison-page.test.tsx` | +1 | withheld recommendation reasons (OBS-02) |
| agent-frontend | `e2e/live.acceptance.spec.ts` | 1 | SQ-0 review in the browser against a real backend + axe on real-data pages |
| agent-frontend | `e2e/a11y.spec.ts`, `e2e/helpers.ts` | strengthened | the scan waits for the rendered screen, the dialog fully open and a quiet DOM; no rule disabled |

**Reused unchanged:** every other backend test (Chapter 13 end to end, failure paths, UAT controls, Stage 2 gaps, follow-up
and supplier-follow-up authorisation, order confirmation, jobs, audit access, operations, dashboards, daily summaries, SLA,
send window, policies, PostgreSQL concurrency, skills, guardrails, LangChain runtime, database schema/constraints/snapshots,
gateway harness) and every frontend Playwright and Vitest test. No assertion was weakened and no failing test was removed.

## 9. Remaining business decisions

| Decision | Owner |
|---|---|
| Supplier quotation rules Q-1 … Q-15 (incl. **Q-14 authorised exclusion**, the only alternative to supplier evidence) and v3 | Finance Head, Purchase Manager, master-data owner |
| The 20 UAT cases that still need human judgment (column "Human business judgment still required") and the open observations OBS-04…OBS-09 | Project owner, Sales Head, Purchase Manager |
| Hosting confirmation, region, budget (OQ-27); RPO / RTO and retention (OQ-28) | Management, IT |
| Identity provider / SSO (DP-04); named approvers | IT, business owners |
| Live mailbox: owner consent, pilot mailbox, allowlist; send window (OQ-17) | IT, Operations |
| Gateway budget amounts | Finance |
| ERP integration (DP-02 / OQ-03 / OQ-08) | IT, Finance |
| Supervised pilot approval, scope and exit criteria | Project owner |

## 10. Remaining production blockers

See `production-readiness-plan.md` §1. Summary: no production profile; trial-sized infrastructure not applied; no PITR,
restore drill, DR targets, external monitoring or alert routing; no SSO or user provisioning; live mailbox security review
not done; worker/scheduler HA; deployment rollback not rehearsed; ERP, peer agents and supplier-quotation business rules
blocked; no supervised pilot; manual UAT waived (not passed).

## 11. Changed files, local commits and rollback

**agent-backend** (branch `feat/acceptance-readiness`, from `master` a8e4025; not pushed)

| Commit | Content |
|---|---|
| `3de5e3c` | SQ0/2: `app/agents/procurement/quote_guard.py`, `app/api/procurement.py` (review evidence), `app/api/platform.py` (evidence download gate), `app/agents/procurement/capabilities.py` (resolutions in the selection package), `tests/test_sq0_resolution.py`, `tests/test_sq0_guard.py` |
| `e0d8c6e` | `tests/test_uat_acceptance.py`, `app/api/procurement.py` (review note required), `scripts/reset_test_database.py`, `CLAUDE.md`, design doc §7.1a, `uat-control-matrix.md` (waived), `open-questions.md`, `production-readiness-plan.md` |
| (last) | this report, `testing-status.md`, `requirements-traceability.md` |

**agent-frontend** (branch `feat/acceptance-readiness`, from `master` cf8b6c9; not pushed)

| Commit | Content |
|---|---|
| `c38ef7e` | accessibility flake fix: `e2e/a11y.spec.ts`, `e2e/helpers.ts`, `src/components/feedback/app-loader.tsx`, `src/test/setup.ts` |
| `5c637eb` | `sq-guard-review.tsx` (+test), `quote-review-page.tsx`, `procurement-queries.ts`, `comparison-page.tsx` (+test), `approval-queue-page.tsx`, `e2e/live.acceptance.spec.ts`, `e2e/live.chapter13.spec.ts` |

**litellm-gateway:** unchanged (`master` 23407e3).

**No database migration** in this stage: SQ0/2 stores its data in the existing `supplier_quotations.conflicts` JSON and the
existing artifact store. The development database was not touched.

**Rollback**
- Code: `git switch master` in each repository (nothing was merged or pushed), or `git revert` the commits above.
- Data written by SQ0/2 (only when the new code runs): resolutions carry `kind`, `evidence`, `corrected`, `values_hash`;
  voided ones sit under `void_resolutions`. SQ0/1 code ignores these keys and treats any reason without `resolved` as open,
  so a rollback can only keep more quotations blocked, never release one.
- Running services: the API on :8000 still runs the code it was started with (no reload). Its next restart will load
  whatever is checked out: `feat/acceptance-readiness` now. The dev consoles on :5173/:5174 serve the working tree with
  hot reload and already show the new review panel.
