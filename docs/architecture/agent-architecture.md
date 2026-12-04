# Agent architecture

## Principle
Agents are **capabilities**: typed handlers that run as queued tasks and return a P-02 envelope. Each handler is mostly deterministic code. The LLM is used only where language has to be understood:

| Use of LLM | Schema | Guard |
|---|---|---|
| Classify customer mail | `Classification` | label enum; low confidence → review |
| Extract enquiry | `EnquiryExtraction` | numbers grounded in source; missing → `missing_fields` |
| Customer reply intent | `Intent` | stage change limited to quoted → negotiation; won/lost only by a human |
| Classify supplier mail | `SupplierClassification` | |
| Extract supplier quote | `QuoteExtraction` (value + locator per field) | grounding, footing, landed cost in code |
| Extract ETA | `EtaExtraction` | date must appear in the text |

The model never receives write tools. The `fixture` provider implements the same schemas with rules, so tests and demos are deterministic and free. The `anthropic` provider uses `claude-sonnet-5-5` (extraction) and `claude-haiku-5-5` (classification) through `messages.parse` with Pydantic output.

## AG-02 capabilities
`SALES.MONITOR_MAIL` (L4), `SALES.EXTRACT_ENQUIRY`, `SALES.IDENTIFY_CUSTOMER`, `SALES.DRAFT_QUOTATION`, `SALES.SUBMIT_APPROVAL`, `SALES.SEND_QUOTATION` (execution only after approval), `SALES.FOLLOWUP_DRAFT`, `SALES.REPORT_PIPELINE`, `SALES.LOST_ANALYSIS`.

## AG-04 capabilities
`PRC.HANDLE_PR`, `PRC.SUPPLIER_LOOKUP`, `PRC.SUPPLY_OPTIONS`, `PRC.DRAFT_RFQ`, `PRC.SEND_RFQ`, `PRC.REMIND_SUPPLIER`, `PRC.MONITOR_MAIL` (PROPOSED name), `PRC.EXTRACT_QUOTE`, `PRC.COMPARE`, `PRC.DRAFT_PO`, `PRC.SEND_PO`, `PRC.TRACK_CONFIRM`, `PRC.DELAY_MANAGE`, `PRC.REPORT_DAILY` (PROPOSED name).

## Peer stubs (simulated)
`INV.CHECK_AVAILABILITY`, `INV.SHORTAGE_CALC` (publishes `shortage.identified`), `PRD.LEADTIME_ESTIMATE`, `FIN.PRICE_QUOTE`. Every result is `data_mode=simulated`. Dev fault injection (`policies.fault_injection.peer_unavailable`) makes them fail for tests.

## Autonomy and control
- L4 (autonomous): reading and classifying mail, drafting, computing. Never external sends.
- Every external effect needs an approval (AP-*) or an explicit human click (follow-up Send). It is performed by the execution service.
- Pause per agent or capability, plus a global emergency stop, is checked at task claim and again at execution.

## Tools (Ch 15)
Registered in `agents/tool_registry.py` with an id, kind, effect and allowed agents. The LLM-visible read tools are TL-PL-03, TL-SA-01/02/05/06 and TL-PR-01/02/03. CODE tools are TL-SA-11, TL-PR-09 and TL-PR-11. EXEC tools TL-PL-04 and TL-PR-14 are refused unless called by the execution service. There is no generic SQL, shell or HTTP tool.

## Runtime skills
Agent prompts, customer/supplier-facing templates and reference vocabularies are runtime skills (SKL-SA-01…08, SKL-PR-01…08, SKL-PL-01/02) in `backend/skills/`. A capability selects its skill by purpose; the prompt contains only the guardrails, the agent's rules skill and the bound skill. Inside a skill scope `tools.call` accepts only the skill's `allowed_tools`, a subset of the agent allowlist with no EXEC tools. Business arithmetic and approvals stay in code. Full inventory and mappings: `skills-architecture.md`.

## Multi-agent coordination
There are no direct agent-to-agent calls. Coordination happens through the task queue (request/response with `parent_task_id` and the workflow wait) and the events outbox (publish/subscribe with dedupe). A single trace ID propagates from the inbound mail through every task, event and approval.
