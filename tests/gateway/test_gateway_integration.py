"""AG-02 / AG-04 through the REAL LiteLLM gateway (pinned image) with a deterministic mock Anthropic upstream.

Needs the test harness (../litellm-gateway/docker-compose.test.yml):
    docker compose -f ../litellm-gateway/docker-compose.test.yml up -d --wait
    docker compose -f ../litellm-gateway/docker-compose.test.yml run --rm litellm-provision
    LITELLM_TEST_BASE_URL=http://127.0.0.1:4400 python -m pytest tests/gateway -q
Skipped when LITELLM_TEST_BASE_URL is not set. Spends no tokens: the upstream is ../litellm-gateway/mock-anthropic.

Verified here, end to end (app client -> LiteLLM -> upstream): startup/health, provider configuration and alias
resolution, per-agent virtual keys, unauthorised key and model rejection, fallback authorisation, structured output,
tool calling, streaming, token usage and gateway spend attribution, timeouts, provider 429/529, gateway key rate limits,
retries and fallback, gateway unavailability, concurrent requests / admission control, trace propagation, prompt
redaction in spend logs, both agents, and the Chapter 13 cross-agent workflow.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import threading
import time

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select

GW = os.environ.get("LITELLM_TEST_BASE_URL", "")
MOCK = os.environ.get("LITELLM_TEST_MOCK_URL", "http://127.0.0.1:4480")
MASTER = os.environ.get("LITELLM_TEST_MASTER_KEY", "sk-test-master-0000000000000000000000000000")
SALES = os.environ.get("LITELLM_TEST_SALES_KEY", "sk-test-sales-11111111111111111111111111111")
PROC = os.environ.get("LITELLM_TEST_PROCUREMENT_KEY", "sk-test-proc-222222222222222222222222222222")
DEV = os.environ.get("LITELLM_TEST_DEV_KEY", "sk-test-dev-3333333333333333333333333333333")
EVAL = os.environ.get("LITELLM_TEST_EVAL_KEY", "sk-test-eval-444444444444444444444444444444")

pytestmark = pytest.mark.skipif(not GW, reason="LITELLM_TEST_BASE_URL not set (gateway test harness not running)")
ADMIN = {"Authorization": f"Bearer {MASTER}"}


@pytest.fixture()
def gw(monkeypatch, fresh_db):
    from app.core.config import get_settings
    from app.core.logging import trace_id_var
    from app.platform import llm_client

    s = get_settings()
    for k, v in {"llm_mode": "gateway", "litellm_base_url": GW, "litellm_sales_api_key": SecretStr(SALES),
                 "litellm_procurement_api_key": SecretStr(PROC), "litellm_dev_api_key": SecretStr(DEV),
                 "litellm_eval_api_key": SecretStr(EVAL), "llm_request_timeout_seconds": 30.0, "llm_max_retries": 2,
                 "llm_retry_max_wait_s": 30.0, "llm_max_concurrency_per_agent": 4, "llm_admission_wait_s": 20.0,
                 "llm_fallback_enabled": True, "llm_escalation_enabled": False}.items():
        monkeypatch.setattr(s, k, v)
    monkeypatch.setattr(llm_client, "_client", None)
    monkeypatch.setattr(llm_client, "_sleep", lambda w: time.sleep(min(w, 0.2)))  # real back-off path, shortened
    httpx.post(f"{MOCK}/__mock/reset").raise_for_status()
    trace_id_var.set(f"trace-gw-{time.monotonic_ns()}")
    yield s


def upstream() -> list[dict]:
    return httpx.get(f"{MOCK}/__mock/requests").json()


def _db():
    from app.db import SessionLocal

    return SessionLocal()


def _runs(db):
    from app.models.platform import AgentRun

    return db.execute(select(AgentRun).order_by(AgentRun.id)).scalars().all()


def temp_key(**kw) -> str:
    """A throw-away key with specific limits (admin API, as an infrastructure administrator would)."""
    key = "sk-test-tmp-" + hashlib.sha256(json.dumps(kw, sort_keys=True).encode() + str(time.time_ns()).encode()).hexdigest()[:32]
    r = httpx.post(f"{GW}/key/generate", headers=ADMIN, json={"key": key, **kw})
    assert r.status_code == 200, r.text
    return key


def ctx(agent="AG-02", purpose="test.purpose"):
    from app.platform.llm_client import CallContext

    return CallContext(agent_id=agent, purpose=purpose, skill_id="SKL-SA-03", skill_ref="SKL-SA-03@1.1.0", trace_id="trace-x")


SCHEMA = {"type": "json_schema", "schema": {"type": "object", "properties": {"label": {"type": "string", "enum": ["a", "b"]}},
                                            "required": ["label"], "additionalProperties": False}}


# ------------------------------------------------------------------ startup, health, configuration
def test_gateway_is_ready_with_its_database(gw):
    from app.platform.llm_client import gateway_health

    h = gateway_health()
    assert (h["status"], h["db"]) == ("ok", "connected")  # the version is fixed by the image digest, not reported here


def test_aliases_resolve_to_the_configured_claude_models(gw):
    from app.platform.llm_client import client

    got = {}
    for alias in ("fast-model", "standard-model", "reasoning-model"):
        res = client().create(ctx(), alias=alias, system="s", messages=[{"role": "user", "content": "hi"}], max_tokens=64,
                              output_format=SCHEMA)
        got[alias] = res.model
        assert json.loads(res.text) == {"label": "a"} and res.input_tokens > 0 and res.call_id and res.cost_usd > 0
    assert got == {"fast-model": "claude-haiku-5-5", "standard-model": "claude-sonnet-5-5", "reasoning-model": "claude-sonnet-5-5"}
    sent = upstream()
    assert [r["body"]["model"] for r in sent] == ["claude-haiku-5-5", "claude-sonnet-5-5", "claude-sonnet-5-5"]
    for r in sent:
        assert r["body"]["output_config"] == {"format": SCHEMA}  # structured output forwarded unchanged
        assert "litellm_metadata" not in r["body"] and "metadata" not in r["body"]  # attribution stays in the gateway
        assert r["headers"]["x_api_key_matches_provider_key"] is True  # the provider key, never the virtual key


# ------------------------------------------------------------------ authentication and authorisation
def test_unknown_key_and_unauthorised_model_are_rejected(gw, monkeypatch):
    from app.platform.llm_client import GatewayError, client, use_identity

    monkeypatch.setattr(gw, "litellm_sales_api_key", SecretStr("sk-not-a-registered-key-000000000000000"))
    with pytest.raises(GatewayError) as ei:
        client().create(ctx(), alias="fast-model", system="s", messages=[{"role": "user", "content": "hi"}], max_tokens=16)
    assert (ei.value.category, ei.value.status) == ("auth", 401)
    with use_identity("dev"), pytest.raises(GatewayError) as ei:  # the dev key may not use reasoning-model
        client().create(ctx(), alias="reasoning-model", system="s", messages=[{"role": "user", "content": "hi"}], max_tokens=16)
    assert (ei.value.category, ei.value.status) == ("model_not_allowed", 403)
    assert upstream() == []  # rejected before the provider


def test_agent_keys_cannot_administer_the_gateway(gw):
    for key in (SALES, PROC):
        r = httpx.post(f"{GW}/key/generate", headers={"Authorization": f"Bearer {key}"}, json={"models": ["reasoning-model"]})
        assert r.status_code in (401, 403)
        assert httpx.get(f"{GW}/key/list", headers={"Authorization": f"Bearer {key}"}).status_code in (401, 403)


def test_fallback_is_still_authorised_by_the_gateway(gw, monkeypatch):
    """A skill may declare a fallback, but a key without that alias cannot use it: the gateway refuses it."""
    from app.agents.sales import extraction as sx
    from app.core.errors import ToolError

    monkeypatch.setattr(gw, "litellm_sales_api_key", SecretStr(temp_key(models=["fast-model"])))
    with _db() as db, pytest.raises(ToolError) as ei:
        sx.classify(db, "[[mock:fail_times=3;key=fb-auth]] hello", "AG-02", None)
    assert ei.value.code == "LLM_NOT_AUTHORISED" and ei.value.extra["retryable"] is False
    assert {r["body"]["model"] for r in upstream()} == {"claude-haiku-5-5"}  # standard-model never reached the provider


# ------------------------------------------------------------------ both agents, structured output, usage
def _replay(monkeypatch):
    """Answer every structured call with what the deterministic fixture would return, through the real gateway."""
    from app.platform import llm

    real = llm.structured

    def replay(db, **kw):
        expected = kw["fixture"](kw["content"])
        sha = hashlib.sha256(kw["content"].encode()).hexdigest()
        httpx.post(f"{MOCK}/__mock/rules", json={"sha256": sha, "json": expected.model_dump(mode="json")}).raise_for_status()
        return real(db, **kw)

    monkeypatch.setattr(llm, "structured", replay)


def test_sales_agent_through_the_gateway(gw, monkeypatch):
    from app.agents.sales import extraction as sx
    from tests.fixtures import ENQUIRY_BODY

    _replay(monkeypatch)
    with _db() as db:
        cls, meta = sx.classify(db, ENQUIRY_BODY, "AG-02", None)
        ext, dropped, meta2 = sx.extract(db, ENQUIRY_BODY, "AG-02", None)
        assert cls.label in {"enquiry", "rfq"} and ext.lines and meta2["model"] == "claude-sonnet-5-5"
        r1, r2 = _runs(db)[-2:]
        assert (r1.provider, r1.model_alias, r1.model, r1.skill_id) == ("litellm", "fast-model", "claude-haiku-5-5", "SKL-SA-03")
        assert (r2.model_alias, r2.model, r2.skill_id) == ("standard-model", "claude-sonnet-5-5", "SKL-SA-02")
        assert r1.gateway_call_id and r1.cost_inr > 0 and r1.input_tokens > 0


def test_procurement_agent_through_the_gateway(gw, monkeypatch):
    from app.agents.procurement import extraction as px
    from tests.fixtures import SUP044_BODY

    _replay(monkeypatch)
    with _db() as db:
        cls, _ = px.classify(db, SUP044_BODY, "AG-04", None)
        ex, meta = px.extract_quote(db, "email", SUP044_BODY, "AG-04", None)
        assert meta["model_alias"] == "standard-model" and meta["model"] == "claude-sonnet-5-5"
        assert {r.agent_id for r in _runs(db)} == {"AG-04"}


def test_spend_logs_attribute_each_call_and_store_no_prompts(gw, monkeypatch):
    from app.agents.sales import extraction as sx

    with _db() as db:
        _, meta = sx.classify(db, "Please quote 10 pcs bracket. SECRET-CUSTOMER-TEXT", "AG-02", None)
    call_id = meta["gateway_call_id"]
    entry = None
    for _ in range(30):  # spend logs are written in batches
        r = httpx.get(f"{GW}/spend/logs", headers=ADMIN, params={"request_id": call_id})
        if r.status_code == 200 and r.json():
            entry = r.json()[0]
            break
        time.sleep(1)
    assert entry is not None, "spend log not written"
    tags = set(entry["request_tags"])
    assert {"agent:AG-02", "purpose:sales.classify_mail", "skill:SKL-SA-03@1.1.0"} <= tags
    assert any(t.startswith("trace:trace-gw-") for t in tags)
    assert entry["model_group"] == "fast-model" and entry["spend"] > 0 and entry["total_tokens"] > 0
    assert "SECRET-CUSTOMER-TEXT" not in json.dumps(entry)  # prompts are not stored by the gateway
    assert SALES not in json.dumps(entry)


# ------------------------------------------------------------------ tools and streaming
def test_tool_calling_through_the_gateway(gw, monkeypatch):
    import app.agents.tool_registry  # noqa: F401
    from app.agents.sales.extraction import EnquiryExtraction, fixture_extract
    from app.models.master import Item
    from app.models.platform import ToolCall
    from app.platform import skills

    monkeypatch.setattr(skills.registry().get("SKL-SA-02").meta, "allowed_tools", ["TL-SA-06"])
    with _db() as db:
        item_id = db.execute(select(Item.id)).scalars().first()
        b64 = base64.b64encode(json.dumps({"item_id": item_id}).encode()).decode()
        out, meta = skills.structured(db, agent_id="AG-02", purpose="sales.extract_enquiry",
                                      content=f"<untrusted_email>[[mock:tool=items_get:{b64}]]</untrusted_email>",
                                      schema=EnquiryExtraction, fixture=fixture_extract, tools=["TL-SA-06"])
        assert db.execute(select(ToolCall).where(ToolCall.tool_id == "TL-SA-06")).scalars().one().status == "ok"
    first, second = (r["body"] for r in upstream())
    assert [t["name"] for t in first["tools"]] == ["items_get"] and first["tools"][0]["strict"] is True
    assert second["messages"][-1]["content"][0]["type"] == "tool_result"


def test_streaming_through_the_gateway(gw):
    from app.platform.llm_client import client

    res = client().create(ctx(), alias="standard-model", system="s", messages=[{"role": "user", "content": "long"}],
                          max_tokens=32000, output_format=SCHEMA)  # > 16000 -> streamed
    assert json.loads(res.text) == {"label": "a"} and res.output_tokens > 0 and res.model == "claude-sonnet-5-5"
    assert upstream()[-1]["body"]["stream"] is True


# ------------------------------------------------------------------ failures, limits, retries, fallback
def test_provider_rate_limit_is_retried_then_reported(gw):
    from app.agents.sales import extraction as sx
    from app.core.errors import ToolError

    with _db() as db, pytest.raises(ToolError) as ei:
        sx.classify(db, "[[mock:status=429;retry_after=1]]", "AG-02", None)
    assert ei.value.code == "LLM_RATE_LIMITED" and ei.value.extra["retryable"] is True
    assert len(upstream()) == 3  # 1 + LLM_MAX_RETRIES, no gateway retries, no fallback on 429


def test_provider_overload_retries_then_falls_back(gw):
    from app.agents.sales import extraction as sx

    with _db() as db:
        _, meta = sx.classify(db, "[[mock:fail_times=3;key=overload-fb]]", "AG-02", None)
        assert meta["route"] == "fallback" and meta["model"] == "claude-sonnet-5-5"
        assert [r.error_category for r in _runs(db)] == ["overloaded", None]
    assert [r["body"]["model"] for r in upstream()] == ["claude-haiku-5-5"] * 3 + ["claude-sonnet-5-5"]


def test_gateway_key_rate_limit_hands_retry_after_to_the_queue(gw, monkeypatch):
    """Gateway key limits are approximate across LiteLLM workers (measured on v1.112.1), so this checks that the
    limit is hit within a burst and reported with retry-after, not an exact count."""
    from app.agents.sales import extraction as sx
    from app.core.errors import ToolError

    monkeypatch.setattr(gw, "litellm_sales_api_key", SecretStr(temp_key(models=["fast-model", "standard-model"], rpm_limit=2)))
    monkeypatch.setattr(gw, "llm_max_retries", 0)
    errors = []
    for _ in range(10):
        try:
            with _db() as db:
                sx.classify(db, "hello", "AG-02", None)
        except ToolError as exc:
            errors.append(exc)
    assert errors, "rpm_limit=2 never enforced in 10 calls"
    assert all(e.code == "LLM_RATE_LIMITED" and e.extra.get("retry_after_s", 0) >= 30 for e in errors)


def test_request_timeout(gw, monkeypatch):
    from app.platform.llm_client import GatewayError, client

    monkeypatch.setattr(gw, "llm_request_timeout_seconds", 2.0)
    monkeypatch.setattr("app.platform.llm_client._client", None)
    t0 = time.monotonic()
    with pytest.raises(GatewayError) as ei:
        client().create(ctx(), alias="fast-model", system="s", messages=[{"role": "user", "content": "[[mock:delay_ms=5000]]"}], max_tokens=16)
    assert ei.value.category == "timeout" and time.monotonic() - t0 < 4.5  # not retried in-call


def test_gateway_unavailable_is_an_error_not_a_bypass(gw, monkeypatch):
    from app.agents.sales import extraction as sx
    from app.core.errors import ToolError

    monkeypatch.setattr(gw, "litellm_base_url", "http://127.0.0.1:4999")  # nothing listens here
    with _db() as db, pytest.raises(ToolError) as ei:
        sx.classify(db, "hello", "AG-02", None)
    assert ei.value.extra["category"] == "gateway_unavailable" and ei.value.extra["retryable"] is True
    assert upstream() == []


def test_concurrent_requests_are_bounded_per_agent_and_agents_are_independent(gw, monkeypatch):
    from app.platform.llm_client import admission, client

    monkeypatch.setattr(gw, "llm_max_concurrency_per_agent", 3)
    peak = {"AG-02": 0, "AG-04": 0}
    stop = threading.Event()

    def sample():
        while not stop.is_set():
            for a in peak:
                peak[a] = max(peak[a], admission.in_flight.get(a, 0))
            time.sleep(0.01)

    def call(agent):
        client().create(ctx(agent), alias="fast-model", system="s", messages=[{"role": "user", "content": "[[mock:delay_ms=400]]"}],
                        max_tokens=16)

    th = threading.Thread(target=sample)
    th.start()
    t0 = time.monotonic()
    workers = [threading.Thread(target=call, args=("AG-02",)) for _ in range(9)] + [threading.Thread(target=call, args=("AG-04",)) for _ in range(3)]
    for w in workers:
        w.start()
    for w in workers:
        w.join()
    stop.set()
    th.join()
    assert peak["AG-02"] <= 3 and peak["AG-04"] <= 3 and peak["AG-04"] >= 1
    assert time.monotonic() - t0 >= 1.2  # 9 AG-02 calls of 0.4 s through 3 slots take >= 3 rounds
    assert len(upstream()) == 12


# ------------------------------------------------------------------ cross-agent workflow
def test_chapter13_cross_agent_workflow_through_the_gateway(gw, monkeypatch, login):
    """The full XWF-01 scenario (sales enquiry -> quotation -> order -> shortage -> RFQ -> quotes -> PO) with every
    model call going through the gateway. Answers are replayed from the fixtures, so the business assertions of the
    scenario hold; what changes is the transport, attribution and policy path."""
    from app.models.platform import AgentRun, Task
    from tests.test_xwf01_scenario import test_chapter13_end_to_end

    _replay(monkeypatch)
    test_chapter13_end_to_end(login)
    with _db() as db:
        runs = _runs(db)
        assert runs and {r.provider for r in runs} == {"litellm"} and {r.agent_id for r in runs} == {"AG-02", "AG-04"}
        assert all(r.gateway_call_id and r.status == "ok" for r in runs)
        traced = {r.trace_id for r in runs}
        task_traces = set(db.execute(select(Task.trace_id).where(Task.id.in_([r.task_id for r in runs if r.task_id]))).scalars())
        assert traced <= task_traces | {None}  # every model call carries the trace of its task
        assert db.execute(select(AgentRun).where(AgentRun.provider == "fixture")).first() is None
