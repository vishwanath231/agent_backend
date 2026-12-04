# LangChain / LangGraph architecture assessment and phased proposal

**Status:** DECIDED 04-Dec-2026 (see §0). Phase 1 implemented, awaiting review. AG-00: design only.
**Question:** are we using LangChain appropriately for a scalable enterprise multi-agent platform, and should LangGraph orchestrate our workflows and a future AG-00 coordinator?

**Evidence used**
- **Installed packages:** `langchain 1.5.2`, `langchain-anthropic 1.8.0`, `langchain-core 1.9.0`, `langgraph 1.2.25`, `langgraph-checkpoint 4.3.2`. Their APIs were inspected in the installed source.
- **Official docs:** docs.langchain.com (Python v1.x), the pages on structured output, built-in middleware, interrupts, persistence and checkpointers, multi-agent patterns, and subgraphs. Quotes are kept short.
- **This repository:**
  - code: `app/platform/{lc_runtime,llm,llm_client,workflow,runtime,approvals,execution,events,scheduler,skills,tools}.py`, `app/agents/**`, 18 skills, 13 registered tools;
  - ADR-002…024;
  - playbooks: P-01 operating model, P-02 agent contract, P-07 cross-agent workflows. The AG-00 BRD PDF is not in the repository; AG-00 duties are taken from P-01 and P-07.

---

## 0. Architecture decision (user, 04-Dec-2026)
**LangChain is the standard agent framework** for model interaction, structured output, middleware and tool orchestration. **LangGraph remains an underlying dependency of LangChain only.** No explicit LangGraph workflow orchestration will be introduced unless a concrete business requirement justifies it.

| Approved | Status |
|---|---|
| Phase 1: improve the LangChain implementation | **Done, awaiting review** (ADR-023 amendment; `testing-status.md`) |
| Explicit `ProviderStrategy`, after verifying LiteLLM and all aliases | Done: byte-identical requests for the 6 output schemas; the 3 aliases checked through the real LiteLLM image (mock upstream) |
| Built-in refusal handling and model-call limit, after confirming parity | Done: same error codes, costing and order of checks on both runtimes |
| Replace dependencies on private LangChain methods | Done: public httpx response hook; only the public `bind_tools` is overridden; guarded by a test |
| Keep custom middleware for security, authorisation, retries, admission, deadlines, cost tracking | Kept (§3.2) |
| Keep the workflow engine, PostgreSQL transactions, task queue, scheduler, approvals, execution controls | Unchanged |
| Keep the SDK runtime as rollback | Kept (`LLM_RUNTIME=sdk`) |
| AG-00: requirements and architecture design only, as a controlled multi-agent router; compare the workflow engine against an explicit LangGraph `StateGraph`; prefer the engine unless LangGraph shows a measurable benefit | Next. Design only; no implementation without architecture approval |

**Not approved:**
- migrating existing workflows to LangGraph;
- additional checkpointing databases or persistence layers;
- LangGraph-specific workflow infrastructure;
- LangSmith or external tracing;
- autonomous multi-agent supervisors;
- live model spend without separate approval.

Option B (§4) and Phase 4 (§5) are therefore **closed**. Option C1 survives only as a *design comparison* for AG-00: a router built on the workflow engine versus one built on an explicit `StateGraph`, with no checkpointer either way (persistence layers are not approved).

## 1. Summary

| Question | Short answer |
|---|---|
| Are we using LangChain correctly? | Mostly yes, as a **stateless model-step agent**, which is the pattern the docs call "subagents" and "skills". Three things should change to fit supported patterns better (§3.1, §3.3). |
| Does our middleware duplicate the framework? | Partly. Admission, retry-after-aware retries, accounting and tool re-authorisation have **no framework equivalent**. The round limit, refusal handling and structured-output parsing **do**, and should move to built-ins (§3.2). |
| `output_config` or native structured output? | **Native `ProviderStrategy`, set explicitly.** It produces the same wire format through the same `anthropic.transform_schema`. Auto-selection must never be used: our aliases have no model profile, so LangChain would fall back to `ToolStrategy` (§3.3). |
| Should the workflow engine move to LangGraph? | **Not now.** It already provides everything LangGraph would add for WF-01/02/04, and it commits business writes, enqueued work and workflow state in **one PostgreSQL transaction**. A LangGraph checkpointer cannot join that transaction (§3.4, §3.9). |
| Where does LangGraph pay off? | In **AG-00**, the coordinator the playbooks describe: interpret, decompose, fan out, wait, consolidate, flag conflicts. That is a graph problem, built as a **controlled router**, not an autonomous supervisor (§3.7). |
| Recommendation | **Option A now, hardened (Phase 1).** AG-00 as a LangGraph router over the existing task bus when OQ-23 is decided (Phase 2–3). Option B only if the criteria in §6 are met. Option C, LangGraph-led multi-agent orchestration, is **not recommended** for binding business processes. |

---

## 2. Current state

```mermaid
flowchart TB
    subgraph ui[agent-frontend]
      con[Console / approval inbox]
    end
    subgraph be[agent-backend]
      api[REST API · RBAC · CSRF] --> wf
      ev[events outbox<br/>dedupe keys] --> wf
      sch[scheduler<br/>timeouts · SLA · jobs] --> wf
      wf[workflow engine<br/>WF-01 · WF-02 · WF-04 · XWF-01<br/>step fns · waits · checkpoint per step]
      wf -->|enqueue in same txn| tq[(task queue<br/>leases · retries · fairness)]
      tq --> cap[capabilities AG-02 / AG-04<br/>deterministic Python]
      cap --> sk[skills.structured / execute]
      sk --> llm[llm.structured<br/>pause · budget · routing · fallback · escalation]
      llm --> lc[lc_runtime: LangChain create_agent<br/>one model step]
      cap --> ap[approvals<br/>hash-bound]
      ap --> wf
      cap --> ex[execution.py<br/>sole external writer]
      cap --> au[(audit hash chain)]
    end
    con --> api
    lc --> gw[LiteLLM gateway<br/>keys · limits · guardrails]
    gw --> fd[(Claude on Foundry)]
    ex --> mail[(mail / ERP)]
```

- **LangChain** is used for exactly one thing: the **model step** of a skill, meaning a tool loop over read-only tools plus a schema-validated answer (ADR-023).
- **Orchestration** is our own: the workflow engine (ADR-003), the task bus (ADR-002), the events outbox (ADR-008), the scheduler, and hash-bound approvals (ADR-006).
- **Scale today:** 3 workflow definitions plus the XWF-01 composition, 37 waits across agents, 18 skills (6 model-backed), 13 tools (8 read tools offered to models, 3 code tools, 2 execution tools).

---

## 3. Evaluation

### 3.1 Are `create_agent`, ChatAnthropic, middleware, structured output and tools used in supported ways?
| Element | Assessment |
|---|---|
| `create_agent(model, tools, system_prompt, middleware)` | ✅ Documented API. Used **statelessly** (no checkpointer), which matches the docs' "subagents are stateless by design". |
| `ChatAnthropic(client=…)` | ✅ Documented: "Pass any client with the `anthropic.Anthropic` interface." This keeps gateway URL, virtual key, retries 0 and timeout in one place. |
| `AgentMiddleware.wrap_model_call` / `wrap_tool_call` | ✅ Documented hooks, and the docs show retry-style use of `wrap_model_call`. Short-circuiting tool execution in `wrap_tool_call` is allowed ("can skip calling it"). |
| `request.override(tools=<app dicts>, tool_choice="auto")` | ✅ Public API; it keeps the app's strict tool schemas byte-identical. |
| Placeholder `StructuredTool`s that never run | ⚠️ Works, but unusual: the real execution lives in middleware, so LangChain's own argument validation never runs. Acceptable, because our validation (`extra=forbid`) is stricter. Document it, or make the placeholders real functions that call `tools.call`, and keep the middleware for the denial counter and the lock. |
| Header capture by overriding `ChatAnthropic._create` | ❌ **Private API.** It breaks silently if langchain-anthropic renames it. It is covered by tests today, but should be replaced (§5, Phase 1). |
| Structured output through `output_config` on the model | ⚠️ Works and is byte-identical, but bypasses the documented `response_format` path (§3.3). |
| Tracing forced off by environment variables | ✅ Defensive and appropriate. |

### 3.2 Does our middleware duplicate built-ins?
| Our behaviour | Built-in candidate | Verdict |
|---|---|---|
| Retries honouring `retry-after`, a deadline, hand-off to the task queue for long waits, the app's error categories | `ModelRetryMiddleware` (exponential back-off and jitter; default `on_failure="continue"`, which feeds the error *to the model*; `retry-after` handling "not stated", and not present in the installed source) | **Keep ours.** The built-in cannot express retry-after, deadlines or queue hand-off, and its default would hide failures. |
| Fallback only to a *stronger* declared alias, only on overload or 5xx, with its own `agent_runs` row | `ModelFallbackMiddleware` (falls back on any failure, to any model) | **Keep ours,** outside the step (routing policy, ADR-016). |
| Limit of 1 + 4 model calls, raising `SCHEMA_INVALID` | `ModelCallLimitMiddleware(run_limit=5, exit_behavior="error")` | **Adopt the built-in;** map its exception to `SCHEMA_INVALID`. |
| More than 2 *refused* tool calls means stop | `ToolCallLimitMiddleware` counts calls, not refusals | **Keep ours.** |
| Refusal check (`stop_reason == "refusal"`) | `ModelRefusalMiddleware` (langchain ≥ 1.4.9) raises `ModelRefusalError`, including from inside a `ProviderStrategy` parse error | **Adopt the built-in,** after a spike confirms that langchain-anthropic emits the standard refusal block for Claude's `refusal` stop reason. |
| Admission slot per agent, token/cost/call-id accounting into `agent_runs` | none | **Keep ours.** |
| Tool re-authorisation through `tools.call`, untrusted wrapping, DB lock for parallel calls | none (`ToolErrorMiddleware` only formats errors) | **Keep ours.** |
| PII handling | `PIIMiddleware` (email, card, ip, mac, url; block, redact, mask, hash) | **Do not add.** The gateway guardrails (ADR-024) are the single enforcement point, and a second masker would diverge from them. |
| Human approval of tool calls | `HumanInTheLoopMiddleware` (needs a checkpointer) | **Not applicable.** Our approvals are on *artifacts* (hash-bound, ADR-006), and models get read-only tools only. |

About 60 % of the custom middleware is justified business control. The rest should move to built-ins.

### 3.3 Provider `output_config` vs native structured output
- **Same wire format:** `ProviderStrategy` with ChatAnthropic calls `_convert_to_anthropic_output_config_format`, which calls **the same `anthropic.transform_schema`** the app uses.
- **Errors:** a parse failure raises `StructuredOutputValidationError`, carrying the model's message (so `max_tokens` and refusal can still be told apart). The validated object arrives as `structured_response`, so the app no longer parses JSON itself.
- **Auto-selection is unsafe for us:**
  - The docs say a bare schema picks `ProviderStrategy` "if the model and provider chosen supports native structured output". It decides from the model **profile**.
  - Our model names are gateway **aliases** (`fast-model` …). Verified in the installed source: `ChatAnthropic(model="fast-model").profile` has no `structured_output` entry, so LangChain would choose **`ToolStrategy`**.
  - `ToolStrategy` adds a synthetic tool, which the gateway's `tool-allowlist` would reject, and it re-asks the model on validation errors (`handle_errors=True` by default), which means hidden extra calls and spend.
- **Recommendation:** `response_format=ProviderStrategy(schema, strict=True)`, **explicitly**, plus `ModelRefusalMiddleware`. Map `StructuredOutputValidationError` to `SCHEMA_INVALID`, with `max_tokens` taken from `response_metadata`. Keep the parity test that compares requests field by field.
- **Correction (done: ADR-023 amended in Phase 1):** ADR-023 stated that with `ProviderStrategy` "a refusal would surface as a parse error". That is only true **without** `ModelRefusalMiddleware`; the built-in handles exactly that case. ADR-023 should be amended when Phase 1 is done.

### 3.4 Keep the workflow engine, or adopt LangGraph `StateGraph`?
What WF-01/02/04 need, and how each side provides it:

| Need | Our engine (262 lines) | LangGraph 1.2.25 |
|---|---|---|
| Ordered and conditional steps | step functions return `Goto`/`Finish`/`Wait*` | `add_edge`, `add_conditional_edges`, `Command(goto=…)` ✅ |
| Wait for tasks on other workers (leases) | `WaitTasks`, woken by `on_task_done` | No native cross-process task wait. Needs `interrupt()` plus an external `Command(resume=…)` from our task hook. |
| Wait for an approval for days | `WaitApproval`, woken by `on_approval_decided` | `interrupt()` + durable checkpointer + `thread_id` |
| Wait for an event or a timeout | `WaitEvent` + `wake_timeouts` (scheduler) | `interrupt()`; timeouts still need our scheduler |
| Persistence | `agent_runtime.workflows` row, **same transaction** as business writes and `enqueue` | separate checkpointer (`langgraph-checkpoint-postgres`, *not installed*; `.setup()` "creates tables with indexes"), **separate transaction** |
| Resume semantics | resumes at the named next step | "restarts the entire node from the beginning"; code before `interrupt()` runs again, so "side effects … must be idempotent" |
| Concurrency (two resumes at once) | `SELECT … FOR UPDATE` on the workflow row | not handled by the checkpointer; we would still need our lock |
| Audit and SLA per step | built in (`audit.record`, `sla`) | must be re-added as node wrappers |
| Visibility | Workflows UI over our table | LangGraph state is opaque to our UI unless we copy it, and LangGraph Studio is outside our security model |

**Conclusion:** for the current workflows, LangGraph adds a second state store with weaker transactional guarantees, and gives no capability we lack. **Keep the engine.**

### 3.5 Keeping deterministic logic in Python while LangGraph orchestrates (if adopted)
- **Nodes are thin wrappers** over the existing deterministic functions (capabilities, `service.py`, `policies`, `approvals`, `execution`). No prices, quantities, bands, dates or policy decisions in prompts or edges (rule 1, ADR-004).
- **Edges are pure functions of state**, deterministic routing over fields computed in code. Model output may set *labels* (for example an intent) only through a schema-validated skill, never prices or approvals.
- **Side effects stay where they are:**
  - external writes only via `execution.execute_send` with its `execution_key` (ADR-007);
  - enqueue, approval creation and audit happen **after** any `interrupt()` or in their own nodes, so re-execution can't duplicate them; the docs require exactly that.
- **Business tables remain the system of record.** Graph state holds IDs and step flags only, never copies of quotations or prices.

### 3.6 LangGraph for routing, approvals, pause/resume, persistence, recovery and coordination (if adopted)
| Capability | LangGraph mechanism | Our binding |
|---|---|---|
| Conditional routing | `add_conditional_edges`, `Command(goto)` | routing functions over code-computed state |
| Human approval | `interrupt({"approval_id": …})`, then `Command(resume={"status": …})` from `on_approval_decided` | the approval itself stays hash-bound in `approvals.py`; the interrupt only *waits* for it |
| Pause/resume and emergency stop | interrupt / no resume; `durability="sync"` | `controls.is_paused` checked in every node; emergency stop stays in our layer |
| Persistence | PostgresSaver in its **own schema**, owned by its own role, with DDL generated into an Alembic revision rather than `.setup()` at runtime (repo rule: Alembic only) | new dependency `langgraph-checkpoint-postgres`; needs review |
| Failure recovery | node `retry_policy`, `error_handler`, `timeout` (present in 1.2.25); replay from the last checkpoint | idempotency keys already exist (`execution_key`, event `dedupe_key`) |
| Fan-out/fan-in | `Send` to parallel nodes, reducers | parallel enqueue on the task bus; wait for all |
| Cross-agent coordination | subgraphs, or a coordinator graph | **through the task bus**: P-01 forbids an "unmanaged mesh" ("They request peer work through the Master Agent / task bus") |

### 3.7 AG-00 coordinating AG-02, AG-04 and future departmental agents
The playbooks define AG-00 as **controlled orchestration**:
- P-01 §6.1: "Master Agent interprets intent … creates a parent task and one or more specialist tasks … waits for required children (or SLA timeout) … consolidates, marks conflicts, cites sources … If a binding action is implied, Master Agent opens an approval request instead of executing."
- P-01 §7.1 on conflicts: "Not average or invent a third value."

That maps to the docs' **Router** pattern ("A routing step classifies input and directs it to one or more specialized agents. Results are synthesized") with deterministic fan-out. It does **not** map to an autonomous supervisor that freely calls agents as tools.

- **Interpret:** one LangChain skill step (`SKL-PL-xx intent`, `fast-model`) outputs a schema-validated intent and entities, and nothing else.
- **Decompose:** a **code** routing table maps intent to the required specialist capabilities and the data scope allowed for the user's role (RBAC first).
- **Assign / wait:** `enqueue` one child task per capability (`parent_task_id`), then wait on the task bus with the SLA. Specialists keep their own allowlists and keys.
- **Consolidate:** in code, merge the envelopes, list conflicts with sources, never pick a value. An optional LangChain *summary* skill may phrase the answer but may not change numbers (grounding check).
- **Binding action:** open an approval request through `approvals.py`; never execute.
- **LangGraph's role:** the coordinator graph (`interpret → plan → fan-out → wait → consolidate → respond | approval`), with subgraphs per department, compiled **without** a persistent checkpointer for interactive questions (per-invocation subgraphs, as the docs recommend by default). Long-running cross-department processes, such as XWF-01, stay engine workflows; AG-00 becomes their `parent_workflow_id` owner.
- **Not recommended:** `langgraph-supervisor` ("no longer actively maintained", per the docs, which point to subagents instead), and handoffs or swarm-style peer-to-peer control (an unmanaged mesh).

### 3.8 Preserving database state, audit, authorisation and execution controls without duplication
- **One system of record:** the business schemas and `agent_runtime.workflows/tasks`. Any LangGraph state holds IDs and flags only.
- **Authorisation** stays in the API layer (RBAC, row scope) and in tool allowlists. A graph never carries a user's privileges into a specialist: each child task runs under the specialist's own agent identity and key.
- **Audit:** every node that changes state calls the existing `audit.record`; LangGraph checkpoints are not audit evidence. The hash chain stays the only audit trail.
- **Approvals and execution** are unchanged (ADR-006/007). Graphs may *create* approval requests and *wait*; only `execution.py` writes externally.
- **Model access** stays the same in all options: the gateway, virtual keys, guardrails, and the app's single retrying layer.

### 3.9 Does LangGraph add unnecessary complexity?
- **For WF-01/02/04: yes.** It would add:
  - a second persistence layer, with new tables, a new package and a migration-policy exception;
  - replay semantics that force every pre-interrupt step to be idempotent;
  - a split transaction between business writes and workflow state;
  - a second mental model for 3 workflows that are already tested end to end (Chapter 13 numbers asserted).
- **For AG-00: no, with limits.** Fan-out, conditional routing, consolidation and subgraphs per department are exactly what graphs express well. Interactive questions need no durable checkpointer. Durable multi-day coordination can reuse the engine.

---

## 4. Options

### Option A: LangChain at skill level (current, hardened)
```mermaid
flowchart LR
    wf[Workflow engine<br/>deterministic] --> tq[(Task bus)] --> cap[Capabilities<br/>AG-02 / AG-04]
    cap --> st[llm.structured<br/>routing · fallback · budget]
    st --> ag[create_agent per skill step<br/>ProviderStrategy · built-in refusal + call limit<br/>app admission/retry/tool-guard middleware]
    ag --> gw[LiteLLM + guardrails] --> m[(Claude)]
    cap --> ap[approvals] & ex[execution.py]
```
| | |
|---|---|
| **Advantages** | Smallest surface. All business controls unchanged and already tested on both runtimes. Easy rollback (`LLM_RUNTIME=sdk`). Uses LangChain where it is strongest: tool loop, structured output, middleware. |
| **Disadvantages** | No AG-00. Cross-agent coordination stays hand-written per workflow. LangChain contributes little beyond the step. |
| **Complexity** | Low. Phase 1 changes about 3 middleware and structured-output lines, plus tests. |
| **Security** | Unchanged: read-only tools, gateway guardrails, no persistence or tracing. |
| **Operational risk** | Low. The main risk is version coupling (private `_create`), removed in Phase 1. |
| **Migration effort** | 2–3 days (Phase 1), covered by the existing parity suites. |
| **Use cases** | Today's AG-02/AG-04 scope, and any new skill. |

### Option B: LangChain skills + LangGraph business workflows
```mermaid
flowchart LR
    ev[events · API · scheduler] --> g{{LangGraph StateGraph per workflow<br/>WF-01 · WF-02 · WF-04}}
    g -->|nodes call| cap[existing capabilities<br/>deterministic]
    g -->|interrupt / Command resume| ap[approvals hash-bound]
    g --> cp[(PostgresSaver checkpoints<br/>own schema · Alembic DDL)]
    cap --> st[llm.structured → create_agent] --> gw[LiteLLM] --> m[(Claude)]
    cap --> ex[execution.py]
    cap --> db[(business tables<br/>system of record)]
```
| | |
|---|---|
| **Advantages** | Standard, visual graph definitions. Built-in node retry, timeout and error handlers. `Send` fan-out. A common pattern for future departments' teams. |
| **Disadvantages** | Two state stores (checkpoints and business tables), with no shared transaction. Replay re-executes nodes, so every step must be audited for idempotency. Our lock, audit, SLA and Workflows UI must be re-wired. The waits on tasks and events still need our hooks and scheduler, so the engine's job doesn't disappear. |
| **Complexity** | High. Rewrite 3 workflows and the XWF-01 composition, and add a checkpointer with its schema, role and migrations. |
| **Security** | Checkpoints contain workflow state, so their schema needs the same least-privilege role model as `litellm`, and no business payloads in state. A new dependency needs supply-chain review. |
| **Operational risk** | Medium to high. Duplicate side effects on replay, if any step is not idempotent. Divergence between checkpoint and business tables. Migrating in-flight workflows. |
| **Migration effort** | 3–5 weeks including dual-run and rollback, for no new business capability. |
| **Use cases** | Justified only if the criteria in §6 are met (many workflows, department-authored graphs, dynamic composition). |

### Option C: LangChain + LangGraph multi-agent orchestration with a master coordinator
```mermaid
flowchart TB
    u[User · events] --> ag0{{AG-00 coordinator graph<br/>interpret → plan → fan-out → wait → consolidate}}
    ag0 -->|intent skill| lc[create_agent step]
    ag0 -->|code routing table + RBAC scope| plan[plan]
    plan -->|enqueue child tasks| tq[(Task bus)]
    tq --> s2[AG-02 subgraph / capabilities]
    tq --> s4[AG-04 subgraph / capabilities]
    tq --> sx[future AG-0x]
    s2 & s4 & sx -->|envelopes| ag0
    ag0 -->|binding action| ap[approvals]
    ag0 -->|long processes| wf[workflow engine XWF-*]
```
Two variants:
- **C1 (recommended, later): controlled router.** The model only classifies; code plans and fans out through the task bus; specialists are unchanged.
- **C2 (not recommended): autonomous supervisor.** Specialists are tools of a supervising model, which decides which agents to call and in what order.

| | C1 controlled router | C2 autonomous supervisor |
|---|---|---|
| **Advantages** | Delivers AG-00 as the playbooks specify. Scales to new departments as subgraphs. Auditable fan-out through the task bus. | Flexible for open-ended questions. |
| **Disadvantages** | Needs AG-00 scope decided (OQ-23) and its BRD. Adds a coordinator to operate. | Model chooses routing, a mesh driven by the model. Non-deterministic, hard to test and audit; extra model calls and cost. Contradicts P-01 ("not … an unmanaged mesh") and rule 1. |
| **Complexity** | Medium. A new coordinator module; specialists and engine unchanged. | High. |
| **Security** | The coordinator holds no specialist keys or privileges; RBAC scoping before fan-out; binding actions only via approvals. | Prompt injection in one specialist's data can steer which agents run next. |
| **Operational risk** | Medium: SLA and partial results (completed_with_gaps already exist). | High. |
| **Migration effort** | 2–4 weeks for a read-only Q&A coordinator over AG-02/AG-04, after the AG-00 BRD. | n/a |
| **Use cases** | Management questions, fan-out/fan-in, conflict review, escalation. | Exploratory analytics only, never binding processes. |

### Comparison
| Criterion | A | B | C1 |
|---|---|---|---|
| Business-logic change | none | none intended; high rewrite risk | none in specialists |
| New persistence | none | checkpointer schema | none (interactive) / engine for long runs |
| Transactional consistency | ✅ one transaction | ⚠️ split | ✅ (task bus) |
| New dependencies | none | `langgraph-checkpoint-postgres` | none (langgraph already installed) |
| Testability | ✅ existing suites | ⚠️ replay and idempotency suites needed | ✅ deterministic routing table |
| Delivers AG-00 | ❌ | ❌ | ✅ |
| Effort | days | weeks | weeks (after BRD) |

---

## 5. Phased proposal

| Phase | Scope | Changes | Exit criteria | Approval needed |
|---|---|---|---|---|
| **0: Decide** | This document | none | Option and phases accepted; OQ-23 (AG-00 scope) owner named | architecture decision |
| **1: Harden Option A** (DONE 04-Dec-2026) | Model step only | (a) explicit `ProviderStrategy(schema, strict=True)`, removing `output_config` from the model; (b) `ModelRefusalMiddleware`; (c) `ModelCallLimitMiddleware(run_limit=5, exit_behavior="error")`, mapped to `SCHEMA_INVALID`; (d) replace the private `_create` override; (e) document the placeholder-tool pattern; (f) amend ADR-023 | Request-parity test byte-identical to the SDK runtime; `test_llm_gateway.py`, `test_lc_runtime.py`, `tests/gateway` and the full suite green on both runtimes; skill-eval parity 0 differences | yes (code change); no new dependency |
| **2: AG-00 design** | Paper only | AG-00 BRD extraction, intent catalogue, routing table, RBAC scoping, consolidation and conflict rules, SLA, envelope; a threat model for the coordinator | Reviewed design; ADR-025 | yes |
| **3: AG-00 pilot** (needs architecture approval of the Phase 2 design; engine-based unless LangGraph shows measurable benefit) | Management questions over AG-02/AG-04 | LangGraph coordinator graph (no persistent checkpointer); intent skill; child tasks via the task bus; consolidation in code; approvals for binding actions | Deterministic routing tests; injection tests (untrusted text cannot change the plan); conflict tests; cost per question within budget | yes, and the live-spend approval |
| **4: Option B gate** (CLOSED by §0) | One workflow (WF-04, the smallest) as a LangGraph pilot behind a flag, dual-run | checkpointer in its own schema with Alembic DDL; idempotency audit of every step | Only if §6 criteria hold; identical outcomes on dual-run; no duplicate side effects under crash or replay tests | yes, plus a dependency review |

**What stays out of scope in every phase:**
- business logic, pricing, approval policies, authorisation;
- the LiteLLM gateway's security architecture;
- `langgraph-supervisor`;
- LangSmith;
- any LangGraph store holding business data.

## 6. When Option B becomes worth it
Revisit B only if **two or more** of these hold:
1. More than about 10 workflow definitions, or departments authoring their own.
2. Workflows that must be composed or changed at runtime (dynamic graphs).
3. A need for node-level parallel fan-out *inside* one workflow that the task bus cannot express.
4. The architecture board accepts a second state store, with its own schema, role and Alembic-generated DDL, and the dual-transaction risk.

## 7. Decisions requested
1. **Option A, hardened, now (Phase 1).**
2. **AG-00 as a controlled router (C1)** once OQ-23 and the AG-00 BRD are available (Phases 2–3).
3. **Keep the existing workflow engine.** Option B is gated by §6.
4. **Reject the autonomous supervisor (C2)** and peer handoffs for binding business processes.
