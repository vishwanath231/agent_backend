# C2 live validation: report (04-Dec-2026)

**Scope:** `c2-live-validation-plan.md`, approved 04-Dec-2026 with these controls:
- mandatory stop and review at USD 1.00;
- absolute ceiling USD 2.00;
- no automatic increase.

**Models:** on the user's instruction before the run, only Haiku 5.5 and Sonnet 5.5 are used; Opus 5.5 was removed.

**Path:** app → LiteLLM 1.112.1 (`127.0.0.1:4000`, 4 guardrails) → Claude on Microsoft Foundry (`rg-claudeagentapi-resource`).

**Data and environment:**
- synthetic only: the Chapter 13 fixtures and short invented e-mails;
- test database `manufacturing_agents_test`;
- mail simulator (`ALLOW_EXTERNAL_SEND=false`);
- runtime `langchain`; `sdk` for comparison only.

## 1. Expenditure
| | USD |
|---|---|
| Gateway spend log: `c2-validation` | 0.0605212 |
| Gateway spend log: `c2-rpm1` (rate-limit check) | 0.0002462 |
| **Total actual expenditure** | **0.0607674** |
| App ledger (agent_runs) | 0.0607670 |
| Estimate in the plan (Sonnet prices) | ≈ 0.25 |
| Stop threshold / ceiling | 1.00 / 2.00 |

- **Agreement:** the app's per-call costs equal the gateway's for **every** call, to the sixth decimal (§4 C2-07).
- **Temporary keys:** both were **revoked** after the run (`/key/delete` → 200). A request with either key now gets **401**. The local key file was deleted.
- **Permanent keys:** ag02-sales, ag04-procurement, dev, eval and admin-ops spent USD 0.00 during the whole period.

## 2. Results per model alias
| Alias | Foundry deployment that answered | Billed calls | Tokens in / out | USD | Latency p50 / max |
|---|---|---|---|---|---|
| `fast-model` | `claude-haiku-5-5` | 17 | 34,784 / 1,258 | 0.00411 | 1.3 s / 4.1 s |
| `standard-model` | `claude-sonnet-5-5` | 5 | 18,798 / 893 | 0.04653 | 2.4 s / 31.2 s |
| `reasoning-model` | `claude-sonnet-5-5` | 2 | 4,187 / 176 | 0.01013 | 1.5 s / 1.5 s |

- **Resolution:** all three aliases resolve to the intended deployment, as reported by the gateway.
- **Sonnet:** the `claude-sonnet-5-5` deployment exists and answers. The 31.2 s maximum is the extraction with tools offered (C2-04).
- **Structured output:** native output (`ProviderStrategy` → `output_config`) is accepted by Foundry on both Haiku and Sonnet for the classification and enquiry-extraction schemas.

## 3. Block results
| ID | Result | Evidence |
|---|---|---|
| C2-00 pre-flight | ✅ | readiness healthy; credential → 400 `block-credentials`, injection → 400 `prompt-injection-screen`, unknown tool → 400 `tool-allowlist`, each cost 0 |
| C2-05a guardrail → app | ✅ | the injection e-mail is refused at the gateway; the app records `guardrail_blocked`, 0 tokens (task path → `blocked` + human review) |
| C2-06a refusals before the provider | ✅ | removed Opus model → 403 `model_not_allowed`; dev key on `reasoning-model` → 403; 0 spend |
| C2-01 model resolution | ✅ 3/3 | each alias answered by the expected deployment; call id recorded |
| C2-02 native structured output | ✅ 3/3 | Chapter 13 enquiry → `enquiry`, confidence 0.92–0.93, valid schema on all aliases |
| C2-05b masking, live path | ✅ | card and account numbers did not reach the answer; classification still `enquiry`. *Masking itself is proven in the harness, where the upstream request is visible; live, only its effect can be seen.* |
| C2-06b cut-off | ✅ | `max_tokens` 8 → `SCHEMA_INVALID` "cut off", costed (8 output tokens), no retry |
| C2-08 gateway rate limit | ✅ | rpm-1 key: second call → 429 `retry-after` 60 s → `LLM_RATE_LIMITED`, handed to the task queue, no in-call sleep |
| C2-09 runtime parity, live | ✅ (after re-pacing) | sdk and langchain gave identical, correct labels for 3 synthetic e-mails. The first attempt hit the C2 key's own 10 rpm limit: correct back-pressure, test pacing fixed |
| C2-03 large schemas | ⚠️ **defect** | enquiry extraction (Sonnet) ✅. **Supplier-quote extraction fails: Foundry returns 400 `"Schema is too complex."` after 91 s** (§5 D-1) |
| C2-04 tool calling, strict schemas | ✅ partly | a request with strict `items_get` / `items_search` definitions was accepted and the extraction succeeded; **Sonnet chose not to call a tool**, so live tool execution was not exercised (mock-verified) |
| C2-10 Chapter 13 end to end | ⚠️ sales half ✅, procurement half blocked by D-1 | see below |
| C2-07 accounting | ✅ | all 24 billed calls: tokens and cost identical in agent_runs and the gateway spend log; no billed call unknown to the app; **no prompt or response text stored** (`{}`) |

**C2-10, Chapter 13, live.** Every sales-side assertion of the unchanged scenario test passed with real models:
- enquiry ENQ-2026-000418, customer CUST-0042 matched by GSTIN, need-by 30-Dec, quote-by 09-Dec, 500 pcs, target price 480;
- availability 300 / shortage 200, raw-material shortage 68 kg (need 18-Dec), earliest finish 24-Dec;
- pricing 411.90 / 528.0000 / 21.99 %, QUO-2026-0142 totals 264,000.00 / 47,520.00 / 311,520.00;
- approval band B2, self-approval refused (403), send through the simulator, same thread;
- shortage → PR-2026-0087 (100 kg), RFQ-2026-0121 to 3 suppliers, after an exception reason for SUP-044.

The three supplier quotes (e-mail, PDF, Excel) were classified correctly. Each extraction then failed with the D-1 schema error, and the app handled it correctly:
- `LLM_INVALID_REQUEST`, **one attempt each** (not retried, no fallback);
- 3 tasks `failed`, 3 `agent_exception` notifications to the operator;
- no supplier quotation created, so the comparison step was not reached.

**No external send:** all 4 outbound messages and all 4 executions (1 quotation, 3 RFQs) are simulator.

## 4. Security, guardrail and structured-output verification
| Control | Live result |
|---|---|
| All traffic through the gateway | every agent_runs row `provider=litellm`; every billed call has a gateway call id |
| Least privilege | the temporary key was limited to 3 aliases, 10 rpm, 1 in flight, USD 2.00, 24 h; the removed Opus model and the dev key's forbidden alias were refused before the provider |
| Guardrails | all 4 loaded; 3 blocking types verified live at cost 0; masking verified by effect live and by wire content in the harness |
| No content in logs | gateway spend log `messages`/`response` = `{}` for all 35 entries |
| Secrets | provider and master keys were never in the test process (runner passed only the C2, dev and read-only keys); no key value printed or stored outside the session's private scratch directory |
| No external action | mail simulator only; no execution outside the simulator |
| Structured output | native on both models for 4 of 6 schemas exercised live; **QuoteExtraction rejected** (D-1); EtaExtraction, Intent and SupplierClassification: SupplierClassification ✅ live (C2-10); EtaExtraction and Intent not reached |
| Budget controls | app-side budget admission configured (INR 170); per-call output caps; cumulative stop guard across runs (USD 1.00); gateway ceiling (USD 2.00) never approached |

## 5. Findings and decisions needed
- **D-1 (blocking) — supplier-quote schema too complex for native structured output.**
  - `QuoteExtraction` has 15 nested `FieldValue{value, locator}` objects with optional strings. Foundry (Anthropic structured outputs) rejects it with `"Schema is too complex."`, after about 90 s and at zero cost. It affects **both runtimes** (identical requests), so it is not a LangChain issue. Without a fix, AG-04 cannot extract supplier quotes with Claude.
  - Options, each a **skill contract change**, so it needs approval, a skill major-version bump and callers updated:
    1. **Flatten the schema** (recommended): 15 nullable string fields plus one `locators: dict[str, str]`, or a list of `{field, value, locator}` items. This keeps grounding and locators.
    2. **Split into two calls** (commercial fields / terms fields): doubles the calls.
    3. Ask Anthropic or Microsoft about the complexity limits for this deployment.
  - The same check must then cover EtaExtraction and Intent, which were not reached live.
- **D-2 — tool execution not exercised live:** Sonnet did not choose to call the offered read tools. The strict tool definitions were accepted. Execution is mock-verified. A live check needs a case where a tool is required, after the schema fix.
- **D-3 — timeouts:**
  - The provider took 91 s to reject the schema. With the production client timeout (120 s) this surfaces correctly as a non-retryable `LLM_INVALID_REQUEST`.
  - With a shorter client timeout it would look like a retryable timeout, wasting retries. Keep the client timeout above the gateway's (110 s), as configured.
- **D-4 — reconciliation needs the admin role:** the read-only `admin-ops` key cannot read other keys' spend logs (LiteLLM scopes non-admin keys to their own spend). Reconciliation is therefore an administrator task: `litellm-gateway/scripts/c2_reconcile.py`, run with the master key in its own process.
- **D-5 — a running backend in gateway mode, observed:**
  - an API process (port 8000, started 18:01, not by this work) runs with `agent-backend/.env` `LLM_MODE=gateway` (file changed 00:52) and the real agent keys;
  - it made **no** model calls in this period (agent keys USD 0.00);
  - left untouched as instructed; **confirm this is intended.** In gateway mode real mail would spend tokens.

## 6. Production-readiness assessment
| Area | Status |
|---|---|
| Gateway, aliases, keys, limits, guardrails, accounting | **Ready** for supervised use: live-verified |
| LangChain runtime (default) and SDK rollback | **Ready**: live parity; identical requests; same error handling |
| AG-02 sales path (classification, enquiry extraction → quotation) | **Ready for supervised pilot**: Chapter 13 sales half exact live |
| AG-04 supplier-quote extraction | **Not ready**: blocked by D-1 |
| AG-04 ETA / sales reply-intent extraction | **Unverified live**: re-run after D-1 |
| Live tool use by the model | **Unverified live** (D-2) |
| Recommendation | keep `LLM_MODE=mock` for unsupervised use. Fix D-1 (schema change, approval needed), then re-run C2-03, C2-04 and C2-10 (≈ USD 0.05) before enabling AG-04 live. |

Runtime defaults were **not** changed; `LLM_RUNTIME=langchain` stays the default as accepted in Phase 1, and `sdk` stays available.
