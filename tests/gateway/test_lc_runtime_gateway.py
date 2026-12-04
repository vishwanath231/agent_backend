"""Phase 1 (langchain-langgraph-assessment.md §5): explicit ProviderStrategy and the built-in refusal / call-limit
middleware, verified through the REAL LiteLLM gateway (harness, guardrails on, mock upstream, 0 tokens) for every
configured model alias, on both runtimes.
"""
from __future__ import annotations

import pytest

from tests.gateway.test_gateway_integration import GW, _db, _runs, gw, upstream  # noqa: F401 - gw is a fixture

pytestmark = pytest.mark.skipif(not GW, reason="LITELLM_TEST_BASE_URL not set (gateway test harness not running)")
ALIASES = ["fast-model", "standard-model", "reasoning-model"]


def _structured(alias: str, content: str = "<untrusted_email>\nPlease quote 50 pcs bearing 6205-2RS\n</untrusted_email>"):
    from app.agents.sales.extraction import Classification, fixture_classify
    from app.platform import llm, model_routing

    route = model_routing.Route(skill_id="SKL-SA-03", preferred=alias, allowed=(alias,))
    with _db() as db:
        out, meta = llm.structured(db, purpose="sales.classify_mail", instructions="Classify the e-mail.", content=content,
                                   schema=Classification, fixture=fixture_classify, agent_id="AG-02", route=route)
        return out, meta, _runs(db)[-1]


@pytest.mark.parametrize("alias", ALIASES)
def test_every_alias_gets_the_same_request_on_both_runtimes(gw, monkeypatch, alias):  # noqa: F811
    import anthropic
    import httpx

    from app.agents.sales.extraction import Classification
    from tests.gateway.test_gateway_integration import MOCK

    bodies = {}
    for rt in ("sdk", "langchain"):
        monkeypatch.setattr(gw, "llm_runtime", rt)
        httpx.post(f"{MOCK}/__mock/reset").raise_for_status()
        out, meta, run = _structured(alias)
        sent = upstream()
        assert len(sent) == 1, rt
        bodies[rt] = sent[0]["body"]
        assert isinstance(out, Classification) and meta["model_alias"] == alias
        assert run.status == "ok" and run.gateway_call_id  # call id from the real gateway's headers (public hook)
    a, b = bodies["sdk"], bodies["langchain"]
    assert a["output_config"] == b["output_config"] == {"format": {"type": "json_schema", "schema": anthropic.transform_schema(Classification)}}
    for k in ("model", "max_tokens", "system", "messages", "tools", "tool_choice"):
        assert a.get(k) == b.get(k), (alias, k)


@pytest.mark.parametrize("directive,code,detail", [
    ("[[mock:refusal]]", "LLM_REFUSED", "declined"),
    ("[[mock:max_tokens]]", "SCHEMA_INVALID", "cut off"),
    ("[[mock:invalid_json]]", "SCHEMA_INVALID", "schema validation"),
])
def test_refusal_cutoff_and_invalid_output_map_to_the_same_codes(gw, monkeypatch, directive, code, detail):  # noqa: F811
    from app.core.errors import ToolError

    for rt in ("sdk", "langchain"):
        monkeypatch.setattr(gw, "llm_runtime", rt)
        with pytest.raises(ToolError) as ei:
            _structured("fast-model", f"<untrusted_email>\n{directive} hello\n</untrusted_email>")
        assert ei.value.code == code and detail in ei.value.detail, rt
        with _db() as db:
            run = _runs(db)[-1]
            assert run.input_tokens > 0 and run.gateway_call_id, rt  # the failed call is still costed and attributed
