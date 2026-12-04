# Feature validation matrix

_Review date: 04-Dec-2026. Every feature in the implementation document (SA-FR, PR-FR) and every feature found in the code that has no requirement ID. "Current status" is from `docs/analysis/requirements-traceability.md` (RTM), **corrected** where this review found the code differs (marked ⚠)._

**Decisions:** KEEP · SIMPLIFY · MERGE · REMOVE · DEFER · ADD MISSING · NEEDS VALIDATION.
**Priority:** P1 = must be right before business UAT · P2 = needed for production · P3 = improvement.
**Value:** H / M / L, judged on the user's daily work (who uses it, how often, what breaks without it).

## 1. AG-02 Sales & CRM

| Feature | Requirement reference | Value | Current status | Priority | Decision | Reason |
|---|---|---|---|---|---|---|
| SA-FR-01 Mailbox monitoring | SALES.MONITOR_MAIL, P-03 §4.1 | H | VERIFIED (simulator) | P1 | KEEP | Entry point of WF-01. Live mailbox is a dependency (DP-03), not app work |
| SA-FR-02 Mail classification | P-03 §4.1 step 3 | H | VERIFIED | P1 | KEEP | LLM task (fast model); correct use of a model |
| SA-FR-03 Marketing handover | AG-02 §9.4 | L now | BLOCKED | — | DEFER | Needs AG-01, which is out of scope |
| SA-FR-04 Enquiry extraction | SALES.EXTRACT_ENQUIRY, §7.1 | H | VERIFIED | P1 | KEEP | Core value; grounded numbers; UAT-SA-02 |
| SA-FR-05 Multi-line RFQ, drawings | SA-BR-08, SA-BR-09 | H | IN PROGRESS (attachments stored, not parsed) | P2 | KEEP | Parse RFQ PDFs/Excel with the existing `documents.py` used by AG-04; no new component |
| SA-FR-06 Customer identification + profile | SALES.IDENTIFY_CUSTOMER, OUT-SA-02 | H | VERIFIED | P1 | KEEP | Deterministic matching (GSTIN, domain, phone); no LLM needed |
| SA-FR-07 Item matching | SA-BR-01, §7.3 step 1 | H | TESTED | P1 | KEEP | Deterministic with vocabulary; "no SKU → no price" |
| SA-FR-08 Spec validation | PROPOSED (ID §4.3.8) | L | IN PROGRESS (UOM only) | P3 | SIMPLIFY | Keep the UOM-vs-master check. No spec-sheet engine until a rule exists |
| SA-FR-09 Quote pack orchestration | SALES.BUILD_QUOTE_PACK, WF-01 | H | VERIFIED | P1 | KEEP | Deterministic workflow, not an LLM |
| SA-FR-10 Availability | AG-02 §9.1, INV.CHECK_AVAILABILITY | H | TESTED (stub) | P1 | KEEP | Show as a **panel** in Enquiry 360 / quote builder only (see screen audit) |
| SA-FR-11 Shortage + supply options | §7.3 step 3, PRC.SUPPLY_OPTIONS | M | TESTED | P1 | KEEP | Links Sales to AG-04 |
| SA-FR-12 Lead time + AP-DEL-COMMIT | §9.2, P-04 §2 | H | TESTED; AP-DEL-COMMIT path untested | P1 | KEEP + test | Approval path exists; add TC for AP-DEL-COMMIT |
| SA-FR-13 Costing/pricing/AP-DISC | SA-BR-02, §9.3 | H | TESTED; AP-DISC path untested | P1 | KEEP + test | UAT-SA-04 has no automated test |
| SA-FR-14 Policy checks (credit, margin, gaps) | P-04 §6, SA-BR-04 | H | TESTED; credit hold untested E2E | P1 | KEEP + test | SA-BR-04 block must be proven |
| SA-FR-15 Quotation draft + PDF | OUT-SA-03, §10.1 | H | VERIFIED | P1 | KEEP | Letterhead pending OQ-02 |
| SA-FR-16 Approval package | OUT-SA-04, P-04 §4 | H | VERIFIED | P1 | KEEP | Ten sections present |
| SA-FR-17 Communication drafting | P-02 §9 | M | TESTED | P2 | KEEP | Template-only drafting (no LLM wording) is acceptable and safer |
| SA-FR-18 Approved send | SALES.SEND_QUOTATION, SA-BR-05/06 | H | VERIFIED | P1 | KEEP | Exactly-once proven |
| SA-FR-19 Follow-up management | SALES.FOLLOWUP_DRAFT, §7.4 | H | IMPLEMENTED; send untested | P1 | NEEDS VALIDATION | Send has **no approval record and no content hash** (`api/sales.py:369`, `approval_action=None`). AG-02 §5 says customer follow-up is L2/L3. Decide OQ-16; at minimum hash the sent body |
| SA-FR-20 Reply tracking | §7.4, SALES.UPDATE_STAGE | M | IMPLEMENTED | P2 | KEEP | LLM reply-intent is a suggestion; person confirms |
| SA-FR-21 Opportunity / CRM records | SALES.UPDATE_STAGE, SA-BR-10 | H | TESTED | P1 | KEEP | CRM sync is a dependency (DP-01) |
| SA-FR-22 Pipeline + reports | OUT-SA-07…11 | H | IMPLEMENTED | P1 | ADD MISSING | OUT-SA-09 customer order summary and OUT-SA-11 cycle time are not produced (only conversion %). Add as two report kinds on the existing endpoint |
| SA-FR-23 Lost analysis | SALES.LOST_ANALYSIS, OUT-SA-10 | M | IMPLEMENTED | P2 | KEEP | Deterministic grouping; no LLM call (correct) |
| SA-FR-24 Sales intelligence | AG-02 §7.5 | M | ⚠ RTM says NOT STARTED; conversion, lost reasons, repeat customers, pipeline by stage already exist in `agents/sales/reports.py` | P3 | MERGE into SA-FR-22 | Only "high-value customers" is missing: one sort on the existing repeat-customers report |
| SA-FR-25 Exceptions / escalation | P-02 §11, AG-02 §12 | H | TESTED | P1 | KEEP | — |
| SA-FR-26 Audit + communication history | P-04 §8, AG-02 §3 | H | TESTED | P1 | KEEP | Show as timeline **tab** on records (P-05 §8), not a separate page |
| SA-FR-27 Daily activity summary | P-02 §10 | M | ⚠ IMPLEMENTED as a pipeline notification; the six P-02 §10 sections (completed, pending + SLA risk, failed, alerts, open recommendations, KPIs) are not produced | P2 | ADD MISSING | One shared summary builder for both agents (deterministic SQL), stored as an artifact |
| SA-FR-28 Injection defence | P-09 §3 | H | TESTED (mock) | P1 | KEEP | Live red-team pending |
| SA-FR-29 Dashboard feeds | P-05 D-SAL | H | IMPLEMENTED | P2 | SIMPLIFY | Dashboard counts are computed in the browser from capped lists (`page_size: 100`, default 50) → wrong counts at volume. Add one `GET /sales/summary` aggregate |
| SA-FR-30 Evidence + confidence | P-02 §4 | H | TESTED | P1 | KEEP | — |
| SA-FR-31 Similar past quotations | AG-02 §7.2 "last N quotes" + PROPOSED similarity | L | IN PROGRESS | — | MERGE / DEFER | Documented part is the customer profile's last-10 quotes. No vector search |

## 2. AG-04 Procurement & Supplier

| Feature | Requirement reference | Value | Current status | Priority | Decision | Reason |
|---|---|---|---|---|---|---|
| PR-FR-01 Shortage intake | AG-04 §6, §9 | H | TESTED; ⚠ defect | P1 | KEEP + fix | `agents/subscriptions.py:42` uses `pr.id` from the previous loop inside the requirements loop: `UnboundLocalError` when no PR matches, wrong link when several do |
| PR-FR-02 PR creation | OUT-PR-07 | H | TESTED | P1 | KEEP | — |
| PR-FR-03 PR validation | AG-04 §7.2 | H | TESTED | P1 | KEEP | Deterministic |
| PR-FR-04 Approved supplier lookup | PRC.SUPPLIER_LOOKUP, OUT-PR-01 | H | TESTED | P1 | KEEP | — |
| PR-FR-05 Capability matching | PROPOSED | L | TESTED (item approval only) | P3 | SIMPLIFY | Keep item-level approval; no capability model |
| PR-FR-06 Supplier performance | OUT-PR-02, OUT-PR-06 | H | TESTED | P1 | KEEP | Nightly JOB-11 |
| PR-FR-07 Price variation | OUT-PR-05 | M | IMPLEMENTED | P2 | KEEP | — |
| PR-FR-08 Supply options for Sales | AG-04 §9 Phase-1 stub | M | TESTED | P1 | KEEP | — |
| PR-FR-09 RFQ generation | PRC.DRAFT_RFQ, OUT-PR-03 | H | VERIFIED | P1 | KEEP | — |
| PR-FR-10 RFQ approval + send | AP-RFQ-SEND, OQ-10 | H | TESTED | P1 | KEEP | — |
| PR-FR-11 Supplier mail classification | AG-04 §6 trigger | H | TESTED | P1 | KEEP | LLM (fast) |
| PR-FR-12 Quote extraction (mail/PDF/Excel) | PRC.EXTRACT_QUOTE, §7.4 | H | TESTED | P1 | KEEP | UAT-PR-02/03 |
| PR-FR-13 Parse-failure queue | AG-04 §14 | H | TESTED | P1 | KEEP | A **filtered work queue**, not a separate screen (see screen audit) |
| PR-FR-14 Landed cost + FX | PR-BR-04, PR-BR-05 | H | TESTED; FX untested | P1 | KEEP + test | — |
| PR-FR-15 Comparison | PRC.COMPARE, PR-BR-01, §8.1 | H | TESTED | P1 | KEEP | Deterministic scoring |
| PR-FR-16 Recommendation | PRC.RECOMMEND_SUPPLIER, PR-BR-02 | H | TESTED | P1 | KEEP | Code-written text checked against SKL-PR-07 (no LLM) — correct |
| PR-FR-17 Unapproved supplier exception | PR-BR-06 | H | IN PROGRESS (no E2E test) | P1 | KEEP + test | UAT-PR-05 |
| PR-FR-18 Selection approval | AP-SUP-SELECT | H | TESTED | P1 | KEEP | Selection is an **action on the comparison**, not its own page |
| PR-FR-19 PO draft | PRC.DRAFT_PO, PR-BR-08 | H | TESTED | P1 | KEEP | — |
| PR-FR-20 PO approval | AP-PO-ISSUE | H | TESTED | P1 | KEEP | — |
| PR-FR-21 PO send | PRC.SEND_PO | H | TESTED | P1 | KEEP | UAT-PR-06 |
| PR-FR-22 Confirmation + ETA | PRC.TRACK_CONFIRM, OUT-PR-10 | H | TESTED | P1 | KEEP | — |
| PR-FR-23 Supplier reminders | PRC.REMIND_SUPPLIER (L2/L3), PR-BR-07 | H | ⚠ Drafts exist only inside the task envelope (`procurement/capabilities.py:253-271`); not stored, not editable, **no send path** | P1 | ADD MISSING | Persist drafts and send through the execution service in the RFQ thread |
| PR-FR-24 Delay management (WF-04) | PR-BR-10, WF-04 steps 1–8 | H | TESTED; ⚠ supplier follow-up is draft-only, no send (screen-coverage.md UI-PR-12) | P1 | ADD MISSING | WF-04 step 5 follow-up must be sendable after approval |
| PR-FR-25 Risk identification | WF-04, PR-BR-03/06 + PROPOSED register | M | TESTED (flags) | P3 | SIMPLIFY | Keep flags in lookup/comparison; no register |
| PR-FR-26 ERP record updates | INT-ERP-PURCH | H later | BLOCKED | — | DEFER | Keep the refusing EXEC tool as the adapter contract |
| PR-FR-27 Reports | OUT-PR-02, 05, 06, 09, 10 | H | IMPLEMENTED | P2 | KEEP | — |
| PR-FR-28 Exceptions | P-02 §11 | H | IMPLEMENTED | P2 | KEEP | — |
| PR-FR-29 Audit + supplier communication history | P-04 §8, PR-BR-07 | H | TESTED | P1 | KEEP | Thread tab on RFQ / PO / supplier |
| PR-FR-30 Daily summary | P-02 §10 | M | ⚠ Only a pending RFQ/PO notification (JOB-07); no 19:00 AG-04 summary (JOB-08 enqueues only `SALES.REPORT_PIPELINE`, `platform/scheduler.py:159`) | P2 | ADD MISSING | Same shared builder as SA-FR-27 |
| PR-FR-31 Untrusted content | P-09 §3 | H | TESTED (fixture) | P1 | KEEP | — |
| PR-FR-32 Dashboard feeds | P-05 D-PRC | H | IMPLEMENTED | P2 | SIMPLIFY | Same browser-side counting issue as SA-FR-29 → `GET /procurement/summary` |
| PR-FR-33 Negotiation insight | PROPOSED only | L | NOT STARTED | — | REMOVE from scope | No playbook basis |

## 3. Platform features that both agents depend on

| Feature | Requirement reference | Value | Current status | Priority | Decision | Reason |
|---|---|---|---|---|---|---|
| Task queue + workers (DB-backed, in-process) | P-01 §5, P-02 §5 | H | TESTED | P1 | KEEP | Simplest design that meets "no lost tasks" (P-09 §1); no Redis/Celery |
| Workflow engine (WF-01, WF-02, WF-04) | P-07, OQ-23 | H | TESTED | P1 | KEEP | Replaces AG-00 plumbing with no LLM — right call |
| Events outbox + subscriptions | P-01 §2, P-03 §5 | H | TESTED | P1 | KEEP | Only coupling between agents |
| Approval engine (bands, stages, hash, delegation, expiry) | P-04 | H | TESTED (delegation/expiry untested) | P1 | KEEP + test | — |
| Execution service (only external writer) | P-02 §8, P-04 §7 | H | TESTED | P1 | KEEP | — |
| SLA tracking + breach notification | P-02 §5 "notify owner when sla_due_at is missed", P-01 §9, WF-01 §2.4 | H | ⚠ **Missing**: `tasks.sla_due_at` exists but is never set or read outside the model | P1 | ADD MISSING | Set due times from WF-01 §2.4 defaults; extend JOB-05 to notify |
| Audit hash chain | P-04 §8 | H | TESTED | P1 | KEEP | — |
| Emergency stop, pause/resume | ID §19.16 | H | TESTED | P1 | KEEP | — |
| Notifications (in-app, SSE) | P-01 §9 | H | IMPLEMENTED | P2 | KEEP | Bell in top bar; full page reachable from bell |
| Runtime skills (18) | P-02 §12, P-10 §2 | M | TESTED | P3 | SIMPLIFY | 18 → 13 by merging templates and guardrails (see skills-and-tools-inventory.md) |
| Tool registry (13 tools) | P-02 §12, P-10 §6 | M | TESTED | P2 | SIMPLIFY | 6 tools are never called; none is offered to a model in any live path |
| LLM gateway (LiteLLM) | ADR-016 (PROPOSED infra) | M | TESTED (mock upstream) | P2 | KEEP | One key holder, per-agent budgets; justified for a provider key in production |
| Usage/cost API + "Operations & cost" screen | PROPOSED (open-questions.md) | L–M | IMPLEMENTED | P3 | MERGE | Make it a tab of Agent Monitor for operators |
| `/api/v1/llm/gateway`, `/llm/stats` | PROPOSED | L | TESTED | P3 | MERGE | Same Agent Monitor tab; check overlap with `/usage/*` |
| Skill evaluation CLI | P-02 §14 evals | M | TESTED (fixture) | P2 | KEEP | Developer tool, no UI |
| Skills admin UI (enable/disable, view) | PROPOSED | L | IMPLEMENTED | P3 | KEEP (admin-only) | Small; keeps required skills locked |
| Mail simulator | ID UI-PL-08 (demo) | M (demo/UAT) | VERIFIED | P2 | KEEP, dev/demo only | Hide from sidebar in production builds, not only refuse on the server |
| MCP server (MCP-01…06) | PROPOSED (ID §14.11) | L | Not built | — | DEFER | No consumer exists (no AG-00, no assistant). Do not build |
| Master Agent chat (P-05 §5) | P-05 §5 (AG-00) | H for program | Not built (scope decision) | — | DEFER | Needs AG-00 |
| Fault injection policy | Test support | L | IMPLEMENTED (dev-only) | P3 | KEEP | Already refused outside dev |
| CSV export | P-05 §8 asks XLSX | M | IMPLEMENTED (CSV) | P3 | NEEDS VALIDATION | Ask whether CSV is acceptable; openpyxl is already a dependency if not |
| "Assign a human follow-up from any alert" | P-05 §8 | M | Not built | P3 | NEEDS VALIDATION | Low use while notifications carry owners; confirm with Sales Head / Purchase Manager |
| Agent health (healthy/degraded/down), failed-24h, last exception | P-05 §7 | M | ⚠ Partial: `/agents` returns all-time task counts only (`api/platform.py:170-186`) | P2 | ADD MISSING | Derive in the same endpoint |
| Audit read for Finance | P-04 §8 "readable by Management, Finance, and IT" | M | ⚠ `audit.read` excludes `finance` (`core/security.py`) | P2 | ADD MISSING | One-line permission change |
| Quote validity expiry | SA-BR-03 | M | ⚠ JOB-10 marks `draft` and `pending_approval` quotations `expired` but leaves their approval and workflow as they were (`platform/scheduler.py:100-111`). No wrong send is possible (approval expiry is capped at validity), but the quotation, approval and workflow show different states | P2 | SIMPLIFY | Expire `sent`/`approved` quotations; for `pending_approval`, expire the approval through the approval engine so all three agree |
