# AG-00 BRD reconciliation and provisional Phase 1 intent catalogue

**Status:** BLOCKED on D-2. The original AG-00 BRD (`agents/AG-00-master-agent.md`, listed in the playbook README, §"Agent list") **is not in this repository or in `playbook-pdf/`** (only AG-02 and AG-04 are present).

A full reconciliation is therefore **not possible yet**. As instructed ("do not invent missing business requirements"), this document does three things:
1. traces every element of the AG-00 design to the program playbooks that *are* available;
2. marks what only the AG-00 BRD can confirm;
3. gives a **provisional** Phase 1 intent catalogue limited to read-only AG-02 / AG-04 questions (D-3).

**Needed from the business:**
- the AG-00 BRD (Markdown or PDF);
- its OUT-M-01…OUT-M-10 output definitions;
- its intent list and SLAs;
- any AG-00 business rules.

## 1. Trace of the proposed requirements to available sources
Legend:
- ✅ **sourced** (wording and intent in a playbook);
- 🟡 **inferred** (follows from a playbook, details need the BRD);
- ⛔ **removed until the BRD confirms** (no source).

| Proposed | Source available | Status | What the BRD must confirm |
|---|---|---|---|
| MS-FR-01 ask in natural language, role-scoped | P-05 §5 "The chat is the Master Agent, scoped by the user's role"; P-01 §6.1.1; P-09 §3 | ✅ | which roles may use Master chat (`master.ask`) |
| MS-FR-02 interpret into intent + entities | P-11 MST.INTERPRET_REQUEST (L4) "Intent + entities"; P-10 §8 routing evals | ✅ | the intent list and the entity types |
| MS-FR-03 parent + child tasks through the bus | P-01 §2 (no unmanaged mesh), §5.1 `parent_task_id`, §6.1.3; P-11 MST.ROUTE_AND_ASSIGN | ✅ | — |
| MS-FR-04 wait for children or SLA; partial pack with gaps | P-01 §6.1.5; P-09 §1 degraded mode; P-05 §5.1 "show missing departments" | ✅ | **per-intent SLAs** |
| MS-FR-05 consolidate with sources; numbers as returned | P-01 §6.1.6; P-05 §5.1 "Answers must cite sources"; P-10 §4 | ✅ | OUT-M-01 layout |
| MS-FR-06 conflicts: both values, ask owner, record resolution | P-01 §7.1 (four rules) | ✅ | who resolves for each fact type |
| MS-FR-07 binding action → approval request, not execution | P-01 §6.1.7; P-04; P-11 MST.OPEN_APPROVAL (L2, OUT-M-07) | ✅ | OUT-M-07 content |
| MS-FR-08 show agents called and task ids; pin to dashboard | P-05 §5.2 | ✅ | — |
| MS-FR-09 P1/P2 events, exceptions → ranked attention, notify | P-01 §6.2.5; P-02 §11 (agent.exception → Master); P-03 §5 events; P-11 MST.RANK_ATTENTION, MST.NOTIFY | 🟡 | **ranking rules** (OUT-M-04) |
| MS-FR-10 daily / weekly management reports | P-11 MST.REPORT_DAILY / WEEKLY; P-02 §10 ("Weekly summaries … Master Agent capability"); P-08 Phase 1 DoD | 🟡 | **OUT-M-02/03/06/09 content** |
| MS-FR-11 owner of the cross-agent parent workflow; SLA escalation | P-07 "Master Agent owns the parent workflow task"; P-01 §7 escalation; P-11 MST.MONITOR_WORKFLOWS (OUT-M-10) | 🟡 | OUT-M-10; escalation recipients |
| MS-FR-12 audit of every step | P-04; P-09 §3 Audit | ✅ | — |
| MS-BR-01 facts over fluency | P-00 §8.1; P-10 §4 | ✅ | — |
| MS-BR-02 no silent picking | P-01 §7.1 | ✅ | — |
| MS-BR-03 visible gaps / simulated | P-05 §5.1 | ✅ | — |
| MS-BR-04 no execution | P-01 §6.1.7, §4 autonomy (MST.* ≤ L2) | ✅ | — |
| MS-BR-05 user scope | P-09 §3 (RBAC + row-level isolation) | ✅ | — |
| MS-BR-06 untrusted content | P-09 §3 prompt injection | ✅ | — |
| NFR first token p95 < 5 s | P-09 §2 | ✅ | — |
| NFR 50 concurrent users | P-09 §2 | ✅ | — |
| Deterministic routing (model classifies only) | **deviates from** P-10 §4 "Model may own: which peer capability to request (Master planner)" | approved D-1; amendment proposed (`p10-amendment-proposal.md`) | BRD statements that rely on model planning |
| Conversation memory | — (not in available sources) | deferred (D-4) | whether follow-up questions are required |
| Outputs OUT-M-01…10 | named only in P-11 §1 | ⛔ definitions unknown | all ten definitions |

**Removed from the earlier design because they have no source:** none of the functional requirements. The "overview" intent and the production, maintenance and logistics queries are **excluded from Phase 1**: they need agents that are not built (D-3), not new requirements.

## 2. Provisional Phase 1 intent catalogue (read-only, AG-02 + AG-04; to be finalised after the BRD)
Every intent comes from the P-05 §5.1 must-answer list. Every child is a **read-only query capability** (`query=True`, L4) built over the service function behind an existing REST endpoint, with the same row scope and field masks (authorization design E5).

| ID | Intent (P-05 query) | Entities | Child (agent) → backing endpoint | Required permission | Row / field scope | SLA | Answer (sources) |
|---|---|---|---|---|---|---|---|
| I-01 | `quotations_awaiting_approval`: "Which quotations are awaiting approval?" | optional customer, owner | `SALES.QUERY_QUOTATIONS(status=pending_approval)` (AG-02) → `GET /sales/quotations`; `PLATFORM.QUERY_APPROVALS(pending)` → `GET /approvals` | `sales.read` (+ `approvals.read` for approval detail) | sales owner scope; cost/margin masked | 10 s | table: quotation, customer, value, band, waiting since, approver role (source: quotation id, approval id) |
| I-02 | `enquiries_received`: "Show all customer enquiries received today" | date (default today, IST), optional customer | `SALES.QUERY_ENQUIRIES(received_on)` (AG-02) → `GET /sales/enquiries` | `sales.read` | sales owner scope | 10 s | table: enquiry id, customer, items, status, SLA (gap: "Marketing (AG-01) not live") |
| I-03 | `supplier_quotes_pending`: "Which supplier quotations are pending?" | optional RFQ, item | `PRC.QUERY_RFQS(open)` (AG-04) → `GET /procurement/rfqs`, `GET /procurement/supplier-quotations` | `procurement.read` | role level | 10 s | RFQ ageing: RFQ, supplier, sent, quotes received / expected, days open |
| I-04 | `suppliers_not_responded`: "Which suppliers have not responded to RFQs?" | optional days | `PRC.QUERY_SUPPLIER_FOLLOWUPS` (AG-04) → `GET /procurement/rfqs`, `GET /procurement/supplier-followups` | `procurement.read` | role level | 10 s | ageing list: supplier, RFQ, sent date, reminders sent, next reminder |
| I-05 | `materials_to_buy`: "Which materials need to be purchased?" | optional item | `PRC.QUERY_SHORTAGES_PR` (AG-04) → `GET /procurement/shortages`, `GET /procurement/requisitions`; INV.SHORTAGE_CALC (AG-03 **stub**) | `procurement.read` | role level | 15 s | shortage + PR/RFQ status; inventory figures badged **Simulated** (stub) |

**Not in Phase 1** (D-3 or missing sources): overview; orders delayed / at risk (need Production and Logistics); attention ranking (needs the OUT-M-04 rules); daily and weekly reports (need the OUT-M definitions); production, maintenance and HR queries (agents not built).

An unknown or out-of-catalogue question gets a clarification or "not supported in Phase 1", with the list above.

## 3. Specialist capability review (D-3)
- **AG-02 / AG-04 today:** they have workflow capabilities (L1–L3) and two report capabilities (`SALES.REPORT_PIPELINE`, `PRC.REPORT_DAILY`, L4). **None is user-scoped.**
- **Phase 1 needs** 5–6 new **read-only query capabilities.** They are thin wrappers over the existing list services, with the shared scope functions and serializers, and no new business logic or calculation. They are the only specialist change AG-00 requires.
