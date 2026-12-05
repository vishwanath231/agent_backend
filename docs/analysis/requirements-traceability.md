# Requirements traceability matrix (RTM)

**Status meanings used here**
- **NOT STARTED**: no code.
- **IN PROGRESS**: partial code; the gap is noted.
- **IMPLEMENTED**: code exists, but no dedicated automated test.
- **TESTED**: an automated test covers it and passed when last run (see `docs/implementation/testing-status.md`).
- **VERIFIED**: TESTED, and also exercised by hand on the live server with background workers and through the browser UI on 03-Dec-2026.
- **BLOCKED**: needs an external dependency or decision.

Test files: `xwf` = `tests/test_xwf01_scenario.py`, `fail` = `tests/test_failure_paths.py`, `unit` = `tests/test_units.py`.

## AG-02 Sales & CRM
| ID | Requirement | Code | Test | Status | Notes |
|---|---|---|---|---|---|
| SA-FR-01 | Sales mailbox monitoring and ingestion | `platform/mail.py`, `SALES.MONITOR_MAIL` | xwf, fail::duplicate_inbound | VERIFIED | Simulator and .eml ingest. A live mailbox connector is BLOCKED on DP-03 / OQ-04 |
| SA-FR-02 | Email classification | `sales/extraction.py` classify | xwf | VERIFIED | Fixture classifier by default; Claude provider is optional |
| SA-FR-03 | Marketing handover intake | — | — | BLOCKED | AG-01 is out of scope (DP-09) |
| SA-FR-04 | Enquiry and RFQ extraction | `SALES.EXTRACT_ENQUIRY` | xwf, fail::missing_quantity | VERIFIED | SA-BR-01 grounding; SA-BR-07 target price informational only |
| SA-FR-05 | Multi-line RFQs, attachments and drawings | extraction (numbered lines, drawing refs) | — | IN PROGRESS | Attachments are stored but not parsed for sales enquiries |
| SA-FR-06 | Customer identification and profile pack | `matching.match_customer`, `SALES.IDENTIFY_CUSTOMER` | xwf (gstin) | VERIFIED | |
| SA-FR-07 | Product identification and item matching | `matching.match_item` | xwf | TESTED | |
| SA-FR-08 | Product specification validation | UOM conflict check in extraction | — | IN PROGRESS | Only UOM versus item master; no spec-sheet comparison |
| SA-FR-09 | Quote pack orchestration | `sales/wf01.py` | xwf, fail::peer_unavailable | VERIFIED | Peer timeout 300 s → gap |
| SA-FR-10 | Inventory availability check | stub `INV.CHECK_AVAILABILITY` | xwf | TESTED | Simulated (DP-10) |
| SA-FR-11 | Shortage identification and supply options | stub `INV.SHORTAGE_CALC`, `PRC.SUPPLY_OPTIONS` | xwf | TESTED | |
| SA-FR-12 | Lead-time estimate and delivery commitment | stub `PRD.LEADTIME_ESTIMATE`, AP-DEL-COMMIT check | xwf | TESTED | AP-DEL-COMMIT path has no dedicated test (TC-SA-17 not automated) |
| SA-FR-13 | Costing, pricing and discount validation | stub `FIN.PRICE_QUOTE`, AP-DISC | xwf, unit::cost_and_margin | TESTED | Simulated (DP-12) |
| SA-FR-14 | Commercial policy checks | `sales/service.policy_checks` | xwf, fail::prompt_injection | TESTED | Credit-hold block not tested end to end |
| SA-FR-15 | Quotation draft and PDF | `SALES.DRAFT_QUOTATION`, `render.quotation_pdf` | xwf | VERIFIED | Template is generic (OQ-02 / DP-13) |
| SA-FR-16 | Quotation approval package | `approval_package` (ten sections) | xwf | VERIFIED | |
| SA-FR-17 | Customer communication drafting | quotation email, follow-up drafts | xwf | TESTED | |
| SA-FR-18 | Approved quotation delivery | `SALES.SEND_QUOTATION` → execution service | xwf, fail::send_failure, fail::emergency_stop | VERIFIED | Same thread (SA-BR-05) |
| SA-FR-19 | Follow-up management | `SALES.FOLLOWUP_DRAFT`, JOB-02, `/followups/{id}/send` | xwf (T+3/T+7 created) | IMPLEMENTED | Send path has no automated test |
| SA-FR-20 | Customer response tracking | reply intent → opportunity stage | — | IMPLEMENTED | |
| SA-FR-21 | Opportunity and CRM records | `service.set_stage` | xwf (won with PO ref) | TESTED | CRM sync BLOCKED (DP-01 / OQ-11) |
| SA-FR-22 | Pipeline and sales reports | `sales/reports.py` | — | IMPLEMENTED | Checked by hand through the API |
| SA-FR-23 | Lost opportunity analysis | `SALES.LOST_ANALYSIS`, reports | — | IMPLEMENTED | |
| SA-FR-24 | Sales intelligence | — | — | NOT STARTED | |
| SA-FR-25 | Exception handling and escalation | runtime `agent.exception` event and notification | fail::send_failure | TESTED | |
| SA-FR-26 | Audit and communication history | `platform/audit.py`, threads | unit::audit_chain, xwf | TESTED | |
| SA-FR-27 | Daily activity summary | report `activity`, JOB-08 | — | IMPLEMENTED | |
| SA-FR-28 | Prompt-injection defence | `llm.wrap`/GUARD, guardrail skill SKL-PL-01 in every prompt, `grounding.suspected_instructions` backstop → conflict + audit, deterministic policy | fail::prompt_injection; test_skills (backstop, sales e2e, eval critical cases) | TESTED | Mock mode, and through the LiteLLM gateway with a mock upstream (guard + wrapping on the wire, `tests/test_llm_gateway.py`); a red-team run against live Claude is pending |
| SA-FR-29 | Management query and dashboard feeds | `/metrics`, list APIs, Dashboard UI | — | IMPLEMENTED | |
| SA-FR-30 | Extraction evidence and confidence review | envelope sources and confidence, UI | xwf | TESTED | |
| SA-FR-31 | Similar past quotations | TL-SA-02 customer history (last 10) | — | IN PROGRESS | No similarity retrieval |

## AG-04 Procurement & Supplier
| ID | Requirement | Code | Test | Status | Notes |
|---|---|---|---|---|---|
| PR-FR-01 | Shortage and requirement intake | `shortage.identified` → `PRC.HANDLE_PR` | xwf, fail::duplicate_events | TESTED | |
| PR-FR-02 | Purchase requisition creation | `PRC.HANDLE_PR`, `POST /requisitions` | xwf, unit::pr_quantity | TESTED | |
| PR-FR-03 | PR validation | `PRC.HANDLE_PR` checks | xwf | TESTED | |
| PR-FR-04 | Approved supplier lookup | `PRC.SUPPLIER_LOOKUP`, TL-PR-01 | xwf | TESTED | |
| PR-FR-05 | Supplier capability matching | supplier–item approval and lead time | xwf | TESTED | Basic item approval only |
| PR-FR-06 | Supplier performance analysis | `compute_performance` | unit::otd, xwf | TESTED | |
| PR-FR-07 | Historical purchase and price variation | `last_price`, report `price_variation` | — | IMPLEMENTED | |
| PR-FR-08 | Supply options for Sales | `PRC.SUPPLY_OPTIONS` | xwf | TESTED | |
| PR-FR-09 | Supplier RFQ generation | `PRC.DRAFT_RFQ`, `render.rfq_pdf` | xwf | VERIFIED | |
| PR-FR-10 | RFQ approval and dispatch | AP-RFQ-SEND, `PRC.SEND_RFQ` | xwf | TESTED | |
| PR-FR-11 | Supplier mail monitoring and classification | `PRC.MONITOR_MAIL` (PROPOSED name) | xwf | TESTED | |
| PR-FR-12 | Supplier quote extraction (email/PDF/Excel) | `PRC.EXTRACT_QUOTE`, `documents.py` | xwf, test_quote_schema, live C2-R1 | TESTED | Scanned PDFs: NO_TEXT_LAYER → human queue (no OCR). SKL-PR-02 2.0.0; multi-line quotes: RFQ item's line only (no discounts / other lines in the contract, R-1) |
| PR-FR-13 | Parse-failure human queue | `_human_queue`, review PATCH | fail::totals_mismatch | TESTED | |
| PR-FR-14 | Landed cost and currency normalisation | `service.landed`, `fx_rate` | unit::landed, xwf | TESTED | FX conversion has no test; FX source is a fixture (DP-14). Single-item quotes only. Since SQ-0 (04-Dec-2026), quotes with discounts, shared or unclassified charges, a UoM mismatch or a different quantity basis go to review and are never ranked (`quote_guard.py`, test_sq0_guard). Computing such terms waits for v3. |
| PR-FR-15 | Supplier quotation comparison | `build_comparison` | xwf, unit::scoring, test_sq0_guard | TESTED | SQ-0: every quote is revalidated per build; quotes that need review are shown, but not scored or ranked (PR-BR-01) |
| PR-FR-16 | Supplier recommendation | `build_comparison` reasons | xwf, test_sq0_guard | TESTED | SQ-0: recommendation withheld while any quote of the RFQ needs review |
| PR-FR-17 | Unapproved supplier exception path | exception reason, B3 band | xwf (RFQ add) | IN PROGRESS | Selecting an unapproved supplier has no end-to-end test |
| PR-FR-18 | Supplier selection approval | AP-SUP-SELECT, OQ-12 guard | xwf | TESTED | |
| PR-FR-19 | PO draft generation | `PRC.DRAFT_PO`, `render.po_pdf` | xwf | TESTED | |
| PR-FR-20 | PO approval | AP-PO-ISSUE | xwf | TESTED | |
| PR-FR-21 | PO issue and communication | `PRC.SEND_PO` | xwf | TESTED | |
| PR-FR-22 | Supplier confirmation and delivery tracking | `PRC.TRACK_CONFIRM`, `/confirmation`, GRN (simulated) | xwf | TESTED | |
| PR-FR-23 | Supplier reminders and follow-up | `PRC.REMIND_SUPPLIER`, JOB-03 | — | IMPLEMENTED | |
| PR-FR-24 | Supplier delay management (WF-04) | `start_delay`, `PRC.DELAY_MANAGE` | xwf (delay, duplicate) | TESTED | Live: **verified end to end inside Chapter 13 (C13, 04-Dec-2026, 4 Haiku calls, USD 0.000969)** |
| PR-FR-25 | Procurement risk identification | risk flags in lookup and comparison | xwf | TESTED | |
| PR-FR-26 | ERP record updates | TL-PR-14 refuses; fixture `SIM-ERP-*` reference | xwf | BLOCKED | Live ERP needs DP-02 / OQ-03 / OQ-08 |
| PR-FR-27 | Procurement reports | `procurement/reports.py` | — | IMPLEMENTED | |
| PR-FR-28 | Exception handling and escalation | runtime notifications | — | IMPLEMENTED | |
| PR-FR-29 | Audit and supplier communication history | audit, threads, supplier 360 | xwf | TESTED | |
| PR-FR-30 | Daily activity summary | `PRC.REPORT_DAILY` (PROPOSED name), JOB-07 | — | IMPLEMENTED | |
| PR-FR-31 | Untrusted supplier content defence | same guard + SKL-PL-01 backstop on supplier quotes; footing and grounding | fail::totals_mismatch; test_skills (procurement e2e injection conflict, eval critical cases) | TESTED | Fixture provider only |
| PR-FR-32 | Dashboard and management feeds | `/metrics`, list APIs | — | IMPLEMENTED | |
| PR-FR-33 | Negotiation insight | — | — | NOT STARTED | |

## Business rules
| Rule | Status | Evidence |
|---|---|---|
| SA-BR-01 never invent qty/price/date | TESTED | fail::missing_quantity, unit::number_grounding |
| SA-BR-03 validity | TESTED | xwf (valid_until) |
| SA-BR-04 credit hold | IMPLEMENTED | policy_checks; no automated test |
| SA-BR-05 same thread | TESTED | xwf |
| SA-BR-07 target price informational | TESTED | xwf |
| SA-BR-10 won/lost requirements | TESTED | xwf (won) |
| PR-BR-01 one row per quote | TESTED | xwf, fail::no_response |
| PR-BR-06 unapproved never default winner | TESTED | xwf (SUP-044 80.00 not eligible) |
| PR-BR-08 PO equals selected quote | TESTED | xwf |
| OQ-12 no PO on provisional demand | TESTED | xwf (409 DEMAND_PROVISIONAL) |

## Cross-cutting
| Item | Status | Evidence |
|---|---|---|
| XWF-01 one trace across agents (TC-MA-01) | TESTED | xwf |
| Hash-bound approvals, no self-approval | TESTED | fail::approval_bound_to_hash, fail::self_approval |
| Idempotent execution (no duplicate send) | TESTED | fail::send_failure_retry |
| Duplicate mail and event suppression | TESTED | fail::duplicate_* |
| Emergency stop | TESTED | fail::emergency_stop |
| RBAC, CSRF, If-Match | TESTED | fail::csrf, fail::rbac, fail::missing_quantity |
| Peer unavailable → gaps | TESTED | fail::peer_unavailable |
| Supplier no response | TESTED | fail::no_response |
| Ch 16 data model: 16.3.1–16.3.33 entities mapped to 54 tables in 9 schemas (`docs/database/data-ownership.md`) | TESTED | `tests/database/test_db_schema.py` (placement, drift, types) |
| 16.3.18 procurement_requirements (dedupe key unique while open) | TESTED | `test_db_constraints.py::test_open_requirement_dedupe…`, `::test_requirement_created_and_converted_on_pr_intake` |
| 16.4 every FK column indexed; business IDs from sequence table; partial unique dedupe | TESTED | `test_db_schema.py::test_every_foreign_key_column_is_indexed`; `test_postgres.py` (ids) |
| 16.5 enums with fixed value sets as CHECK constraints (approvals, tasks, opportunities stage, …) | TESTED | `test_db_constraints.py` |
| Approved artifact versions preserved (P-04 §5; approval bound to exact content) | TESTED | `test_db_snapshots_migrations.py` (snapshot re-hash, `APPROVAL_STALE`, immutable) |
| Append-only audit log (16.3.32), least-privilege DB roles | TESTED | `test_db_schema.py` privilege probes, trigger tests; `unit::audit_chain_detects_tamper` (trigger bypass still detected) |
| Cost/margin visibility by role (OQ-29) at the data-access layer | TESTED | `test_db_pydantic_schemas.py`, `fail::rbac_cost`, `xwf` |
| Idempotent seeds; no demo data in production | TESTED | `test_db_schema.py::test_seeds_…`, `::test_demo_seed_refused_in_production` |

## PROPOSED: LLM gateway (ADR-016; no source requirement ID)
The gateway is infrastructure requested on 03-Dec-2026. It serves existing requirements and adds none:
- SA-FR-28 / PR prompt-injection defences: unchanged, and now verified on the gateway path. Since ADR-024 (04-Dec-2026) the gateway also refuses a call whose untrusted content matches the SKL-PL-01 patterns, so in gateway mode such an e-mail goes to human review instead of being processed with an alert.
- OQ-18: data leaving the premises is documented.

| Item | Implementation | Tests | Status |
|---|---|---|---|
| One provider key, held only by the gateway; per-agent virtual keys | `../litellm-gateway/` (separate compose project) | `tests/gateway` (auth, admin routes) + compose secret audit | TESTED (mock upstream) |
| Alias routing, no downgrade, bounded fallback/escalation | `platform/model_routing.py`, skill front matter | `test_llm_gateway.py`, `test_skills.py` | TESTED |
| Rate limits, back-pressure, fairness, retry-after | `llm_client._Admission`, `runtime._claim`, `keys.yaml` | `test_llm_gateway.py`, `tests/gateway`, `test_postgres.py` | TESTED (mock upstream) |
| Usage attribution and monitoring without content | migration 0010, `/api/v1/llm/*`, `/metrics` | `test_llm_gateway.py`, `tests/gateway` spend-log test | TESTED |
| Live Anthropic behaviour | `tests/gateway/test_live_smoke.py` | — | NOT RUN (no key; needs approval) |
| Gateway guardrails: credentials blocked, payment data masked, injection screened, tool allowlist (ADR-024) | `../litellm-gateway/config.yaml` `guardrails:`, `guardrails/*.py` | `tests/gateway/test_guardrails_gateway.py` (16), `tests/test_guardrails.py` (13) | TESTED (mock upstream); blocking also checked on the local gateway |
| Guardrail block → no retry, no fallback, human review (D3) | `llm_client.classify`/`guardrail_of`, `runtime._guardrail_blocked` | `tests/test_guardrails.py` | TESTED |
| LangChain model-step runtime, SDK runtime kept for rollback (ADR-023) | `app/platform/lc_runtime.py`, `llm._call`/`_call_sdk`, `LLM_RUNTIME` | `tests/test_lc_runtime.py` (17); `test_llm_gateway.py` + `tests/gateway` on both runtimes | TESTED (mock upstream); live NOT RUN (C2, needs approval) |
| LangChain Phase 1: explicit ProviderStrategy, built-in refusal + call limit, no private LangChain methods (ADR-023 amendment) | `app/platform/lc_runtime.py`, `llm_client.http_client` | `tests/test_lc_runtime.py` (23), `tests/gateway/test_lc_runtime_gateway.py` (6) on both runtimes | TESTED (mock upstream); live NOT RUN (not approved) |
| C2 live validation (Foundry, Haiku 5.5 + Sonnet 5.5) | `tests/live/` (approval-gated), `litellm-gateway/scripts/c2_*.py` | `c2-live-validation-report.md` | VERIFIED live for gateway, guardrails, accounting, AG-02 Chapter 13 sales half; **AG-04 quote extraction blocked (C2-D1)** |
| C2-D1 fix: provider-compatible supplier-quote schema (SKL-PR-02 2.0.0) | `extraction.QuoteExtractionLLM.to_canonical`, skill v2 | `tests/test_quote_schema.py`; C2-R1 live | VERIFIED live (Chapter 13, multi-line PDF/Excel) |
| No LangSmith tracing / telemetry; no LangGraph persistence | `lc_runtime` env lock, `config._check_llm`, `pyproject.toml` | `tests/test_lc_runtime.py` (tracing tests) | TESTED |


## Review of 04-Dec-2026: corrections and decisions
Source: `docs/review/` (analysis only; no code changed). Decisions are PROPOSED until `docs/review/final-validated-scope.md` §6 is answered. The status columns above are unchanged; where the review found the code differs, the corrected status is given here and takes precedence.

### Status corrections
| ID | Status above | Corrected status | Evidence |
|---|---|---|---|
| SA-FR-24 Sales intelligence | NOT STARTED | IMPLEMENTED (mostly): conversion, lost reasons, repeat customers and pipeline by stage exist in `agents/sales/reports.py`; only "high-value customers" is missing | review: feature-validation-matrix §1 |
| SA-FR-19 Follow-up management | IMPLEMENTED | IMPLEMENTED with governance gap: send has no approval record or content hash (`api/sales.py:369`) | security review F-01 |
| SA-FR-22 Pipeline and reports | IMPLEMENTED | IN PROGRESS: OUT-SA-09 order summary and OUT-SA-11 cycle time not produced | missing-requirements M-06 |
| SA-FR-27 / PR-FR-30 Daily summary | IMPLEMENTED | IN PROGRESS: P-02 §10 six sections not produced; no AG-04 evening summary (JOB-08 enqueues only sales) | M-05 |
| PR-FR-01 Shortage intake | TESTED | TESTED with defect: `agents/subscriptions.py:42` uses `pr` from the previous loop in `confirm_demand` | M-04 |
| PR-FR-23 Supplier reminders | IMPLEMENTED | IN PROGRESS: drafts only in task output; not stored, not sendable | M-02 |
| PR-FR-24 Delay management (WF-04) | TESTED | TESTED except step 5: follow-up draft cannot be sent; cover days not computed | M-03, M-08 |
| SA-FR-29 / PR-FR-32 Dashboard feeds | IMPLEMENTED | IMPLEMENTED with defect: KPI counts computed in the browser from capped lists | M-10 |
| P-02 §5 SLA tracking (no row above) | — | NOT STARTED: `tasks.sla_due_at` never set or read | M-01 |
| P-05 §7 agent health (no row above) | — | IN PROGRESS: no healthy/degraded/down, failed-24h or last exception | M-07 |
| P-04 §8 audit readable by Finance (no row above) | — | NOT STARTED: `finance` missing from `audit.read` | M-09 |

### Decisions per requirement
| ID | Decision | Note |
|---|---|---|
| SA-FR-03 | DEFER | Needs AG-01 |
| SA-FR-08 | SIMPLIFY | UOM check only (PROPOSED feature) |
| SA-FR-10 | KEEP as panel | Standalone `/sales/inventory` page removed (UI-SA-07 is a panel per ID §7.2) |
| SA-FR-24 | MERGE into SA-FR-22 | Add high-value customers sort |
| SA-FR-31 | MERGE / DEFER | Last-10 quotations meet AG-02 §7.2; no similarity search |
| PR-FR-05, PR-FR-25 | SIMPLIFY | Keep item approval and risk flags; no capability model or register |
| PR-FR-26 | DEFER | DP-02; refusing EXEC tool stays as contract |
| PR-FR-33 | REMOVE from scope | No playbook basis |
| PR-FR-23, PR-FR-24 step 5, SLA, daily summary, OUT-SA-09/11, agent health, finance audit | ADD MISSING | `docs/review/missing-requirements.md` M-01…M-12 |
| All other SA-FR / PR-FR | KEEP | See `docs/review/feature-validation-matrix.md` |
| MCP-01…06 (ID §15.7) | DEFER | Not built; no consumer |
| PROPOSED Operations & cost screen | KEEP (restored, ADR-022) | Own screen `/platform/operations` under Admin (`agents.read`): operations overview, cost & usage, gateway, usage history. Stage 3 had merged it into an Agent monitor tab; the user reversed that on 04-Dec-2026. Tests: `tests/test_operations_and_admin.py`, agent-frontend `operations-page.test.tsx`, `e2e/navigation.mock.spec.ts` |

### Screen traceability after the proposed consolidation
Each documented screen ID keeps a home; see `docs/review/optimized-navigation.md` §2. UI-SA-03 RFQ list → Enquiries "Open RFQs" view; UI-SA-07 → panel; UI-SA-08 → Quotations "Follow-ups due" view + quotation tab; UI-SA-09 → Activity tabs; UI-PR-02 → Requisitions tab; UI-PR-07 list → RFQ views/tab; UI-PR-08 list → RFQ "Ready to select"; UI-PR-09 → dialog on comparison; UI-PR-12 → PO views; UI-PR-13 → Emails tabs; UI-PR-14 → Agent monitor filter.

## Stage 1 results (04-Dec-2026, branch `feat/stage1-governance`; scope approved in `docs/review/final-validated-scope.md` §6a)
These rows take precedence over the "Status corrections" above. TESTED means the tests named here were executed and passed (full backend suite 224 passed; see `docs/implementation/testing-status.md`).

| ID | Status now | Implementation | Tests |
|---|---|---|---|
| PR-FR-01 / OQ-12 order confirmation (M-04) | **TESTED** (defect fixed) | `agents/subscriptions.py::confirm_demand`: per-PR notification from the PR itself; only `provisional` rows change; idempotent on redelivery | `tests/test_order_confirmation.py` (8): no PR, one PR, several PRs + other order untouched, cancelled stays cancelled, duplicate confirmation, redelivery, rollback + retry, event without enquiry. Fails on the old code (verified) |
| SA-FR-19 follow-up management / AG-02 §7.4 / S-2 (F-01) | **TESTED** | AP-FUP-SEND (matrix + `requester_may_approve`), `agents/sales/followups.py`, `/sales/followups/{id}` `/draft` `/request-approval` `/send` `/authorisation`; migration 0012 | `tests/test_followup_authorisation.py` (12): no approval → refused; owner authorises exact message; full record (approver, role, basis, time, recipient, subject, body, attachments, version, approval, snapshot, execution, result, trace); other salesperson / other roles refused; edit after approval → refused even if forced; edit while pending supersedes; displayed hash must match; request cannot change recipient/text; recipient change after approval → refused; duplicate send suppressed; failure recorded + retry sends once; customer reply closes approved follow-up |
| PR-FR-23 supplier reminders / PR-BR-07 / S-3 (F-02, M-02) | **TESTED** | `procurement.supplier_followups` (migration 0013), `agents/procurement/supplier_followups.py`, `PRC.REMIND_SUPPLIER` stores drafts + requests AP-SUP-FUP-SEND, JOB-03 reconciles, `/procurement/supplier-followups…` | `tests/test_supplier_followups.py` (7): drafted with approval request, nothing sent, no stacking; send needs approval, goes once in the RFQ thread (`in_reply_to`), `reminders_sent`; edited message needs a second person; unauthorised roles refused; supplier reply stops it and reconciliation cancels; supplier address change → refused; failure + retry once |
| PR-FR-24 step 5 delay follow-up (M-03) | **TESTED** | `PRC.DELAY_MANAGE` stores the follow-up + AP-SUP-FUP-SEND; send in the PO thread | `test_xwf01_scenario.py` (Chapter 13 E2E): not sent before approval (409), approved by Purchase Manager, sent once in the PO thread to the supplier |
| P-04 §8 audit readable by Finance (M-09, F-04) | **TESTED** | `audit.read` += finance (backend; frontend mock mirror) | `tests/test_audit_access.py` (12): 4 reader roles 200 on `/audit` and `/audit/verify`; 7 other roles 403; finance has no write path and cannot change policies |
| P-04 §5.2 requester approval "if matrix allows" | **TESTED** | `approvals.decide`/`can_decide`: requester right only where the matrix row sets `requester_may_approve`; decisions record `roles` and `basis` | `test_followup_authorisation.py::test_requester_right_is_only_where_the_matrix_says_so`, `test_xwf01` (owner still refused on AP-QUO-SEND), `test_supplier_followups.py::test_edited_reminder_needs_a_second_person` |
| UI-SA-08 follow-up editor | IMPLEMENTED (frontend) | save draft → request approval → open approval → send approved (hash sent back) | frontend lint, typecheck, 42 unit tests, build, verify:dist, Playwright mock 45 passed. No UI test drives the new flow yet (mock fixtures have no follow-ups) |

## Stage 2 results (04-Dec-2026, branch `feat/stage2-operations`)
These rows take precedence over the earlier tables and the "Status corrections". TESTED means the named tests ran and passed (see `docs/implementation/testing-status.md`, Stage 2). Business-owner UAT is PENDING for every row (`docs/implementation/uat-control-matrix.md`).

| ID | Status now | Implementation | Tests |
|---|---|---|---|
| P-04 §5.1 / S-5 policy governance (F-03) | **TESTED** | versioned append-only policies (0015), financial keys only for Finance/Management (A-S5-1), sign-off, `If-Match`, JOB-14 effective time, approval re-derivation (ADR-018) | `tests/test_policy_management.py` (14); frontend `e2e/policies.mock.spec.ts` (4) |
| P-02 §5 SLA tracking, WF-01 §2.4, P-01 §9, P-05 §6 (M-01) | **TESTED** | `platform/sla.py`, `sla_due_at`/`sla_breached_at` (0016), policy `sla` (elapsed time, A-S2-SLA-1), JOB-05 watcher, SLA badges and banners (ADR-019) | `tests/test_sla.py` (9), `tests/test_postgres.py::test_sla_watcher_notifies_each_breach_once_under_concurrency`; `e2e/sla.mock.spec.ts` (3) |
| SA-FR-29 / PR-FR-32 dashboard feeds, P-05 D-SAL / D-PRC (M-10) | **TESTED** | `GET /sales/summary`, `GET /procurement/summary` (SQL, row scope, `Decimal`, `as_of`, unavailable ≠ 0) (ADR-021) | `tests/test_dashboard_summary.py` (4; 330 sales rows, 160 shortages) |
| SA-FR-27 / PR-FR-30 Daily Activity Summary, P-02 §10 (M-05) | **TESTED** | `platform/daily_summary.py`, six sections, JOB-08 for AG-02 and AG-04, artifact per agent per day, owner notified once; Agent monitor tab | `tests/test_daily_summary.py` (2); `e2e/daily-summaries.mock.spec.ts` (2), a11y |
| P-01 §11 send window (S-8, F-07) | **TESTED**, enforcement **off by default** (OQ-17) | `execution.execute_send` deferral, resend at opening with re-validation, cancel on reply, approver override (ADR-020) | `tests/test_send_window.py` (7); `e2e/send-window.mock.spec.ts` (1) |
| SA-FR-13 AP-DISC (UAT-SA-04) | **TESTED** | `service.policy_checks` | `tests/test_uat_controls.py::test_uat_sa_04_price_below_policy_needs_ap_disc_before_any_send` |
| SA-FR-12 AP-DEL-COMMIT | **TESTED** | `service.policy_checks` | `test_uat_controls::test_ap_del_commit_needed_for_a_date_before_earliest_finish` |
| SA-BR-04 credit hold | **TESTED** | `service.policy_checks`, `/customers/{id}/credit-override` (Finance) | `test_uat_controls::test_sa_br_04_credit_hold_blocks_send_approval_until_finance_overrides` |
| SA-BR-10 lost reason (UAT-SA-09) | **TESTED** | `service.set_stage` | `test_uat_controls::test_uat_sa_09_lost_needs_a_reason` |
| UAT-SA-10 customer PDF without cost | **TESTED** | `agents/render.py` | `test_uat_controls::test_uat_sa_10_customer_pdf_has_no_cost_sheet` |
| UAT-SA-07 / UAT-SA-08 pending report and figure | **TESTED** (UAT-SA-08 against D-SAL; Master Agent deferred) | `reports.pending_quotes`, `/sales/summary` | `test_uat_controls::test_uat_sa_07_08_pending_report_and_dashboard_list_the_quote` |
| PR-BR-05 FX with a dated rate | **TESTED** | `procurement.service.landed` | `test_uat_controls::test_pr_br_05_foreign_currency_needs_a_dated_rate` |
| UAT-PR-06 PO send blocked without approval | **TESTED** | `execution.execute_send` → `approvals.verify_for_execution` | `test_uat_controls::test_uat_pr_06_po_send_blocked_without_approval` |
| P-04 §11 tests 1 and 7 | **TESTED** | execution service; `mail.outbound_mode`, `recipient_allowed` | `test_uat_controls::test_p04_11_1_…`, `test_p04_11_7_…` |
| P-04 approval expiry and delegation | **TESTED** | `approvals.expire_if_due` (JOB-05), `_user_can_act` | `test_uat_controls::test_approval_expiry_job_expires_and_nothing_can_be_sent`, `test_delegation_is_honoured_only_while_current` |

## Automated acceptance and SQ0/2 (05-Dec-2026, branch `feat/acceptance-readiness`)
Owner decision: manual UAT waived and replaced by automated acceptance (`docs/implementation/automated-acceptance-report.md`,
115 cases mapped). These rows take precedence over the earlier tables. Business-owner UAT is recorded as WAIVED, not passed.

| ID | Status now | Implementation | Tests |
|---|---|---|---|
| PR-FR-13 human review queue | **TESTED** (defect D-AT-01 fixed) | review PATCH requires a reasoned note (≥ 5 characters) for every correction | `test_uat_acceptance::test_uat_04_25_…` |
| PR-FR-14 / PR-FR-15 / PR-FR-16 SQ-0 guard | **TESTED** (SQ0/2) | reasons sticky; resolved only with corrected commercial evidence (supplier document, required corrections, grounded numbers, note); resolution bound to the commercial values; legacy note-only resolutions void; resolutions in the AP-SUP-SELECT package; review screen "Resolve with evidence" | `test_sq0_guard.py` (26), `test_sq0_resolution.py` (9), frontend `sq-guard-review.test.tsx` (6), `comparison-page.test.tsx`, `e2e/live.acceptance.spec.ts` |
| PR-FR-17 unapproved supplier | **TESTED** | exception reason on RFQ add and on selection | `test_uat_acceptance::test_uat_04_02_…`, `test_xwf01_scenario` |
| PR-FR-22 confirmation / ETA (buyer-recorded) | **TESTED** | `/purchase-orders/{id}/confirmation` later ETA → WF-04 | `test_uat_acceptance::test_uat_04_07_to_18_and_31_…` |
| SA-FR-02 classification (noise, complaint) | **TESTED** | fixture classifier; complaint notifies the Sales Head | `test_uat_acceptance::test_uat_02_02_…` |
| SA-FR-20 customer response tracking | **TESTED** (was IMPLEMENTED) | reply intents question / negotiate / reject / accept; follow-ups closed | `test_uat_acceptance::test_uat_02_22_…` |
| SA-FR-22 reports | **TESTED** (API) | `/sales/reports/{kind}` | `test_uat_acceptance::test_uat_02_26_…` |
| P-05 agent control (pause/resume), emergency stop queueing | **TESTED** | `/agents/{id}/pause|resume`, `/emergency-stop` | `test_uat_acceptance::test_uat_ui_16_…`, `::test_uat_ui_17_…` |
