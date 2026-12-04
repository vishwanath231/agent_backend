# Model-call attribution design (DESIGN, not implemented)

Status: **Option A approved and IMPLEMENTED on 04-Dec-2026 (MA-1)**, see §7. This addresses risk R-4
(`c2r1-revalidation-report.md`).

## 1. Problem

The app writes **one `platform.agent_runs` row per model step** (`llm.py` → `_record`, written after the step in its own
transaction). A step can contain:
- several gateway calls (tool rounds in `lc_runtime` / `_call_sdk`; up to `MAX_TOOL_ROUNDS + 1`);
- in-call retries (`llm_client`, `llm_max_retries`);
- a fallback or escalation, which already gets a **separate** row with `route` and `routed_from`.

The row stores the summed tokens and cost and only the **last** call's `gateway_call_id`. Earlier calls of the step
are in the gateway spend logs, but nothing joins them to the row exactly. In C2-R1, R1-04 (two tool rounds) could be
matched only by trace and task tags.

## 2. What already exists (reuse, no new infrastructure)

| Source | Per | Fields available today |
|---|---|---|
| `agent_runs` | model step (one per route: primary, fallback, escalation) | `id`, `task_id`, `agent_id`, `purpose`, `skill_id`, `skills` (skill@version), `model_alias`, `model` (answered), `route`, `routed_from`, `retries`, tokens (sum), `cost_inr` (sum), `latency_ms`, `status`, `error_category`, `trace_id`, `correlation_id`, `gateway_call_id` (last), `prompt_hash` |
| Gateway request tags (`CallContext.tags()`, sent as `litellm_metadata`, not forwarded to Anthropic) | every gateway call | `agent:`, `purpose:`, `skill:` (id@version), `task:`, `trace:`, `corr:` |
| Gateway response headers (`llm_client`) | every gateway call | `x-litellm-call-id`, `x-litellm-model-name`, `x-litellm-response-cost` |
| Gateway spend logs (schema `litellm`, read with the master key by an administrator only) | every gateway call | `litellm_call_id` (request_id), api_key hash, model, model_group (alias), tokens, spend, startTime/endTime, request_tags, metadata (applied guardrails). **Prompts and responses are not stored:** `store_prompts_in_spend_logs: false`, `turn_off_message_logging: true`. |
| App log line on a failed attempt (`llm_client.py:360`) | failed attempt | agent, purpose, alias, category, status, retry, wait, call_id |

## 3. Proposed design

### 3.1 Four more request tags (no schema change)

These are added to `CallContext.tags()` and set per gateway call:

| Tag | Value | Purpose |
|---|---|---|
| `step:<uuid4>` | generated once per model step (= one future `agent_runs` row), before the first call | exact join key from every gateway call to the step row |
| `seq:<n>` | 1-based call number within the step (tool round) | call order |
| `att:<n>` | 0-based retry attempt of that call | retry attempt |
| `rt:<langchain\|sdk>` | runtime | runtime comparison and rollback evidence |

Tags carry ids only; they contain no business content. Neither the gateway nor Anthropic interprets them, and they are
not forwarded upstream. The existing tags already carry the agent, skill version, task, trace and alias (model_group).

### 3.2 Linking the step row to its calls (two options)

- **Option A (recommended): add one nullable column `agent_runs.step_id varchar(36)`.**
  - One additive Alembic revision with an index; no new table.
  - Join: `agent_runs.step_id = tag step:<uuid>`. The step row then links exactly to all of its calls, including
    retries and tool rounds.
- **Option B (zero migration):** write the step uuid into the existing `agent_runs.correlation_id` when it is empty.
  - Rejected as the default: `correlation_id` already has a meaning (cross-task correlation), and overloading it would
    blur the audit.
  - Without a column, join on `(task, trace, purpose, skill)` plus the time window, as today. That is approximate when
    the same purpose runs twice in a task.

### 3.3 Per-call app log line (no table)

After each gateway call the runtime emits one structured log line from `GatewayCallMiddleware._account` and from the
SDK loop:

```
llm_call step=<uuid> run_seq=<n> att=<n> agent=AG-04 skill=SKL-PR-02@2.0.0 task=TSK-… trace=… alias=standard-model
model=claude-sonnet-5-5 call_id=<litellm_call_id> in=<tokens> out=<tokens> cost_usd=<header> ms=<latency> status=<ok|category>
```

It contains **no** prompt, response, document text, e-mail address, key or header value other than the call id and cost.
Today's warning line is extended with `step` and `seq`.

### 3.4 Reconciliation (existing script, extended)

`litellm-gateway/scripts/c2_reconcile.py` already joins on `litellm_call_id`. The extension:
- groups spend-log rows by the `step:` tag;
- compares the summed tokens and spend with `agent_runs` (Option A: by `step_id`);
- reports, per step: calls, retries, models, tokens, cost, latency (min start to max end) and status.

It stays an administrator script run in a separate process with the master key. The app never reads the spend logs.

### 3.5 Field coverage

| Required field | Where |
|---|---|
| gateway call id | spend log `litellm_call_id`; header; log line; `agent_runs.gateway_call_id` (last) |
| parent agent_run id | `step:` tag ↔ `agent_runs.step_id` (Option A) |
| task id, agent, skill version | existing tags `task:`, `agent:`, `skill:` (id@version); `agent_runs` |
| alias, resolved model | spend log model_group / model; `agent_runs.model_alias` / `model` |
| call sequence, retry attempt | `seq:`, `att:` tags; log line |
| tokens, cost, latency, status | spend log (per call); log line; `agent_runs` (per step) |

## 4. Privacy and security

- No raw prompts, responses, credentials or business data are persisted. The gateway settings that guarantee this are
  kept and checked by the existing tests.
- Tags are ids. `purpose` and `skill` are code constants.
- The spend logs remain readable only with the master key. Agent keys and the admin-ops key cannot read other keys'
  logs (verified in C2).
- The log lines are covered by the existing secret-redaction rule (no header values except the call id).

## 5. Tests (offline, mock gateway, 0 tokens)

1. Unit: `tags()` contains `step`, `seq`, `att`, `rt` and never message content.
2. A `tests/gateway` test against the mock gateway: a two-round tool step produces two calls with the same `step:`, `seq`
   1 and 2, and an `agent_runs` row whose `step_id` matches (Option A).
3. A retry test: a 529 then a success gives `att:0` and `att:1` with the same `seq`.
4. Both runtimes (`LLM_RUNTIME=langchain|sdk`), per CLAUDE.md rule 9.
5. A log-capture test: the log line has no prompt or response text (a canary string in the prompt must not appear).

## 6. Effort and approval

- Small: about 40 lines in `llm_client.py`/`llm.py`/`lc_runtime.py`, one Alembic revision (Option A) and the tests.
- No new dependency, table or service.
- Needs approval of Option A, i.e. the column.

## 7. Implementation (MA-1, 04-Dec-2026)

| Part | Where |
|---|---|
| Tags `step:` `seq:` `att:` `rt:` (ids only) | `llm_client.CallContext.tags(seq, att)`. The SDK path re-tags every attempt in `GatewayClient.create(seq=…)`. The LangChain path rewrites the step model's own tag list before every attempt (`GatewayCallMiddleware`; `ChatAnthropic` reads `model_kwargs` when it builds each request). |
| One step id per model step and route | `llm.structured`: a new UUID per route attempt (primary, fallback, escalation), also for mock runs. It is stored in `agent_runs.step_id`. |
| Column | `agent_runtime.agent_runs.step_id varchar(36) NULL`, index `ix_agent_runtime_agent_runs_step_id`. Migration `0017_agent_run_step_id`: additive, no backfill. `correlation_id` is unchanged. |
| Per-call log line | Logger `app.llm.calls`, one INFO line per gateway attempt: step, seq, att, rt, agent, skill, task, trace, alias, model, call_id, tokens, cost_usd, ms, status. No content. |
| Export | `scripts/export_attribution.py`: read-only JSONL of the attribution columns |
| Reconciliation | `../litellm-gateway/scripts/c2_reconcile.py --steps runs.jsonl`. Pure function `reconcile_steps`. It reports per step: calls, seqs, retries, failed, models, tokens, spend, latency. It also reports orphaned gateway calls (no app row), app rows without gateway calls, token, cost and last-call-id mismatches, and any content in the spend log. The C2 mode is unchanged. |

**Verified on the real LiteLLM gateway** (test harness, mock upstream, 0 tokens), on both runtimes, by
`tests/gateway/test_attribution_gateway.py`:
- tool rounds (seq 1, 2 on one step);
- retries (att 0, 1, 2; failures unbilled);
- fallback and escalation (separate steps);
- four concurrent steps (no shared calls);
- a failed request (logged as failure, unbilled);
- a guardrail block (attributed, no spend);
- an orphaned billed call (reported with its task);
- the per-call log line (ids present, canary text absent).

**Limits.**
- Rows written before MA-1 have no step id; their calls were never tagged.
- A guardrail block that LiteLLM does not write to its spend log appears as "app row without gateway call" with
  category `guardrail_blocked`, never as a mismatch.
