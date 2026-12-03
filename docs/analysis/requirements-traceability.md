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
| PR-FR-12 | Supplier quote extraction (email/PDF/Excel) | `PRC.EXTRACT_QUOTE`, `documents.py` | xwf | TESTED | Scanned PDFs: NO_TEXT_LAYER → human queue (no OCR) |
| PR-FR-13 | Parse-failure human queue | `_human_queue`, review PATCH | fail::totals_mismatch | TESTED | |
| PR-FR-14 | Landed cost and currency normalisation | `service.landed`, `fx_rate` | unit::landed, xwf | TESTED | FX conversion has no test; FX source is a fixture (DP-14) |
| PR-FR-15 | Supplier quotation comparison | `build_comparison` | xwf, unit::scoring | TESTED | |
| PR-FR-16 | Supplier recommendation | `build_comparison` reasons | xwf | TESTED | |
| PR-FR-17 | Unapproved supplier exception path | exception reason, B3 band | xwf (RFQ add) | IN PROGRESS | Selecting an unapproved supplier has no end-to-end test |
| PR-FR-18 | Supplier selection approval | AP-SUP-SELECT, OQ-12 guard | xwf | TESTED | |
| PR-FR-19 | PO draft generation | `PRC.DRAFT_PO`, `render.po_pdf` | xwf | TESTED | |
| PR-FR-20 | PO approval | AP-PO-ISSUE | xwf | TESTED | |
| PR-FR-21 | PO issue and communication | `PRC.SEND_PO` | xwf | TESTED | |
| PR-FR-22 | Supplier confirmation and delivery tracking | `PRC.TRACK_CONFIRM`, `/confirmation`, GRN (simulated) | xwf | TESTED | |
| PR-FR-23 | Supplier reminders and follow-up | `PRC.REMIND_SUPPLIER`, JOB-03 | — | IMPLEMENTED | |
| PR-FR-24 | Supplier delay management (WF-04) | `start_delay`, `PRC.DELAY_MANAGE` | xwf (delay, duplicate) | TESTED | |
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
- SA-FR-28 / PR prompt-injection defences: unchanged, and now verified on the gateway path.
- OQ-18: data leaving the premises is documented.

| Item | Implementation | Tests | Status |
|---|---|---|---|
| One provider key, held only by the gateway; per-agent virtual keys | `../litellm-gateway/` (separate compose project) | `tests/gateway` (auth, admin routes) + compose secret audit | TESTED (mock upstream) |
| Alias routing, no downgrade, bounded fallback/escalation | `platform/model_routing.py`, skill front matter | `test_llm_gateway.py`, `test_skills.py` | TESTED |
| Rate limits, back-pressure, fairness, retry-after | `llm_client._Admission`, `runtime._claim`, `keys.yaml` | `test_llm_gateway.py`, `tests/gateway`, `test_postgres.py` | TESTED (mock upstream) |
| Usage attribution and monitoring without content | migration 0010, `/api/v1/llm/*`, `/metrics` | `test_llm_gateway.py`, `tests/gateway` spend-log test | TESTED |
| Live Anthropic behaviour | `tests/gateway/test_live_smoke.py` | — | NOT RUN (no key; needs approval) |

