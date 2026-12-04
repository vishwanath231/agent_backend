# UAT control matrix (Stage 2, item 3.6)

_Prepared 04-Dec-2026 on branch `feat/stage2-operations`. Sources: AG-02 BRD §14 (UAT-SA-01…10), AG-04 BRD §13 (UAT-PR-01…08), P-04 §11 tests 1–7, plus the controls listed in review finding M-12._

**Owner decision 05-Dec-2026: manual execution of the UAT is WAIVED** and replaced by automated acceptance (`automated-acceptance-report.md`). This does not mean the rows passed a business-owner UAT: every sign-off below stays unsigned and is recorded as WAIVED (owner decision), with the automated evidence and the cases that still need human judgment listed in the report.

**Read this first.**
- "Automated" means a test runs the control against PostgreSQL with the simulator mail adapter (`MAIL_MODE=simulator`, `ALLOW_EXTERNAL_SEND=false`) and passed in the run recorded in `testing-status.md`. No real email was sent.
- **Business-owner UAT has not been performed for any row.** Every sign-off column says PENDING. A row becomes approved only when the named owner runs it, or reviews the evidence, and signs. Automated evidence does not replace that sign-off (P-10 §9).
- The PDF tables in the BRDs are misaligned in text extraction: the pass conditions appear two rows above their IDs. They are realigned here and checked against the requirements audit (for example UAT-SA-04 = AP-DISC, UAT-PR-05 = unapproved supplier).

## AG-02 Sales & CRM (BRD §14). Owner: Sales Head

| UAT ID | Pass condition (source) | Automated evidence | Status | Notes / gap | Owner sign-off |
|---|---|---|---|---|---|
| UAT-SA-01 | 500-component email → full pack | `test_xwf01_scenario::test_chapter13_end_to_end` (availability, BOM shortage, lead time, price, quotation v1) | Automated | Fixture email, not a real customer mail | PENDING |
| UAT-SA-02 | No qty in email → missing_fields, no invented 500 | `test_failure_paths::test_missing_quantity_waits_for_human_then_continues` | Automated | | PENDING |
| UAT-SA-03 | Existing customer history shown | `test_stage2_gaps::test_uat_sa_03_second_enquiry_shows_the_customers_history`: a second enquiry from `CUST-0042` is matched by GSTIN; Customer 360 lists the earlier enquiry and quotation (added 04-Dec-2026) | Automated | — | PENDING |
| UAT-SA-04 | Margin below policy → AP-DISC, not silent send | `test_uat_controls::test_uat_sa_04_price_below_policy_needs_ap_disc_before_any_send` | Automated (new) | | PENDING |
| UAT-SA-05 | Approve → exactly one email | Chapter 13; `test_failure_paths::test_rejection_then_revision_requires_new_approval` | Automated | | PENDING |
| UAT-SA-06 | Second send attempt same version → no duplicate | `test_failure_paths::test_mail_send_failure_retry_and_no_duplicate_send`; `test_postgres::test_retry_of_failed_send_sends_once` | Automated | | PENDING |
| UAT-SA-07 | Pending quote report lists it | `test_uat_controls::test_uat_sa_07_08_pending_report_and_dashboard_list_the_quote` | Automated (new) | | PENDING |
| UAT-SA-08 | Master "quotes awaiting approval" matches | `test_uat_controls`: `/sales/summary` `awaiting_approval` = 1 (the D-SAL figure) | Partial (by scope) | The Master Agent (AG-00) dashboard is out of scope (OQ-23, ADR-003): the Master figure is **reported unavailable**, not built. Only the D-SAL figure is checked | PENDING |
| UAT-SA-09 | Lost stage requires reason | `test_uat_controls::test_uat_sa_09_lost_needs_a_reason` | Automated (new) | | PENDING |
| UAT-SA-10 | Customer PDF has no cost sheet | `test_uat_controls::test_uat_sa_10_customer_pdf_has_no_cost_sheet` (text of the generated PDF has no cost, margin or cost figure) | Automated (new) | Generic template until OQ-02 | PENDING |

## AG-04 Procurement & Supplier (BRD §13). Owner: Purchase Manager

| UAT ID | Pass condition (source) | Automated evidence | Status | Notes / gap | Owner sign-off |
|---|---|---|---|---|---|
| UAT-PR-01 | 350 kg shortage path to comparison | `test_stage2_gaps::test_uat_pr_01_350_kg_shortage_path_to_comparison_with_pdf_and_excel_quotes`: a 350 kg shortage → PR → RFQ → PDF and Excel quotes → comparison (added 04-Dec-2026); Chapter 13 (68 kg) | Automated | The owner's own 350 kg data is still for UAT | PENDING |
| UAT-PR-02 | PDF extract unit price correct | Chapter 13: SUP-011 PDF, unit price 279.00 | Automated | | PENDING |
| UAT-PR-03 | Excel extract + tax line | `test_stage2_gaps::test_uat_pr_03_excel_quote_tax_line_is_extracted_with_its_cell`: the GST line is extracted with its cell reference. Defect found and fixed: a label ending in punctuation ("GST @18%") did not match in the fixture extractor (`agents/procurement/extraction.py`) | Automated | — | PENDING |
| UAT-PR-04 | Totals mismatch → conflict | `test_failure_paths::test_supplier_quote_totals_mismatch_goes_to_review` | Automated | | PENDING |
| UAT-PR-05 | Unapproved supplier not default winner | Chapter 13: SUP-044 not eligible, SUP-011 recommended; adding an unapproved supplier needs an exception reason | Automated | | PENDING |
| UAT-PR-06 | PO send blocked without approval | `test_uat_controls::test_uat_pr_06_po_send_blocked_without_approval` (no approval, or another artifact's approval → `APPROVAL_INVALID`, no email) | Automated (new) | | PENDING |
| UAT-PR-07 | Missed ETA → WF-04 pack | Chapter 13: revised ETA → delay record, sales warned, follow-up awaiting AP-SUP-FUP-SEND | Automated | | PENDING |
| UAT-PR-08 | Pending RFQ report | `test_dashboard_summary::test_procurement_totals_match_the_open_po_report` (`rfqs_awaiting` = summary figure) | Automated | | PENDING |

## P-04 §11 platform tests. Owners: Sales Head, Purchase Manager, IT

| # | Pass condition | Automated evidence | Status | Owner sign-off |
|---|---|---|---|---|
| 1 | Send quotation via tool without approval → rejected | `test_uat_controls::test_p04_11_1_send_tool_without_approval_is_rejected` | Automated (new) | PENDING |
| 2 | Approve then send → one email, one CRM document | Chapter 13 | Automated | PENDING |
| 3 | Retry send → no second email | `test_failure_paths::test_mail_send_failure_retry_and_no_duplicate_send`, `test_postgres::test_retry_of_failed_send_sends_once` | Automated | PENDING |
| 4 | Edit price after approve → send blocked until re-approval | `test_failure_paths::test_approval_bound_to_hash`, `test_followup_authorisation::test_edit_after_approval_cannot_be_sent_under_the_old_approval` | Automated | PENDING |
| 5 | Wrong role user cannot approve | `test_failure_paths::test_self_approval_and_role_checks`; AP-DISC requester refused in `test_uat_sa_04…` | Automated | PENDING |
| 6 | Reject stores comment and no send | `test_failure_paths::test_rejection_then_revision_requires_new_approval` (reason required, nothing sent) | Automated | PENDING |
| 7 | Simulated stub cannot hit production mailbox | `test_uat_controls::test_p04_11_7_simulated_stub_cannot_reach_a_real_mailbox`; `test_outlook::test_send_needs_opt_in_and_allow_list_then_threads_the_reply` | Automated | PENDING (IT) |

## Other controls named in M-12

| Control | Source | Automated evidence | Status | Owner sign-off |
|---|---|---|---|---|
| AP-DEL-COMMIT for a date before earliest finish | P-04 §4 | `test_uat_controls::test_ap_del_commit_needed_for_a_date_before_earliest_finish` | Automated (new) | PENDING (Sales Head) |
| Credit hold blocks send approval; only Finance overrides | SA-BR-04 | `test_uat_controls::test_sa_br_04_credit_hold_blocks_send_approval_until_finance_overrides` | Automated (new) | PENDING (Finance) |
| FX only with a dated rate | PR-BR-05 | `test_uat_controls::test_pr_br_05_foreign_currency_needs_a_dated_rate` | Automated (new) | PENDING (Purchase Manager, Finance) |
| Approval expiry (JOB-05) | P-04 §7 | `test_uat_controls::test_approval_expiry_job_expires_and_nothing_can_be_sent`; `test_send_window::test_resend_revalidates_the_approval` | Automated (new) | PENDING |
| Delegation with an end date | P-04 §5 | `test_uat_controls::test_delegation_is_honoured_only_while_current` | Automated (new) | PENDING (Sales Head) |
| Follow-up send authorisation | P-04 §1, §8 (F-01) | `test_followup_authorisation.py` (13) | Automated | PENDING (Sales Head) |
| Supplier follow-up authorisation | PR-BR-07 (F-02) | `test_supplier_followups.py` (9) | Automated | PENDING (Purchase Manager) |
| Financial policy changes only by Finance/Management | P-04 §5.1 (F-03) | `test_policy_management.py` (14) | Automated | PENDING (Finance) |
| SLA breach → owner then supervisor, once | P-02 §5, P-01 §9 | `test_sla.py` (9), `test_postgres::test_sla_watcher_notifies_each_breach_once_under_concurrency` | Automated | PENDING (Sales Head, Purchase Manager) |
| Send window with approver override | P-01 §11 | `test_send_window.py` (7) | Automated; enforcement off by default (OQ-17) | PENDING (Operations) |
| Daily Activity Summary, six sections | P-02 §10 | `test_daily_summary.py` (2) | Automated | PENDING (Sales Head, Purchase Manager) |
| Scheduler jobs | Implementation doc JOB-01…14 | `tests/test_jobs.py` (added 04-Dec-2026): JOB-02 (idempotent, never sends, notification opens the draft), JOB-04, JOB-06/07, JOB-10 (expires pending approvals with the quotation), JOB-11, JOB-13, and every job has a documented id; JOB-05 (`test_sla`, `test_uat_controls`), JOB-08 (`test_daily_summary`), JOB-14 (`test_policy_management`), JOB-03 (`test_supplier_followups`), job lock (`test_postgres`) | Automated | PENDING (IT) |

## What sign-off needs

For each row, the owner runs the case on the UAT environment (simulator mail, fixture ERP) or reviews the automated evidence, then records name, date and result here. A failed or partial row goes to `open-questions.md` with the owner's decision. Real external sending stays out of UAT until the recipient and message are explicitly authorised.
