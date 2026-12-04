# LLM rate limits, concurrency and budgets

## The one fact that drives everything
**There is one Anthropic account, and its limits are the ceiling.** Requests per minute, input tokens per minute and output tokens per minute are set per model class and workspace in the Anthropic Console. None of the following adds provider quota:
- more virtual keys;
- more LiteLLM workers or replicas;
- more app workers;
- duplicating a deployment with the same key in `model_list`.

Extra keys and processes only divide the same quota more finely. `config.yaml` therefore has exactly one deployment per alias, and `simple-shuffle` is configured only so that a second, **separately-quota'd** deployment could be added later. Adding one would need a different Anthropic workspace or key, which is a business decision.

## Layers (outermost first)

| Layer | Where | Enforces | Exact? |
|---|---|---|---|
| Anthropic account | Anthropic | RPM / ITPM / OTPM per model class | yes (the provider answers 429) |
| Gateway team `team-anthropic-primary` | LiteLLM (one process, in-memory counters) | `LLM_PROVIDER_RPM_LIMIT`, `LLM_PROVIDER_TPM_LIMIT`, daily USD budget, all keys together | exact while the process runs (counters reset on restart); team level not separately measured |
| Gateway key per agent | LiteLLM (one process, in-memory counters) | rpm, tpm, `max_parallel_requests`, `reasoning-model` rpm, daily USD budget, allowed aliases | **exact** (measured, see below); rate counters reset on restart |
| App admission | `llm_client._Admission` | `LLM_MAX_CONCURRENCY_PER_AGENT` in-flight calls per agent per process; waits `LLM_ADMISSION_WAIT_S`, then back-pressure | exact per process |
| App task fairness | `runtime._claim` | an agent at `WORKER_MAX_INFLIGHT_PER_AGENT` running tasks yields workers to the other agent (work-conserving) | soft |
| App daily budget | `llm._budget_inr` | `LLM_DAILY_BUDGET_INR` (and the per-agent policy) from recorded costs | exact |

- **Measured on v1.112.1, one worker, no Redis (03-Dec-2026, harness, mock upstream):**
  - a key `rpm_limit=3` let exactly 3 of 8 calls through;
  - a key `max_parallel_requests=2` let exactly 2 of 6 concurrent calls through.
- The earlier layout (2 workers sharing Redis) let 6 of 8 and 4 of 6 through. That is why the gateway now runs as **exactly one** process with one worker.
- A restart resets the per-minute counters: at most one extra minute's quota right after a restart. Spend and budgets are stored in the database and survive restarts.
- A second gateway process would double every limit. Never run one.
- The precise control is the app's admission semaphore.
  - Several **API** processes (not the gateway) multiply that per-process cap. With P processes, set `LLM_MAX_CONCURRENCY_PER_AGENT` to about (key parallel limit ÷ P).

## Fairness between AG-02 and AG-04
- Each agent key gets a **share** of the team limit: defaults 16 + 16 rpm of 40, and 24k + 24k tpm of 60k. Neither agent can consume the whole account, while together they can use most of it.
- In the app, each agent has its own admission semaphore, so a backlog in one agent cannot occupy the other agent's call slots. This is verified in `test_concurrent_requests_are_bounded_per_agent_and_agents_are_independent`.
- In the task queue, an agent at its running-task cap stops being preferred, so the other agent's queued tasks are claimed first. When nothing else is queued, its own tasks still run. This is verified in `test_a_saturated_agent_does_not_starve_the_other`.

## Setting the numbers
1. Read the Console **Limits** page for the workspace of `ANTHROPIC_API_KEY`, for each model class you map (Haiku and Sonnet have separate limits; Opus is not used).
2. Team rpm/tpm: about 80% of the **lowest** relevant account limit (headroom for retries and other users of the workspace). Set `LLM_PROVIDER_RPM_LIMIT` / `LLM_PROVIDER_TPM_LIMIT`.
3. Agent shares: each about 40% of the team value. Their sum may exceed the team value; the team limit still caps the total.
4. `max_parallel_requests` per key is roughly `rpm × average call seconds ÷ 60`, rounded up.
   - Example: 16 rpm × 8 s ÷ 60 ≈ 2.1, so the default of 4 leaves room for bursts.
5. Budgets: `LLM_GATEWAY_DAILY_BUDGET_USD` (all agents), per-agent `LLM_*_DAILY_BUDGET_USD`, and the app's `LLM_DAILY_BUDGET_INR`. The stricter one applies first.
6. Apply them in `../litellm-gateway` with `./provision-keys.sh` (the gateway must be running). Changing `.env` alone is not enough.

**Defaults are deliberately small**, and they are not derived from a real account; no key was available. Treat them as placeholders until step 1 is done.

## What happens at the limit
- **Gateway key/team 429:** the response carries `retry-after: 60`. That is more than `LLM_RETRY_MAX_WAIT_S` (30 s), so the app does not sleep: it raises `LLM_RATE_LIMITED`, and the task queue reschedules the task after `max(exponential back-off, retry-after)`, up to 600 s.
- **Provider 429:** LiteLLM v1.112.1 does **not** pass the provider's `retry-after` through (measured). The app therefore retries with full-jitter exponential back-off (at most 2 retries, each wait capped at 30 s), then hands the task to the queue.
- **Back-pressure:** if no admission slot frees up within `LLM_ADMISSION_WAIT_S`, the call fails with `LLM_BACKPRESSURE` and a retry-after of 5–15 s, and the task is re-queued.
- **No retry amplification:** the SDK and gateway retries are both 0, so one app attempt sends at most one upstream request. A 429 never triggers a fallback.
