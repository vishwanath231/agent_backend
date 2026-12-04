"""C13: the remaining Chapter 13 integrated validation (docs/implementation/chapter13-delay-revalidation-plan.md, Option A,
approved 04-Dec-2026). Expected spend USD 0.003; stop USD 0.02 (C2_STOP_USD); ceiling USD 0.05 (temporary Haiku-only key);
at most four live Haiku calls.

The unchanged Chapter 13 scenario runs with the MOCK model up to the WF-04 delay mail. From that mail on (two deliveries:
classification + ETA each), the model calls go live through the gateway. Synthetic data, test database, mail simulator.
Hard cap: a fifth live model call stops the run before it is sent. Retries, fallback and escalation are off, so one
admission = one gateway call.
"""
from __future__ import annotations

import os
from contextlib import contextmanager

import pytest
from sqlalchemy import select

MAX_LIVE_CALLS = 4
DELAY_MARKER = "furnace breakdown"


@pytest.mark.c2(id="C13", reserve_usd=0.01, allow_fixture=True)
def test_c13_chapter13_delay_step_live(login, monkeypatch):
    import tests.test_xwf01_scenario as sc
    from app.core.config import get_settings
    from app.platform import llm_client

    s = get_settings()
    monkeypatch.setattr(s, "llm_mode", "mock")  # everything before the delay mail: fixture models, 0 tokens
    monkeypatch.setattr(s, "llm_max_retries", 0)
    monkeypatch.setattr(s, "llm_fallback_enabled", False)
    monkeypatch.setattr(s, "llm_escalation_enabled", False)

    live = {"calls": 0, "switched": False}
    real_slot = llm_client.admission.slot

    @contextmanager
    def capped(agent_id, wait):  # taken once per model call on both runtimes, only in gateway mode
        live["calls"] += 1
        if live["calls"] > MAX_LIVE_CALLS:
            pytest.exit(f"C13 STOP: a live model call beyond the approved {MAX_LIVE_CALLS} was requested", returncode=3)
        with real_slot(agent_id, wait):
            yield

    monkeypatch.setattr(llm_client.admission, "slot", capped)
    real_send = sc.send_mail

    def send(sess, mailbox, frm, subject, body, *a, **k):
        if DELAY_MARKER in body and not live["switched"]:
            monkeypatch.setattr(s, "llm_mode", "gateway")
            live["switched"] = True
            print("\n[C13] delay mail: switching to live models (gateway)")
        return real_send(sess, mailbox, frm, subject, body, *a, **k)

    monkeypatch.setattr(sc, "send_mail", send)
    if os.environ.get("C13_REPLAY_MOCK") == "1":  # offline rehearsal only: harness gateway + mock upstream, 0 tokens
        assert "127.0.0.1:4400" in os.environ.get("C2_GATEWAY", ""), "C13_REPLAY_MOCK is for the test harness gateway only"
        from tests.gateway.test_gateway_integration import _replay

        _replay(monkeypatch)
    sc.test_chapter13_end_to_end(login)  # all of the scenario's own WF-04 assertions run here

    from app.db import SessionLocal
    from app.models.platform import AgentRun, Execution, MailMessage

    assert live["switched"], "the delay mail was never sent"
    with SessionLocal() as db:
        runs = db.execute(select(AgentRun).order_by(AgentRun.id)).scalars().all()
        gw_runs = [r for r in runs if r.provider == "litellm"]
        sent = db.execute(select(MailMessage).where(MailMessage.direction == "out")).scalars().all()
        execs = db.execute(select(Execution)).scalars().all()
    assert 1 <= len(gw_runs) <= MAX_LIVE_CALLS and live["calls"] == len(gw_runs)
    assert {r.purpose for r in gw_runs} <= {"procurement.classify_mail", "procurement.extract_eta"}
    assert {"procurement.classify_mail", "procurement.extract_eta"} <= {r.purpose for r in gw_runs}
    assert all(r.status == "ok" and r.model == "claude-haiku-5-5" and r.gateway_call_id and r.step_id for r in gw_runs)
    assert all(r.provider == "fixture" for r in runs if r not in gw_runs)  # nothing else reached a model
    assert sent and all(m.provider_message_id.startswith("<sim-") for m in sent)
    assert all(e.target_mode == "simulator" for e in execs)
    print(f"[C13] live calls={len(gw_runs)} " + ", ".join(f"{r.purpose}:{r.model}:{r.input_tokens}/{r.output_tokens}:"
                                                          f"INR {r.cost_inr}" for r in gw_runs))
