# Task backlog

Priority: P0 = before any pilot with real mail; P1 = before production; P2 = improvement.

| # | Task | Priority | Status | Refs |
|---|---|---|---|---|
| B-01 | Evaluate the Claude provider on a sample of real (anonymised) enquiries and supplier quotes; tune prompts; record accuracy | P0 | NOT STARTED | DP-05, OQ-18, OQ-19 |
| B-02 | Red-team prompt-injection tests with the Claude provider | P0 | NOT STARTED | SA-FR-28, PR-FR-31 |
| B-03 | Attachment malware scanning before parsing | P0 | NOT STARTED | DP-16 |
| B-04 | Live mailbox adapter (Graph/Gmail/IMAP) with least-privilege OAuth | P0 | PARTIAL: Outlook/Graph adapter built and tested against a fake Graph (PROPOSED); Gmail/IMAP not built; production mailboxes still need OQ-04 | DP-03, OQ-04 |
| B-05 | Build and smoke-test the Docker image; compose up; healthcheck | P0 | NOT STARTED | Docker daemon was unavailable |
| B-06 | Automated tests: AP-DEL-COMMIT (TC-SA-17), AP-DISC, credit hold (SA-BR-04), follow-up send, unapproved supplier selection (B3), FX quote, scanned PDF, reminders, lost stage | P1 | NOT STARTED | RTM gaps |
| B-07 | Frontend tests (component + Playwright e2e for the Chapter 13 path) | P1 | NOT STARTED | |
| B-08 | OIDC login and role mapping | P1 | BLOCKED | DP-04 |
| B-09 | ERP adapter (PO create, GRN, stock, BOM, history) replacing fixtures | P1 | BLOCKED | DP-02, OQ-03, OQ-08 |
| B-10 | CRM sync | P1 | BLOCKED | DP-01, OQ-11 |
| B-11 | Replace peer stubs with AG-03/05/08 when available | P1 | BLOCKED | DP-10…12 |
| B-12 | Official templates and letterhead for quotation/RFQ/PO | P1 | BLOCKED | OQ-02, DP-13 |
| B-13 | PostgreSQL run of the full suite; multi-worker load test | P1 | PARTLY DONE: suite + concurrency tests pass on PG 16; load test not run | ADR-013 |
| B-14 | Parse sales enquiry attachments (PDF/Excel RFQs, drawings list) | P1 | NOT STARTED | SA-FR-05 |
| B-15 | Spec validation against item specs | P2 | NOT STARTED | SA-FR-08 |
| B-16 | Similar past quotations retrieval | P2 | NOT STARTED | SA-FR-31 |
| B-17 | Sales intelligence; negotiation insight | P2 | NOT STARTED | SA-FR-24, PR-FR-33 |
| B-18 | Marketing handover intake | P2 | BLOCKED | SA-FR-03, DP-09 |
| B-19 | OCR for scanned supplier PDFs | P2 | NOT STARTED | PR-FR-12 |
| B-20 | Retention / backup policy implementation | P1 | BLOCKED | OQ-28 |
