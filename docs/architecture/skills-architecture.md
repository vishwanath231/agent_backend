# Agent skills architecture

_Status: implemented and tested 03-Dec-2026. Sources: implementation document §6.7–6.8 (AG-02 prompts and skills), §11.9–11.10 (AG-04), §15.1–15.3 (skills and tool registry), P-02 §3–4, §12, §15, P-09 §3, P-10 §2._

## 1. Two kinds of skill, kept apart

| | Runtime business skills | Development skills |
|---|---|---|
| Where | `backend/skills/<name>/SKILL.md` | `.claude/skills/<name>/SKILL.md` |
| Used by | AG-02 and AG-04 inside the running application | Claude Code (or a developer) working on this repository |
| Loaded by | `app/platform/skills.py` (our registry and loader) | Claude Code |
| IDs | SKL-SA-xx, SKL-PR-xx, SKL-PL-xx from the implementation document | names only |
| Effect | prompt text, templates and reference data for agent capabilities | instructions for engineering tasks |

The application never reads `.claude/skills`, and Claude Code skills are not available to the application at runtime.

## 2. What is a skill here, and what is not

The implementation document defines a skill as "a versioned instruction file loaded into the prompt (rules, examples, templates); it is not executable code and cannot change state" (§15.1, §6.8). Every other building block stays what the document says it is:

| Building block | What it is | Examples in this repo |
|---|---|---|
| Agent responsibility | What an agent owns and is accountable for | AG-02 enquiry → quotation; AG-04 demand → PO (`agents/*/capabilities.py`) |
| **Runtime skill** | Versioned instructions, templates or reference data used by a capability | SKL-SA-02 enquiry extraction, SKL-PR-04 RFQ templates |
| Tool | Typed, allowlisted function (LLM / CODE / EXEC) | TL-SA-05 `items.search`, TL-PR-11 `suppliers.score`, TL-PL-04 mail send (EXEC) |
| MCP tool | Read-only status for external assistants (MCP-01..06) | Not built (out of scope for this phase) |
| Deterministic service | Business arithmetic and rules in code | pricing, landed cost (SVC-16), footing (SVC-17), scoring (SVC-18), grounding (SVC-22), matching (SVC-15/20) |
| Workflow node | A step in WF-01 / WF-02 / WF-04 / XWF-01 | `wf01.py`, `procurement/workflows.py` |
| Hook | Code reacting to a decision or event | `approvals.on_decided(...)`, event subscriptions |
| Guardrail | Always-on constraint | SKL-PL-01/02 (prompt side) **and** schema validation, grounding, approvals, the execution service (code side) |
| Scheduled job | Time-based work | JOB-02 follow-ups, JOB-03 RFQ due, JOB-04 PO ETA… (`platform/scheduler.py`) |

Logic is not duplicated: a rule that code enforces (for example the 18 % margin floor or PO = selection) appears in a rules skill only as a statement for the model, and the skill says that code decides.

## 3. Runtime design

### 3.1 Skill package
```
backend/skills/<kebab-name>/
  SKILL.md              front matter (SkillMeta) + 12 required sections
  references/*.yaml     reference data read by code (only if needed)
  templates/*.txt       ${placeholder} text filled by code (only if needed)
  schemas/*.json        exported JSON Schema of the output model (instruction skills)
  examples/fewshots.md  worked examples included in the prompt (only if needed)
  examples/eval.jsonl   evaluation cases (instruction skills)
```
Front matter (`SkillMeta`, `extra="forbid"`): `id`, `name` (= folder), `version` (semver), `description`, `kind` (`instruction | rules | guardrail | template | reference`), `agents`, `requirement_ids`, `owner`, `bindings` (capability and, for model calls, purpose), `always_include_for`, `includes`, `allowed_tools`, `model_tier`, `output_model`, `output_schema`, `prompt_examples`, `templates`, `references`, `approval_actions`, `required`, `min_runtime`, `eval`.

Required body sections: Objective, Triggers, Preconditions, Inputs, Instructions, Business rules, Allowed tools, Prohibited actions, Approval requirements, Expected output, Exception handling, Examples.

### 3.2 Registry, discovery and validation (`app/platform/skills.py`)
- **Discovery** reads only the front matter of each `SKILL.md` and validates it with Pydantic: id format, semver, kebab name equal to the folder, known requirement-id format, no unknown keys, no duplicate ids, `min_runtime` ≤ runtime version (1.0). Invalid skills are not registered; the errors are listed by `/api/v1/skills`.
- **Full check** (`SkillRegistry.check()`, run at start-up and by `python -m app.platform.skills check`):
  - all 12 sections present;
  - every declared file exists and no undeclared files exist;
  - each allowed tool exists, is not an EXEC tool, and is on the allowlist of every agent the skill serves;
  - bound capabilities exist and belong to the skill's agents;
  - includes resolve;
  - guardrail and rules skills are `required`;
  - instruction skills have a tier, an output model, a purpose and an up-to-date schema file;
  - templates contain no digits;
  - no purpose is bound twice.

  Outside development the application refuses to start when the check fails.

### 3.3 Selection
`skills.select(db, agent_id, purpose=… | capability=… | skill_id=…, major=1)` returns the skill or fails with one of these codes. All are non-retryable, and each one fails the task visibly instead of guessing:

| Code | Cause |
|---|---|
| `SKILL_NOT_FOUND` | No skill with that id, or none bound to the purpose or capability |
| `SKILL_AGENT_MISMATCH` | The skill does not serve this agent; for example AG-04 cannot use an AG-02 skill |
| `SKILL_VERSION_INCOMPATIBLE` | The skill's major version differs from the one the caller pins |
| `SKILL_DISABLED` | An administrator has disabled the skill |

### 3.4 Progressive, bounded prompt composition
`skills.build_prompt(db, agent_id, purpose)` composes the system prompt in this fixed order:
1. Guardrails SKL-PL-01 and SKL-PL-02.
2. The agent's rules skill (SKL-SA-01 or SKL-PR-01).
3. Skills listed in `includes`, for example SKL-SA-08 inside SKL-SA-07.
4. The bound skill, with only its prompt sections: Instructions, Business rules, Expected output, plus its few-shots.

Triggers, tools, approvals and the other sections are never sent to a model. Bodies, references and templates are read on first use and cached by file mtime. Each file is capped at 64 KB and the composed text at 24,000 characters (`PROMPT_TOO_LARGE`). Skills of the other agent are never loaded.

### 3.5 Execution scope, tool allowlist and tracing
`with skills.execute(db, agent_id, skill, capability=…, task_id=…)` opens a context-local scope around a block:
- **Tool calls.** `tools.call` refuses any tool not in the skill's `allowed_tools` (`SKILL_TOOL_NOT_ALLOWED`), logs the denial in `tool_calls`, and records the tools invoked. The agent allowlist and the EXEC rule are checked first, so a skill can only narrow access.
- **Model calls.** `llm.structured` records provider, model and tokens in the scope. `agent_runs.skills` stores the composed prompt version (for example `SKL-SA-02@1.0.0`, P-02 §15).
- **Trace.** On exit one `skill_executions` row is written. It records agent, skill, version, SHA-256 of the SKILL.md, included skills, capability, purpose, task, workflow, trace id, provider, model, LLM calls, tools invoked and denied, tokens, duration, status and error code.
- **Failures.** If the capability's transaction is rolled back after an error, the runtime re-adds the failure trace after the rollback (`persist_unsaved`), so failed executions are not lost.

Entry points used by the agents:
- `skills.structured(...)` is a model call whose prompt is built from skills. The caller's schema must equal the skill's declared `output_model` (`SKILL_SCHEMA_MISMATCH`).
- `skills.render(db, agent, skill_id, template, values)` fills a template using `string.Template`. A missing value raises `TEMPLATE_VALUE_MISSING`; it is never left blank.
- `skill.reference_data(name)` returns the YAML reference data read by deterministic code.

### 3.6 Administration
- `GET /api/v1/skills` (`agents.read`) lists the registry with enabled state, run and error counts, and discovery errors.
- `GET /api/v1/skills/{id}` returns metadata, sections, content hash, declared files and recent executions.
- `GET /api/v1/skills/{id}/files/{path}` serves declared files only.
- `GET /api/v1/skills/executions?skill_id=&agent_id=&trace_id=&status=` lists execution traces.
- `POST /api/v1/skills/{id}/disable|enable` (`agents.control`) needs a reason to disable and is audited (`skill.disabled` / `skill.enabled`). Guardrail and rules skills return 409 `SKILL_REQUIRED`.
- UI: Platform → Skills (registry with enable/disable, executions tab, detail with sections and files).

A disabled skill makes the capabilities that use it fail visibly. The operator is notified through the failed task and nothing falls back to a guess. Example: with SKL-SA-03 disabled, incoming sales mail is not classified and no enquiry is filed until it is re-enabled (tested).

### 3.7 Versioning and change control
Any content change bumps `version`. Callers pin the major version (`major=1`), so a 2.x skill is refused until code is updated. The content hash in every trace shows exactly which text ran. Changes go through review by the owner named in the front matter and must pass the skill's evaluation set (§15.2 change control).

### 3.8 Evaluation
`python -m app.platform.skill_eval [--skill ID] [--json] [--yes]` replays `examples/eval.jsonl` through the same function production uses: gateway, skills and grounding. It scores dotted-path expectations (`equals`, `contains`, `nonempty`, `len`). A skill passes when accuracy ≥ `eval.min_accuracy` and every `critical` case passes; critical cases cover injection and never-invent. With `LLM_PROVIDER=anthropic` the runner refuses to start without `--yes`, because the run spends tokens.

**Limit:** the fixture provider is rule-based, so 100 % on fixtures shows the pipeline works, not that a model is accurate. A Claude evaluation is still pending (next-steps B-01/B-02).

## 4. Skill inventory

| ID | Skill | Kind | Agent | Used by (capability) | Requirements |
|---|---|---|---|---|---|
| SKL-PL-01 | untrusted-content | guardrail (required) | both | every AG-02/AG-04 prompt; injection-pattern backstop on enquiries and supplier quotes | P-09 §3, SA-FR-28, PR-FR-31 |
| SKL-PL-02 | envelope-honesty | guardrail (required) | both | every AG-02/AG-04 prompt | P-02 §3, §4 |
| SKL-SA-01 | sales-domain-rules | rules (required) | AG-02 | every AG-02 prompt | SA-BR-01..10, P-04 §6 |
| SKL-SA-02 | sales-enquiry-extraction | instruction (strong) | AG-02 | SALES.EXTRACT_ENQUIRY | SA-FR-04, 05, 30; SA-BR-01, 07, 08 |
| SKL-SA-03 | sales-mail-classification | instruction (fast) | AG-02 | SALES.MONITOR_MAIL | SA-FR-01, 02, 28 |
| SKL-SA-04 | sales-item-matching | reference; tool TL-SA-05 | AG-02 | SALES.EXTRACT_ENQUIRY (item matching) | SA-FR-07, 08; SA-BR-01 |
| SKL-SA-05 | sales-quotation-templates | template | AG-02 | SALES.DRAFT_QUOTATION, SALES.SEND_QUOTATION | SA-FR-15, 17; SA-BR-05, 06, 08, 09 |
| SKL-SA-06 | sales-followup-templates | template | AG-02 | SALES.FOLLOWUP_DRAFT | SA-FR-17, 19; SA-BR-05; OQ-16 |
| SKL-SA-07 | sales-reply-intent | instruction (fast), includes SA-08 | AG-02 | SALES.MONITOR_MAIL (replies) | SA-FR-20, 23; SA-BR-10 |
| SKL-SA-08 | sales-lost-reasons | reference | AG-02 | SALES.LOST_ANALYSIS; included in SA-07 | SA-FR-23; SA-BR-10; OQ-21 |
| SKL-PR-01 | procurement-rules | rules (required) | AG-04 | every AG-04 prompt | PR-BR-01..10 |
| SKL-PR-02 | supplier-quote-extraction | instruction (strong) | AG-04 | PRC.EXTRACT_QUOTE | PR-FR-12, 13, 14; PR-BR-03, 09 |
| SKL-PR-03 | supplier-mail-classification | instruction (fast) | AG-04 | PRC.MONITOR_MAIL | PR-FR-11, 31 |
| SKL-PR-04 | rfq-templates | template | AG-04 | PRC.DRAFT_RFQ (+ exceptional supplier from the RFQ page) | PR-FR-09, 10; PR-BR-03, 07 |
| SKL-PR-05 | po-templates | template | AG-04 | PRC.SEND_PO | PR-FR-19, 21; PR-BR-08 |
| SKL-PR-06 | supplier-reminder-templates | template | AG-04 | PRC.REMIND_SUPPLIER | PR-FR-23; PR-BR-07 |
| SKL-PR-07 | recommendation-style | reference; tool TL-PR-11 | AG-04 | PRC.COMPARE | PR-FR-15, 16; PR-BR-01, 02, 06 |
| SKL-PR-08 | delay-pack | instruction (fast) + template + reference | AG-04 | PRC.TRACK_CONFIRM, PRC.DELAY_MANAGE | PR-FR-22, 24, 25; PR-BR-10 |

The document also defines two skills that are not shipped:

| ID | Reason |
|---|---|
| SKL-PR-09 pr-interpretation | There is no free-text PR intake. The PR API and the AG-03 shortage path both carry an item id, so free-text interpretation (PR-FR-03 AI part) has no caller. A placeholder would be dead content. |
| SKL-PR-10 negotiation-insight | Its feature PR-FR-33 (P3, PROPOSED) is not built. |

## 5. Requested topics validated against the documents

The request listed candidate skills. Each one was checked against the documents. A topic became a skill only where the documents define one or where a model or template needs versioned content; everything else stays where the documents put it.

**AG-02**

| Requested topic | Decision |
|---|---|
| Customer inquiry analysis / RFQ extraction | SKL-SA-02 (one skill; the document treats enquiry and RFQ extraction as one capability, SA-FR-04/05) |
| Email classification | SKL-SA-03 |
| Customer profiling | Deterministic: SVC-15 matcher + profile pack in SALES.IDENTIFY_CUSTOMER (SA-FR-06). No model work, no skill in §6.8 |
| Product matching | SKL-SA-04 (vocabulary for the deterministic matcher SVC-20) |
| Inventory analysis | AG-03 responsibility (INV.CHECK_AVAILABILITY, simulated peer), not an AG-02 skill |
| Material shortage identification | AG-03 responsibility (INV.SHORTAGE_CALC); AG-02 only displays the result |
| Quotation preparation | Deterministic pricing and policy checks (SA-FR-13/14) + SKL-SA-05 for the customer-facing text |
| Opportunity analysis | Deterministic stage machine (SA-FR-21) + SKL-SA-07 reply intent + SKL-SA-08 lost reasons |
| Customer communication | SKL-SA-05 (quotation cover) and SKL-SA-06 (follow-ups) |
| Follow-up | SKL-SA-06 |
| Reporting | Deterministic SQL reports (SA-FR-22/27/29); no model work, no skill |

**AG-04**

| Requested topic | Decision |
|---|---|
| Requirement analysis / PR preparation | Deterministic PR sizing and validation (PR-FR-01..03); SKL-PR-09 deferred (see §4) |
| Supplier matching | Deterministic approved-supplier lookup (PR-FR-04/05, TL-PR-01) |
| Supplier evaluation | Deterministic performance and scoring (SVC-18, PR-FR-06/07) |
| RFQ preparation | SKL-PR-04 |
| Quotation extraction | SKL-PR-02 (+ SKL-PR-03 for mail classification) |
| Comparison / recommendation | Deterministic comparison and weighted scoring; SKL-PR-07 governs the recommendation text |
| PO preparation | Deterministic PO = selection (PR-BR-08) + SKL-PR-05 cover email |
| Delivery risk | SKL-PR-08 (ETA extraction + delay pack); severity rule in code (OQ-25) |
| Supplier follow-up | SKL-PR-06 (RFQ reminders) and the SKL-PR-08 recovery request |
| Reporting | Deterministic (PR-FR-27/30/32) |

**Shared candidates**

| Candidate | Decision |
|---|---|
| Document extraction | Covered by SKL-PR-02 / SKL-SA-02 plus the deterministic parsers (`platform/documents.py`) and SVC-22; a generic skill would duplicate them |
| Email composition | Covered by the per-agent template skills (SA-05, SA-06, PR-04, PR-05, PR-06, PR-08); one generic skill would mix owners (Sales Head vs Purchase Manager) |
| Business-rule interpretation | Rejected: rules are code; SKL-SA-01 / SKL-PR-01 state them for the model |
| Data-validation assistance | Covered by SKL-PL-02 (missing_fields, conflicts, confidence) and schema validation |
| Exception analysis | Deterministic: failed tasks → `agent.exception` event + operator notification (SA-FR-25, PR-FR-28) |
| Approval summary | Deterministic ten-section package built by code (P-04); a model must not write approval content |
| Report generation | Deterministic |
| Cross-agent handoff | Event contract and workflow nodes (XWF-01), not a skill |
| Untrusted-content handling | SKL-PL-01 (shared by both agents) |

## 6. Agent → capability → skill mapping

| Capability | Skills (primary · composed) |
|---|---|
| SALES.MONITOR_MAIL | SA-03 · PL-01, PL-02, SA-01; replies: SA-07 · PL-01, PL-02, SA-01, SA-08 |
| SALES.EXTRACT_ENQUIRY | SA-02 · PL-01, PL-02, SA-01; then SA-04 (item matching scope) |
| SALES.DRAFT_QUOTATION | SA-05 (notes, exclusions) |
| SALES.SEND_QUOTATION | SA-05 (cover email, partial note) |
| SALES.FOLLOWUP_DRAFT | SA-06 |
| SALES.LOST_ANALYSIS | SA-08 |
| SALES.IDENTIFY_CUSTOMER, SUBMIT_APPROVAL, REPORT_PIPELINE | none (deterministic) |
| PRC.MONITOR_MAIL | PR-03 · PL-01, PL-02, PR-01 |
| PRC.EXTRACT_QUOTE | PR-02 · PL-01, PL-02, PR-01 |
| PRC.DRAFT_RFQ | PR-04 |
| PRC.REMIND_SUPPLIER | PR-06 |
| PRC.COMPARE | PR-07 |
| PRC.SEND_PO | PR-05 |
| PRC.TRACK_CONFIRM | PR-08 · PL-01, PL-02, PR-01 |
| PRC.DELAY_MANAGE | PR-08 (template + pack structure) |
| PRC.HANDLE_PR, SUPPLIER_LOOKUP, SUPPLY_OPTIONS, SEND_RFQ, DRAFT_PO, REPORT_DAILY | none (deterministic) |

Cross-agent reuse: SKL-PL-01 and SKL-PL-02 are composed into every prompt of both agents, and the injection-pattern reference of SKL-PL-01 is used by the deterministic backstop for both customer and supplier content.

## 7. Skill → tool mapping

| Skill | Allowed tools | Notes |
|---|---|---|
| SKL-SA-04 | TL-SA-05 `items.search` (read) | Everything else inside the scope is refused (tested with TL-SA-01) |
| SKL-PR-07 | TL-PR-11 `suppliers.score` (read) | Reads the weights to check cited numbers |
| All other skills | none | Model calls use structured output only; the model is offered no tools. Templates and references are rendered and read by code |

No skill may list an EXEC tool (TL-PL-04, TL-PR-14). Sends always go through the execution service with an approval: AP-QUO-SEND, AP-RFQ-SEND or AP-PO-ISSUE, as noted in each template skill's `approval_actions`.

## 8. Skill → requirement → test traceability

| Skill | Requirements | Tests (`backend/tests`) |
|---|---|---|
| PL-01 | P-09 §3, SA-FR-28, PR-FR-31 | `test_skills::test_suspected_instructions_backstop`, `test_sales_skills_end_to_end` (alert on enquiry), `test_procurement_skills_end_to_end` (alert on supplier quote), eval critical cases, `test_failure_paths::test_prompt_injection_has_no_authority` |
| PL-02 | P-02 §3–4 | `test_prompt_composes_guardrails_rules_and_only_the_bound_skill`; SA-02 eval `no-qty`, `qty-in-words`, `ungrounded-date` |
| SA-01 / PR-01 | SA-BR-*, PR-BR-* | prompt composition test; per-agent isolation (no SA-01 in AG-04 prompts) |
| SA-02 | SA-FR-04/05/30 | eval (8 cases), `test_chapter13_end_to_end`, `test_missing_quantity_waits_for_human_then_continues` |
| SA-03 | SA-FR-02 | eval (10 cases: noise, job seeker, vendor pitch, injection), admin-disable test |
| SA-04 | SA-FR-07/08 | `test_skill_scope_restricts_tools_and_is_traced` (vocabulary + allowlist), Chapter 13 match |
| SA-05 | SA-FR-15/17 | `test_sales_skills_end_to_end` (notes, cover email), missing-value test |
| SA-06 | SA-FR-19 | `test_sales_skills_end_to_end` (JOB-02 → draft) |
| SA-07 / SA-08 | SA-FR-20/23 | eval (7 cases), taxonomy = code enum test, `test_sales_skills_end_to_end` |
| PR-02 | PR-FR-12/14 | eval (5 cases: body, PDF, Excel locators, no total, injection), Chapter 13, totals-mismatch test |
| PR-03 | PR-FR-11 | eval (7 cases), Chapter 13 |
| PR-04 / PR-06 | PR-FR-09/23 | `test_procurement_skills_end_to_end` (RFQ body, JOB-03 reminders) |
| PR-05 | PR-FR-21 | Chapter 13 (PO sent) |
| PR-07 | PR-FR-16 | `test_recommendation_style_rules`; Chapter 13 (tool TL-PR-11 traced) |
| PR-08 | PR-FR-22/24 | eval (3 cases), Chapter 13 WF-04 (follow-up draft, pack sections, `delay_pack` trace) |

Platform-level tests:
- discovery and the clean check;
- front-matter-only discovery;
- invalid metadata (5 variants);
- unsafe skills (EXEC tool, widening the allowlist, unknown tool, missing section, undeclared file, digits in a template, duplicate id);
- schema contract;
- selection correct and incorrect;
- major-version refusal;
- prompt cap and includes;
- structured-output contract and closed enum;
- failure trace after rollback;
- the evaluation runner;
- admin enable/disable with RBAC, audit and fail-visible behaviour.

## 9. Native Claude API Agent Skills (evaluated, not adopted): ADR-012
Claude offers native Agent Skills (folders with `SKILL.md` uploaded to the API and used with the code-execution container). We did not adopt them:
1. **Provider independence.** The gateway must run with the offline fixture provider in development and tests, and must keep a second provider possible (OQ-18/19). Native skills exist only on one provider.
2. **Data and execution.** Native skills run in a code-execution container and need skill content uploaded to the vendor. Our skills are prompt content plus code-run templates and do not need a container. Uploading content and running vendor-side code would widen the data-residency question (OQ-18, OQ-27) for no functional gain.
3. **Control.** We need per-call allowlists, hash-pinned versions, admin disable, and traces joined to our tasks and approvals. These are simpler to enforce in our own runtime.

We kept the same file convention (`SKILL.md` with YAML front matter, `name` and `description`). Moving later would be a packaging change, not a rewrite.

## 10. Development skills (`.claude/skills`)
- requirements-analysis
- architecture-review
- agent-development
- skill-development
- tool-development
- api-development
- database-migration
- code-review-checklist
- security-review-checklist
- agent-evaluation
- integration-testing
- deployment-validation

Two are named `*-checklist` so they do not shadow Claude Code's built-in `code-review` and `security-review` commands. Each one points at this repository's real files, commands and rules.
