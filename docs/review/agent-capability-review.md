# Agent capability review

_Review date: 04-Dec-2026. Files read: `app/agents/sales/{capabilities,extraction,service,wf01,reports}.py`, `app/agents/procurement/{capabilities,extraction,service,workflows,reports}.py`, `app/agents/stubs/peers.py`, `app/agents/subscriptions.py`, `app/platform/{runtime,workflow,llm,skills}.py`._

## 1. Headline finding

The backend is **not** over-engineered in its use of AI. Each agent is a set of deterministic Python capabilities that call the model in exactly three places each, all for classification or extraction, which is what P-10 §4 p2 allows the model to own:

| Agent | Model calls (all through `skills.structured`) | Everything else |
|---|---|---|
| AG-02 | mail classification (SKL-SA-03, fast), enquiry extraction (SKL-SA-02, standard), reply intent (SKL-SA-07, fast) — `agents/sales/extraction.py:177,184,219` | Matching, pricing, policy checks, drafting from templates, approvals, sending, reports |
| AG-04 | supplier-mail classification (SKL-PR-03, fast), quote extraction (SKL-PR-02, standard), delay/ETA extraction (SKL-PR-08, fast) — `agents/procurement/extraction.py:209,215,223` | PR validation, lookup, RFQ/PO drafting, landed cost, scoring, recommendation text, reminders, reports |

There is no separate agent per capability and no LLM in arithmetic, status transitions, approvals or sends. Do not add LLM steps. The over-build is in the **UI layer** and in a few **unused platform registrations** (tools), not in the agents.

## 2. AG-02 Sales & CRM

**Responsibility (AG-02 §1 p1):** enquiry-to-order commercial lifecycle. **Boundary (§4 p2):** no unapproved sends, no pricing outside policy, no inventory/production planning, no legal contracts.

### 2.1 Capability map (playbook vs code)

| Playbook capability (AG-02 §5) | Level | Code | Operation type | LLM needed? | Verdict |
|---|---|---|---|---|---|
| SALES.MONITOR_MAIL | L4 | capability `SALES.MONITOR_MAIL` | Integration + LLM classification + orchestration | Classification only | KEEP |
| SALES.EXTRACT_ENQUIRY | L1 | capability | Structured extraction | Yes | KEEP |
| SALES.IDENTIFY_CUSTOMER | L1 | capability → `matching.match_customer` | Deterministic + DB | No | KEEP |
| SALES.BUILD_QUOTE_PACK | L1 | WF-01 steps `avail…price` (`sales/wf01.py`) | Workflow orchestration + peer calls | No | KEEP (as workflow, correctly not a capability) |
| SALES.DRAFT_QUOTATION | L2 | capability | Deterministic + template | No | KEEP |
| SALES.SUBMIT_APPROVAL | L2 | capability | Deterministic policy checks + approval create | No | KEEP |
| SALES.SEND_QUOTATION | L3 | capability → execution service | External integration (gated) | No | KEEP |
| SALES.FOLLOWUP_DRAFT | L2 (send L3) | capability + `POST /followups/{id}/send` | Template + human send | No | KEEP; fix send governance (OQ-16) |
| SALES.UPDATE_STAGE | L4 internal | `service.set_stage` via API and reply intent | Deterministic status transition | No (intent suggestion only) | KEEP |
| SALES.REPORT_PIPELINE | L4 | capability (JOB-06/08) + API | DB aggregation | No | KEEP; add OUT-SA-09/11 |
| SALES.LOST_ANALYSIS | L1 | capability + API | DB aggregation | No | KEEP |

### 2.2 Triggers, data, approvals, dependencies

| Aspect | Implemented | Gap |
|---|---|---|
| Triggers (AG-02 §6 p2) | mail.received, human "prepare quote" (`/quote-pack`), peer completion (workflow wait), approval decided, follow-up due (JOB-02), daily (JOB-06/08) | `lead.qualified` (needs AG-01, deferred) |
| Data sources | customers, contacts, items, price list, stock projection, quotations, threads | Live CRM/ERP (DP-01/02) |
| Approvals | AP-QUO-SEND, AP-DISC, AP-DEL-COMMIT | Follow-up send has no approval record |
| Peers | INV.CHECK_AVAILABILITY, PRD.LEADTIME_ESTIMATE, FIN.PRICE_QUOTE, PRC.SUPPLY_OPTIONS (all `data_mode=simulated`) | Live agents (Phase 2–4) |
| Scheduled | JOB-02 follow-ups, JOB-06 pipeline, JOB-08 summary, JOB-10 validity | P-02 §10 summary content incomplete |
| Exceptions (AG-02 §12) | unreadable drawing → queue, peer timeout → gap, send fail → retry idempotent + alert, two contacts → one enquiry | — |

## 3. AG-04 Procurement & Supplier

**Responsibility (AG-04 §1 p1):** turn demand into comparable supplier options and purchase documents without silently awarding business. **Boundary (§4):** no payments, no new legal entities, no unapproved suppliers without exception approval.

### 3.1 Capability map

| Playbook capability (AG-04 §5) | Level | Code | Operation type | LLM? | Verdict |
|---|---|---|---|---|---|
| PRC.SUPPLIER_LOOKUP | L4/L1 | capability + `service.supplier_lookup` | DB + deterministic | No | KEEP |
| PRC.HANDLE_PR | L1 | capability (event `shortage.identified`, manual PR) | Validation + DB | No | KEEP; fix `subscriptions.py:42` |
| PRC.DRAFT_RFQ | L2 | capability | Template | No | KEEP |
| PRC.SEND_RFQ | L3 | capability → execution | Integration (gated) | No | KEEP |
| PRC.EXTRACT_QUOTE | L1 | capability + `documents.py` (PDF text, Excel cells) | Extraction + grounding + footing check | Yes | KEEP |
| PRC.COMPARE | L1 | capability → `build_comparison` | Deterministic scoring | No | KEEP |
| PRC.RECOMMEND_SUPPLIER | L1 | folded into PRC.COMPARE (reasons) | Deterministic text, checked by SKL-PR-07 | No | KEEP (merged is fine) |
| PRC.DRAFT_PO | L2 | capability | Template + PR-BR-08 check | No | KEEP |
| PRC.SEND_PO | L3 | capability → execution | Integration (gated) | No | KEEP |
| PRC.TRACK_CONFIRM | L1 | capability + `/confirmation` | Extraction (ETA) + status | ETA extraction | KEEP |
| PRC.DELAY_MANAGE | L1/L2 | capability + WF-04 | Deterministic impact pack (PO lines, linked demand) + template | No | KEEP; add send; state "cover days: not available (stub)" as a gap |
| PRC.REMIND_SUPPLIER | L2/L3 | capability (JOB-03) | Template | No | **ADD send + persistence** |
| PRC.SUPPLY_OPTIONS (stub for Sales) | L1 | capability | Deterministic | No | KEEP |
| PRC.MONITOR_MAIL, PRC.REPORT_DAILY | PROPOSED names (C-05) | capabilities | Routing / aggregation | Classification | KEEP |

### 3.2 Triggers and gaps

| Trigger (AG-04 §6 p2) | Implemented by |
|---|---|
| Shortage / PR from Inventory | `shortage.identified` subscription → PRC.HANDLE_PR |
| Mail from supplier | `mail.received` (purchase mailbox) → PRC.MONITOR_MAIL |
| RFQ due date | JOB-03 (closes collection or drafts reminders) |
| PO ETA missed | JOB-04 (marks `unconfirmed`/`delayed`, notifies); late committed date → WF-04 |
| Master queries | Not applicable (no AG-00); served by lists and reports |
| Daily pending RFQ/PO report | JOB-07 |

**Gap — JOB-03 reminder cadence:** it enqueues a reminder task for every open RFQ every hour it runs, deduplicated per day (`platform/scheduler.py:44-56`), so each open RFQ gets a new set of drafts and a notification every day until its due date. AG-04 §7.3 asks for "reminders", and P-01 §9 says "agents must not spam". **PROPOSED:** draft reminders once at a configurable offset before the due date (for example due − 1 business day) and once on the due date. Needs Purchase Manager confirmation.

## 4. Cross-agent interaction (AG-02 ↔ AG-04)

Validated against P-07 WF-01 step 4 and WF-02, AG-02 §7.3 step 3 and AG-04 §9 p3:

| Interaction | Documented | Implemented | Verdict |
|---|---|---|---|
| Sales asks for supply options when there is a shortage | AG-02 §7.3 step 3, AG-04 §9 "PRC.SUPPLY_OPTIONS" | WF-01 `supply_options` step | Correct |
| Shortage starts procurement | WF-02 trigger, P-03 §5 `shortage.identified` | AG-03 stub publishes; AG-04 subscribes | Correct; no direct agent-to-agent call (P-01 §2) |
| Procurement before the customer orders | Not stated; OQ-12 | RFQ allowed on provisional demand; selection and PO blocked until `order.confirmed` | Sensible default; **needs management confirmation** (already OQ-12) |
| Order confirmed releases PO | P-03 §5 `order.confirmed` | `confirm_demand` subscription | Correct intent; **defect** at `subscriptions.py:42` |
| Shortage does not block quotation | WF-01 §2.2 | Quote continues with lead time from stub | Correct |

No invented workflow sequences were found. The Chapter 13 scenario test (`tests/test_xwf01_scenario.py`) exercises this chain end to end.

## 5. Stubs (AG-03, AG-05, AG-08)

Four stub capabilities in `agents/stubs/peers.py` meet P-03 §8 and P-10 §7: same schema, `data_mode=simulated`, real arithmetic (availability formula from P-11 §4 p2), no mail. Their seed tables (`stock_balances`, `bom_lines`, `routings`, `price_list`, `material_shortages`) are **projections of systems the agents do not own** (P-03 §1). Keep them, but label them in `docs/database/data-ownership.md` as "stub fixture; replace with adapter" so nobody builds features on them.

## 6. What not to add

- No Master Agent, no chat, no "AI assistant" panel: AG-00 is out of scope and the screens already answer the P-05 §5.1 sales and procurement questions.
- No LLM for recommendation wording, quote drafting or follow-up wording. Templates are faster, cheaper, deterministic and already approved-template-shaped (P-02 §9, A-08).
- No vector store for similar quotations (SA-FR-31): the profile's last-10 quotations meet AG-02 §7.2.
