# LLM monitoring

Nothing here contains prompt or response text. See [llm-security.md](llm-security.md).

## Sources

| Source | What | Access |
|---|---|---|
| App `GET /api/v1/llm/gateway` | mode, gateway readiness, aliases, routing table, which identities are configured (booleans), limits, in-flight calls per agent, agent pause state | console users with `agents.read` |
| App `GET /api/v1/llm/stats?minutes=60&agent_id=` | calls, tokens and cost by alias, model and agent; errors by category; rate-limit and back-pressure events; fallbacks, escalations, retries; p50/p95 latency | `agents.read` |
| App `GET /api/v1/usage/summary`, `/runs` | usage and cost over `agent_runs` | console |
| App `/metrics` (Prometheus text) | `app_llm_calls_total`, `app_llm_input_tokens_total`, `app_llm_output_tokens_total`, `app_llm_retries_total` {agent, alias, model, status}; `app_llm_errors_total` {agent, category}; `app_llm_in_flight` {agent}; `app_llm_cost_inr`; queue depth and age | internal network |
| App table `agent_runtime.agent_runs` | one row per attempt: task, trace, correlation, skill, alias, model, route, retries, error category, tokens, cost, duration, `gateway_call_id` | SQL (`agents_readonly`) |
| LiteLLM `/metrics/` (trailing slash; auth needed; open-source Prometheus callback, verified) | request, latency, token, spend and rate-limit series per key, team and model | admin-ops key |
| LiteLLM `/spend/logs?request_id=<gateway_call_id>` | the gateway record for one call: `request_tags`, tokens, spend, model group | admin-ops key |
| LiteLLM `/health/readiness` | `{"status":"healthy","db":"connected"}` | no key |

**Joining app and gateway records:** `agent_runs.gateway_call_id` is the gateway's `request_id`. Each call's tags also include `task:<id>`, `trace:<id>` and `corr:<workflow id>`, so a gateway entry leads back to the app task and its whole workflow.

## Suggested alerts

| Condition | Meaning | Action |
|---|---|---|
| `/api/v1/llm/gateway` → `health.status != ok` for 2 minutes | gateway or its DB down; all model calls fail, tasks wait | check the `run-local.sh` process and PostgreSQL (schema `litellm`, role `litellm_gateway`) |
| `rate(app_llm_errors_total{category="rate_limited"}[10m]) > 0` sustained | a gateway or provider limit is reached | compare with the Console limits; raise the shares or slow intake |
| `app_llm_errors_total{category="backpressure"}` rising | the app is queueing on its own admission cap | expected under bursts; persistent means the cap or processes need sizing |
| `category="auth"` or `"model_not_allowed"` > 0 | a key expired, was rotated incompletely, or the configuration has drifted | `./provision-keys.sh --check` |
| `category="budget_exceeded"` > 0 | a daily budget was hit | review usage; raise the budget deliberately |
| `app_queue_oldest_age_seconds` > 900 | tasks are waiting (gateway down, limits or a paused agent) | check the three above |
| p95 latency (`/stats`) > 2× baseline | provider slowness | check Anthropic status |
| Daily cost > 80% of a budget | approaching the cap | — |

A Prometheus scrape example for both `/metrics` endpoints (loopback only, using the admin-ops key for LiteLLM) is in `../litellm-gateway/monitoring/prometheus.yml`.

## Logs
- **LiteLLM** writes JSON logs (`JSON_LOGS=True`, level from `LITELLM_LOG_LEVEL`). Message logging is off.
- **App:** `llm call failed agent=… purpose=… alias=… category=… status=… retry=… wait=… call_id=…` at WARNING, once per failed attempt.
