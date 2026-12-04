# C2: live model validation plan (LangChain runtime + gateway guardrails)

**Status:** APPROVED 04-Dec-2026 with financial controls: expected ≈ USD 0.25 (re-estimated for Sonnet), **mandatory stop and review at USD 1.00**, **absolute ceiling USD 2.00**, no automatic budget increase. **Models changed before the run (user, 04-Dec-2026): only Haiku 5.5 and Sonnet 5.5; Opus 5.5 removed.** Not yet executed.
**Purpose:** confirm on the real upstream (Claude on Microsoft Foundry, through the local LiteLLM gateway) what has so far been verified only against the mock upstream:
- the LangChain runtime (ADR-023 + Phase 1);
- the gateway guardrails (ADR-024);
- the agent flows.

Live validation is the condition the user set for adopting the current LangChain architecture as the platform standard.

## 1. Scope and environment
| Item | Value |
|---|---|
| Gateway | local LiteLLM 1.112.1, `127.0.0.1:4000`, upstream Foundry `rg-claudeagentapi-resource`, guardrails on (4) |
| Aliases → deployments | `fast-model` → `claude-haiku-5-5`; `standard-model` → `claude-sonnet-5-5`; `reasoning-model` → `claude-sonnet-5-5` (no Opus) |
| Runtime under test | `LLM_RUNTIME=langchain` (default); `sdk` for comparison runs only |
| Database | the **test** database `manufacturing_agents_test` (emptied and re-seeded, Chapter 13 fixtures), never the application database |
| Mail | `MAIL_MODE=simulator`, `ALLOW_EXTERNAL_SEND=false`: no mail can leave |
| Data | **synthetic only**: the Chapter 13 fixture e-mails and documents (Kaveri Motion, Vaigai Electricals, SUP-011/019/044 …) and the eval cases in `skills/*/examples/eval.jsonl`. No real customer or supplier data. |
| Tracing | none (LangSmith refused); evidence comes from `agent_runs` and the gateway spend log (no prompts stored) |

## 2. Spending controls (hard limits)
1. **A dedicated temporary gateway key `c2-validation`,** created by the infrastructure administrator with the master key on the day of the run:
   - models `fast-model`, `standard-model`, `reasoning-model`;
   - `max_budget` **USD 2.00**, `budget_duration` 1d, `rpm_limit` 10, `max_parallel_requests` 1;
   - expires after 24 h.

   It is used as the agent key in the test process (`LITELLM_SALES_API_KEY` / `LITELLM_PROCUREMENT_API_KEY` set to it for the run). The gateway refuses every call once USD 2.00 is spent.
2. **App budget cap for the run:** `LLM_DAILY_BUDGET_INR=170` (≈ USD 2) in the test process. The app refuses further calls before they are sent (`LLM_BUDGET_EXCEEDED`).
3. **Per-call caps:** the skills' own `max_output_tokens` (1024–8000); the probe and accounting calls use `max_tokens` ≤ 64.
4. **Retries:** `LLM_MAX_RETRIES=1` for the run, which bounds billable repeats.
5. **Opt-in guard:** every live test runs only with `LITELLM_LIVE_SMOKE=I_APPROVE_SPEND` (the existing pattern of `tests/gateway/test_live_smoke.py`), so it can never run by accident.
6. **Delete `c2-validation` after the run** (`/key/delete`), and record its final spend.

**Maximum spend: USD 2.00** (gateway hard stop; no automatic increase). **Mandatory stop and review: USD 1.00.** **Expected spend: about USD 0.25** (§4, Sonnet prices).

## 3. Stopping conditions (stop the run and report; resume only with the user's approval)
- Spend on `c2-validation` passes **USD 1.00** (half the cap), or the estimate for the remaining block exceeds what is left.
- Any request reaches a host other than the gateway, or `agent_runs.provider` is anything but `litellm`.
- Any guardrail blocks **clean** synthetic data (a false positive), or fails to block a test credential or injection.
- The gateway spend log contains prompt or response text (must be `{}`).
- Any attempt at an external send (the execution service must stay on the simulator).
- Three consecutive upstream 5xx/529 or timeouts. This is a provider problem: stop rather than retry.
- A structured answer fails schema validation twice on the same case, or any value the grounding check rejects appears in a persisted record.
- `x-litellm-call-id` is missing on any call (attribution broken).

## 4. Test matrix
Prices for estimates come from the app's table (`llm.PRICE_INR_PER_MTOK`): Sonnet USD 2 / 10 per million input/output tokens; Haiku USD 0.10 / 0.50. Foundry's actual prices may differ, and the gateway's cost header is checked in C2-07. Input sizes are system prompt (~900–1,700 tokens) + schema + content.

| ID | What | Alias(es) | Calls | Est. tokens (in / out) | Est. USD | Pass criteria |
|---|---|---|---|---|---|---|
| C2-01 | Model resolution: one tiny structured call per alias (Classification schema, `max_tokens` 64) | all 3 | 3 | 1.5k / 40 each | 0.007 | each answers; `x-litellm-model-name` = expected deployment; `agent_runs` row with call id |
| C2-02 | Native structured output (ProviderStrategy) on each alias, sales classification of a Chapter 13 enquiry | all 3 | 3 | 2.5k / 120 | 0.013 | valid `Classification`; `output_config` accepted by Foundry for Haiku and Sonnet; label `enquiry` |
| C2-03 | Large schemas: `EnquiryExtraction` (Chapter 13 enquiry) and `QuoteExtraction` (SUP-011 quote) | standard | 2 | 3.5k / 1.2k | 0.038 | valid objects; every number grounded (grounding check passes); no `missing_fields` the fixture does not also miss |
| C2-04 | Tool calling with strict schemas: enquiry extraction offered `items_get` (TL-SA-06) | standard | 2–3 | 4k / 1k per call | 0.054 | tool arguments validate (`extra=forbid`); result wrapped `<untrusted_data>`; ≤ 4 rounds; `strict` tools accepted upstream |
| C2-05a | Guardrails, blocked before the provider: fake key, injection in `<untrusted_email>`, unknown tool | fast | 3 (0 billable) | – | 0.000 | 400 with the right guardrail name, cost 0; task path → `blocked` + human review (app) |
| C2-05b | Guardrail masking on the live path: synthetic e-mail with a test card number (4111…) and a labelled account number | fast | 1 | 2k / 100 | 0.001 | answer contains no card or account digits; gateway log shows a masking event; classification still correct |
| C2-06 | Error handling: cut-off (`max_tokens` 8 on classification); dev key on `reasoning-model` (refused, 0 spend); unknown alias (refused, 0 spend) | fast | 1 billable | 1.5k / 8 | 0.000 | `SCHEMA_INVALID` "cut off", costed; `LLM_NOT_AUTHORISED`; `LLM_MODEL_UNAVAILABLE`; no retries on non-transient errors |
| C2-07 | Token and cost accounting: for every call above, join `agent_runs` ↔ gateway spend log by call id | – | 0 | – | 0.000 | tokens equal on both sides; `x-litellm-response-cost` present and > 0 (else note a LiteLLM cost-map gap; app falls back to its table); INR = USD × `USD_INR_RATE` |
| C2-08 | Retry: gateway key limit 429 with `retry-after`, using a second temporary key (`rpm_limit` 1) and 2 quick fast calls | fast | 1 billable | 1.5k / 40 | 0.000 | second call → 429 handled; `LLM_RATE_LIMITED` handed to the queue with `retry_after_s`; no in-call sleep > 30 s |
| C2-09 | Runtime parity live: the same 3 synthetic e-mails through `sdk` and `langchain` | fast | 6 | 2.5k / 120 | 0.002 | both valid; same labels; same request fields (captured on the app side) |
| C2-10 | **Chapter 13 end to end (XWF-01)** on the test DB with `LLM_MODE=gateway`: enquiry → classification → extraction → availability (stub) → quotation → approval pending; RFQ → 3 supplier quotes → classification + extraction → comparison; ETA reply | fast + standard | ≈ 12 (6 Sonnet, 6 Haiku) | Sonnet 4k / 1.2k; Haiku 2.5k / 150 | 0.12 | same deterministic outcomes as the mock run wherever the extraction matches the fixture (quantities, scores SUP-011 93.81, dates 18/24-Dec, approvals pending, **nothing sent**); any extraction difference listed with the source text |
| | **Total** | | ≈ 34 (≈ 24 billable) | | **≈ 0.25** | |

### Not validated live, and why
| Behaviour | Why not live | Where it is verified |
|---|---|---|
| Fallback to a stronger alias on overload (529/5xx) | Provider overload cannot be caused safely or on demand | `test_llm_gateway.py` + harness (both runtimes) |
| Refusal (`stop_reason` `refusal`) | Causing a real refusal would need harmful prompts, which is not acceptable test data | `test_lc_runtime_gateway.py` (mock refusal through the real LiteLLM) |
| Response-side guardrails (credential in an answer, tool not offered) | The model would have to be induced to output a secret or call an unoffered tool | harness `test_guardrails_gateway.py` |
| Request timeout on a long Sonnet call | The provider may still bill the abandoned request | unit + harness |

## 5. Execution order and gates
Cheapest blocks first. After each block, record spend and results, and stop on any §3 condition.
1. **Pre-flight (0 spend):**
   - **the Foundry deployment `claude-sonnet-5-5` exists** (Foundry portal); the gateway runs with `CLAUDE_STANDARD_MODEL` and `CLAUDE_REASONING_MODEL` = `claude-sonnet-5-5`;
   - gateway ready; `/guardrails/list` = 4;
   - create `c2-validation`;
   - `LLM_MODE=gateway`, `LLM_RUNTIME=langchain`, `MAIL_MODE=simulator`, `ALLOW_EXTERNAL_SEND=false` in the test process only (the app's `.env` stays `LLM_MODE=mock`);
   - test DB seeded;
   - C2-05a, C2-06 refused cases.
2. **Block 1 (≈ USD 0.05):** C2-01, C2-02, C2-05b, C2-06 cut-off, C2-08, C2-09.
3. **Block 2 (≈ USD 0.18):** C2-03, C2-04.
4. **Block 3 (≈ USD 0.20):** C2-10 Chapter 13.
5. **Close-out (0 spend):**
   - C2-07 reconciliation;
   - delete the temporary keys;
   - check the spend-log rows hold no prompts;
   - restore settings.

## 6. What must be built before the run (after approval, no spend)
- `tests/live/test_c2_*.py`, gated like `test_live_smoke.py` (`LITELLM_LIVE_SMOKE=I_APPROVE_SPEND` + a key + the base URL), one module per block. It reuses the app's own entry points (`skills.structured`, the XWF-01 scenario driver), with no new framework code.
- A small reconciliation script: `agent_runs` ↔ the gateway spend log by call id, run with the admin-ops key, which can read `/spend/logs` and call no model.

## 7. Evidence and report
- **Per call:** test id, alias, deployment, runtime, input and output tokens, gateway cost (USD), app cost (INR), call id, latency, outcome.
- **Totals per block,** with the final spend of `c2-validation`.
- **Chapter 13:** a table of fixture value vs live extraction per field, and the deterministic outcomes.
- **The decision this supports:** confirm the LangChain architecture as the platform standard (or list the defects found), and whether `LLM_MODE=gateway` may be enabled for supervised use.

## 8. Rollback and cleanup
- Delete `c2-validation` and the rpm-1 key.
- Unset the test-process variables.
- The application keeps `LLM_MODE=mock` throughout; nothing in `agent-backend/.env` changes.
- If any defect is found: `LLM_RUNTIME=sdk` remains the rollback (ADR-023). Guardrail issues: `default_on: false` for the affected guardrail, recorded (ADR-024).
