# LLM load testing

## What is being tested
The model-call path is the bottleneck. Everything else in the app (PostgreSQL, the task queue, the API) handles far more than the Anthropic account's rate limits allow. The questions are:
1. Does the app stay inside its limits under bursts, without errors piling up?
2. Is the work shared fairly between AG-02 and AG-04?
3. Does pressure turn into **back-pressure and re-queueing** (good), rather than timeouts, retry storms or lost work (bad)?
4. What is the real ceiling? It is the provider's, not ours.

## Method
`scripts/llm_load_test.py` drives the **real app client** (admission control, retries, error mapping) through the **real pinned LiteLLM** (key and team limits in the one gateway process's memory, spend logs in PostgreSQL) to the **mock Anthropic upstream**, with a fixed latency per call. It spends no tokens, and it refuses to run if the upstream is not the mock, unless `--i-know-this-spends-money` is given.

- Each simulated task makes the calls a real task makes: one `fast-model` classification, then one `standard-model` extraction. Tasks alternate between AG-02 and AG-04.
- All N tasks start at the same instant, which is the worst-case burst: a mailbox sync delivering N mails at once.
- Settings: 1 process, `LLM_MAX_CONCURRENCY_PER_AGENT=4`, `LLM_MAX_RETRIES=2`, `LLM_ADMISSION_WAIT_S=20`, mock latency 800 ms. Harness gateway limits: 100 rpm per key, 200 rpm for the team.
- Levels are 65 s apart so that per-minute windows reset.

```bash
python -X utf8 scripts/llm_load_test.py --levels 10,25,50,100 --latency-ms 800 \
    --json docs/infrastructure/load-test-results.json
```

## Results (03-Dec-2026, mock upstream; raw data in `load-test-results.json`)

| Concurrent tasks | Calls | OK | Wall (s) | Calls/min | Call p50 / p95 (s)* | Task p50 / p95 (s) | Peak in flight AG-02 / AG-04 | Errors |
|---|---|---|---|---|---|---|---|---|
| 10 | 20 | 20 | 6.9 | 175 | 4.19 / 5.98 | 5.12 / 6.84 | 4 / 4 | — |
| 25 | 50 | 50 | 7.0 | 431 | 0.91 / 4.55 | 3.60 / 5.44 | 4 / 4 | — |
| 50 | 100 | 100 | 12.3 | 489 | 0.92 / 9.86 | 6.99 / 10.75 | 4 / 4 | — |
| 100 | 196 | 192 | 21.4 | 549 | 0.96 / 18.73 | 12.37 / 21.13 | 4 / 4 | 4 × `backpressure` |

\* Call time includes the wait for an admission slot. That wait is what grows with load; the gateway's own overhead does not.

**Reading:**
- **The cap held exactly.** Each agent had at most 4 calls in flight at every level. The theoretical ceiling with 8 slots and 0.8 s calls is 600 calls/min; at 100 tasks the measured rate was 549 calls/min (92%). The gateway added little overhead once warm.
- **The first level is slow** (p50 4.2 s against 0.8 s of upstream latency): connection set-up and LiteLLM's first-request path. Later levels show the warm figure (p50 about 0.9 s).
- **Fairness:** completed tasks were split evenly at every level (5/5, 13/12, 25/25, 48/48).
- **Overload degraded gracefully.** At 100 simultaneous tasks, 4 extraction calls waited more than `LLM_ADMISSION_WAIT_S` (20 s) for a slot and failed fast with `LLM_BACKPRESSURE`. In the app this is a retryable task error, and the task queue re-queues it after 5–15 s. Nothing timed out, nothing was retried in a storm (0 in-call retries), and no request reached the provider beyond the caps.
- **The gateway's limits were not hit,** as intended: 196 calls in 21 s stays under 100 rpm per key. The behaviour of gateway 429s is covered separately by `tests/gateway` (`test_gateway_key_rate_limit_hands_retry_after_to_the_queue`).

## What this means against a real account
The real ceiling is the Anthropic account's limits, which are far below the 549 calls/min the gateway path sustained here.

- **Example:** with the default team limit of 40 rpm, the system processes about **20 mails a minute** (2 calls each).
- A burst of 100 mails then drains in about 5 minutes:
  - the app admits 4 calls per agent at a time;
  - the gateway's team rpm returns 429 with `retry-after: 60` when exceeded;
  - the task queue waits and resumes.
- Nothing is lost; latency grows. Raise throughput by raising the **account** limits and the team and key numbers to match, not by adding replicas.

Size as follows:
- `calls/min needed ≈ mails per minute at peak × 2` (classification + extraction), plus PDF/Excel quotes (about one more extraction each).
- `LLM_MAX_CONCURRENCY_PER_AGENT × processes ≈ (agent rpm share × average call seconds) ÷ 60`, rounded up.

## 200 users
Console users are not LLM callers. A person reading dashboards, opening enquiries or approving does not trigger model calls; model calls come from **inbound mail and supplier documents** through the task queue. So 200 users is mostly an **API/PostgreSQL** load, and it affects LLM load only through the mail volume those users' customers and suppliers generate.

Plan for the 200-user test (to run in a staging environment):
1. **API load** (k6 or Locust; not run yet): 200 virtual users with 5–15 s think time across login, list pages, the enquiry and quotation detail, approvals and Agent Monitor. Targets: p95 < 500 ms on reads; no 5xx; PostgreSQL connections within `DATABASE_POOL_SIZE + MAX_OVERFLOW` per process.
2. **Concurrent model work:** at the same time, inject mail at 2× the expected peak through the mail simulator. Check that:
   - console latency does not degrade: model calls run on worker threads and never in request handlers;
   - the queue age recovers after the burst;
   - `app_llm_errors_total{category="rate_limited"|"backpressure"}` rises and falls with no `auth`, `budget_exceeded` or timeout errors.
3. **Failure under load:** stop `litellm` for 2 minutes during the run. Calls fail as `gateway_unavailable`, tasks wait, nothing is sent directly to Anthropic, and work resumes when it returns.
4. **Live confirmation** (needs approval and a budget): repeat step 2 at the real account limits with `--i-know-this-spends-money` and a small `--levels 10,25`, to confirm the provider's 429 behaviour and the real latency (the mock's 0.8 s is an assumption).

## Not yet done
- Live-provider load: no key, and it needs spend approval.
- Multi-process load: several API/worker processes against one gateway. Expect the per-process admission caps to add up, and size them as above.
- The 200-user API test: steps 1–3 above.
