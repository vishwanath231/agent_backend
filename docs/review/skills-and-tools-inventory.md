# Skills and tools inventory

_Review date: 04-Dec-2026. Files read: `skills/*/SKILL.md` (front matter of all 18), `app/platform/skills.py` usage sites, `app/agents/tool_registry.py`, `app/platform/tools.py`, `app/platform/llm.py:105-160`, `.claude/skills/` listing. Usage found with `grep` over `app/`, `tests/`, `skills/`._

## 1. Two kinds of skills — keep them apart

| Kind | Where | Loaded by the app? | Count | Decision |
|---|---|---|---|---|
| **Development skills** (Claude Code / engineers) | `agent-backend/.claude/skills/` | No | 12 | KEEP as developer documentation. Not part of the product; excluded from all counts below |
| **Runtime skills** (prompt text, templates, reference data) | `agent-backend/skills/` | Yes (`platform/skills.py`) | 18 | SIMPLIFY to 13 |

## 2. Runtime skills

Every runtime skill **is** wired into a running capability (verified by the `skills.execute/render/structured` call sites), so none is documentation-only. The question is whether 18 separate packages are needed.

| Skill ID | Name | Kind | Agent | Model | Used at | Requirement refs | Decision | Reason |
|---|---|---|---|---|---|---|---|---|
| SKL-PL-01 | untrusted-content | guardrail (required) | both | — (in every prompt) | all 6 model calls; `grounding.suspected_instructions` patterns | P-09 §3, SA-FR-28, PR-FR-31 | MERGE with SKL-PL-02 → **SKL-PL-01 agent-guardrails** | Both are always included together in every prompt; one file is one review and one version |
| SKL-PL-02 | envelope-honesty | guardrail (required) | both | — | all 6 model calls | P-02 §4 | MERGE (above) | — |
| SKL-SA-01 | sales-domain-rules | rules (required) | AG-02 | — | sales prompts | SA-BR-01…10 | KEEP | P-10 §5 asks for `domain-rules.md` with BRD IDs |
| SKL-SA-02 | sales-enquiry-extraction | instruction | AG-02 | standard | `sales/extraction.py:184` | SALES.EXTRACT_ENQUIRY, OUT-SA-01 | KEEP | Real LLM task with schema, few-shots, eval set |
| SKL-SA-03 | sales-mail-classification | instruction | AG-02 | fast | `sales/extraction.py:177` | SALES.MONITOR_MAIL | KEEP | Real LLM task |
| SKL-SA-04 | sales-item-matching | reference (vocabulary) | AG-02 | — | `matching.py:75` (deterministic matcher) | SA-BR-01, SA-FR-07 | KEEP | Owned by Sales; versioned synonyms. Not a model skill, but harmless as reference data |
| SKL-SA-05 | sales-quotation-templates | template | AG-02 | — | `sales/capabilities.py:286,373` | OUT-SA-03/05, P-02 §9 | MERGE with SKL-SA-06 → **SKL-SA-05 sales-templates** | P-10 §2 expects one `templates.md` per agent; same owner (Sales Head) and same approval (A-08) |
| SKL-SA-06 | sales-followup-templates | template | AG-02 | — | `sales/capabilities.py:428` | OUT-SA-06 | MERGE (above) | — |
| SKL-SA-07 | sales-reply-intent | instruction | AG-02 | fast | `sales/extraction.py:219` | SA-FR-20 | KEEP | Separate model call only on quotation-thread replies; merging into classification would add tokens to every mail |
| SKL-SA-08 | sales-lost-reasons | reference (taxonomy) | AG-02 | — | included into SKL-SA-07; `SALES.LOST_ANALYSIS` | SA-BR-10, OQ-21 | MERGE into SKL-SA-07 `references/` | The taxonomy is only used by reply intent and must equal the code enum `LOST_REASONS`; one place, and a skills-check that compares them |
| SKL-PR-01 | procurement-rules | rules (required) | AG-04 | — | procurement prompts | PR-BR-01…10 | KEEP | — |
| SKL-PR-02 | supplier-quote-extraction | instruction | AG-04 | standard | `procurement/extraction.py:215` | PRC.EXTRACT_QUOTE, OUT-PR-11 | KEEP | Real LLM task |
| SKL-PR-03 | supplier-mail-classification | instruction | AG-04 | fast | `procurement/extraction.py:209` | AG-04 §6 | KEEP | Real LLM task |
| SKL-PR-04 | rfq-templates | template | AG-04 | — | `procurement/capabilities.py:160-186` | OUT-PR-03 | MERGE with PR-05, PR-06 → **SKL-PR-04 procurement-templates** | Same owner (Purchase Manager), same legal approval |
| SKL-PR-05 | po-templates | template | AG-04 | — | `procurement/capabilities.py:588` | OUT-PR-08 | MERGE (above) | — |
| SKL-PR-06 | supplier-reminder-templates | template | AG-04 | — | `procurement/capabilities.py:259` | PR-BR-07 | MERGE (above); add the WF-04 delay follow-up template here too | — |
| SKL-PR-07 | recommendation-style | reference | AG-04 | — | `procurement/service.py:368` (code check of recommendation text) | PR-BR-02, PR-FR-16 | KEEP | Purchase-Manager-owned wording rules checked by code |
| SKL-PR-08 | delay-pack | instruction | AG-04 | fast | `procurement/extraction.py:223`, `capabilities.py:683` | PR-BR-10, WF-04 | KEEP | ETA extraction is a real LLM task |

**Result: 18 → 13 runtime skills** (6 model-backed instruction skills unchanged). This is a P3 tidy-up: it reduces review and version churn for the business owners who sign templates, but it does not change behaviour. Each merge needs a major version bump, the caller's `major=` pin, `python -m app.platform.skills check`, the fixture `skill_eval`, and the test suite (CLAUDE.md "Runtime skills").

**Missing runtime skill:** none required. The WF-04 supplier follow-up and the persisted RFQ reminder (see missing-requirements.md) reuse the merged procurement template skill.

## 3. Tools

### 3.1 What is registered and what is used

The registry has 13 tools. The tool layer is worth keeping (allowlists, timeouts, retry, traced `tool_calls`, refusal of EXEC tools outside the execution service), but most registrations are never exercised:

| Tool ID | Name | Kind / effect | Agent | Called in production code? | Offered to a model? | Decision | Reason |
|---|---|---|---|---|---|---|---|
| TL-SA-05 | items.search | LLM / read | AG-02 | Yes, by code (`sales/capabilities.py:144`) | No | KEEP (re-label CODE) | Real use |
| TL-PR-11 | suppliers.score | CODE / read | AG-04 | Yes (`procurement/capabilities.py:461`) | No | KEEP | Real use |
| TL-PL-04 | mail.messages.send | EXEC / write_external | both | Refusal marker; real send is `execution.execute_send` | Never | KEEP | Documents and enforces "only the execution service sends" |
| TL-PR-14 | erp.po.create | EXEC / write_external | AG-04 | Refuses (`ERP_UNAVAILABLE`) | Never | KEEP | Adapter contract for PR-FR-26 |
| TL-SA-01 | crm.customer.find | LLM / read | AG-02 | No (tests only) | No | REMOVE from registry (move to test fixture) | Matching is called directly |
| TL-SA-06 | items.get | LLM / read | both | No (tests only) | No | REMOVE (test fixture) | — |
| TL-PR-01 | suppliers.approved.list | LLM / read | AG-04 | No (tests only) | No | REMOVE (test fixture) | — |
| TL-PL-03 | mail.thread.get | LLM / read | both | No | No | REMOVE | Dead |
| TL-SA-02 | crm.customer.history.get | LLM / read | AG-02 | No | No | REMOVE | Dead; duplicates `GET /sales/customers/{id}` |
| TL-SA-11 | policy.quote_checks.run | CODE / read | AG-02 | No | No | REMOVE | Dead; `service.policy_checks` is called directly |
| TL-PR-02 | suppliers.performance.get | LLM / read | AG-04 | No | No | REMOVE | Dead |
| TL-PR-03 | purchase.history.get | LLM / read | AG-04 | No | No | REMOVE | Dead |
| TL-PR-09 | fx.rate.get | CODE / read | AG-04 | No | No | REMOVE | Dead; `service.fx_rate` is called directly |

Other `TL-*` IDs appear only as comments naming functions in `documents.py`, `notifications.py`, `artifacts.py`, `render.py` (TL-PL-05/06/12/13, TL-PR-06/12, TL-SA-13). They are plain Python functions, not registry entries. That is correct: P-02 §12 asks for one tool per *external system action*, not a registered tool per internal function.

**Why this matters:** none of the six model calls passes `tools=` (`agents/*/extraction.py`), and only two skills declare `allowed_tools`, neither of which calls a model. The "tools offered to a model" path in `platform/llm.py:105-160` is therefore dormant in production. That is the right design for extraction tasks (P-10 §4: code owns lookups). Keeping nine unused registrations suggests a capability the agents do not have and widens the allowlist surface shown in Agent Monitor (`llm_tool_allowlist`).

**Result: 13 → 4 registered tools** (2 used read tools, 2 EXEC guards). Keep the dormant offering code and its tests, using test-local tool registrations, so it is ready if a future capability needs model-driven lookups.

### 3.2 Validated tool registry (target)

| Tool ID | Name | Description | Agent | Input → output | Business service | External dependency | Permission | Approval | Timeout / retry | Requirement | Decision |
|---|---|---|---|---|---|---|---|---|---|---|---|
| TL-SA-05 | items.search | Candidate SKU for free product text | AG-02 | `{text, code?, drawing_refs?}` → `{item_id, confidence, method}` | `matching.match_item` | Item master (INT-ERP-ITEM later) | agent allowlist | None (read) | 10 s / 1 | SA-BR-01, SA-FR-07 | KEEP |
| TL-PR-11 | suppliers.score | Current scoring weights | AG-04 | `{}` → `{weights}` | `policies.get("scoring_weights")` | — | agent allowlist | None (read) | default / 1 | PR-BR-02, OQ-14 | KEEP |
| TL-PL-04 | mail.messages.send | External email | execution service only | outbound mail → provider id | `execution.execute_send` | INT-MAIL | EXEC (agents refused) | Verified approval, hash-bound | 30 s / policy | P-02 §8, P-04 §7 | KEEP |
| TL-PR-14 | erp.po.create | ERP PO write | execution service only | PO → ERP number | ERP adapter (not built) | INT-ERP-PURCH | EXEC | AP-PO-ISSUE | 30 s / policy | PR-FR-26 | KEEP (refusing) |

### 3.3 MCP

Not implemented anywhere (no MCP dependency or module). The implementation document lists MCP-01…06 as **optional, read-only, PROPOSED** for an external assistant (`ID §14.11`). There is no such consumer in scope. **Decision: DEFER; do not build.** If a Master Agent or desktop assistant is approved later, expose the existing REST endpoints (which already enforce RBAC) rather than a parallel tool surface.

### 3.4 Duplication between tools, APIs and services

| Overlap | Decision |
|---|---|
| TL-SA-02 vs `GET /sales/customers/{id}` vs `service` | Remove the tool; the API and service remain |
| `GET /api/v1/items` and `GET /api/v1/procurement/items` | Keep one (see database-and-api-review.md) |
| `GET /api/v1/metrics` (JSON) and `/metrics` (Prometheus text) | Keep both: different consumers (UI vs scraper), same `collect_metrics` |
