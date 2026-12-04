# LLM gateway (LiteLLM) for AG-02 and AG-04

Status: **implemented and verified against the pinned LiteLLM image with a mock Anthropic upstream.** Not yet verified against the live Anthropic API: no Anthropic key is available in this environment (see "Verification status").
Related: [model-routing.md](model-routing.md), [../infrastructure/litellm-setup.md](../infrastructure/litellm-setup.md), [llm-rate-limits](../infrastructure/llm-rate-limits.md), [llm-security](../infrastructure/llm-security.md), [llm-monitoring](../infrastructure/llm-monitoring.md), [llm-load-testing](../infrastructure/llm-load-testing.md). Decision record: ADR-016 in [architecture-decisions.md](architecture-decisions.md).

## Why
- AG-02 (Sales & CRM) and AG-04 (Procurement & Supplier) share one Anthropic account and its rate limits.
- Before this change, each process called Anthropic (or Foundry) directly with the provider key in the app's environment.
- The gateway gives:
  - one place for the provider key;
  - per-agent identities, limits and budgets;
  - one routing table of model aliases;
  - one usage record per call;
  - a hard ceiling that holds however many API/worker processes run.

## Shape

```
browser ──/api──▶ agent-frontend (nginx) ──▶ api (FastAPI + workers)
                                               │  Authorization: Bearer <agent virtual key>
                                               │  model = fast-model | standard-model | reasoning-model
                                               ▼   http://127.0.0.1:4000 (loopback only, never public)
                                            litellm  (ONE native process, 1 worker: rate-limit counters in memory)
                                               │     ──▶ PostgreSQL manufacturing_agents, schema litellm only
                                               │         (role litellm_gateway: keys, spend logs; no business schemas)
                                               │  x-api-key: <provider key>  (only this process has it)
                                               ▼
              api.anthropic.com  or  <resource>.services.ai.azure.com/anthropic  (LLM_UPSTREAM=anthropic|foundry)
                                     (external: data leaves the premises here)
```

- The **browser never talks to LiteLLM.** The frontend proxies only `/api`, `/healthz` and `/readyz`. LiteLLM listens on the loopback interface only.
- The **app** holds only `LITELLM_SALES_API_KEY` and `LITELLM_PROCUREMENT_API_KEY`. It never holds the provider key or the master key: `migrate` and `api` get those as empty strings in compose, and production start-up refuses an `ANTHROPIC_API_KEY` or `ANTHROPIC_FOUNDRY_API_KEY` in the app's environment.
- **LiteLLM** runs **without Docker**, from `../litellm-gateway/.venv`, started by `run-local.sh`. It holds the provider key, the master key and its DB password. `scripts/resolve-env.sh` refuses to start with any of them empty, because an empty master key would disable authentication.
- **One database, no Redis** (user decision, 03-Dec-2026):
  - The gateway's tables live in schema `litellm` of `manufacturing_agents`. That schema is owned by role `litellm_gateway`, which has no rights on the nine business schemas, and `PUBLIC` (so also the app roles) has no access to `litellm`.
  - The role and schema are created by `../litellm-gateway/scripts/init-litellm-db.sh`, which is idempotent and never drops anything. Alembic and `verify_database.py` ignore the schema.
  - Without Redis, **exactly one** gateway process may run. Its in-memory rate-limit counters are exact but reset on restart. Response caching is off.
- **Version:** LiteLLM `1.112.1` (pip, pinned). The Docker test harness pins the same version's image by digest.

## Request path in the app

```
capability → skills.structured(...)                         app/platform/skills.py
           → llm.structured(..., route=Route)              app/platform/llm.py
               pause check (AGENT_PAUSED) → budget check (LLM_BUDGET_EXCEEDED)
               for each attempt in [preferred, fallback?, escalation?]:
                   → llm._call: ONE model step on LLM_RUNTIME (ADR-023)
                       langchain (default): lc_runtime.run_step → LangChain create_agent + app middleware
                       sdk (rollback):      llm._call_sdk     → llm_client.client().create(...) loop
                       either way, per model call:
                         admission slot per agent (LLM_BACKPRESSURE if none in LLM_ADMISSION_WAIT_S)
                         anthropic SDK client → LiteLLM /v1/messages (max_retries=0, timeout=LLM_REQUEST_TIMEOUT_SECONDS)
                           LiteLLM guardrails (ADR-024) before and after the provider
                         bounded retry of transient errors, honouring retry-after ≤ LLM_RETRY_MAX_WAIT_S
                       tool-call loop (≤4 rounds, ≤2 denials, typed + allowlisted read tools only)
                   schema validation, grounding, AgentRun row (own transaction)
```

- **Mode switch:** `LLM_MODE=mock` (default) uses the deterministic fixture extractors, with no network. `LLM_MODE=gateway` uses LiteLLM.
  - There is no third mode: `LLM_PROVIDER=anthropic|foundry` is refused at start-up with a message pointing at the gateway.
  - A gateway failure is an error that the task queue retries. It **never** falls back to a direct Anthropic call or to the mock.
- **Wire format:** the Anthropic-native Messages API (`/v1/messages`) through the official `anthropic` SDK with `base_url` set to the gateway.
  - LiteLLM forwards `output_config` (JSON-schema structured output), `tools` with `strict`, `tool_choice` and streaming unchanged. This was verified against the pinned image.
  - Requests with `max_tokens` above 16000 are streamed, so long generations do not hit HTTP idle timeouts.
- **Attribution:** every call carries `litellm_metadata.tags` (`agent:`, `purpose:`, `skill:`, `task:`, `trace:`, `corr:`).
  - LiteLLM keeps these in its spend log and does **not** forward them upstream (verified).
  - The response headers `x-litellm-call-id` and `x-litellm-response-cost` are stored on the app's `agent_runtime.agent_runs` row (`gateway_call_id`, `cost_inr`), so an app task and a gateway spend-log entry can be joined.

## Model step: LangChain runtime (ADR-023)

`LLM_RUNTIME=langchain` (default) runs the model step as a LangChain agent. The SDK loop is kept as
`LLM_RUNTIME=sdk` (comparison and rollback). Nothing else moves: the boxes outside "model step" are the same code
for both runtimes.

```mermaid
flowchart LR
    subgraph app[agent-backend]
      cap[capability<br/>deterministic code] --> sk[skills.structured]
      sk --> st[llm.structured<br/>pause · budget · routing<br/>fallback · escalation · agent_runs]
      st -->|LLM_RUNTIME=langchain| lc
      st -->|LLM_RUNTIME=sdk| sdk[llm._call_sdk<br/>SDK loop]
      subgraph lc[lc_runtime.run_step: one model step]
        ag[LangChain create_agent<br/>ProviderStrategy schema, strict] --> bi[built-ins<br/>ModelCallLimit 5 · ModelRefusal]
        ag --> gcm[GatewayCallMiddleware<br/>admission · retries · deadline<br/>tokens · cost · call id]
        ag --> tgm[ToolGuardMiddleware<br/>≤2 denials · validate args · tools.call<br/>untrusted wrap · lock]
        gcm --> cm[GatewayChatAnthropic<br/>same SDK client<br/>httpx hook: gateway headers]
      end
      tgm --> tools[tools.call<br/>agent + skill allowlist<br/>read-only]
      st --> gr[grounding · matching · policies]
    end
    cm -->|virtual key| gw
    sdk -->|virtual key| gw
    subgraph gw[LiteLLM gateway 127.0.0.1:4000]
      g1[block-credentials] --> g2[mask-payment-data] --> g3[prompt-injection-screen] --> g4[tool-allowlist]
    end
    gw --> up[(Claude on Microsoft Foundry)]
```

One model step with one tool round, on the LangChain runtime:

```mermaid
sequenceDiagram
    participant L as llm.structured
    participant R as lc_runtime.run_step
    participant A as create_agent (LangGraph)
    participant G as GatewayCallMiddleware
    participant T as ToolGuardMiddleware
    participant W as LiteLLM gateway
    participant P as Claude (Foundry)
    L->>R: ctx, alias, system, content, schema, route, deadline, tools, AgentRun
    R->>A: invoke(HumanMessage(content))
    A->>G: model call 1
    A->>A: before_model: denials ≤ 2 (ToolGuard), calls ≤ 5 (ModelCallLimit)
    G->>G: admission slot
    G->>W: POST /v1/messages (agent key, strict tools, output_config from ProviderStrategy, tags)
    W->>W: pre-call guardrails
    W->>P: request (payment data masked)
    P-->>W: tool_use
    W->>W: post-call guardrails
    W-->>G: 200 + x-litellm-call-id, cost (captured by the httpx response hook)
    G->>G: account tokens/cost on AgentRun; cut-off / no-tool-offered checks
    A->>T: tool calls (parallel threads)
    T->>T: lock · validate args · tools.call · wrap <untrusted_data>
    T-->>A: ToolMessages (one user turn)
    A->>G: model call 2
    G->>W: POST /v1/messages
    W-->>G: 200 JSON answer
    A-->>R: structured_response (ProviderStrategy-validated)
    Note over A,R: refusal → ModelRefusalError → LLM_REFUSED · parse error → SCHEMA_INVALID
    R-->>L: (output, last call)
    Note over G,W: guardrail 400 → GatewayError guardrail_blocked:<br/>no retry, no fallback → task blocked, human review
```

## Retries, fallback, escalation: one layer each

| Layer | Retries | Why |
|---|---|---|
| Anthropic SDK in the app | 0 | so the app's own loop is the only in-call retry |
| App client (`llm_client`) | `LLM_MAX_RETRIES` (2), full-jitter back-off, honours `retry-after` up to `LLM_RETRY_MAX_WAIT_S` (30 s) | transient: 429, 529, 5xx, network, gateway unavailable |
| LiteLLM router | 0 (`num_retries: 0`, `fallbacks: []`) | no amplification: one app attempt = one upstream request |
| Task queue (`runtime.py`) | per capability policy; the delay is `max(exponential, retry_after)` | longer waits (a 60 s gateway window) without holding a worker thread |

- **Fallback** happens only on `overloaded` (529) or `provider_error` (5xx) and only to an alias the skill declares.
  - The target must be stronger: never a downgrade.
  - The gateway authorises it again (an agent key without that alias gets a 403).
  - **Not** on 429: another alias on the same account shares the same limits, so it would only add load.
- **Escalation** to `reasoning-model` applies only to skills that declare it, only below their confidence threshold, at most once. It is off by default (`LLM_ESCALATION_ENABLED=false`) until a live evaluation justifies it.

## Failure behaviour (all verified, see tests)

| Situation | What the caller sees | Retryable |
|---|---|---|
| Gateway down / unreachable | `LLM_UNAVAILABLE` (`gateway_unavailable`) | yes (task queue) |
| Provider 429 | `LLM_RATE_LIMITED` after in-call retries | yes, with retry-after |
| Gateway key/team limit 429 (`retry-after: 60`) | `LLM_RATE_LIMITED`, handed straight to the queue | yes |
| Provider 529 / 5xx | retried, then a declared stronger fallback, then `LLM_UNAVAILABLE` | yes |
| App admission full | `LLM_BACKPRESSURE` (task re-queued in 5–15 s) | yes |
| Unknown/expired key | `LLM_NOT_AUTHORISED` (401) | no |
| Alias not allowed for the key | `LLM_NOT_AUTHORISED` (403) | no |
| Budget exhausted (app or gateway) | `LLM_BUDGET_EXCEEDED` | no |
| Context window exceeded | `LLM_CONTEXT_TOO_LARGE` | no |
| Refusal / invalid JSON / truncated | `LLM_REFUSED` / `SCHEMA_INVALID` (cost still recorded) | per capability |
| Agent paused (emergency stop) | `AGENT_PAUSED` before any model call | yes, after resume |
| Gateway guardrail block (ADR-024) | `LLM_GUARDRAIL_BLOCKED`; task `blocked`, `human_review`, operator notified | no (no retry, no fallback) |
| More than 2 refused tool calls / more than 4 tool rounds | `TOOL_NOT_ALLOWED` / `SCHEMA_INVALID` | no |

## Verification status

| Area | Mock-verified (pinned LiteLLM + mock upstream) | Live-verified (Anthropic API) |
|---|---|---|
| Health, DB, alias → model resolution | ✅ `tests/gateway` | ❌ no key |
| Per-agent keys, unauthorised key/model, admin routes refused | ✅ | ❌ |
| Structured output, tools, streaming, usage, cost header | ✅ | ❌ |
| Provider 429/529, timeout, gateway down, gateway key limits | ✅ | ❌ |
| Concurrency/admission, fairness, both agents, Chapter 13 XWF-01 | ✅ | ❌ |
| Spend-log tags; no prompts stored | ✅ | ❌ |
| Model ids exist on the account (`verify_models.py`) | — | ❌ not run |
| Load (10/25/50/100 concurrent tasks) | ✅ [llm-load-testing.md](../infrastructure/llm-load-testing.md) | ❌ |
| Guardrails: block, mask, injection, tool allowlist, `strict` kept | ✅ `tests/gateway/test_guardrails_gateway.py` | blocking only, on the local gateway (no upstream call) |
| LangChain runtime = SDK runtime (requests, results, limits) | ✅ both runtimes, all suites | ❌ (C2, needs approval) |

The live smoke test (`tests/gateway/test_live_smoke.py`) and the model check are ready, but they need an Anthropic key and explicit approval for the spend.
