# Requirements analysis

Labels: **DOCUMENTED** means stated in the source documents. **PROPOSED** means a design decision made here. **ASSUMPTION** means a working assumption that needs confirmation. **DEPENDENCY** means it needs an external system or decision. **OPEN QUESTION** refers to an OQ-xx in the source.

## 1. Scope
- **In scope (DOCUMENTED):** AG-02 Sales & CRM (SA-FR-01…31) and AG-04 Procurement & Supplier (PR-FR-01…33). This includes the cross-agent workflow XWF-01, approvals AP-QUO-SEND, AP-DISC, AP-DEL-COMMIT, AP-RFQ-SEND, AP-SUP-SELECT and AP-PO-ISSUE, and workflows WF-01, WF-02 and WF-04.
- **Minimal shared orchestration (PROPOSED, OQ-23):** a database-backed task queue, workflow engine, event outbox and scheduler stand in for the AG-00 master agent for this pair.
- **Peer agents (DEPENDENCY DP-10/11/12):** AG-03 Inventory (INV.CHECK_AVAILABILITY, INV.SHORTAGE_CALC), AG-05 Production (PRD.LEADTIME_ESTIMATE) and AG-08 Finance (FIN.PRICE_QUOTE) are development stubs over fixture master data, labelled `data_mode=simulated`.
- **Out of scope:** AG-01 Marketing (so the SA-FR-03 handover cannot be built; DP-09), AG-00 business features, and AG-05/06/07/09/10 beyond the stubs.

## 2. Functional areas (AG-02)
| Area | Key requirements | Business rules |
|---|---|---|
| Intake and classification | SA-FR-01, 02, 28 | Untrusted content; dedupe on provider message id |
| Extraction | SA-FR-04, 05, 30 | **SA-BR-01** never invent quantity, price or date; **SA-BR-07** customer target price is informational only |
| Customer and item identification | SA-FR-06, 07, 08 | Match cascade GSTIN → email → phone → domain → fuzzy (DOCUMENTED order) |
| Quote pack | SA-FR-09…13 | Peer results keep their `data_mode`; a missing peer becomes a gap, never a guess |
| Policy and approval | SA-FR-14, 16 | **SA-BR-03** validity; **SA-BR-04** credit hold blocks the quote; margin below the floor needs AP-DISC; a promised date before the earliest finish needs AP-DEL-COMMIT |
| Quotation and delivery | SA-FR-15, 17, 18 | **SA-BR-05** reply in the customer's thread; the PDF shows customer-facing fields only (cost and margin stay internal, OQ-29) |
| Follow-up and response | SA-FR-19, 20 | Follow-ups at T+3 and T+7 business days; the salesperson's Send counts as approval (OQ-16, ASSUMPTION) |
| CRM and reports | SA-FR-21…23, 27, 29 | **SA-BR-10** won needs the customer PO reference, lost needs a reason from the taxonomy (OQ-21) |
| Audit and exceptions | SA-FR-25, 26 | Hash-chained audit log; agent exceptions raise notifications |

## 3. Functional areas (AG-04)
| Area | Key requirements | Business rules |
|---|---|---|
| Requirement intake and PR | PR-FR-01…03 | PR qty = roundup_to_lot(max(shortage, MOQ)); shortages deduplicated by item, plant and demand |
| Supplier intelligence | PR-FR-04…08, 25 | OTD from purchase history; quality incidents over 12 months; price stale after 60 days; OTD below 85% flagged |
| RFQ | PR-FR-09, 10, 23 | **OQ-10** RFQ send always needs approval (PROPOSED default); unapproved suppliers need an exception reason |
| Supplier quotes | PR-FR-11…14, 31 | Every field keeps its source locator (email line, PDF text, `Sheet!B7`); totals footing within ₹1 or the quote goes to conflict review; landed cost excludes recoverable GST (OQ-15) |
| Comparison and selection | PR-FR-15…18 | **PR-BR-01** one row per quote, none hidden; **PR-BR-06** an unapproved supplier is never the default winner; weights 30/20/20/15/10/5 (OQ-14) |
| PO | PR-FR-19…21, 26 | **PR-BR-08** PO lines equal the selected quote; **OQ-12** no selection or PO while demand is provisional; ERP write is fixture-only (DP-02) |
| Tracking and delay | PR-FR-22, 24 | ETA later than committed starts WF-04; severity is high when the ETA is past need-by (OQ-25 default) |
| Reports | PR-FR-27, 30, 32 | Pending actions, supplier performance, price variation, expected deliveries |

## 4. Non-functional (P-09)
- Security: session cookie with CSRF header, argon2 passwords, lockout, rate limits, RBAC with row-level visibility, CSP and security headers, no secrets in code.
- Reliability: idempotent tasks and executions, leases with recovery, retry with backoff, dead-letter events, emergency stop.
- Traceability: one W3C trace ID per business flow; each task, event, approval and audit row carries it.
- Data handling: untrusted-content wrapping, number grounding, LLM budget cap, attachments content-addressed with integrity check.

## 5. Chapter 13 acceptance numbers (DOCUMENTED)
| Quantity | Value |
|---|---|
| FG availability / shortage | 300 / 200 pcs |
| RM required / available / shortage | 200 × 0.80 × 1.05 = 168 kg / 100 kg / 68 kg |
| PR quantity | max(68, MOQ 100), lot 50 → 100 kg |
| RM need-by / earliest finish | 18-Dec / 24-Dec |
| Unit cost / price / margin | 411.90 / 528.00 / 21.99 % |
| Quotation | 264,000 + GST 47,520 = 311,520 (band B2) |
| Landed cost per kg | SUP-011 294, SUP-044 285, SUP-019 304 |
| Scores | SUP-011 93.81 (recommended), SUP-019 63.73, SUP-044 80.00 (not eligible, unapproved) |
| PO | PO-2026-0412, 100 kg × 279 + freight 1,500 + GST 5,292 = 34,692 (B2) |
| Confirmation | ETA 17-Dec |
