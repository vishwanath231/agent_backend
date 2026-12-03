"""Load test of the model-call path: app client -> LiteLLM -> upstream, at several task concurrencies.

Drives the REAL app client (admission control, retries, error mapping) against a gateway whose upstream is the mock
Anthropic API with a realistic delay, so it measures the gateway path and the app's back-pressure without spending
tokens. Each simulated agent task makes the calls a real one makes: a fast-model classification, then a
standard-model extraction. Half the tasks are AG-02, half AG-04.

    # harness up (../litellm-gateway/docker-compose.test.yml), then from agent-backend/:
    python -X utf8 scripts/llm_load_test.py --base-url http://127.0.0.1:4400 \
        --levels 10,25,50,100 --latency-ms 800 --json docs/infrastructure/load-test-results.json

NEVER point this at a gateway whose upstream is the real Anthropic API without written approval: 100 tasks are
200 billable calls per level. The script refuses unless the upstream answers the mock's /__mock/requests endpoint
(--i-know-this-spends-money overrides, for an approved live run).
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def configure(base_url: str, sales: str, proc: str, per_agent: int, max_retries: int) -> None:
    os.environ.update(LLM_MODE="gateway", LITELLM_BASE_URL=base_url, LITELLM_SALES_API_KEY=sales,
                      LITELLM_PROCUREMENT_API_KEY=proc, LLM_MAX_CONCURRENCY_PER_AGENT=str(per_agent),
                      LLM_MAX_RETRIES=str(max_retries), LLM_PROVIDER="")
    from app.core import config

    config.get_settings.cache_clear()


def run_level(n_tasks: int, latency_ms: int) -> dict:
    from app.platform import llm_client
    from app.platform.llm_client import CallContext, GatewayError

    llm_client._client = None
    calls: list[dict] = []
    lock = threading.Lock()
    peak = Counter()
    stop = threading.Event()

    def sampler():
        while not stop.is_set():
            for a, v in list(llm_client.admission.in_flight.items()):
                peak[a] = max(peak[a], v)
            time.sleep(0.02)

    def call(agent: str, alias: str, task: int) -> dict:
        ctx = CallContext(agent_id=agent, purpose=f"loadtest.{alias}", skill_id="LOADTEST", skill_ref="LOADTEST@0",
                          task_id=f"LT-{task}", trace_id=f"loadtest-{task}")
        t0 = time.monotonic()
        try:
            res = llm_client.client().create(
                ctx, alias=alias, system="load test", max_tokens=256,
                messages=[{"role": "user", "content": f"[[mock:delay_ms={latency_ms}]] task {task}"}])
            return {"agent": agent, "alias": alias, "ok": True, "s": time.monotonic() - t0, "retries": res.retries}
        except GatewayError as exc:
            return {"agent": agent, "alias": alias, "ok": False, "s": time.monotonic() - t0, "category": exc.category,
                    "retries": exc.retries}

    def task(i: int) -> dict:
        agent = "AG-02" if i % 2 == 0 else "AG-04"
        t0 = time.monotonic()
        a = call(agent, "fast-model", i)
        b = call(agent, "standard-model", i) if a["ok"] else None
        with lock:
            calls.extend(x for x in (a, b) if x)
        return {"agent": agent, "ok": a["ok"] and bool(b and b["ok"]), "s": time.monotonic() - t0}

    th = threading.Thread(target=sampler, daemon=True)
    th.start()
    t0 = time.monotonic()
    with ThreadPoolExecutor(max_workers=n_tasks) as pool:  # every task starts at once: the worst case burst
        tasks = list(pool.map(task, range(n_tasks)))
    wall = time.monotonic() - t0
    stop.set()
    th.join()

    lat = sorted(c["s"] for c in calls if c["ok"])
    tl = sorted(t["s"] for t in tasks)

    def pct(xs, p):
        return round(xs[min(len(xs) - 1, int(p * len(xs)))], 2) if xs else None

    return {
        "tasks": n_tasks, "wall_s": round(wall, 2), "tasks_ok": sum(t["ok"] for t in tasks),
        "calls": len(calls), "calls_ok": len(lat), "calls_per_min": round(len(calls) / wall * 60, 1),
        "call_p50_s": pct(lat, 0.50), "call_p95_s": pct(lat, 0.95), "call_max_s": pct(lat, 1.0),
        "task_p50_s": pct(tl, 0.50), "task_p95_s": pct(tl, 0.95),
        "retries": sum(c.get("retries", 0) for c in calls),
        "errors": dict(Counter(c["category"] for c in calls if not c["ok"])),
        "peak_in_flight": dict(peak),
        "ok_by_agent": dict(Counter(t["agent"] for t in tasks if t["ok"])),
        "mean_call_s": round(statistics.mean(lat), 2) if lat else None,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base-url", default="http://127.0.0.1:4400")
    ap.add_argument("--mock-url", default="http://127.0.0.1:4480")
    ap.add_argument("--sales-key", default=os.environ.get("LITELLM_SALES_API_KEY", "sk-test-sales-11111111111111111111111111111"))
    ap.add_argument("--procurement-key", default=os.environ.get("LITELLM_PROCUREMENT_API_KEY", "sk-test-proc-222222222222222222222222222222"))
    ap.add_argument("--levels", default="10,25,50,100")
    ap.add_argument("--latency-ms", type=int, default=800, help="mock upstream latency per call")
    ap.add_argument("--per-agent", type=int, default=4, help="LLM_MAX_CONCURRENCY_PER_AGENT (per process)")
    ap.add_argument("--max-retries", type=int, default=2)
    ap.add_argument("--pause-s", type=float, default=65, help="pause between levels so per-minute windows reset")
    ap.add_argument("--json", help="write results to this file")
    ap.add_argument("--i-know-this-spends-money", action="store_true")
    args = ap.parse_args()

    import httpx

    try:
        httpx.post(f"{args.mock_url}/__mock/reset", timeout=3).raise_for_status()
    except Exception:  # noqa: BLE001
        if not args.i_know_this_spends_money:
            print("refusing: the mock upstream is not reachable, so this could be a real (billable) provider")
            return 2
    configure(args.base_url, args.sales_key, args.procurement_key, args.per_agent, args.max_retries)
    results = []
    levels = [int(x) for x in args.levels.split(",")]
    for i, n in enumerate(levels):
        r = run_level(n, args.latency_ms)
        results.append(r)
        print(json.dumps(r), flush=True)
        if i < len(levels) - 1:
            time.sleep(args.pause_s)
    out = {"latency_ms": args.latency_ms, "per_agent": args.per_agent, "max_retries": args.max_retries,
           "processes": 1, "results": results}
    if args.json:
        Path(args.json).write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
