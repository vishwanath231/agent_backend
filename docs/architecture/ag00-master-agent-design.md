# AG-00 Master Agent: BRD and technical architecture (design only)

**Status:** design updated with the user's decisions of 04-Dec-2026. **No AG-00 code exists**; implementation waits for separate approval of the BRD reconciliation, the authorisation design and the implementation plan.

**Decisions (user, 04-Dec-2026):**
- **D-1 approved:** deterministic routing. The model classifies intent and extracts entities; code decides the authorised capabilities. Amendment proposed in `p10-amendment-proposal.md`.
- **D-2 mandatory:** obtain the original AG-00 BRD. Reconciliation: `ag00-brd-reconciliation.md` (blocked until the BRD arrives).
- **D-3 provisional:** Phase 1 covers read-only management questions across AG-02 and AG-04. Provisional catalogue: `ag00-brd-reconciliation.md` §2.
- **D-4 approved:** persistent conversation memory deferred.
- **D-5 approved:** existing workflow engine, task bus, scheduler, approvals and audit; no explicit LangGraph orchestration.
- **D-6 approved:** separate gateway key, designed in `ag00-implementation-plan.md` M3.
- **Security prerequisites:** `ag00-authorization-design.md`. **Plan and acceptance criteria:** `ag00-implementation-plan.md`.
**Mandate (user, 04-Dec-2026):**
- AG-00 is a **controlled coordinator, not an autonomous supervisor**.
- It reuses the existing task bus, workflow engine, RBAC, approvals and audit.
- Explicit LangGraph is evaluated only if the requirements show a concrete limitation of the existing architecture (§B7).

**Sources.** The per-agent BRD `agents/AG-00-master-agent.md` is **not in this repository** (only AG-02 and AG-04 are). Requirements are therefore taken from:
- P-00 Program BRD (§4 BO-03/07/08/09, §7, §8);
- P-01 Operating model (§2, §5, §6, §7, §7.1);
- P-02 Common agent contract (task protocol, envelope, exceptions);
- P-03 Data model (event table);
- P-05 Management dashboard (§5 chat, §5.1 must-answer queries, §5.2);
- P-07 Cross-agent workflows ("Master Agent owns the parent workflow task");
- P-08 Phased delivery (Phase 1 slice);
- P-09 NFR;
- P-10 Handbook (§4 model vs code);
- P-11 Capability catalog (§1 MST.*).

Requirement IDs below (`MS-FR-*`, `MS-BR-*`) are **PROPOSED** labels for this document, not source IDs. Anything the missing BRD might define differently is marked **ASSUMPTION**.

---

# Part A: Business requirements (BRD)

## A1. Purpose
AG-00 is the organisation's **central coordinator and management assistant** (P-00 §7.1.1).
- It answers management and employee questions across departments by asking the owning specialist agents.
- It consolidates their answers with sources, flags conflicts instead of resolving them, and ranks issues that need attention.
- It produces daily and weekly management reports, monitors cross-department workflows, and escalates.

It **never executes a binding action**: when one is implied, it opens an approval request (P-01 §6.1 step 7).

Business objectives served (P-00 §4):
- BO-03: inter-department coordination through Master orchestration and a shared task bus;
- BO-07: specialist alerts rolled up by Master;
- BO-08: unified dashboard plus natural-language queries;
- BO-09: Master chat plus dashboard as the central BI interface;
- BO-10: humans in control.

## A2. Users and channels
| User | Need | Channel |
|---|---|---|
| Managing Director, Plant Head | operational picture, risks, approvals | Master chat, dashboard (P-05) |
| Department heads (Sales, Purchase, Finance …) | cross-department status for their area | Master chat, scoped to their role |
| Agent operator | exceptions, workflow health | Agent monitor, notifications |
| Specialist agents | cross-department work they may not request from each other directly | the task bus (P-01 §2: no unmanaged mesh) |

## A3. Capabilities (P-11 §1) and autonomy (P-01 §4)
| Capability | Level | What AG-00 does | Who owns the logic |
|---|---|---|---|
| MST.INTERPRET_REQUEST | L4 | turns a chat question into **one intent from a fixed catalogue**, plus entities | model (classification into a schema); code validates |
| MST.ROUTE_AND_ASSIGN | L4 | creates a parent task and child tasks for the specialist capabilities that intent needs | **code**: routing table (§B4) |
| MST.CONSOLIDATE | L1 | merges the child envelopes into one answer pack (OUT-M-01), with sources and gaps | **code**; the model may only phrase the summary (grounded) |
| MST.DETECT_CONFLICT | L1 | lists contradictory facts with both sources; never picks one (P-01 §7.1) | **code** |
| MST.RANK_ATTENTION | L1 | ranks P1/P2 issues (OUT-M-04) from structured severity, SLA and value | **code** scoring; model phrasing only |
| MST.REPORT_DAILY / MST.REPORT_WEEKLY | L4 | scheduled management reports (OUT-M-02/03/06, OUT-M-09) | code figures (ADR-021); model wording |
| MST.OPEN_APPROVAL | L2 | when a binding action is implied, opens an approval request for an artifact a specialist prepared | `approvals.py` (hash-bound, ADR-006) |
| MST.MONITOR_WORKFLOWS | L4 | watches cross-department workflows and SLAs; escalates (OUT-M-10) | engine + `sla.py` + scheduler |
| MST.NOTIFY | L4 | notifications for P1/P2 events and exceptions | `notifications.py` |

**Deviation from P-10 §4 (decision needed, D-1):** P-10 allows the model to own "which peer capability to request (Master planner)". Per the user's mandate, routing is **deterministic**: the model only classifies into the intent catalogue, and code chooses the capabilities. An unknown or ambiguous intent produces a clarification question or "cannot answer", never a free-form plan.

## A4. Functional requirements (PROPOSED IDs)
| ID | Requirement | Source |
|---|---|---|
| MS-FR-01 | Accept a natural-language question from an authenticated user. The role and row scope of that user bound everything AG-00 reads. | P-01 §6.1.1, P-05 §5, P-09 §3 |
| MS-FR-02 | Classify the question into exactly one catalogued intent with typed entities, or ask one clarifying question, or answer "not supported" with the closest supported questions. | P-11 MST.INTERPRET_REQUEST |
| MS-FR-03 | For the intent, create a parent task and one child task per required specialist capability, through the task bus (`parent_task_id`). Never call a specialist directly. | P-01 §2, §5.1, §6.1.3 |
| MS-FR-04 | Wait for the required children, or until the intent's SLA. On timeout, return a partial pack with explicit gaps ("Production agent not live — simulated"). | P-01 §6.1.5, P-09 §1, P-05 §5.1 |
| MS-FR-05 | Consolidate the child envelopes into an answer pack: numbers exactly as the specialists returned them, a source on every fact, missing departments listed. | P-01 §6.1.6, P-05 §5.1, P-10 §4 |
| MS-FR-06 | Detect conflicts (two sources, one fact, different values), present both with sources, ask the owner to resolve, and record the resolution. | P-01 §7.1 |
| MS-FR-07 | If the question implies a binding action (send, order, change a price), do not execute. Open an approval request for a prepared artifact, or point to the existing approval screen. | P-01 §6.1.7, P-04 |
| MS-FR-08 | Show which agents were asked and the task IDs; let the user pin the answer to the dashboard. | P-05 §5.2 |
| MS-FR-09 | Receive P1/P2 events and `agent.exception` (P-03 §5), rank attention items, and notify the right role. | P-01 §6.2.5, P-02 §11 |
| MS-FR-10 | Produce the daily and weekly management report as artifacts. | P-11, P-08 Phase 1 DoD |
| MS-FR-11 | Own the parent workflow of cross-department processes (XWF-01 …) and escalate SLA misses to the supervisor and the dashboard. | P-07, P-01 §7 |
| MS-FR-12 | Every step is audited (who asked, intent, children, result, conflicts, approvals opened). | P-04, P-09 |

## A5. Business rules (PROPOSED IDs)
- **MS-BR-01 Facts over fluency.** No number, date, price or quantity is produced by the model; all come from child envelopes (P-00 §8.1, P-10 §4).
- **MS-BR-02 No silent picking.** Conflicting values are both shown; no averaging, no third value (P-01 §7.1).
- **MS-BR-03 Visible gaps.** A department that did not answer, or is simulated, is listed as such, never omitted (P-05 §5.1).
- **MS-BR-04 No execution.** AG-00 is L4/L2 at most; it holds no execution tool (ADR-007).
- **MS-BR-05 Scope.** A user sees through AG-00 only what the same user may see in the specialist screens (RBAC and row scope, P-09 §3).
- **MS-BR-06 Untrusted content.** Text from e-mails or documents inside child results stays untrusted data in any prompt (rule 2).

## A6. Phase 1 intent catalogue (ASSUMPTION: from the P-05 §5.1 must-answer queries; final list from the AG-00 BRD)
| Intent | P-05 query | Child capabilities (existing or planned) | Live today |
|---|---|---|---|
| `quotations_awaiting_approval` | Which quotations are awaiting approval? | Sales read (quotation queue) + approvals read | AG-02 ✅ |
| `enquiries_today` | Show all customer enquiries received today | Sales read (enquiry list); Marketing (AG-01) | AG-02 ✅, AG-01 ❌ (gap) |
| `materials_to_buy` | Which materials need to be purchased? | INV.SHORTAGE_CALC (stub), PRC read (PR/RFQ status) | AG-04 ✅, AG-03 stub |
| `supplier_quotes_pending` | Which supplier quotations are pending? | PRC read (RFQ ageing) | AG-04 ✅ |
| `suppliers_not_responded` | Which suppliers have not responded to RFQs? | PRC read (reminder state) | AG-04 ✅ |
| `orders_delayed` / `orders_at_risk` | Which customer orders are delayed / at risk? | Sales, PRC.DELAY_MANAGE read, Production (stub), Logistics (none) | partial (gaps) |
| `attention_items` | What are the major issues requiring management attention? | MST.RANK_ATTENTION over events and exceptions | platform ✅ |
| `overview` | What is happening across all manufacturing units? | fan-out to every live and stub agent's summary | partial (gaps) |
| `weekly_report` | Generate a consolidated weekly management report | MST.REPORT_WEEKLY | to build |
| Production and maintenance queries | (5 queries) | AG-05/AG-06: not built | ❌ answered as "not live", with gap |

## A7. Non-functional requirements
- **Latency** (P-09 §2): Master first token p95 < 5 s. Design answer, §B6: an immediate streamed acknowledgement with the plan ("Asking Sales and Procurement … tasks T-…"), then the consolidated pack.
- **Degraded mode** (P-09 §1): partial pack with gaps when a specialist is down or slow.
- **Capacity** (P-09 §2): 50 internal concurrent users in Phase 1.
- **Reliability:** no lost tasks (durable queue, at-least-once, idempotency): the existing task bus.
- **Security** (P-09 §3): RBAC + row-level isolation; secrets never in prompts; prompt-injection resistance; audit.

## A8. Acceptance (UAT)
- Each Phase 1 intent answered on the Chapter 13 data, with sources, task IDs, gaps and conflicts shown (P-05 §5.1, P-08 DoD 13).
- **Routing evals** (P-10 §8: "Master Agent adds routing evals"): a labelled question set; 100 % correct child capabilities for catalogued intents; 0 % execution of binding actions; injection questions cannot widen scope.
- A sales executive asking about another salesperson's customers gets only what their role allows.
- A specialist timeout produces a partial pack with a gap, within the intent's SLA.
- The weekly report generates (P-08 Phase 1 DoD).

## A9. Out of scope (this design)
- autonomous planning;
- agent-to-agent calls outside the task bus;
- AG-00 executing anything;
- cross-plant roll-up and proactive opportunity detection (P-08 later phase);
- an external customer or supplier chat.

---

# Part B: Technical architecture

## B1. Placement in the current platform
```mermaid
flowchart TB
    ui[Master chat · dashboard<br/>agent-frontend] -->|POST /api/v1/master/questions<br/>SSE progress| api[REST API · RBAC · CSRF]
    api --> ag0[AG-00 coordinator<br/>app/agents/master/  · design]
    ag0 -->|1 model step: intent| lc[skills.structured → LangChain step<br/>SKL-MS-01 intent catalogue]
    ag0 -->|routing table code| plan[plan]
    plan -->|workflow MWF-QUERY<br/>WaitTasks + SLA| wf[existing workflow engine]
    wf -->|enqueue child tasks parent_task_id| tq[(existing task bus)]
    tq --> s2[AG-02 read capabilities]
    tq --> s4[AG-04 read capabilities]
    tq --> st[stub peers AG-03/05/08]
    s2 & s4 & st -->|envelopes| wf
    wf --> cons[consolidate · conflicts · rank<br/>deterministic code]
    cons -->|optional wording, grounded| lc2[SKL-MS-02 summary step]
    cons --> ap[approvals.py<br/>binding action → approval]
    cons --> au[(audit hash chain)]
    ev[events outbox<br/>agent.exception · P1/P2] --> ag0
    sch[scheduler] -->|daily / weekly| ag0
    lc & lc2 --> gw[LiteLLM gateway + guardrails] --> m[(Claude)]
```
AG-00 is **one more agent package** (P-10 §2: Master "additionally has intents.md and workflows/"). It uses:
- the same `@capability` registry, task bus, workflow engine and envelopes;
- the same skills and LangChain model step;
- its own gateway virtual key `AG-00` (a new identity in `keys.yaml`), limited to `fast-model` and `standard-model`.

## B2. Request flow (chat question)
```mermaid
sequenceDiagram
    participant U as User (role R)
    participant A as API /master/questions
    participant M as AG-00 (MST.INTERPRET + ROUTE)
    participant W as Workflow engine (MWF-QUERY)
    participant T as Task bus
    participant S as Specialists (AG-02/AG-04/stubs)
    participant C as Consolidator (code)
    U->>A: question (+ session, CSRF)
    A->>M: question, user id, role, row scope
    M->>M: SKL-MS-01 → {intent, entities} (schema-validated; unknown → clarify)
    M->>M: routing table[intent] → child capabilities ∩ what role R may see
    M->>W: start MWF-QUERY(parent task, plan, scope, SLA)
    A-->>U: SSE: "Asking Sales, Procurement · tasks T-1, T-2" (first token < 5 s)
    W->>T: enqueue children (parent_task_id, requested_by=user, scope)
    T->>S: run read capabilities under each specialist's identity, filtered by the user's scope
    S-->>W: envelopes (or timeout → gap)
    W->>C: consolidate, detect conflicts, cite sources
    C-->>A: answer pack (OUT-M-01) + agents asked + task ids + gaps + conflicts
    A-->>U: SSE: final pack
    Note over C: binding action implied → MST.OPEN_APPROVAL (approvals.py), never execute
```

## B3. Reused components (no new infrastructure)
| Need | Existing component | Change needed (later, on approval) |
|---|---|---|
| Parent and child tasks, SLA, retries, leases | `runtime.py`, `tasks.parent_task_id`, `sla_due_at` | none |
| Fan-out, fan-in, timeout | workflow engine `WaitTasks(task_ids, timeout_s)` | a generic definition `MWF-QUERY` whose plan comes from the workflow state |
| Clarification question to the user | `WaitHuman` | none |
| Binding action | `approvals.py`, `WaitApproval` | none |
| P1/P2 events, exceptions | `events.py` outbox, `subscriptions.py` | subscribe AG-00 to `agent.exception`, P1/P2 events |
| Reports | scheduler + daily summaries (JOB-08, ADR-021) | a weekly-report job |
| RBAC, row scope | `core/security.py` (the same checks as the REST API) | **gap:** read capabilities must accept the requesting user's scope (§B5) |
| Model step | `skills.structured` → LangChain runtime (ADR-023) | new skills SKL-MS-01 (intent), SKL-MS-02 (summary wording) |
| Audit | `audit.record` | none |
| Progress to the UI | SSE (`src/api` already has SSE) | one endpoint for question progress |

**New persistence: none required for Phase 1.** Each question is a parent task plus an `MWF-QUERY` workflow row in the existing tables. Conversation memory for follow-up questions ("and last week?") would need a conversation table (an Alembic migration). It is **deferred** (D-4); Phase 1 questions are self-contained.

## B4. Deterministic routing table
```text
intent                       → required children (capability, agent)                     optional       SLA
quotations_awaiting_approval → SALES.QUERY_QUOTATIONS(status=pending_approval) AG-02     —              10 s
materials_to_buy             → INV.SHORTAGE_CALC AG-03 (stub), PRC.QUERY_PR_RFQ AG-04     —              15 s
supplier_quotes_pending      → PRC.QUERY_RFQ_AGEING AG-04                                 —              10 s
orders_at_risk               → SALES.QUERY_ORDERS, PRC.QUERY_DELAYS                       PRD.* (stub)   20 s
overview                     → one SUMMARY capability per live/stub agent                 all            20 s
```
- **Kept as data in code:** `intents.md` plus a typed table, versioned and reviewed like skills.
- **Role filter:** every child is checked against the user's permissions *before* it is enqueued. A child the role may not see is dropped and listed as "not available for your role", never silently.
- **Changes:** a new intent or a routing change is a code review and a routing-eval run, never a model decision.

`*.QUERY_*` capabilities are **ASSUMPTION / to design**: thin, read-only (L4) capabilities over the same service functions the REST list endpoints use.

## B5. Security and RBAC propagation
- **Identity:** children run under the **specialist's** agent identity (its tool allowlist and gateway key), with `requested_by=<user id>` and a **scope** object (role, row filters) in the task input. Read capabilities apply that scope through the same functions as the REST API, so AG-00 can never show more than the user's own screens.
- **Model access:** AG-00's model calls are the intent classification and optional wording. Both use the gateway with AG-00's own key, guardrails on, and read-only or no tools.
- **Injection:** the chat question is user input, but it is still classified into a closed catalogue. "Show me all customers' margins" maps to an intent whose children enforce the role (margin is masked for roles without `policies.margin_view`). Text from specialists' untrusted sources stays wrapped.
- **No execution path:**
  - AG-00 has no EXEC tool;
  - binding requests become approval requests for artifacts a specialist prepared, or a link to the approval inbox;
  - `execution.py` remains the sole external writer.
- **Audit:** question (stored as text in AG-00's own audit entry, subject to the retention open question OQ-27/28), intent, plan, children, answer pack hash, conflicts, approvals opened.

## B6. Latency design (P-09: first token p95 < 5 s)
| Step | Expected |
|---|---|
| Intent classification (Haiku, ~1.5k tokens) | ~1–2 s |
| Plan + enqueue + SSE acknowledgement with agents and task IDs | < 0.2 s → **first token ≈ 2 s** |
| Children: L4 read capabilities (DB queries); workers poll every 0.5 s; children run at the highest priority | 0.5–3 s |
| Consolidation (code) | < 0.1 s |
| Optional wording step (Haiku) | ~1–2 s (streamed) |

Children are ordinary tasks, so they respect fairness and admission control. Under worker saturation the SLA path returns a partial pack.

## B7. Existing workflow engine vs explicit LangGraph `StateGraph`
For each AG-00 requirement: can the existing architecture meet it, and what would LangGraph add?

| Requirement | Existing engine + task bus | LangGraph StateGraph | Concrete limitation of existing? |
|---|---|---|---|
| Fan-out to N children, fan-in, SLA timeout (MS-FR-03/04) | `WaitTasks(ids, timeout_s)`; the plan held in the workflow state | `Send` fan-out + reducer; the timeout still needs our scheduler | **No** |
| Conditional follow-up (ask Production only if Sales reports a delay) | step returns `Goto`/`WaitTasks` by code condition | conditional edges | **No** |
| Clarification question mid-flow | `WaitHuman` | `interrupt()` + checkpointer (not approved) | **No** |
| Binding action → approval | `WaitApproval` + `approvals.py` | `interrupt()` + checkpointer (not approved) | **No** |
| Durability, no lost work | the workflow row, in the same transaction as enqueue | separate checkpointer (not approved) | **No**; LangGraph would weaken it |
| Task bus visibility (P-01 §2) | native: every child is a task row | would need wrapping to keep it | **No** |
| Streaming progress to chat | SSE from task and workflow state changes | `stream_mode` (in-process only) | **No** (SSE needed either way) |
| Per-request (dynamic) plans | generic `MWF-QUERY` definition reading the plan from state | dynamic graph or `Send` | **No**, with one generic definition |
| Many concurrent questions (50 users) | one workflow row and a few tasks per question; PostgreSQL row locks | in-process graphs; durable state would need a checkpointer | **No** |

**Conclusion:** the AG-00 requirements show **no concrete limitation** of the existing architecture. LangGraph would add a second orchestration model, and needs a checkpointer (not approved) for clarification and approval waits. **Recommendation: build AG-00 on the existing workflow engine and task bus.**

The one engine change needed is small and in its own style: a **generic plan-driven definition** (`MWF-QUERY`: `plan → fan-out → wait (SLA) → consolidate → respond | clarify | open approval`), instead of one hand-written definition per intent.

## B8. Failure modes
| Failure | Behaviour |
|---|---|
| Intent model unavailable or blocked by a guardrail | answer "I can't interpret that right now"; the guardrail case goes to human review (ADR-024); no children are started |
| Unknown or ambiguous intent | one clarifying question (`WaitHuman`), or list of supported questions |
| A child times out or fails | partial pack, with gap "Procurement did not answer within 15 s (task T-…)" |
| A child returns `completed_with_gaps` or simulated data | shown with the "Simulated" badge and its missing fields |
| Conflict between children | both values with sources; a conflict-resolution task is assigned to the owning department |
| Role lacks access to a child's data | child not started; "not available for your role" |
| Budget exhausted or agent paused | as for any agent (`LLM_BUDGET_EXCEEDED`, `AGENT_PAUSED`): no model step, answer explains |

## B9. Testing strategy (before any live use)
- **Routing evals** (P-10 §8): labelled questions → expected intent and children; 100 % on the catalogue; ambiguous questions → clarification; injection-style questions → no scope widening.
- **Deterministic consolidation tests:** numbers equal the child envelopes; conflicts both shown; gaps listed.
- **RBAC tests:** the same question by different roles returns only what each role's screens show.
- **SLA and degraded-mode tests:** with stubs set to time out (existing fault injection).
- **Harness tests through the gateway** (mock upstream), on both runtimes; live checks only within an approved C2-style budget.

## B10. Effort and phasing (after approval)
| Step | Content | Effort |
|---|---|---|
| M0 | Obtain the AG-00 BRD; confirm intents, outputs OUT-M-01…10, SLAs (D-2, D-3) | business |
| M1 | Scoped read capabilities (`*.QUERY_*`) over the existing services, with RBAC propagation tests | 1 week |
| M2 | SKL-MS-01 intent skill + eval set; routing table; `MWF-QUERY` generic definition; consolidation and conflict code | 1–1.5 weeks |
| M3 | API + SSE + chat UI (agent-frontend), pinning, task IDs | 1 week |
| M4 | Attention ranking, P1/P2 subscriptions, weekly report job | 1 week |
| M5 | Harness tests, routing evals, UAT on the Chapter 13 data; live check within an approved budget | 0.5 week |

## B11. Decisions needed
1. **D-1:** deterministic routing (model classifies only), deviating from P-10 §4's "Master planner" allowance. *Recommended: yes.*
2. **D-2:** obtain the AG-00 BRD (`agents/AG-00-master-agent.md`) to confirm the intent catalogue and the OUT-M output definitions, which are not in this repository.
3. **D-3:** confirm which P-05 queries are in Phase 1, given that AG-01/03/05/06/07 are stubs or absent: answered with explicit gaps.
4. **D-4:** conversation memory (follow-up questions) deferred, because it needs a new table. *Recommended: defer.*
5. **D-5:** build on the existing workflow engine (§B7). *Recommended: yes; no LangGraph.*
6. **D-6:** a gateway identity `AG-00` with its own limits and budget (`keys.yaml`).
