"""AUTHORISED live smoke test: the real Anthropic API through the gateway. SPENDS (very few) tokens.

Runs only when ALL of these are set, so it can never run by accident in CI or a normal `pytest`:
    LITELLM_LIVE_SMOKE=I_APPROVE_SPEND        explicit, per run
    LITELLM_TEST_BASE_URL=http://...:4000     a gateway whose ANTHROPIC_API_KEY is real
    LITELLM_LIVE_DEV_KEY=sk-dev-...           the dev-test virtual key (fast/standard only, $1/day, 1 in flight)

Cost: two fast-model calls with max_tokens <= 64 (well under USD 0.01). It does not touch reasoning-model.
"""
from __future__ import annotations

import json
import os

import pytest
from pydantic import SecretStr

GW = os.environ.get("LITELLM_TEST_BASE_URL", "")
DEV = os.environ.get("LITELLM_LIVE_DEV_KEY", "")
APPROVED = os.environ.get("LITELLM_LIVE_SMOKE") == "I_APPROVE_SPEND"

pytestmark = pytest.mark.skipif(not (GW and DEV and APPROVED),
                                reason="live smoke needs LITELLM_LIVE_SMOKE=I_APPROVE_SPEND, LITELLM_TEST_BASE_URL, LITELLM_LIVE_DEV_KEY")


@pytest.fixture()
def live(monkeypatch):
    from app.core.config import get_settings
    from app.platform import llm_client

    s = get_settings()
    for k, v in {"llm_mode": "gateway", "litellm_base_url": GW, "litellm_dev_api_key": SecretStr(DEV),
                 "llm_max_retries": 1, "llm_request_timeout_seconds": 60.0}.items():
        monkeypatch.setattr(s, k, v)
    monkeypatch.setattr(llm_client, "_client", None)
    return s


def _ctx():
    from app.platform.llm_client import CallContext

    return CallContext(agent_id="DEV", purpose="live.smoke", skill_id="LIVE", skill_ref="LIVE@0", trace_id="live-smoke")


def test_live_fast_model_structured_output(live):
    from app.platform.llm_client import client, use_identity

    schema = {"type": "json_schema", "schema": {"type": "object", "additionalProperties": False, "required": ["label"],
                                                "properties": {"label": {"type": "string", "enum": ["rfq", "other"]}}}}
    with use_identity("dev"):
        res = client().create(_ctx(), alias="fast-model", system="Classify the email.", max_tokens=64,
                              messages=[{"role": "user", "content": "Please quote 100 pcs of part BRK-100."}],
                              output_format=schema)
    assert json.loads(res.text)["label"] in {"rfq", "other"}
    assert res.model.startswith("claude-") and res.input_tokens > 0 and res.call_id


def test_live_dev_key_cannot_use_reasoning_model(live):
    from app.platform.llm_client import GatewayError, client, use_identity

    with use_identity("dev"), pytest.raises(GatewayError) as ei:  # refused by the gateway: no tokens spent
        client().create(_ctx(), alias="reasoning-model", system="x", max_tokens=16, messages=[{"role": "user", "content": "x"}])
    assert ei.value.category == "model_not_allowed"
