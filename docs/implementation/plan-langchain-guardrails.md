# Plan: LiteLLM gateway guardrails + LangChain agent runtime

**Status:** APPROVED 04-Dec-2026 (user): D1 model step only, D2 credentials + payment data, D3 block → human review. Part A, B1–B5 and C1 DONE (04-Dec-2026, branch `feat/langchain-guardrails`, mock upstream only). C2 (live) awaits separate approval.
**Scope:** AG-02 Sales & CRM and AG-04 Procurement & Supplier. Requested by the user: "use litellm gateway guardrails and agent use langchain framework".

## 1. Goals and boundaries

| Goal | How |
|---|---|
| Guardrails enforced **at the gateway**, for every key, whoever calls | LiteLLM guardrails in `../litellm-gateway/config.yaml`; checks run locally in the gateway process |
| Agents' model interaction built on **LangChain** | `create_agent` (LangChain 1.5) + `ChatAnthropic`, wrapped by middleware that keeps the app's existing controls |
| Nothing already guaranteed gets weaker | Non-negotiable rules 1–9 (CLAUDE.md) stay as they are; see §5 |

Not changing:
- the workflows (WF-01/02/04, XWF-01);
- approvals and `platform/execution.py`;
- the skills' content;
- `LLM_MODE=mock` for tests;
- the gateway topology (native process, schema `litellm`, no Redis).

## 2. Part A: gateway guardrails (`../litellm-gateway`)

### What is available (checked in the installed LiteLLM 1.112.1)
- **Built-in, local, open source:**
  - `litellm_content_filter`: 85 regex patterns plus custom regexes and blocked words; each match can block or mask.
  - `tool_permission`: an allow/deny list of tool names.
  - custom Python guardrails (`CustomGuardrail`).
- **Enterprise-only:** guardrails attached to a **key or team** (`premium_user_check`). Our guardrails are therefore **global** (`default_on: true` in `config.yaml`) and apply to every key.
- **Not used:**
  - external services (Lakera, Presidio server, Azure Content Safety, Bedrock, …): data would leave the premises or need extra services (Presidio needs its own analyzer service);
  - `llm_as_a_judge`: it spends tokens on every call.

### Proposed guardrails
| Name | Type | When | Action | Why |
|---|---|---|---|---|
| `block-credentials` | content_filter: `anthropic_api_key`, `openai_api_key`, `aws_access_key`, `aws_secret_key`, `github_token`, `slack_token`, `generic_api_key` | pre_call + post_call | **block** | Secrets must never reach the model or come back from it (llm-security.md) |
| `mask-payment-data` | content_filter: `credit_card`, `visa`, `mastercard`, `amex`, `discover`, `iban` (+ custom regex: Indian bank account numbers next to an IFSC code) | pre_call | **mask** (`[CREDIT_CARD_REDACTED]`) | Not needed for enquiry/quote extraction; reduces data sent to Foundry (OQ-18) |
| `prompt-injection-screen` | custom guardrail (`litellm-gateway/guardrails/injection.py`) | pre_call | decision D3 | Defence in depth on top of `<untrusted_*>` wrapping |
| `tool-allowlist` | tool_permission: only the app's read tools (`TL-SA-*` / `TL-PR-*` with kind=LLM) | pre_call + post_call | **block** | A request or response naming any other tool is rejected at the gateway as well as in `tools.call` |

Deliberately **not** masked: e-mail addresses, phone numbers, street addresses, company names, GSTIN/PAN.
- Enquiry and quotation extraction needs them: SA-FR contact capture, supplier matching.
- Masking them would silently break extraction and grounding.

### False positives must be measured before masking is enabled
Part numbers and drawing numbers can look like card or account numbers.
- Step A3 runs every `skills/*/eval.jsonl` case through the guardrails in the harness (mock upstream, 0 tokens) and counts the masked spans.
- Any pattern that hits a legitimate business value is dropped or narrowed **before** it is turned on.

### App handling of a guardrail decision
- LiteLLM answers a blocked request with an error (expected 400; the exact code and body are confirmed in A2).
- `llm_client.classify` gains the category `guardrail_blocked`. It is **not retried** and not routed to a fallback, because another model would get the same content.
- The task goes to the human review queue with the guardrail name, never the matched text.
- `agent_runs.status = 'guardrail_blocked'`. The column has no CHECK constraint, so no migration is needed.
- The console's LLM page and `/metrics` get a count per guardrail.

## 3. Part B: LangChain agent runtime (`agent-backend`)

### Where LangChain sits
Only the **model-interaction step** moves to LangChain: today's `llm._call`, the tool loop plus the structured answer. Everything around it stays in app code:

```
capability (deterministic code)
  → skills.structured / skills.execute            unchanged: skill selection, prompt, versions
  → llm.structured                                 unchanged: pause, budget, routing, fallback, escalation, agent_runs
      → lc_runtime.run_step(...)                   NEW: LangChain create_agent for ONE skill step
          ChatAnthropic(client=<existing SDK client: gateway URL + agent virtual key, max_retries=0>)
          tools = read tools of the skill, as LangChain StructuredTools that call tools.call(...)
          response_format = ProviderStrategy(<Pydantic schema>)    (Claude native structured output)
          middleware = [GatewayCallMiddleware, ToolGuardMiddleware, ModelCallLimitMiddleware]
  → grounding / matching / policy checks (deterministic code)   unchanged
```

### New module `app/platform/lc_runtime.py`
- **`GatewayCallMiddleware`** (`wrap_model_call`) keeps, around each model call:
  - the admission slot per agent;
  - the app's retry policy (`classify`, `_next_wait`, `retry-after`, deadline);
  - capture of `x-litellm-call-id` and `x-litellm-response-cost`, via an httpx response hook on our own SDK client (LangChain exposes only LangSmith headers);
  - token and cost totals into the `AgentRun`;
  - `litellm_metadata` tags (agent, skill, task, trace).

  LangChain's own `ModelRetryMiddleware` and `ModelFallbackMiddleware` are **not** used, so the app remains the one retrying layer (rule 9).
- **`ToolGuardMiddleware`** (`wrap_tool_call`):
  - validates arguments (`extra=forbid`);
  - routes the call through `tools.call` (agent allowlist, skill `allowed_tools`, no EXEC);
  - wraps results as `<untrusted_data>`;
  - stops after `MAX_TOOL_DENIALS`.
- `ModelCallLimitMiddleware(run_limit=MAX_TOOL_ROUNDS + 1)` replaces the hand-written round counter.
- Refusal, cut-off and schema failure map to the same `ToolError` codes as today (`LLM_REFUSED`, `SCHEMA_INVALID`), so callers and tests do not change.
- **Tracing off:**
  - `LANGSMITH_TRACING` / `LANGCHAIN_TRACING_V2` are forced to false at start-up;
  - production start-up refuses `LANGSMITH_API_KEY`, because traces would send prompts to a third party;
  - no checkpointer or store, so nothing is persisted by LangGraph.

### What stays as it is
- `LLM_MODE=mock` keeps the deterministic fixtures. No LangChain object is built in mock mode, so tests stay free and offline.
- `llm_client.GatewayClient` stays as the factory for the SDK client and the home of `classify` and `_next_wait`. Its `create()` is kept until the switch-over, then removed.
- The tool registry, approvals and execution are not touched.

### Dependencies (pinned)
`langchain==1.5.2`, `langchain-anthropic==1.8.0` (pulls `langchain-core 1.9.x`, `langgraph 1.2.25`).
- The installation and APIs were checked in a scratch venv on Python 3.14.
- `langchain-anthropic` requires `anthropic>=0.120.0`, so the app's current SDK, 2.16.0, stays.

### Switch-over
- `LLM_RUNTIME=langchain|sdk` (default `langchain` once B5 passes) lets the two paths be compared on the same eval cases.
- The `sdk` path is deleted after one clean evaluation cycle.

## 4. Steps and verification

| Step | Work | Verified by |
|---|---|---|
| A1 | Guardrail config + `guardrails/injection.py` in `litellm-gateway` | the gateway starts; `/guardrails/list` shows 4 |
| A2 | Harness tests `tests/gateway/test_guardrails.py`: credential blocked (both directions), card masked (mock records what it received), injection handled per D3, unknown tool name rejected, clean request unchanged | pytest vs harness, 0 tokens |
| A3 | False-positive run over all `skills/*/eval.jsonl` | report: masked spans per pattern = 0 on business values |
| A4 | App: `guardrail_blocked` category, human-review routing, metrics, console count | unit tests + harness |
| B1 | Dependencies, `lc_runtime.py` with the middleware, tracing off + production guard | unit tests with LangChain's fake chat model (no network) |
| B2 | `llm.structured` → `lc_runtime` behind `LLM_RUNTIME` | the existing `tests/test_llm_gateway.py` (57) passes on **both** runtimes |
| B3 | Tool loop parity: allowlist, denials, untrusted wrapping, round limit | the existing tool tests + new denial tests |
| B4 | Harness end to end: AG-02, AG-04 and the XWF-01 scenario on `LLM_RUNTIME=langchain` | `tests/gateway` 17 + new ones, 0 tokens |
| B5 | Skill eval parity, fixture provider + harness mock | same results on both runtimes |
| C1 | Docs: ADR-023 (LangChain runtime), llm-gateway.md, llm-security.md (guardrails, tracing), testing-status, RTM | review |
| C2 | Optional, **needs your approval for spend**: live check on Foundry, 1 call per alias through the LangChain path with the guardrails on | `test_live_smoke.py` |

## 5. Rules check
| Rule | Effect |
|---|---|
| 1 Deterministic logic in code | unchanged: LangChain runs one extraction/classification step; the arithmetic, matching and policies stay in code |
| 2 Untrusted content | strengthened: wrapping unchanged, plus the injection screen at the gateway |
| 3/4 Approvals, single external writer | unchanged: LangChain tools are read-only wrappers of `tools.call`; no EXEC tool is ever exposed |
| 8 Typed, allowlisted tools | strengthened: enforced in the app and again at the gateway (`tool-allowlist`) |
| 9 Gateway only, one retry layer | kept: the same SDK client and virtual key, LangChain retries 0, no LangChain fallback; `ANTHROPIC_*` stays out of the app |

## 6. Risks
- **LiteLLM guardrails on the Anthropic-native `/v1/messages` route:** the docs centre on `/chat/completions`. A2 proves each guardrail on the route we use before anything relies on it.
- **Masking vs. structured output:** masking runs on the **request** only. Masking a response would corrupt the JSON.
- **LangChain upgrade churn:** exact pins; an upgrade goes through B2–B5 again.
- **Latency:** the regex guardrails add milliseconds; the LangChain graph adds a few ms per step. Measured in the load test.

## 7. Decisions needed
- **D1:** LangChain scope. Recommended: the model step only, as above. Not recommended: turning the workflows themselves into LangGraph agents, which would move business decisions into a model loop (rule 1).
- **D2:** masking set. Recommended: credentials blocked; payment data masked after A3; contacts never masked.
- **D3:** prompt-injection screen action. Recommended: **block → human review queue**. The other option is flag-only: the app is told and continues.

## 8. Deviations from this plan (found while building, 04-Dec-2026)
| Plan said | Built | Why |
|---|---|---|
| ADR-017 | **ADR-023** (runtime) and **ADR-024** (guardrails) | ADR-017 was already taken (approval-gated follow-ups) |
| `response_format = ProviderStrategy(schema)` | first built with `output_config.format` on the model; **superseded by Phase 1 (04-Dec-2026): explicit `ProviderStrategy` adopted**, see ADR-023 amendment | identical requests and error codes to the SDK runtime; with `ProviderStrategy`, LangChain parses inside the model call, so a refusal would surface as a parse error |
| `ModelCallLimitMiddleware` | first a custom round limit; **superseded by Phase 1: `ModelCallLimitMiddleware` adopted** | it must raise the app's `SCHEMA_INVALID` after exactly 1 + 4 calls, as the SDK runtime does |
| Content filters as `litellm_content_filter` | the same filter, subclassed in `guardrails/keep_tools.py` | LiteLLM 1.112.1 drops `strict: true` from tool definitions whenever a guardrail hands tools back (found by the existing harness test `test_tool_calling_through_the_gateway`) |
| Skill evals unchanged | gateway-mode evals accept a `prompt-injection-screen` block as the safe outcome when the app's own detector agrees | D3 makes the three injection eval cases stop at the gateway; no skill content or version changed |
| (not planned) | mock upstream directive `[[mock:rogue_tool=…]]` | needed to prove the response-side tool allowlist |
| (not planned) | LangSmith pytest plugin disabled (`-p no:langsmith_plugin`) | the `langsmith` package registers a pytest plugin that can send test results to LangSmith |

## 9. Known limitations and unresolved risks
1. **No live verification yet.** The LangChain runtime and the guardrails have run against the mock upstream only. Only blocking guardrails were checked on the real local gateway, because a blocked request never reaches Foundry. C2 needs approval.
2. **Injection screen is pattern-based.** The SKL-PL-01 regexes catch known phrasing; paraphrased or non-English instructions pass, and the content stays wrapped as untrusted data (rule 2), so the existing defences still apply. Legitimate e-mails that quote such phrases go to human review (false positives were measured at 0 on project texts, not on real mail).
3. **Card regex may hit 13–16-digit part numbers that start with 4, 5 or 6 and are grouped like card numbers.** None were found in the project's texts; real supplier documents may differ. Each masked value shows as `[CREDIT_CARD_REDACTED]` and becomes a gap that is never guessed.
4. **Response-side blocks are billed** (the provider already answered). They should be rare: a credential in a model answer, or a tool that was never offered.
5. **Guardrails are global.** Per-key guardrails need LiteLLM Enterprise. The dev and eval keys get the same guardrails as the agents.
6. **No streaming on the LangChain runtime.** Steps needing more than 16,000 output tokens are refused there (use `LLM_RUNTIME=sdk`); no skill needs it today.
7. **Version coupling.** `keep_tools.py` and the header capture rely on LiteLLM 1.112.1 and langchain-anthropic 1.8.0 internals (`_map_tool_helper` behaviour, `ChatAnthropic._create`). Every upgrade must re-run the harness suite: `test_tool_definitions_reach_the_provider_unchanged` and the runtime parity tests catch a break.
8. **`langsmith` is installed** (a langchain-core dependency) but disabled in four places: environment lock, start-up refusal, refusal at run time, and the pytest plugin switched off. A future LangChain version could change those switches; the tracing tests will fail if it does.
9. **About 4–8 ms more per model step** on the LangChain runtime (measured offline and through the harness); negligible next to a model call, not yet measured live.
