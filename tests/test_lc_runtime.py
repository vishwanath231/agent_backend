"""LangChain model-step runtime (ADR-023; plan-langchain-guardrails.md B1-B3). Offline: the same mock transport as
tests/test_llm_gateway.py (whose 57+ tests run on both runtimes: LLM_RUNTIME=sdk|langchain).

Here, what is specific to the runtime switch: the right runtime really runs; both runtimes send byte-for-byte the same
requests; parallel tool calls; round and denial limits; tracing/telemetry refusals; mock mode never builds LangChain.
"""
from __future__ import annotations

import pytest
from sqlalchemy import select

from tests.test_llm_gateway import CLASSIFY, EXTRACT, _body, _db, _runs, _tool_use, err, gw, ok, sa02_tools  # noqa: F401


@pytest.fixture()
def runtime(monkeypatch):
    from app.core.config import get_settings

    def use(name: str):
        monkeypatch.setattr(get_settings(), "llm_runtime", name)
    return use


def _built() -> int:
    from app.platform import lc_runtime

    return lc_runtime.MODELS_BUILT


def test_langchain_runtime_really_runs_and_sdk_runtime_does_not_touch_it(gw, runtime):  # noqa: F811
    from app.agents.sales import extraction as sx

    runtime("langchain")
    before = _built()
    gw["responses"].append(ok(CLASSIFY))
    with _db() as db:
        sx.classify(db, "hello", "AG-02", None)
    assert _built() == before + 1
    runtime("sdk")
    gw["responses"].append(ok(CLASSIFY))
    with _db() as db:
        sx.classify(db, "hello", "AG-02", None)
    assert _built() == before + 1


def test_mock_mode_never_builds_langchain_objects(gw, runtime, monkeypatch):  # noqa: F811
    from app.agents.sales import extraction as sx
    from app.core.config import get_settings

    runtime("langchain")
    monkeypatch.setattr(get_settings(), "llm_mode", "mock")
    before = _built()
    with _db() as db:
        out, meta = sx.classify(db, "Please quote 50 pcs", "AG-02", None)
    assert meta["provider"] == "fixture" and _built() == before and gw["requests"] == []


def _requests_for(gw, runtime, name, responses, call):  # noqa: F811
    runtime(name)
    gw["requests"].clear()
    gw["responses"][:] = list(responses)
    with _db() as db:
        result = call(db)
    return [_body(r) for r in gw["requests"]], result


def test_both_runtimes_send_identical_requests(gw, runtime, sa02_tools):  # noqa: F811
    """Structured-output parity: same model, system, messages, max_tokens, output_config schema, tools (strict),
    tool_choice, gateway tags; the tool round trip is shaped the same way."""
    from app.agents.sales.extraction import EnquiryExtraction, fixture_extract
    from app.models.master import Item
    from app.platform import skills

    with _db() as db:
        item_id = db.execute(select(Item.id)).scalars().first()

    def call(db):
        return skills.structured(db, agent_id="AG-02", purpose="sales.extract_enquiry", content="<untrusted_email>x</untrusted_email>",
                                 schema=EnquiryExtraction, fixture=fixture_extract, tools=["TL-SA-06"])

    script = [_tool_use("items_get", {"item_id": item_id}), ok(EXTRACT, model="claude-sonnet-5-5")]
    sdk_reqs, (sdk_out, sdk_meta) = _requests_for(gw, runtime, "sdk", script, call)
    lc_reqs, (lc_out, lc_meta) = _requests_for(gw, runtime, "langchain", script, call)
    assert len(sdk_reqs) == len(lc_reqs) == 2
    for a, b in zip(sdk_reqs, lc_reqs):
        for k in ("model", "max_tokens", "system", "output_config", "tools", "tool_choice"):
            assert a.get(k) == b.get(k), k

        def fixed(r):  # MA-1: step:<uuid> is new per step and rt: names the runtime; every other tag is identical
            return [t for t in r["litellm_metadata"]["tags"] if not t.startswith(("step:", "rt:"))]
        assert fixed(a) == fixed(b)
    # MA-1: both calls of the step (tool round, answer) carry the same step id, seq 1 and 2, attempt 0, and the runtime
    for reqs, rt in ((sdk_reqs, "sdk"), (lc_reqs, "langchain")):
        tags = [dict(t.split(":", 1) for t in r["litellm_metadata"]["tags"]) for r in reqs]
        assert tags[0]["step"] == tags[1]["step"] and len(tags[0]["step"]) == 36
        assert [(t["seq"], t["att"], t["rt"]) for t in tags] == [("1", "0", rt), ("2", "0", rt)]
    assert sdk_reqs[0]["litellm_metadata"]["tags"] != lc_reqs[0]["litellm_metadata"]["tags"]  # two steps, two ids
    # the tool round: same assistant turn back, same wrapped tool_result (LangChain adds is_error=false explicitly)
    assert sdk_reqs[1]["messages"][1] == lc_reqs[1]["messages"][1]
    sdk_res, lc_res = sdk_reqs[1]["messages"][2]["content"][0], lc_reqs[1]["messages"][2]["content"][0]
    assert (sdk_res["tool_use_id"], sdk_res["content"]) == (lc_res["tool_use_id"], lc_res["content"])
    assert sdk_res.get("is_error", False) is lc_res["is_error"] is False
    assert sdk_out == lc_out
    assert {k: sdk_meta[k] for k in ("provider", "model", "model_alias", "route", "retries", "gateway_call_id")} == \
           {k: lc_meta[k] for k in ("provider", "model", "model_alias", "route", "retries", "gateway_call_id")}


def test_parallel_tool_calls_are_executed_one_by_one_and_answered_in_one_turn(gw, runtime, sa02_tools):  # noqa: F811
    from app.agents.sales.extraction import EnquiryExtraction, fixture_extract
    from app.models.master import Item
    from app.models.platform import ToolCall
    from app.platform import skills

    runtime("langchain")
    with _db() as db:
        item_id = db.execute(select(Item.id)).scalars().first()
        turn = ok("", stop="tool_use", model="claude-sonnet-5-5", content=[
            {"type": "tool_use", "id": "t1", "name": "items_get", "input": {"item_id": item_id}},
            {"type": "tool_use", "id": "t2", "name": "mail_send", "input": {}},                       # not offered
            {"type": "tool_use", "id": "t3", "name": "items_get", "input": {"item_id": item_id, "x": 1}},  # extra arg
        ])
        gw["responses"] += [turn, ok(EXTRACT, model="claude-sonnet-5-5")]
        skills.structured(db, agent_id="AG-02", purpose="sales.extract_enquiry", content="x", schema=EnquiryExtraction,
                          fixture=fixture_extract, tools=["TL-SA-06"])
        results = _body(gw["requests"][1])["messages"][-1]["content"]
        assert [r["tool_use_id"] for r in results] == ["t1", "t2", "t3"]  # ONE user turn, model's order
        assert [r["is_error"] for r in results] == [False, True, True]
        assert results[0]["content"].startswith("<untrusted_data>") and results[1]["content"] == "tool not available"
        assert "invalid arguments" in results[2]["content"]
        assert len(db.execute(select(ToolCall).where(ToolCall.tool_id == "TL-SA-06")).scalars().all()) == 1


@pytest.mark.parametrize("rt", ["sdk", "langchain"])
def test_three_denials_in_one_parallel_turn_stop_before_the_next_model_call(gw, runtime, sa02_tools, rt):  # noqa: F811
    from app.agents.sales.extraction import EnquiryExtraction, fixture_extract
    from app.core.errors import ToolError
    from app.platform import skills

    runtime(rt)
    turn = ok("", stop="tool_use", content=[{"type": "tool_use", "id": f"t{i}", "name": n, "input": {}}
                                           for i, n in enumerate(["mail_send", "erp_po_create", "shell_exec"])])
    gw["responses"] += [turn, ok(EXTRACT)]
    with _db() as db, pytest.raises(ToolError) as ei:
        skills.structured(db, agent_id="AG-02", purpose="sales.extract_enquiry", content="x", schema=EnquiryExtraction,
                          fixture=fixture_extract, tools=["TL-SA-06"])
    assert ei.value.code == "TOOL_NOT_ALLOWED" and ei.value.extra["retryable"] is False
    assert len(gw["requests"]) == 1  # the second model call never happens


@pytest.mark.parametrize("rt", ["sdk", "langchain"])
def test_at_most_four_tool_rounds(gw, runtime, sa02_tools, rt):  # noqa: F811
    from app.agents.sales.extraction import EnquiryExtraction, fixture_extract
    from app.core.errors import ToolError
    from app.models.master import Item
    from app.platform import skills

    runtime(rt)
    with _db() as db:
        item_id = db.execute(select(Item.id)).scalars().first()
        gw["responses"] += [_tool_use("items_get", {"item_id": item_id}, f"t{i}") for i in range(6)]
        with pytest.raises(ToolError) as ei:
            skills.structured(db, agent_id="AG-02", purpose="sales.extract_enquiry", content="x", schema=EnquiryExtraction,
                              fixture=fixture_extract, tools=["TL-SA-06"])
        assert ei.value.code == "SCHEMA_INVALID" and "4 tool rounds" in ei.value.detail
        assert len(gw["requests"]) == 5  # 1 + 4 rounds
        run = _runs(db)[-1]
        assert run.input_tokens == 5 * 1200 and run.status == "schema_invalid"  # every call is costed


def test_tracing_env_set_later_cannot_switch_tracing_on(gw, runtime, monkeypatch):  # noqa: F811
    """lc_runtime forces the *_TRACING_V2 variables to false when it loads; they take precedence in LangSmith."""
    from langsmith import utils

    from app.agents.sales import extraction as sx
    from app.platform import lc_runtime

    runtime("langchain")
    monkeypatch.setenv("LANGSMITH_TRACING", "true")  # (LANGCHAIN_TRACING=true makes LangChain raise; start-up refuses it)
    if hasattr(utils.get_env_var, "cache_clear"):
        utils.get_env_var.cache_clear()
    assert lc_runtime.tracing_enabled() is False
    gw["responses"].append(ok(CLASSIFY))
    with _db() as db:
        sx.classify(db, "hello", "AG-02", None)
    assert len(gw["requests"]) == 1  # only the gateway was called (the mock transport refuses any other host)


def test_tracing_enabled_in_code_is_refused_before_any_call(gw, runtime):  # noqa: F811
    from langsmith.run_helpers import tracing_context

    from app.agents.sales import extraction as sx
    from app.core.errors import ToolError

    runtime("langchain")
    with tracing_context(enabled=True), _db() as db, pytest.raises(ToolError) as ei:
        sx.classify(db, "hello", "AG-02", None)
    assert ei.value.code == "LLM_INVALID_REQUEST" and "tracing" in ei.value.detail
    assert gw["requests"] == []


@pytest.mark.parametrize("env,error", [
    ({"LLM_RUNTIME": "crewai"}, "LLM_RUNTIME must be one of"),
    ({"LANGSMITH_TRACING": "true"}, "must not enable tracing"),
    ({"LANGCHAIN_TRACING_V2": "true"}, "must not enable tracing"),
    ({"APP_ENV": "production", "LANGSMITH_API_KEY": "lsv2_x", "SECRET_KEY": "x" * 40, "SEED_DEMO_DATA": "false"},
     "must not be set in production"),
])
def test_startup_refuses_unknown_runtime_and_any_tracing(monkeypatch, env, error):
    from app.core import config

    for k, v in env.items():
        monkeypatch.setenv(k, v)
    s = config.Settings()
    with pytest.raises(RuntimeError, match=error):
        config._check_llm(s)


def test_runtime_defaults_to_langchain_and_sdk_is_selectable(monkeypatch):
    from app.core import config

    monkeypatch.delenv("LLM_RUNTIME", raising=False)
    s = config.Settings()
    config._check_llm(s)
    assert s.llm_runtime == "langchain"
    monkeypatch.setenv("LLM_RUNTIME", "SDK")
    s = config.Settings()
    config._check_llm(s)
    assert s.llm_runtime == "sdk"


def test_answers_longer_than_the_streaming_threshold_are_refused_on_langchain(gw, runtime, monkeypatch):  # noqa: F811
    from app.agents.sales import extraction as sx
    from app.core.errors import ToolError
    from app.platform import skills

    runtime("langchain")
    s = skills.registry().get("SKL-SA-03")
    monkeypatch.setattr(s.meta, "max_output_tokens", 20000)
    with _db() as db, pytest.raises(ToolError) as ei:
        sx.classify(db, "hello", "AG-02", None)
    assert ei.value.code == "LLM_INVALID_REQUEST" and "LLM_RUNTIME=sdk" in ei.value.detail
    assert gw["requests"] == []


def test_each_step_has_its_own_state_under_concurrency(gw, runtime):  # noqa: F811
    """Two agents at once on the LangChain runtime: each request carries its own agent's key and tags, and each
    agent_runs record its own call."""
    import threading

    from app.agents.procurement import extraction as px
    from app.agents.sales import extraction as sx
    from tests.test_llm_gateway import PROC, SALES

    runtime("langchain")
    gw["responses"] += [ok(CLASSIFY), ok({"label": "quotation", "confidence": 0.9, "reason": "price"})]
    errors = []

    def go(fn, agent):
        try:
            with _db() as db:
                fn(db, "hello", agent, None)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    ts = [threading.Thread(target=go, args=(sx.classify, "AG-02")), threading.Thread(target=go, args=(px.classify, "AG-04"))]
    [t.start() for t in ts]
    [t.join() for t in ts]
    keys = {r.headers["authorization"].removeprefix("Bearer "): _body(r)["litellm_metadata"]["tags"] for r in gw["requests"]}
    assert set(keys) == {SALES, PROC}
    assert "agent:AG-02" in keys[SALES] and "agent:AG-04" in keys[PROC]


# ------------------------------------------------------------------ Phase 1 (langchain-langgraph-assessment.md §5)
def _output_schemas():
    from app.agents.procurement.extraction import EtaExtraction, QuoteExtractionLLM, SupplierClassification
    from app.agents.sales.extraction import Classification, EnquiryExtraction, Intent

    # the schemas the model actually receives (SKL-PR-02 v2 sends QuoteExtractionLLM, C2-D1)
    return [Classification, EnquiryExtraction, Intent, SupplierClassification, QuoteExtractionLLM, EtaExtraction]


def _sample(schema) -> dict:
    """A valid answer for each model-output schema, with numbers as strings (as the skills require)."""
    import typing

    from pydantic import BaseModel

    from pydantic.fields import FieldInfo  # noqa: F401

    out = {}
    for name, f in schema.model_fields.items():
        if not f.is_required():
            continue
        ann = f.annotation
        if isinstance(ann, type) and issubclass(ann, BaseModel):
            out[name] = _sample(ann)
        elif typing.get_origin(ann) is typing.Literal:
            out[name] = typing.get_args(ann)[0]
        elif ann is float:
            out[name] = 0.75
        elif typing.get_origin(ann) is list:
            out[name] = []
        else:
            out[name] = "x"
    if "lines" in schema.model_fields:
        out["lines"] = [{"product_text": "motor housing", "qty": "500", "target_price": "480.50"}]
    if "unit_price" in schema.model_fields:
        out["unit_price"] = {"value": "285.00", "locator": "line 4"}
    return out


def test_every_model_output_schema_is_sent_and_parsed_identically(gw, runtime):  # noqa: F811
    """Explicit ProviderStrategy: the output_config sent equals anthropic.transform_schema(schema) for all six output
    schemas, and LangChain's parsed result equals the app's own JSON-mode validation of the same text."""
    import json

    import anthropic

    from app.platform import llm

    runtime("langchain")
    for i, schema in enumerate(_output_schemas()):
        answer = _sample(schema)
        gw["requests"].clear()
        gw["responses"][:] = [ok(answer)]
        with _db() as db:
            out, _ = llm.structured(db, purpose=f"t.schema{i}", instructions="extract", content="x", schema=schema,
                                    fixture=lambda _t, s=schema: s.model_validate(_sample(s)), agent_id="AG-02")
        sent = _body(gw["requests"][0])
        assert sent["output_config"] == {"format": {"type": "json_schema", "schema": anthropic.transform_schema(schema)}}, schema
        assert out == schema.model_validate_json(json.dumps(answer)), schema


@pytest.mark.parametrize("rt", ["sdk", "langchain"])
def test_requests_without_tools_carry_no_tools_key(gw, runtime, rt):  # noqa: F811
    from app.agents.sales import extraction as sx

    runtime(rt)
    gw["responses"].append(ok(CLASSIFY))
    with _db() as db:
        sx.classify(db, "hello", "AG-02", None)
    body = _body(gw["requests"][0])
    assert "tools" not in body and "tool_choice" not in body


@pytest.mark.parametrize("rt", ["sdk", "langchain"])
def test_denials_on_the_last_round_win_over_the_round_limit(gw, runtime, sa02_tools, rt):  # noqa: F811
    """Four tool rounds, then a fifth turn with three refused tools: TOOL_NOT_ALLOWED (not the round limit)."""
    from app.agents.sales.extraction import EnquiryExtraction, fixture_extract
    from app.core.errors import ToolError
    from app.models.master import Item
    from app.platform import skills

    runtime(rt)
    with _db() as db:
        item_id = db.execute(select(Item.id)).scalars().first()
        bad = ok("", stop="tool_use", content=[{"type": "tool_use", "id": f"b{i}", "name": n, "input": {}}
                                              for i, n in enumerate(["mail_send", "erp_po_create", "shell_exec"])])
        gw["responses"] += [_tool_use("items_get", {"item_id": item_id}, f"t{i}") for i in range(4)] + [bad, ok(EXTRACT)]
        with pytest.raises(ToolError) as ei:
            skills.structured(db, agent_id="AG-02", purpose="sales.extract_enquiry", content="x", schema=EnquiryExtraction,
                              fixture=fixture_extract, tools=["TL-SA-06"])
    assert ei.value.code == "TOOL_NOT_ALLOWED"
    assert len(gw["requests"]) == 5


def test_no_private_langchain_method_is_overridden():
    """Phase 1: the runtime may extend LangChain only through public methods (no `_create` and the like)."""
    from app.platform import lc_runtime

    for cls in (lc_runtime.GatewayChatAnthropic, lc_runtime.GatewayCallMiddleware, lc_runtime.ToolGuardMiddleware):
        own = {n for n in vars(cls) if n.startswith("_") and not (n.startswith("__") and n.endswith("__")) and n != "_abc_impl"}
        base_private = {n for n in own if any(n in vars(b) for b in cls.__mro__[1:])}
        assert not base_private, f"{cls.__name__} overrides private base methods {base_private}"


# ------------------------------------------------------------------ stabilisation checks (B3, B4)
def test_step_limit_cannot_extend_the_five_call_limit_even_with_parallel_tools_and_retries(gw, runtime, sa02_tools, monkeypatch):  # noqa: F811
    """B3. Worst case per round: three parallel tool calls plus a transient retry. The run still stops after exactly
    5 model calls, by the call limit (SCHEMA_INVALID), never by the LangGraph step limit (a step-limit stop would raise
    GraphRecursionError instead). Retries happen inside one model call and parallel tool calls share one tools step,
    so each round costs a fixed number of steps; the step limit can only ever stop a run earlier, never allow more."""
    from app.agents.sales.extraction import EnquiryExtraction, fixture_extract
    from app.core.errors import ToolError
    from app.models.master import Item
    from app.platform import lc_runtime, skills

    runtime("langchain")
    with _db() as db:
        item_id = db.execute(select(Item.id)).scalars().first()

    def round_(i):
        return ok("", stop="tool_use", content=[{"type": "tool_use", "id": f"t{i}{k}", "name": "items_get", "input": {"item_id": item_id}}
                                               for k in range(3)])

    script = []
    for i in range(8):
        script += [err(529, "Overloaded", "overloaded_error"), round_(i)]  # each model call: one retry, then 3 tools
    gw["responses"] += script
    with _db() as db, pytest.raises(ToolError) as ei:
        skills.structured(db, agent_id="AG-02", purpose="sales.extract_enquiry", content="x", schema=EnquiryExtraction,
                          fixture=fixture_extract, tools=["TL-SA-06"])
    assert ei.value.code == "SCHEMA_INVALID" and "4 tool rounds" in ei.value.detail
    assert len(gw["requests"]) == 10  # 5 model calls x (1 retry + 1 success); never a 6th call
    assert lc_runtime.RECURSION_LIMIT == 50


def test_bind_tools_override_binds_the_apps_strict_definitions_unchanged():
    """B4. With tools, the public bind_tools override hands the app's own definitions to LangChain unchanged (strict
    schemas, additionalProperties false) with tool_choice auto; without tools it binds no tools and no tool_choice."""
    import anthropic

    import app.agents.tool_registry  # noqa: F401
    from app.platform import lc_runtime, skills
    from app.platform.llm import tool_definitions

    s = skills.registry().get("SKL-SA-02")
    allowed = s.meta.allowed_tools
    try:
        s.meta.allowed_tools = ["TL-SA-06"]
        with _skill_run(s):
            defs, _ = tool_definitions("AG-02", ["TL-SA-06", "TL-PR-01", "TL-SA-05"])
    finally:
        s.meta.allowed_tools = allowed
    assert [d["name"] for d in defs] == ["items_get"]  # authorisation: other agent's and other skill's tools never offered
    model = lc_runtime.GatewayChatAnthropic(model="fast-model", client=anthropic.Anthropic(api_key="sk-unused", base_url="http://x"))
    bound = model.bind_tools(defs, tool_choice="auto")
    assert bound.kwargs["tools"] == defs and all(t["strict"] is True for t in bound.kwargs["tools"])
    assert bound.kwargs["tools"][0]["input_schema"]["additionalProperties"] is False
    assert bound.kwargs["tool_choice"] == {"type": "auto"}
    empty = model.bind_tools([], tool_choice="auto", strict=True, ls_structured_output_format={"kwargs": {}})
    assert "tools" not in empty.kwargs and "tool_choice" not in empty.kwargs and "strict" not in empty.kwargs


def _skill_run(skill):
    """Make `skill` the active skill (as skills.execute does), so tool_definitions applies its allowed_tools."""
    import contextlib

    from app.platform import skills

    @contextlib.contextmanager
    def cm():
        run = skills.SkillRun(skill=skill, agent_id="AG-02", capability=None, purpose="t", task_id=None, included=[])
        tok = skills._stack.set((*skills._stack.get(), run))
        try:
            yield run
        finally:
            skills._stack.reset(tok)
    return cm()
