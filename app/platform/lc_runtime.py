"""LangChain runtime for ONE model step (ADR-023, amended by Phase 1 of langchain-langgraph-assessment.md).

`llm.structured` keeps everything around the model step: pause and budget checks, routing, fallback, escalation and
the agent_runs record. With LLM_RUNTIME=langchain (default) the step itself, the tool loop plus the structured answer,
runs here as a LangChain `create_agent`. LLM_RUNTIME=sdk runs `llm._call_sdk` instead (comparison and rollback).
Both runtimes send the same requests and enforce the same rules; tests/test_llm_gateway.py runs on both.

LangChain built-ins used (supported patterns, langchain 1.5.2):
* `response_format=ProviderStrategy(schema, strict=True)`: Claude native structured output. langchain-anthropic
  builds `output_config.format` with the same `anthropic.transform_schema` the sdk runtime uses (byte-identical
  requests, tested). Always EXPLICIT: our model names are gateway aliases without a model profile, so automatic
  selection would fall back to ToolStrategy (an extra tool the gateway's tool-allowlist rejects).
* `ModelRefusalMiddleware`: a refusal raises ModelRefusalError (also from inside a structured-output parse error).
* `ModelCallLimitMiddleware(run_limit=1 + MAX_TOOL_ROUNDS, exit_behavior="error")`: at most 4 tool rounds.

App middleware kept on purpose (no framework equivalent):
* ToolGuardMiddleware
  - before_model: more than MAX_TOOL_DENIALS refused tool calls stops the step (TOOL_NOT_ALLOWED). It runs before
    the call limit, as in the sdk runtime.
  - wrap_tool_call: the arguments of every call are validated against the tool's typed model (extra=forbid), and the
    call is authorised again by tools.call (agent allowlist, skill allowed_tools, kind=LLM read tools only). Results
    come back as <untrusted_data>. LangGraph runs parallel tool calls in threads, so execution is serialised with a
    lock (one DB session). The placeholder StructuredTools exist only so that LangGraph knows the tool names; this
    middleware answers every call and never calls the placeholder.
* GatewayCallMiddleware (wrap_model_call)
  - the SAME Anthropic SDK client as the sdk runtime: gateway URL, the calling agent's virtual key, SDK retries 0;
  - the app's admission slot per agent, retry policy (classify, retry-after, full jitter) and deadline. A gateway
    guardrail block (guardrail_blocked) is not retried (decision D3);
  - the gateway's call id, model and cost, read from the response headers through the public httpx hook in
    llm_client (no private LangChain method), plus tokens and INR cost, recorded on the AgentRun. This includes calls
    whose output then fails to parse or is a refusal;
  - a tool call when no tool was offered -> SCHEMA_INVALID (business rule).

Not used on purpose:
* LangChain retry and fallback middleware: retries stay in one layer, and fallback is routing policy (ADR-016).
* PII middleware: the gateway guardrails do this (ADR-024).
* Checkpointers and stores: no LangGraph persistence.
* LangSmith: tracing is forced off, and refused in production.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

# Before LangChain is imported anywhere through this module: no tracing to LangSmith (prompts are business data).
for _var in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING", "LANGSMITH_TRACING_V2"):
    os.environ[_var] = "false"

import anthropic  # noqa: E402
from langchain.agents import create_agent  # noqa: E402
from langchain.agents.middleware import AgentMiddleware, ModelCallLimitMiddleware, ModelRefusalMiddleware  # noqa: E402
from langchain.agents.middleware.model_call_limit import ModelCallLimitExceededError  # noqa: E402
from langchain.agents.structured_output import ProviderStrategy, StructuredOutputValidationError  # noqa: E402
from langchain_anthropic import ChatAnthropic  # noqa: E402
from langchain_core.exceptions import ModelRefusalError  # noqa: E402
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage  # noqa: E402
from langchain_core.tools import StructuredTool  # noqa: E402
from pydantic import BaseModel, ValidationError  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.errors import ToolError  # noqa: E402
from app.platform import llm_client  # noqa: E402
from app.platform.llm_client import STREAM_ABOVE_MAX_TOKENS, CallContext, GatewayClient, LLMResult  # noqa: E402

log = logging.getLogger(__name__)
RECURSION_LIMIT = 50  # LangGraph steps (about 4 per round: 2 before_model hooks, model, tools); the call limit stops at 5 calls
MODELS_BUILT = 0  # number of LangChain chat models created in this process (tests: mock mode builds none)
_built_lock = threading.Lock()


def tracing_enabled() -> bool:
    from langsmith import utils

    return bool(utils.tracing_is_enabled())


# ------------------------------------------------------------------ result + model
@dataclass
class LCResult(LLMResult):
    """LLMResult of one LangChain model call (message is an AIMessage instead of an SDK Message)."""

    @property
    def text(self) -> str:
        return self.message.text

    @property
    def stop_reason(self) -> str | None:
        return self.message.response_metadata.get("stop_reason")


class GatewayChatAnthropic(ChatAnthropic):
    """ChatAnthropic that does not send `tools: []`.

    With a response format, create_agent always calls `bind_tools`, also with no tools. The sdk runtime sends no
    `tools` key in that case, so neither do we. This overrides the public `bind_tools` only."""

    def bind_tools(self, tools, **kwargs):
        if not tools:
            kwargs = {k: v for k, v in kwargs.items() if k not in {"tool_choice", "parallel_tool_calls", "strict"}}
            return self.bind(**kwargs)
        return super().bind_tools(tools, **kwargs)


@dataclass
class _StepState:
    """Mutable state of one model step, shared by its middleware (never across steps)."""

    run: Any  # AgentRun being filled
    totals: list[int] = field(default_factory=lambda: [0, 0])
    cost_inr: Decimal = Decimal(0)
    denials: list[str] = field(default_factory=list)
    last: LCResult | None = None

    def usage(self) -> tuple[int, int]:
        return tuple(self.totals)


# ------------------------------------------------------------------ middleware
class GatewayCallMiddleware(AgentMiddleware):
    def __init__(self, ctx: CallContext, alias: str, defs: list[dict], state: _StepState, deadline: float,
                 tags: list[str] | None = None):
        super().__init__()
        self.ctx, self.alias, self.defs, self.state, self.deadline = ctx, alias, defs, state, deadline
        # MA-1: the step model's own tag list (model_kwargs extra_body, read by ChatAnthropic when each request is
        # built); rewritten before every attempt so each gateway call carries its step / seq / att.
        self.tags = tags if tags is not None else []
        self.seq = 0

    def wrap_model_call(self, request, handler):
        # The app's own tool definitions (strict schemas, identical to the sdk runtime), not LangChain's conversion.
        # With ProviderStrategy, create_agent passes `model_settings` (not request.tool_choice) to bind_tools.
        req = request.override(tools=self.defs, model_settings={**request.model_settings, "tool_choice": "auto"}) if self.defs else request
        sink: dict = {}
        self.seq += 1
        token = llm_client.response_sink.set(sink)
        try:
            resp, retries, t0 = self._call_with_retries(req, handler, sink)
        except StructuredOutputValidationError as exc:
            # the model answered, but its text is not the schema (or a refusal / cut-off): cost it, then let the
            # refusal middleware and run_step classify it
            if exc.ai_message is not None:
                self._account(exc.ai_message, sink, self._retries, self._t0)
            raise
        finally:
            llm_client.response_sink.reset(token)
        msg = next((m for m in reversed(resp.result) if isinstance(m, AIMessage)), None)
        if msg is None:
            raise ToolError("model returned no message", code="SCHEMA_INVALID", extra={"usage": self.state.usage()})
        self._account(msg, sink, retries, t0)
        usage = self.state.usage()
        if self.state.last.stop_reason == "max_tokens":
            raise ToolError("model output was cut off", code="SCHEMA_INVALID", extra={"usage": usage})
        if msg.tool_calls and not self.defs:
            raise ToolError("model asked for a tool although none was offered", code="SCHEMA_INVALID", extra={"usage": usage})
        return resp

    def _call_with_retries(self, req, handler, sink: dict):
        """Admission slot + the app's retry policy around one model call (same rules as GatewayClient.create)."""
        s = get_settings()
        self._retries, self._t0 = 0, time.monotonic()
        with llm_client.admission.slot(self.ctx.agent_id, min(s.llm_admission_wait_s, max(0.1, self.deadline - time.monotonic()))):
            while True:
                sink.clear()
                self.tags[:] = self.ctx.tags(seq=self.seq, att=self._retries)
                self._ta = time.monotonic()
                try:
                    return handler(req), self._retries, self._t0
                except anthropic.APIError as exc:  # LangChain re-raises SDK errors as subclasses: classified as before
                    err = llm_client.classify(exc)
                    err.retries = self._retries
                    wait = GatewayClient._next_wait(err, self._retries, self.deadline)
                    llm_client.log_call(self.ctx, seq=self.seq, att=self._retries, alias=self.alias, status=err.category,
                                        call_id=err.call_id, ms=int((time.monotonic() - self._ta) * 1000))
                    log.warning("llm call failed agent=%s purpose=%s alias=%s category=%s status=%s retry=%s wait=%s call_id=%s runtime=langchain step=%s seq=%s",
                                self.ctx.agent_id, self.ctx.purpose, self.alias, err.category, err.status, self._retries, wait,
                                err.call_id, self.ctx.step_id, self.seq)
                    if wait is None:
                        raise err from exc
                    llm_client._sleep(wait)
                    self._retries += 1

    def _account(self, msg: AIMessage, sink: dict, retries: int, t0: float) -> None:
        from app.platform.llm import _cost_inr

        st, run = self.state, self.state.run
        h = sink.get("headers") or {}
        raw_usage = msg.response_metadata.get("usage") or {}
        tin = int(raw_usage.get("input_tokens", (msg.usage_metadata or {}).get("input_tokens", 0)) or 0)
        tout = int(raw_usage.get("output_tokens", (msg.usage_metadata or {}).get("output_tokens", 0)) or 0)
        cost = h.get("x-litellm-response-cost")
        try:
            cost_usd = float(cost) if cost not in (None, "", "None") else None
        except ValueError:
            cost_usd = None
        model = h.get("x-litellm-model-name") or msg.response_metadata.get("model_name") or msg.response_metadata.get("model") or self.alias
        st.last = LCResult(message=msg, alias=self.alias, model=model, input_tokens=tin, output_tokens=tout, retries=retries,
                           duration_ms=int((time.monotonic() - t0) * 1000), call_id=h.get("x-litellm-call-id"), cost_usd=cost_usd,
                           headers={k: v for k, v in h.items() if k.startswith("x-litellm-") and "key" not in k})
        st.totals[0] += tin
        st.totals[1] += tout
        st.cost_inr += _cost_inr(model, (tin, tout), cost_usd)
        run.model, run.gateway_call_id, run.retries = model, st.last.call_id, (run.retries or 0) + retries
        run.input_tokens, run.output_tokens, run.cost_inr = st.totals[0], st.totals[1], st.cost_inr
        llm_client.log_call(self.ctx, seq=self.seq, att=retries, alias=self.alias, status="ok", model=model,
                            call_id=st.last.call_id, tokens=(tin, tout), cost_usd=cost_usd,
                            ms=int((time.monotonic() - getattr(self, "_ta", t0)) * 1000))


class ToolGuardMiddleware(AgentMiddleware):
    def __init__(self, db, ctx: CallContext, by_name: dict[str, Any], state: _StepState):
        super().__init__()
        self.db, self.ctx, self.by_name, self.state = db, ctx, by_name, state
        self._lock = threading.Lock()

    def before_model(self, state, runtime):
        from app.platform.llm import MAX_TOOL_DENIALS

        if len(self.state.denials) > MAX_TOOL_DENIALS:
            raise ToolError(f"model requested tools it may not use: {sorted(set(self.state.denials))}", code="TOOL_NOT_ALLOWED",
                            extra={"retryable": False, "usage": self.state.usage()})
        return None

    def wrap_tool_call(self, request, handler):
        """Executes the call itself (the placeholder tool's function never runs): validated, re-authorised, wrapped."""
        from app.platform import tools
        from app.platform.llm import _tool_args_model, wrap
        from app.platform.llm_client import redact

        call = request.tool_call
        tid, name = call.get("id"), call.get("name")
        with self._lock:  # LangGraph runs parallel tool calls in threads; the DB session is not thread-safe
            spec = self.by_name.get(name)
            if spec is None:
                self.state.denials.append(str(name))
                return ToolMessage(content="tool not available", tool_call_id=tid, status="error")
            try:
                args = _tool_args_model(spec).model_validate(call.get("args") if isinstance(call.get("args"), dict) else {}).model_dump()
                out = tools.call(self.db, self.ctx.agent_id, spec.id, task_id=self.ctx.task_id, **args)
                return ToolMessage(content=wrap("data", json.dumps(out, default=str)[:20000]), tool_call_id=tid)
            except ValidationError as exc:
                return ToolMessage(content=f"invalid arguments: {exc.errors()[0]['msg'] if exc.errors() else 'invalid'}",
                                   tool_call_id=tid, status="error")
            except ToolError as exc:
                if exc.code in {"TOOL_NOT_ALLOWED", "SKILL_TOOL_NOT_ALLOWED"}:
                    self.state.denials.append(spec.id)
                return ToolMessage(content=f"{exc.code}: {redact(exc.detail, 200)}", tool_call_id=tid, status="error")


def _placeholder(name: str, spec) -> StructuredTool:
    from app.platform.llm import _tool_args_model

    def _never(**_kw):  # ToolGuardMiddleware answers every call; reaching this would be a wiring bug
        raise RuntimeError(f"tool {name} must be executed by ToolGuardMiddleware")

    return StructuredTool.from_function(func=_never, name=name, description=(spec.description or spec.name)[:900],
                                        args_schema=_tool_args_model(spec))


# ------------------------------------------------------------------ the step
def run_step(db, ctx: CallContext, alias: str, system: str, content: str, schema: type[BaseModel], output_format: dict,
             route, deadline: float, tool_ids: list[str] | None, run) -> tuple[BaseModel, LCResult]:
    """One routed model step on LangChain. Same contract as llm._call_sdk: returns (validated output, last call).
    `output_format` is not used here: ProviderStrategy derives the identical format from `schema`."""
    global MODELS_BUILT
    from app.platform.llm import MAX_TOOL_ROUNDS, tool_definitions

    if tracing_enabled():  # belt and braces: the module forces it off, a later change in code must not turn it on
        raise ToolError("LangSmith tracing is enabled; refused (prompts are business data)", code="LLM_INVALID_REQUEST",
                        extra={"retryable": False})
    if route.max_output_tokens > STREAM_ABOVE_MAX_TOKENS:
        # The sdk runtime streams such long answers; the LangChain runtime does not. No skill needs it today.
        raise ToolError(f"max_output_tokens {route.max_output_tokens} needs streaming: use LLM_RUNTIME=sdk",
                        code="LLM_INVALID_REQUEST", extra={"retryable": False})
    defs, by_name = tool_definitions(ctx.agent_id, tool_ids) if tool_ids else ([], {})
    state = _StepState(run=run)
    model = GatewayChatAnthropic(
        model=alias, client=llm_client.client().sdk(llm_client.identity_for(ctx.agent_id)),
        max_tokens=route.max_output_tokens, model_kwargs={"extra_body": {"litellm_metadata": {"tags": ctx.tags(seq=1, att=0)}}})
    step_tags = model.model_kwargs["extra_body"]["litellm_metadata"]["tags"]  # the instance's own list (MA-1)
    with _built_lock:
        MODELS_BUILT += 1
    agent = create_agent(
        model, tools=[_placeholder(n, spec) for n, spec in by_name.items()], system_prompt=system,
        response_format=ProviderStrategy(schema, strict=True),
        # order matters: before_model hooks run in this order (denials before the call limit, as in the sdk runtime);
        # wrap_model_call nests first-outermost (refusal check outside the app's call/retry/accounting layer)
        middleware=[ToolGuardMiddleware(db, ctx, by_name, state),
                    ModelCallLimitMiddleware(run_limit=MAX_TOOL_ROUNDS + 1, exit_behavior="error"),
                    ModelRefusalMiddleware(),
                    GatewayCallMiddleware(ctx, alias, defs, state, deadline, step_tags)])
    try:
        result = agent.invoke({"messages": [HumanMessage(content=content)]}, config={"recursion_limit": RECURSION_LIMIT})
    except ModelRefusalError as exc:
        raise ToolError("model declined the request; routed to human queue", code="LLM_REFUSED",
                        extra={"usage": state.usage()}) from exc
    except ModelCallLimitExceededError as exc:
        raise ToolError(f"no answer after {MAX_TOOL_ROUNDS} tool rounds", code="SCHEMA_INVALID",
                        extra={"retryable": False, "usage": state.usage()}) from exc
    except StructuredOutputValidationError as exc:
        stop = (exc.ai_message.response_metadata.get("stop_reason") if exc.ai_message is not None else None)
        if stop == "max_tokens":
            raise ToolError("model output was cut off", code="SCHEMA_INVALID", extra={"usage": state.usage()}) from exc
        raise ToolError("model output failed schema validation", code="SCHEMA_INVALID",
                        extra={"usage": state.usage(), "validation": str(exc.source)[:2000]}) from exc
    out = result.get("structured_response")
    if not isinstance(out, schema) or state.last is None:
        raise ToolError("model step ended without an answer", code="SCHEMA_INVALID", extra={"usage": state.usage()})
    return out, state.last
