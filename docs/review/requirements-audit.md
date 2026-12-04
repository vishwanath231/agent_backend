# Requirements audit (AG-02 Sales & CRM, AG-04 Procurement & Supplier)

_Review date: 04-Dec-2026. Status: **for stakeholder review**. Nothing in the code, database or UI was changed by this review._

## 1. Method and sources

| Source | What was read | How it is cited here |
|---|---|---|
| `playbook-pdf/00…11`, `README.pdf` | All 13 program documents, text extracted per page | `P-xx §n pN` (page = PDF page) |
| `playbook-pdf/agents/AG-02-sales-crm.pdf` (7 pp), `AG-04-procurement-supplier.pdf` (5 pp) | In full | `AG-02 §n pN`, `AG-04 §n pN` |
| `docs/AG-02_AG-04_Complete_Agent_Design_and_Implementation.docx` (the "implementation document", 25 chapters) | Outline in full; chapters 4.1, 7.2, 9.1, 12.1, 14.4, 14.11, 15.1–15.3, 15.7 read in detail | `ID §n.n` (e.g. `ID §4.3.9`) |
| `docs/analysis/*`, `docs/implementation/*`, both `CLAUDE.md`, `agent-frontend/docs/screen-coverage.md` | In full | file name |
| Code: `agent-backend/app`, `migrations`, `skills`, `tests`; `agent-frontend/src`; `litellm-gateway`; `gcp-infra` | Inventoried and spot-read (see each review file for the files read) | `path:line` |

Rules followed: requirement IDs are only those in the sources (`SALES.*`, `PRC.*`, `SA-BR-*`, `PR-BR-*`, `OUT-*`, `UAT-*`, `AP-*`, `WF-*`, `D-*` from the playbooks; `SA-FR-*`, `PR-FR-*`, `OQ-*`, `UI-*` from the implementation document). Anything else is labelled **PROPOSED** or **ASSUMPTION**.

## 2. Validating the implementation document against the playbooks

The implementation document is mostly faithful to the playbooks. Its own labels (`DOCUMENTED` / `PROPOSED` / `DEPENDENCY`) are accurate where checked. Five places go beyond the playbooks and must not be treated as mandatory:

| Implementation-document item | Playbook basis | Finding |
|---|---|---|
| SA-FR-08 Product specification validation (`ID §4.3.8`) | Specs are *extracted* (AG-02 §7.1 p3); no validation rule exists | PROPOSED. Keep the existing UOM check only |
| SA-FR-31 Similar past quotations (`ID §4.3.31`) | AG-02 §7.2 p3 asks only for "last N quotes" | The documented part is already met by the customer profile pack; similarity search is PROPOSED |
| PR-FR-05 Supplier capability matching (`ID §9.3.5`) | AG-04 §7.1–7.2 p2: approved suppliers *per item* | Item-level approval is documented; capability attributes are PROPOSED |
| PR-FR-25 Procurement risk identification (`ID §9.3.25`) | Individual risks (PR-BR-03, PR-BR-06, WF-04) are documented; a risk register is not | Keep the flags; do not build a register |
| PR-FR-33 Negotiation insight (`ID §9.3.33`) | Not in AG-04 | PROPOSED only; out of scope |
| MCP-01…06 (`ID §15.7`), UI "Operations & cost" (screen-coverage.md) | Not in any playbook | PROPOSED; MCP is not built, the cost screen is |
| Master Agent chat / natural-language queries (P-05 §5 p2–3) | Documented, Phase 1 | Explicitly not built: AG-00 is out of scope (decision 02-Dec-2026, `ID §14.4`, OQ-23). The P-05 §5.1 questions about sales and procurement are answered by lists and reports instead |

Scope conflict already recorded (C-03, OQ-32): P-08 puts Procurement in Phase 2 and Master + Marketing in Phase 1; the confirmed scope for this project is AG-02 + AG-04 with stubs for AG-03 / AG-05 / AG-08 and a non-LLM workflow engine in place of AG-00. This review keeps that scope.

## 3. Business requirements as the playbooks state them

### 3.1 Problems being solved (P-00 §1–2 p1–2)
Enquiries are typed by hand, stock/cost/capacity are chased across departments, supplier quotes are compared in spreadsheets, follow-ups are missed, and nobody can prove who approved a price or a PO.

### 3.2 Users and their daily work

| User | Daily responsibility | What they need from the application | Source |
|---|---|---|---|
| Sales executive | Read enquiries, prepare quotes, follow up | A queue of new enquiries with the extracted facts and gaps; a quote draft to correct; follow-up drafts due today | AG-02 §2 p1, P-01 §3.1 p2 |
| Sales Head | Approve quotations and discounts; watch the pipeline | Approval inbox; pipeline, pending and lost reports | AG-02 §2, P-04 §2 p1 |
| Purchase executive | Turn shortages into RFQs, chase suppliers, review extracted quotes | Shortage/PR queue; RFQ status; quotes that failed parsing; reminders | AG-04 §2 p1 |
| Purchase Manager | Approve RFQ send, supplier selection, PO issue | Approval inbox with the comparison; pending RFQ/PO report | AG-04 §2, P-04 §2 |
| Finance | Margin exceptions, credit override, PO above band | Approval inbox; audit log | P-04 §2, §8 p4 |
| Stores | Record goods receipt (simulated here) | PO with GRN action | AG-04 §2 |
| Management | Overview, approvals by band | Dashboards, approvals, audit | P-05 §2 p1 |
| Agent operator / IT | Keep the agents running | Agent monitor, task trace, pause/emergency stop | P-05 §7 p3–4 |
| Auditor | Prove who approved what | Audit log, approval history | P-04 §8 p4 |

### 3.3 What the AI automates vs what humans decide

| Automated (L0/L1/L4) | Human decides (gate) | Source |
|---|---|---|
| Read and classify sales and purchase mail; extract enquiries and supplier quotes; match customer and item; ask stock/lead-time/cost peers; draft quotation, RFQ, PO, follow-ups, reminders; compare quotes and recommend; daily reports; reminders to staff | Send quotation (AP-QUO-SEND), discount/margin exception (AP-DISC), delivery commitment (AP-DEL-COMMIT), send RFQ (AP-RFQ-SEND), select supplier (AP-SUP-SELECT), issue PO (AP-PO-ISSUE), lost reason (SA-BR-10), parse-failure review, unapproved supplier exception (PR-BR-06), credit override (SA-BR-04) | AG-02 §5 p2, AG-04 §5 p1–2, P-04 §2–3 p1–2 |

### 3.4 Artifacts the application must produce
OUT-SA-01…11 (AG-02 §10 p5) and OUT-PR-01…11 (AG-04 §10 p3–4), each in the P-02 §3 result envelope (P-02 p2), plus one approval package per gate (P-04 §4 p2) and a Daily Activity Summary per agent (P-02 §10 p5).

### 3.5 Systems to integrate
INT-MAIL (Phase 1 live), INT-CRM, INT-ERP-ITEM/STOCK/SALES/PURCH, INT-IDP (P-03 §4 p4–5). In this build: mail is a simulator/.eml path; CRM, ERP and IdP are fixtures or local accounts (DP-01…04). These are **dependencies**, not features to build in the app.

### 3.6 Expected business outcomes
P-00 §5 p2–3 (60 % faster enquiry-to-draft, 90 % follow-ups on time, 40 % faster RFQ-to-comparison, 0 unapproved external sends); AG-02 §13 p6 (extraction p95 < 15 min, quote pack p95 < 4 business hours); AG-04 §12 p4 (≥ 95 % extraction accuracy, 100 % of quotes in the comparison, 0 unapproved PO sends).

## 4. Requirement register

Columns: **Src** = document, section, page. **Resp.** = responsible agent/user. **Out.** = expected output. **Dep.** = business dependency. **Acceptance** = the documented pass condition (UAT/test ID where one exists).

### 4.1 AG-02 Sales & CRM

| Req ID | Src | Business purpose | Resp. | Trigger | Out. | Dep. | Acceptance |
|---|---|---|---|---|---|---|---|
| SALES.MONITOR_MAIL (SA-FR-01/02) | AG-02 §5 p2, P-03 §4.1 p5 | Nothing in the sales inbox is missed or duplicated | AG-02 (L4) | mail.received | Classified message, enquiry created | INT-MAIL | Duplicate mail creates no second enquiry (P-08 §3.4 p2) |
| SALES.EXTRACT_ENQUIRY (SA-FR-04/05) | AG-02 §7.1 p3 | Structure customer demand | AG-02 (L1) | New enquiry mail | OUT-SA-01 | — | UAT-SA-01, UAT-SA-02 (no invented qty) |
| SALES.IDENTIFY_CUSTOMER (SA-FR-06) | AG-02 §7.2 p3 | Know who is asking and their history | AG-02 (L1) | Enquiry extracted | OUT-SA-02 | INT-CRM | UAT-SA-03 |
| SALES.BUILD_QUOTE_PACK (SA-FR-09…13) | AG-02 §7.3 p3, §9 p4 | Get stock, lead time and price without chasing | AG-02 + AG-03/05/08 stubs | Enquiry ready / "prepare quote" | Peer envelopes | AG-03, AG-05, AG-08 (stubs OK, P-03 §8 p6–7) | P-08 §3.4 WF-01 steps 1–10 |
| SALES.DRAFT_QUOTATION (SA-FR-15) | AG-02 §7.3, §10.1 p5 | Consistent quote with gaps shown | AG-02 (L2) | Pack complete | OUT-SA-03 | Templates (OQ-02) | UAT-SA-10 (no cost on PDF) |
| SALES.SUBMIT_APPROVAL (SA-FR-14/16) | AG-02 §7.3 step 9, P-04 §4, §6 | Right approver sees the right evidence | AG-02 (L2) | Draft ready | OUT-SA-04 | Approval matrix (OQ-01) | UAT-SA-04 (margin → AP-DISC) |
| SALES.SEND_QUOTATION (SA-FR-18) | AG-02 §5, SA-BR-05/06 p4 | Exactly one approved email in thread | AG-02 (L3) | AP-QUO-SEND approved | OUT-SA-05 | INT-MAIL | UAT-SA-05, UAT-SA-06; P-04 §11 tests 1–4 |
| SALES.FOLLOWUP_DRAFT (SA-FR-19/20) | AG-02 §7.4 p3 | No pending quote is forgotten | AG-02 (L2; send L3) | Follow-up due | OUT-SA-06 | — | WF-01 §2.4 T+3/T+7 |
| SALES.UPDATE_STAGE (SA-FR-21) | AG-02 §5, SA-BR-10 | Pipeline is accurate | Salesperson + AG-02 (L4) | Reply / human | Stage change, order.confirmed | INT-CRM | UAT-SA-09 (lost needs reason) |
| SALES.REPORT_PIPELINE (SA-FR-22, 24, 27) | AG-02 §7.5 p4, OUT-SA-07…09, 11 | Sales Head sees pipeline and pending | AG-02 (L4) | Daily / on demand | OUT-SA-07, 08, 09, 11 | — | UAT-SA-07, UAT-SA-08 |
| SALES.LOST_ANALYSIS (SA-FR-23) | AG-02 §5, OUT-SA-10 | Learn why business is lost | AG-02 (L1) | On demand | OUT-SA-10 | Taxonomy (OQ-21) | Reasons + competitor if stated |
| SA-BR-01…10 | AG-02 §8 p4 | Commercial safety rules | Code | — | — | — | See business-rule tests in RTM |

### 4.2 AG-04 Procurement & Supplier

| Req ID | Src | Business purpose | Resp. | Trigger | Out. | Dep. | Acceptance |
|---|---|---|---|---|---|---|---|
| PRC.SUPPLIER_LOOKUP (PR-FR-04…07) | AG-04 §7.1 p2 | Know who can supply, at what price and reliability | AG-04 (L4/L1) | PR / shortage | OUT-PR-01, 02, 05, 06 | INT-ERP-PURCH | FRD step 1 (AG-04 §11 p4) |
| PRC.HANDLE_PR (PR-FR-01…03) | AG-04 §7.2 p2 | Valid, complete requisitions | AG-04 (L1) | shortage.identified / manual PR | OUT-PR-07 | AG-03 | Free text → missing_fields |
| PRC.DRAFT_RFQ / SEND_RFQ (PR-FR-09/10) | AG-04 §7.3 p2 | Supplier-specific RFQs, sent once after approval | AG-04 (L2/L3) | PR validated | OUT-PR-03 | INT-MAIL, OQ-10 | Idempotent key rfq+supplier+version (AG-04 §14 p5) |
| PRC.REMIND_SUPPLIER (PR-FR-23) | AG-04 §5 p2, PR-BR-07 | Chase non-responding suppliers in the same thread | AG-04 (L2/L3) | RFQ due date | Reminder draft → send | INT-MAIL | Same RFQ thread |
| PRC.EXTRACT_QUOTE (PR-FR-11…13) | AG-04 §7.4 p2, §14 | Stop retyping supplier quotes | AG-04 (L1) | supplier.quote.received | OUT-PR-11 | — | UAT-PR-02, 03, 04 |
| PRC.COMPARE / RECOMMEND_SUPPLIER (PR-FR-14…16) | AG-04 §7.5, §8.1 p3 | Fair, complete, non-price-only comparison | AG-04 (L1) | Collection closed | OUT-PR-04 | FX source (DP-14) | UAT-PR-01, UAT-PR-05; KPI 100 % rows |
| AP-SUP-SELECT (PR-FR-17/18) | AG-04 §7.5, P-04 §2 | Humans award business | Purchase Manager | Recommendation | Approval | — | UAT-PR-05 |
| PRC.DRAFT_PO / SEND_PO (PR-FR-19…21) | AG-04 §7.5, PR-BR-08 | PO equals approved selection; sent once | AG-04 (L2/L3) | Selection approved | OUT-PR-08 | INT-MAIL, INT-ERP-PURCH | UAT-PR-06 |
| PRC.TRACK_CONFIRM (PR-FR-22) | AG-04 §5 | Know confirmation and ETA | AG-04 (L1) | PO sent / supplier mail | OUT-PR-10 | — | FRD step 10 |
| PRC.DELAY_MANAGE (PR-FR-24) | PR-BR-10, WF-04 (P-07 §5 p4) | Act on late material before it hits customers | AG-04 (L1/L2) | ETA missed / later date | WF-04 pack, follow-up draft | AG-03, AG-05 | UAT-PR-07 |
| Reports (PR-FR-27, 30, 32) | OUT-PR-02, 05, 06, 09, 10; AG-04 §12 "RFQ ageing visible daily" | Pending RFQ/PO visibility | AG-04 (L4) | Daily | OUT-PR-09, 10 | — | UAT-PR-08 |
| PR-BR-01…10 | AG-04 §8 p3 | Procurement safety rules | Code | — | — | — | RTM business-rule rows |

### 4.3 Platform (shared) requirements that apply to both agents

| Req | Src | Purpose | Acceptance |
|---|---|---|---|
| Result envelope | P-02 §3 p2 | One auditable result shape | Every capability returns it |
| Never invent / cite / confidence < 0.7 | P-02 §4 p3 | Facts over fluency | Honesty evals (P-02 §14) |
| Task tracking, SLA, retries | P-02 §5 p3, P-01 §5 p2–3 | No orphan work; SLA miss notified | "Notify owner when sla_due_at is missed" |
| Peer contract, timeout → gap | P-02 §6 p3–4 | Never fabricate peer data | Peer down → completed_with_gaps |
| Approval protocol | P-02 §7 p4, P-04 §4–8 p2–4 | Hash-bound, role-correct approvals | P-04 §11 tests 1–7 p5 |
| Execution protocol | P-02 §8 p4, P-04 §7 p3 | Exactly-once external writes | Retry = no second email |
| Daily Activity Summary | P-02 §10 p5 | Pending, failed, SLA risk visible daily | Six sections per agent per day |
| Exception sequence | P-02 §11 p5 | Never fail silently | agent.exception + human notified |
| Stub policy | P-03 §8 p6–7 | Honest simulated data | "Simulated" badge; stubs never send mail |
| Dashboards D-SAL, D-PRC, D-APR, D-AGT | P-05 §3, §6, §7 p1–4 | One place to see and approve | P-05 §10 acceptance 1–5 |
| Record 360 + timeline; export | P-05 §8 p4 | Every row opens its record and history | XLSX/PDF export |
| Security | P-09 §3 p1–2 | RBAC, injection, secrets, audit | Isolation, injection, authz tests |

## 5. Classification summary

Full per-feature classification is in `feature-validation-matrix.md`. Totals over the 64 implementation-document features (SA-FR-01…31, PR-FR-01…33):

"Mandatory" means the playbooks state it (a capability, business rule, output, approval, P-02 contract clause or P-09 control). "Essential supporting" means it is not stated but a mandatory item cannot work without it.

| Category | Count | IDs |
|---|---|---|
| Mandatory | 53 | SA-FR-01, 02, 04…07, 09…16, 18, 19, 21…23, 25…29 (24); PR-FR-01…04, 06…24, 27…32 (29) |
| Essential supporting | 3 | SA-FR-17 (cover email), SA-FR-20 (reply tracking), SA-FR-30 (evidence/confidence display) |
| Recommended (keep, simplified) | 3 | SA-FR-08, PR-FR-05, PR-FR-25 |
| Duplicate | 2 | SA-FR-24 (covered by SA-FR-22 reports), SA-FR-31 (documented part covered by SA-FR-06; similarity search deferred) |
| Future scope | 2 | SA-FR-03 (needs AG-01), PR-FR-26 live ERP write (needs DP-02; adapter contract stays) |
| Unnecessary for this scope | 1 | PR-FR-33 negotiation insight |
| **Total** | **64** | |

Items that are not features but need a business decision: follow-up send authorisation (OQ-16 / C-06), XLSX vs CSV export (P-05 §8), who may edit the approval matrix (P-04 §5). See `final-validated-scope.md` §6.
