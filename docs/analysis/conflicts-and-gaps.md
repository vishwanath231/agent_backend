# Conflicts, gaps and risks

## Conflicts found in the sources and how they were resolved
| # | Conflict | Resolution | Label |
|---|---|---|---|
| C-01 | Chapter 13 sample quotation line shows promised date 24-Dec-2026, but the narrative says the promised date is 30-Dec (customer need-by) and "no AP-DEL-COMMIT because 30-Dec is after earliest finish 24-Dec" | Promise the customer's need-by when the earliest finish is on or before it; show the earliest finish as its own column | PROPOSED |
| C-02 | RM need-by 18-Dec and earliest finish 24-Dec are given without a formula | RM need-by = FG need-by − (5 production + 5 QC/dispatch buffer business days, Mon–Sat); finish = RM date + 5 bd. Reproduces both dates | PROPOSED (buffer constant in `stubs/peers.py`) |
| C-03 | Phase plan P-08 makes Phase 1 = Master + Sales; the brief asks for Sales + Procurement | Built Sales + Procurement with a minimal workflow engine in place of AG-00 | OQ-23, OQ-32 |
| C-04 | Supplier ETA basis (quote date versus PO date) is not fixed | ETA = comparison date + quoted lead time, which reproduces the scores 93.81 / 63.73 / 80.00 | PROPOSED |
| C-05 | Capability names for supplier-mail monitoring and the procurement daily report are not in the catalogue | `PRC.MONITOR_MAIL`, `PRC.REPORT_DAILY` | PROPOSED |
| C-06 | Follow-up approval (OQ-16) | The salesperson's explicit Send is the approval; no automatic follow-up sends | ASSUMPTION |
| C-07 | Selecting an unapproved supplier: approver unclear | Escalate to band B3 (purchase manager, then finance) with a mandatory exception reason | PROPOSED |

## Gaps (not implemented)
- SA-FR-03 marketing handover, SA-FR-24 sales intelligence and PR-FR-33 negotiation insight are not built.
- SA-FR-05: sales enquiry attachments (drawings, RFQ PDFs) are stored but not parsed.
- SA-FR-31: no similarity search over past quotations.
- No OCR for scanned supplier PDFs (they go to the human queue).
- No antivirus scanning of attachments (DP-16).
- No live mailbox, CRM or ERP adapters (DP-01…03).
- No OIDC (DP-04).
- The Anthropic provider is implemented but has **not been exercised against the live API** in this environment (no key used). Prompt quality and red-team results with a real model are unknown.
- The Docker image has **not been built** here because the Docker daemon was not running.
- No frontend automated tests. The UI was checked by hand in a browser (login, mail simulator, enquiry, approval, quotation, RFQ screens).

## Risks
| Risk | Impact | Mitigation in place | Remaining action |
|---|---|---|---|
| LLM extraction error on real mail | Wrong quantity or price on a quote | Number grounding, confidence < 0.7 → review, deterministic pricing, human approval before any send | Evaluate on real mail samples with the Claude provider |
| Prompt injection in customer or supplier mail | Unauthorised action | The LLM has no write tools; EXEC tools are refused for agents; approvals are hash-bound; tested | Red-team with the live model |
| SQLite write contention with several workers | Latency | WAL + `BEGIN IMMEDIATE`, busy timeout | Use PostgreSQL for multi-user production |
| Approval matrix not signed | Wrong approver | Matrix is policy-driven and editable by admin with audit | Obtain DP-06 |
| Peer stubs mistaken for live data | Wrong commitments | `data_mode=simulated` everywhere; "Simulated" badges; environment banner | Replace stubs with live adapters |
| Malware in attachments | Compromise | Files are never executed; parsing uses pypdf/openpyxl only | Add AV scanning (DP-16) |
