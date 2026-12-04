"""LangChain runtime for ONE model step (ADR-023; plan-langchain-guardrails.md, Part B).

`llm.structured` keeps everything around the model step: pause and budget checks, routing, fallback, escalation and
the agent_runs record. With LLM_RUNTIME=langchain (default) the step itself, the tool loop plus the structured answer,
runs here as a LangChain `create_agent`. LLM_RUNTIME=sdk runs `llm._call_sdk` instead (comparison and rollback).
Both runtimes send the same requests and enforce the same rules; tests/test_llm_gateway.py runs on both.

What LangChain does here: the agent loop (model -> read tools -> model), message bookkeeping, parallel tool dispatch.
What stays in app code, as middleware around every call:

* GatewayCallMiddleware (wrap_model_call)
  - the SAME Anthropic SDK client as the sdk runtime: gateway URL, the calling agent's virtual key, SDK retries 0;
  - the app's admission slot per agent, retry policy (classify, retry-after, full jitter), and deadline;
  - the gateway's call id, model name and cost (response headers), tokens, INR cost into the AgentRun as it goes;
  - stop reasons: refusal -> LLM_REFUSED, max_tokens -> SCHEMA_INVALID, tool_use with no tools offered -> SCHEMA_INVALID;
  - limits: at most MAX_TOOL_ROUNDS + 1 model calls, at most MAX_TOOL_DENIALS refused tool calls.
  A gateway guardrail block (category guardrail_blocked) is not retried: it surfaces at once (decision D3).
* ToolGuardMiddleware (wrap_tool_call)
  - every tool call is validated against the tool's typed argument model (extra=forbid) and authorised again by
    tools.call (agent allowlist, skill allowed_tools, kind=LLM read tools only); results return as <untrusted_data>;
  - LangGraph runs parallel tool calls in threads: execution is serialised with a lock (one DB session).

Not used on purpose: LangChain retry, fallback, PII and call-limit middleware (they would duplicate or contradict the
app's single retrying layer and the gateway guardrails), checkpointers and stores (no LangGraph persistence),
LangSmith (tracing is forced off and refused in production).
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
from langchain.agents.middleware import AgentMiddleware  # noqa: E402
from langchain_anthropic import ChatAnthropic  # noqa: E402
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage  # noqa: E402
from langchain_core.tools import StructuredTool  # noqa: E402
from pydantic import BaseModel, PrivateAttr, ValidationError  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.errors import ToolError  # noqa: E402
from app.platform import llm_client  # noqa: E402
from app.platform.llm_client import STREAM_ABOVE_MAX_TOKENS, CallContext, GatewayClient, LLMResult  # noqa: E402

log = logging.getLogger(__name__)
RECURSION_LIMIT = 25  # LangGraph steps; MAX_TOOL_ROUNDS bounds the loop well before this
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
    """ChatAnthropic that keeps the raw response headers of each call (LiteLLM call id, model name, cost).
    LangChain itself exposes only LangSmith gateway headers."""

    _last_headers: dict[str, str] = PrivateAttr(default_factory=dict)

    def _create(self, payload: dict) -> Any:
        self._last_headers = {}
        raw = super()._create(payload)
        self._last_headers = {k.lower(): v for k, v in raw.headers.items()}
        return raw


@dataclass
class _StepState:
    """Mutable state of one model step, shared by its two middleware (never across steps)."""

    run: Any  # AgentRun being filled
    calls: int = 0
    totals: list[int] = field(default_factory=lambda: [0, 0])
    cost_inr: Decimal = Decimal(0)
    denials: list[str] = field(default_factory=list)
    last: LCResult | None = None

    def usage(self) -> tuple[int, int]:
        return tuple(self.totals)


# ------------------------------------------------------------------ middleware
class GatewayCallMiddleware(AgentMiddleware):
    def __init__(self, ctx: CallContext, alias: str, model: GatewayChatAnthropic, defs: list[dict], state: _StepState,
                 deadline: float):
        super().__init__()
        self.ctx, self.alias, self.model, self.defs, self.state, self.deadline = ctx, alias, model, defs, state, deadline

    def wrap_model_call(self, request, handler):
        from app.platform.llm import MAX_TOOL_DENIALS, MAX_TOOL_ROUNDS

        st = self.state
        if len(st.denials) > MAX_TOOL_DENIALS:
            raise ToolError(f"model requested tools it may not use: {sorted(set(st.denials))}", code="TOOL_NOT_ALLOWED",
                            extra={"retryable": False, "usage": st.usage()})
        if st.calls >= MAX_TOOL_ROUNDS + 1:
            raise ToolError(f"no answer after {MAX_TOOL_ROUNDS} tool rounds", code="SCHEMA_INVALID", extra={"retryable": False})
        st.calls += 1
        # The app's own tool definitions (strict schemas, identical to the sdk runtime), not LangChain's conversion.
        req = request.override(tools=self.defs, tool_choice="auto") if self.defs else request
        resp, retries, t0 = self._call_with_retries(req, handler)
        msg = next((m for m in reversed(resp.result) if isinstance(m, AIMessage)), None)
        if msg is None:
            raise ToolError("model returned no message", code="SCHEMA_INVALID", extra={"usage": st.usage()})
        self._account(msg, retries, t0)
        usage = st.usage()
        stop = st.last.stop_reason
        if stop == "refusal":
            raise ToolError("model declined the request; routed to human queue", code="LLM_REFUSED", extra={"usage": usage})
        if stop == "max_tokens":
            raise ToolError("model output was cut off", code="SCHEMA_INVALID", extra={"usage": usage})
        if msg.tool_calls and not self.defs:
            raise ToolError("model asked for a tool although none was offered", code="SCHEMA_INVALID", extra={"usage": usage})
        return resp

    def _call_with_retries(self, req, handler):
        """Admission slot + the app's retry policy around one model call (same rules as GatewayClient.create)."""
        s = get_settings()
        retries, t0 = 0, time.monotonic()
        with llm_client.admission.slot(self.ctx.agent_id, min(s.llm_admission_wait_s, max(0.1, self.deadline - time.monotonic()))):
            while True:
                try:
                    return handler(req), retries, t0
                except anthropic.APIError as exc:  # LangChain re-raises SDK errors as subclasses: classified as before
                    err = llm_client.classify(exc)
                    err.retries = retries
                    wait = GatewayClient._next_wait(err, retries, self.deadline)
                    log.warning("llm call failed agent=%s purpose=%s alias=%s category=%s status=%s retry=%s wait=%s call_id=%s runtime=langchain",
                                self.ctx.agent_id, self.ctx.purpose, self.alias, err.category, err.status, retries, wait, err.call_id)
                    if wait is None:
                        raise err from exc
                    llm_client._sleep(wait)
                    retries += 1

    def _account(self, msg: AIMessage, retries: int, t0: float) -> None:
        from app.platform.llm import _cost_inr

        st, run = self.state, self.state.run
        h = self.model._last_headers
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


class ToolGuardMiddleware(AgentMiddleware):
    def __init__(self, db, ctx: CallContext, by_name: dict[str, Any], state: _StepState):
        super().__init__()
        self.db, self.ctx, self.by_name, self.state = db, ctx, by_name, state
        self._lock = threading.Lock()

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
    """One routed model step on LangChain. Same contract as llm._call_sdk: returns (validated output, last call)."""
    global MODELS_BUILT
    from app.platform.llm import tool_definitions

    if tracing_enabled():  # belt and braces: the module forces it off, a later env change must not turn it on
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
        max_tokens=route.max_output_tokens, output_config={"format": output_format},
        model_kwargs={"extra_body": {"litellm_metadata": {"tags": ctx.tags()}}})
    with _built_lock:
        MODELS_BUILT += 1
    agent = create_agent(
        model, tools=[_placeholder(n, spec) for n, spec in by_name.items()], system_prompt=system,
        middleware=[GatewayCallMiddleware(ctx, alias, model, defs, state, deadline), ToolGuardMiddleware(db, ctx, by_name, state)])
    result = agent.invoke({"messages": [HumanMessage(content=content)]}, config={"recursion_limit": RECURSION_LIMIT})
    final = result["messages"][-1]
    if not isinstance(final, AIMessage) or state.last is None:
        raise ToolError("model step ended without an answer", code="SCHEMA_INVALID", extra={"usage": state.usage()})
    try:
        return schema.model_validate_json(final.text), state.last
    except ValidationError as exc:
        raise ToolError("model output failed schema validation", code="SCHEMA_INVALID",
                        extra={"usage": state.usage(), "validation": str(exc)[:2000]}) from exc
