"""C2 live validation harness (docs/implementation/c2-live-validation-plan.md). SPENDS TOKENS: runs only when ALL of
    LITELLM_LIVE_SMOKE=I_APPROVE_SPEND   explicit approval, per run
    C2_GATEWAY=http://127.0.0.1:4000     the local gateway (Foundry upstream, guardrails on)
    C2_KEY=sk-c2-...                     the temporary restricted key (USD 2.00 ceiling at the gateway)
are set. Uses the TEST database (emptied per test by tests/conftest.py) and the mail simulator only.

Financial controls (approved 04-Dec-2026): mandatory stop at USD 1.00 (this guard), absolute ceiling USD 2.00 (the
key's max_budget at the gateway). Before each test: spend so far + the test's worst-case reserve + a margin for usage
reported late must stay under USD 1.00, else the run stops. Spend so far = the app's own per-call cost records (gateway
`x-litellm-response-cost`, else the conservative price table), collected after every test.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest
from pydantic import SecretStr

GW = os.environ.get("C2_GATEWAY", "")
KEY = os.environ.get("C2_KEY", "")
APPROVED = os.environ.get("LITELLM_LIVE_SMOKE") == "I_APPROVE_SPEND"
LIVE = bool(GW and KEY and APPROVED)
STOP_USD = float(os.environ.get("C2_STOP_USD", "1.00"))         # mandatory stop-and-review threshold (C2 1.00, C2-R1 0.15)
LATE_MARGIN_USD = float(os.environ.get("C2_LATE_MARGIN_USD", "0.05"))  # usage not yet reported (in-flight / delayed)
USD_INR = 84.0
EVIDENCE = Path(os.environ.get("C2_EVIDENCE", "c2-evidence.jsonl"))


class Ledger:
    # every call of the whole C2 run, across pytest invocations: loaded from the evidence file, so the stop threshold
    # applies to the cumulative spend, not just to this process
    calls: list[dict] = ([json.loads(x) for x in EVIDENCE.read_text(encoding="utf-8").splitlines() if x.strip()]
                         if EVIDENCE.exists() else [])
    sonnet_missing: bool = False

    @classmethod
    def spent_usd(cls) -> float:
        return round(sum(c["cost_usd"] for c in cls.calls), 6)


def pytest_collection_modifyitems(config, items):
    if LIVE:
        return
    skip = pytest.mark.skip(reason="C2 live validation needs LITELLM_LIVE_SMOKE=I_APPROVE_SPEND, C2_GATEWAY and C2_KEY")
    for it in items:
        if "tests/live" in str(it.fspath).replace("\\", "/"):
            it.add_marker(skip)


def pytest_configure(config):
    config.addinivalue_line("markers", "c2(id, reserve_usd, allow_fixture): C2 test block id, its worst-case spend reserve, "
                                       "and whether mock-served (fixture) steps are expected in the same test (C13)")


@pytest.fixture(autouse=True)
def live_settings(request, monkeypatch, fresh_db):
    """Gateway mode against the real local gateway, with the C2 key as both agent keys; bounded retries and budget."""
    if not LIVE:
        yield
        return
    from app.core.config import get_settings
    from app.platform import llm_client

    m = request.node.get_closest_marker("c2")
    cid, reserve = (m.kwargs.get("id", "?"), float(m.kwargs.get("reserve_usd", 0.0))) if m else ("?", 0.0)
    allow_fixture = bool(m and m.kwargs.get("allow_fixture"))
    before = Ledger.spent_usd()
    if before + reserve + LATE_MARGIN_USD > STOP_USD:
        pytest.exit(f"C2 STOP before {cid}: spent USD {before:.4f} + reserve {reserve:.2f} + margin {LATE_MARGIN_USD} "
                    f"would pass the USD {STOP_USD:.2f} stop threshold", returncode=3)
    s = get_settings()
    for k, v in {"llm_mode": "gateway", "litellm_base_url": GW, "litellm_sales_api_key": SecretStr(KEY),
                 "litellm_procurement_api_key": SecretStr(KEY), "litellm_eval_api_key": SecretStr(""),
                 "litellm_dev_api_key": SecretStr(""), "llm_max_retries": 1, "llm_request_timeout_seconds": 120.0,  # production value
                 "llm_daily_budget_inr": 170.0, "usd_inr_rate": USD_INR, "llm_escalation_enabled": False,
                 "llm_fallback_enabled": True, "llm_runtime": os.environ.get("C2_RUNTIME", "langchain")}.items():
        monkeypatch.setattr(s, k, v)
    assert s.mail_mode == "simulator" and not s.allow_external_send, "C2 must run on the mail simulator only"
    monkeypatch.setattr(llm_client, "_client", None)
    t0 = time.time()
    yield
    rows = _collect(cid, request.node.name)
    for r in rows:
        if allow_fixture and r["provider"] == "fixture":
            continue  # C13: steps before the delay mail are served by the mock on purpose (0 tokens)
        assert r["provider"] == "litellm", f"{cid}: a call bypassed the gateway"
        if r["input_tokens"]:
            assert r["gateway_call_id"], f"{cid}: billed call without a gateway call id"
    spent = Ledger.spent_usd()
    print(f"\n[C2] {cid} {request.node.name}: calls={len(rows)} spend=USD {spent - before:.5f} total=USD {spent:.5f} "
          f"({time.time() - t0:.0f}s)")
    if spent + LATE_MARGIN_USD > STOP_USD:
        pytest.exit(f"C2 STOP after {cid}: total USD {spent:.4f} reached the USD {STOP_USD:.2f} threshold", returncode=3)


def _collect(cid: str, test: str) -> list[dict]:
    """agent_runs of this test (the test DB is emptied per test) -> ledger + evidence. No prompt text is read."""
    from sqlalchemy import select

    from app.db import SessionLocal
    from app.models.platform import AgentRun

    from app.platform.llm import PRICE_INR_PER_MTOK, UNKNOWN_MODEL_PRICE_INR_PER_MTOK

    out = []
    with SessionLocal() as db:
        for r in db.execute(select(AgentRun).order_by(AgentRun.id)).scalars():
            tin, tout = r.input_tokens or 0, r.output_tokens or 0
            pin, pout = PRICE_INR_PER_MTOK.get(r.model, UNKNOWN_MODEL_PRICE_INR_PER_MTOK)
            table_inr = (tin * pin + tout * pout) / 1_000_000
            # conservative: the higher of the recorded cost (gateway header if present) and the token-based table estimate,
            # so a gateway that reports 0 for an unpriced model cannot hide spend from the stop threshold
            ledger_usd = round(max(float(r.cost_inr or 0), table_inr) / USD_INR, 6)
            row = {"c2": cid, "test": test, "agent_id": r.agent_id, "purpose": r.purpose, "alias": r.model_alias, "model": r.model,
                   "route": r.route, "status": r.status, "error_category": r.error_category, "input_tokens": tin,
                   "output_tokens": tout, "cost_inr_recorded": float(r.cost_inr or 0), "cost_inr_table": round(table_inr, 6),
                   "cost_usd": ledger_usd, "gateway_call_id": r.gateway_call_id,
                   "latency_ms": r.latency_ms, "retries": r.retries, "provider": r.provider, "step_id": r.step_id,
                   "task_id": r.task_id, "cost_inr": float(r.cost_inr or 0),
                   "runtime": os.environ.get("C2_RUNTIME", "langchain")}
            out.append(row)
    Ledger.calls.extend(out)
    with EVIDENCE.open("a", encoding="utf-8") as f:
        for row in out:
            f.write(json.dumps(row) + "\n")
    return out
