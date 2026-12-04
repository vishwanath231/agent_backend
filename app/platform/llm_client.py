"""Shared LLM client: the ONE way application code reaches a model (docs/architecture/llm-gateway.md).

Transport: the official Anthropic SDK pointed at the internal LiteLLM gateway's Anthropic-native endpoint
(LITELLM_BASE_URL/v1/messages). Verified on LiteLLM v1.112.1 against a mock upstream: `output_config` (structured
outputs), `tools` incl. `strict`, `tool_choice`, streaming and usage pass through unchanged; aliases resolve to the
configured Claude ids; `litellm_metadata` is consumed by the gateway (spend-log tags) and NOT forwarded to Anthropic;
the agent's virtual key never reaches Anthropic.

What this layer owns
* Identity: each agent calls with ITS virtual key (AG-02 -> sales key, AG-04 -> procurement key); no shared key, never
  the master key, never the provider key.
* Admission control: a bounded number of concurrent model calls per agent per process; a caller that cannot get a slot
  in LLM_ADMISSION_WAIT_S gets back-pressure (retryable, the task is re-queued) instead of piling onto the gateway.
* Retries: the ONLY in-call retry layer (SDK max_retries=0, gateway num_retries=0). Bounded (LLM_MAX_RETRIES),
  exponential backoff with full jitter, honours retry-after up to LLM_RETRY_MAX_WAIT_S, never past the call deadline.
  A longer retry-after is returned to the task queue (not slept on). Timeouts are not retried in-call (the provider
  may still be working and billing); the task queue decides.
* Classification of every failure into a stable category (rate_limited, overloaded, timeout, model_not_allowed...).
* Attribution: tags agent/skill/purpose/task/trace/correlation on every request (gateway spend logs) and returns the
  actual model, gateway call id, token usage and gateway cost.
* No prompt, completion or key ever goes to a log line; error texts are redacted.
"""
from __future__ import annotations

import contextvars
import logging
import random
import re
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Iterator

from app.core.config import get_settings
from app.core.errors import ToolError

log = logging.getLogger(__name__)
_sleep = time.sleep  # indirection so tests can observe back-off without waiting

# Response headers of the current model call (LiteLLM call id, model, cost), captured by a public httpx response hook
# on the SDK client. The LangChain runtime sets a dict here around each call (lc_runtime.GatewayCallMiddleware);
# outside such a call the hook does nothing. The sdk runtime reads headers from `with_raw_response` instead.
response_sink: contextvars.ContextVar[dict | None] = contextvars.ContextVar("llm_response_sink", default=None)


def _capture_headers(response) -> None:
    sink = response_sink.get()
    if sink is not None:
        sink["headers"] = {k.lower(): v for k, v in response.headers.items()}


def http_client(transport=None):
    """The HTTP client of every gateway SDK client: the SDK's default client plus the header-capturing hook.
    `transport` is for tests (mock transport); production uses the default."""
    import anthropic

    kw = {"transport": transport} if transport is not None else {}
    return anthropic.DefaultHttpxClient(event_hooks={"response": [_capture_headers]}, **kw)

# Agent -> settings attribute holding its virtual key. Agents not listed (peer stubs) have no model access.
IDENTITIES = {"AG-02": "litellm_sales_api_key", "AG-04": "litellm_procurement_api_key",
              "evaluation": "litellm_eval_api_key", "dev": "litellm_dev_api_key"}
STREAM_ABOVE_MAX_TOKENS = 16000  # non-streaming requests stay short enough for HTTP timeouts

# category -> (ToolError code, retryable by the task queue)
CATEGORIES: dict[str, tuple[str, bool]] = {
    "rate_limited": ("LLM_RATE_LIMITED", True),
    "overloaded": ("LLM_UNAVAILABLE", True),
    "provider_error": ("LLM_UNAVAILABLE", True),
    "timeout": ("LLM_UNAVAILABLE", True),
    "gateway_unavailable": ("LLM_UNAVAILABLE", True),
    "network": ("LLM_UNAVAILABLE", True),
    "backpressure": ("LLM_BACKPRESSURE", True),
    "model_unavailable": ("LLM_MODEL_UNAVAILABLE", False),
    "model_not_allowed": ("LLM_NOT_AUTHORISED", False),
    "auth": ("LLM_NOT_AUTHORISED", False),
    "budget_exceeded": ("LLM_BUDGET_EXCEEDED", False),
    "context_window": ("LLM_CONTEXT_TOO_LARGE", False),
    "invalid_request": ("LLM_INVALID_REQUEST", False),
    # A gateway guardrail refused the request or the response (../litellm-gateway/config.yaml). Never retried and
    # never sent to a fallback model (another model would get the same content): the task goes to human review.
    "guardrail_blocked": ("LLM_GUARDRAIL_BLOCKED", False),
}

# Guardrails configured in the gateway; anything else that looks like a guardrail block is reported as "unknown".
GUARDRAILS = frozenset({"block-credentials", "mask-payment-data", "prompt-injection-screen", "tool-allowlist"})
_GUARDRAIL_IN_TEXT = re.compile(r"Guardrail: ([A-Za-z0-9_-]+)|Content blocked: ([A-Za-z0-9_-]+)")

_SECRET = re.compile(r"(sk-[A-Za-z0-9_\-]{6})[A-Za-z0-9_\-]+|(Bearer\s+)[A-Za-z0-9_\-.]+|([0-9a-f]{12})[0-9a-f]{52}", re.I)


def redact(text: str | None, limit: int = 600) -> str:
    """Remove key material (sk-..., Bearer ..., 64-hex key hashes) from an error/log text and bound its length."""
    if not text:
        return ""
    out = _SECRET.sub(lambda m: (m.group(1) or m.group(2) or m.group(3) or "") + "[REDACTED]", text)
    return out[:limit]


# ------------------------------------------------------------------ errors
class GatewayError(Exception):
    """A model call that failed after this layer's retries. `category` drives fallback and task retry decisions."""

    def __init__(self, category: str, message: str, *, status: int | None = None, retry_after_s: float | None = None,
                 retries: int = 0, call_id: str | None = None, guardrail: str | None = None):
        super().__init__(message)
        self.category, self.status, self.retry_after_s, self.retries, self.call_id = category, status, retry_after_s, retries, call_id
        self.guardrail = guardrail

    @property
    def retryable(self) -> bool:
        return CATEGORIES.get(self.category, ("", False))[1]

    def to_tool_error(self) -> ToolError:
        code, retryable = CATEGORIES.get(self.category, ("LLM_UNAVAILABLE", False))
        extra: dict[str, Any] = {"retryable": retryable, "category": self.category, "retries": self.retries}
        if self.retry_after_s is not None:
            extra["retry_after_s"] = self.retry_after_s
        if self.guardrail is not None:
            extra["guardrail"] = self.guardrail
        return ToolError(f"LLM {self.category}: {redact(str(self), 300)}", code=code, extra=extra)


def _retry_after(headers) -> float | None:
    if headers is None:
        return None
    for h, scale in (("retry-after-ms", 0.001), ("retry-after", 1.0)):
        v = headers.get(h)
        if v:
            try:
                return max(0.0, float(v) * scale)
            except ValueError:
                return None
    return None


def guardrail_of(exc) -> str | None:
    """Name of the gateway guardrail that blocked this 400, or None if it is not a guardrail block.

    Pre-call blocks carry error.provider_specific_fields.guardrail_name; post-call blocks only say
    "Guardrail raised an exception, Guardrail: <name>, ...". The matched text is never returned."""
    body = getattr(exc, "body", None)
    err = body.get("error") if isinstance(body, dict) else None
    psf = err.get("provider_specific_fields") if isinstance(err, dict) else None
    if isinstance(psf, dict):
        name = psf.get("guardrail_name") or psf.get("guardrail")
        if isinstance(name, str) and name:
            return name if name in GUARDRAILS else "unknown"
    text = str(err.get("message", "")) if isinstance(err, dict) else str(exc)
    low = text.lower()
    if not ("content blocked" in low or "guardrail" in low):
        return None
    m = _GUARDRAIL_IN_TEXT.search(text)
    name = next((g for g in (m.groups() if m else ()) if g), None)
    return name if name in GUARDRAILS else "unknown"


def classify(exc: Exception) -> GatewayError:
    """Map an SDK exception (raised by the gateway's response) to a stable category."""
    import anthropic

    if isinstance(exc, anthropic.APITimeoutError):
        return GatewayError("timeout", "request timed out")
    if isinstance(exc, anthropic.APIConnectionError):
        return GatewayError("gateway_unavailable", f"gateway unreachable: {type(exc.__cause__ or exc).__name__}")
    if not isinstance(exc, anthropic.APIStatusError):
        return GatewayError("network", f"{type(exc).__name__}")
    st = exc.status_code
    msg = redact(str(exc), 400)
    low = msg.lower()
    hdrs = exc.response.headers if exc.response is not None else None
    call_id = hdrs.get("x-litellm-call-id") if hdrs is not None else None
    ra = _retry_after(hdrs)
    if st == 400 and (guardrail := guardrail_of(exc)) is not None:
        # only the guardrail's name is kept: the error text may quote the blocked content
        return GatewayError("guardrail_blocked", f"blocked by gateway guardrail {guardrail}", status=st, call_id=call_id,
                            guardrail=guardrail)
    if "budget" in low and ("exceed" in low or "crossed" in low):
        cat = "budget_exceeded"
    elif st == 429:
        cat = "rate_limited"
    elif st == 529 or "overloaded" in low or "no deployments available" in low:
        cat = "overloaded"
    elif st == 401:
        cat = "auth"
    elif st == 403:
        cat = "model_not_allowed"
    elif st == 404:
        cat = "model_unavailable"
    elif st == 408:
        cat = "timeout"
    elif st == 400 and ("contextwindowexceeded" in low or "prompt is too long" in low or "context window" in low):
        cat = "context_window"
    elif st in (400, 413, 422):
        cat = "invalid_request"
    elif st >= 500:
        cat = "provider_error"
    else:
        cat = "invalid_request"
    return GatewayError(cat, msg, status=st, retry_after_s=ra, call_id=call_id)


# ------------------------------------------------------------------ context and result
@dataclass
class CallContext:
    agent_id: str
    purpose: str
    skill_id: str | None = None
    skill_ref: str | None = None  # "SKL-SA-02@1.1.0"
    task_id: str | None = None
    trace_id: str | None = None
    correlation_id: str | None = None
    step_id: str | None = None  # MA-1: one per model step (= one agent_runs row)
    runtime: str | None = None  # langchain | sdk

    def tags(self, seq: int | None = None, att: int | None = None) -> list[str]:
        """Gateway request tags: ids only, never content. MA-1 adds step / seq (call number in the step) / att (retry
        attempt of that call, 0-based) / rt (runtime)."""
        pairs = [("agent", self.agent_id), ("purpose", self.purpose), ("skill", self.skill_ref or self.skill_id),
                 ("task", self.task_id), ("trace", self.trace_id), ("corr", self.correlation_id), ("step", self.step_id),
                 ("seq", seq), ("att", att), ("rt", self.runtime)]
        return [f"{k}:{v}" for k, v in pairs if v is not None and v != ""]


call_log = logging.getLogger("app.llm.calls")


def log_call(ctx: CallContext, *, seq: int | None, att: int, alias: str, status: str, model: str | None = None,
             call_id: str | None = None, tokens: tuple[int, int] = (0, 0), cost_usd: float | None = None,
             ms: int | None = None) -> None:
    """MA-1 per-call metadata line (one per gateway attempt). Ids, counts and status only: never prompt, response,
    document text, addresses, keys or header values other than the gateway call id and cost."""
    call_log.info("llm_call step=%s seq=%s att=%s rt=%s agent=%s skill=%s task=%s trace=%s alias=%s model=%s call_id=%s "
                  "in=%s out=%s cost_usd=%s ms=%s status=%s",
                  ctx.step_id, seq, att, ctx.runtime, ctx.agent_id, ctx.skill_ref or ctx.skill_id, ctx.task_id, ctx.trace_id,
                  alias, model, call_id, tokens[0], tokens[1], cost_usd, ms, status)


@dataclass
class LLMResult:
    message: Any  # anthropic.types.Message
    alias: str
    model: str  # the model that answered (gateway header), e.g. claude-haiku-5-5
    input_tokens: int
    output_tokens: int
    retries: int
    duration_ms: int
    call_id: str | None = None
    cost_usd: float | None = None
    headers: dict[str, str] = field(default_factory=dict)

    @property
    def text(self) -> str:
        return "".join(b.text for b in self.message.content if getattr(b, "type", None) == "text")

    @property
    def stop_reason(self) -> str | None:
        return self.message.stop_reason


# ------------------------------------------------------------------ identity
_identity_override: contextvars.ContextVar[str | None] = contextvars.ContextVar("llm_identity", default=None)


@contextmanager
def use_identity(name: str) -> Iterator[None]:
    """Run model calls under another gateway identity ("evaluation", "dev") - e.g. skill_eval, smoke tests."""
    if name not in IDENTITIES:
        raise ValueError(f"unknown gateway identity {name}")
    tok = _identity_override.set(name)
    try:
        yield
    finally:
        _identity_override.reset(tok)


def identity_for(agent_id: str) -> str:
    return _identity_override.get() or agent_id


def _key_for(identity: str) -> str:
    attr = IDENTITIES.get(identity)
    if attr is None:
        raise GatewayError("auth", f"no gateway identity for {identity}: only AG-02 and AG-04 may call models")
    v = getattr(get_settings(), attr).get_secret_value()
    if not v:
        raise GatewayError("auth", f"virtual key for {identity} is not configured ({attr.upper()})")
    return v


# ------------------------------------------------------------------ admission control
class _Admission:
    """Per-agent bounded concurrency in this process. The gateway's per-key max_parallel_requests is the cross-replica
    safety net; this is the primary control (verified: LiteLLM's limiter is approximate with several workers)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._sems: dict[str, threading.BoundedSemaphore] = {}
        self._size = 0
        self.in_flight: dict[str, int] = {}

    def _sem(self, key: str) -> threading.BoundedSemaphore:
        size = get_settings().llm_max_concurrency_per_agent
        with self._lock:
            if size != self._size:  # settings changed (tests / reload): new semaphores
                self._sems, self._size = {}, size
            if key not in self._sems:
                self._sems[key] = threading.BoundedSemaphore(size)
            return self._sems[key]

    @contextmanager
    def slot(self, key: str, wait_s: float) -> Iterator[None]:
        sem = self._sem(key)
        if not sem.acquire(timeout=wait_s):
            raise GatewayError("backpressure", f"{key}: all {self._size} model-call slots busy for {wait_s:.0f}s",
                               retry_after_s=round(5 + random.uniform(0, 10), 1))
        with self._lock:
            self.in_flight[key] = self.in_flight.get(key, 0) + 1
        try:
            yield
        finally:
            with self._lock:
                self.in_flight[key] -= 1
            sem.release()


admission = _Admission()


# ------------------------------------------------------------------ the client
class GatewayClient:
    def __init__(self):
        self._clients: dict[tuple[str, str, float], Any] = {}
        self._lock = threading.Lock()

    def sdk(self, identity: str):
        """Anthropic SDK client bound to the gateway and one identity's virtual key. SDK retries are OFF."""
        import anthropic

        s = get_settings()
        key = _key_for(identity)
        ck = (identity, s.litellm_base_url, s.llm_request_timeout_seconds)
        with self._lock:
            c = self._clients.get(ck)
            if c is None or c.api_key != key:
                # An explicit api_key is "total" in SDK 2.x: no ANTHROPIC_API_KEY / AUTH_TOKEN / profile is read from the
                # environment, so no ambient credential can ride along to the gateway.
                c = anthropic.Anthropic(base_url=s.litellm_base_url, api_key=key, max_retries=0, http_client=http_client(),
                                        timeout=s.llm_request_timeout_seconds)
                self._clients[ck] = c
            return c

    def create(self, ctx: CallContext, *, alias: str, system: str, messages: list[dict], max_tokens: int,
               output_format: dict | None = None, tools: list[dict] | None = None, deadline: float | None = None,
               stream: bool | None = None, seq: int | None = None) -> LLMResult:
        s = get_settings()
        client = self.sdk(identity_for(ctx.agent_id))
        kw: dict[str, Any] = {"model": alias, "max_tokens": max_tokens, "system": system, "messages": messages,
                              "extra_body": {"litellm_metadata": {"tags": ctx.tags()}}}
        if output_format is not None:
            kw["output_config"] = {"format": output_format}
        if tools:
            kw["tools"] = tools
            kw["tool_choice"] = {"type": "auto"}  # forced tool_choice is rejected by current Claude models
        use_stream = stream if stream is not None else max_tokens > STREAM_ABOVE_MAX_TOKENS
        deadline = deadline or (time.monotonic() + s.llm_request_timeout_seconds * (s.llm_max_retries + 1))
        retries = 0
        t0 = time.monotonic()
        with admission.slot(ctx.agent_id, min(s.llm_admission_wait_s, max(0.1, deadline - time.monotonic()))):
            while True:
                kw["extra_body"] = {"litellm_metadata": {"tags": ctx.tags(seq=seq, att=retries)}}  # per attempt (MA-1)
                ta = time.monotonic()
                try:
                    msg, headers = self._send(client, kw, use_stream)
                    res = self._result(msg, headers, alias, retries, t0)
                    log_call(ctx, seq=seq, att=retries, alias=alias, status="ok", model=res.model, call_id=res.call_id,
                             tokens=(res.input_tokens, res.output_tokens), cost_usd=res.cost_usd,
                             ms=int((time.monotonic() - ta) * 1000))
                    return res
                except Exception as exc:  # noqa: BLE001 - classified below; never logged with content
                    err = exc if isinstance(exc, GatewayError) else classify(exc)
                    err.retries = retries
                    wait = self._next_wait(err, retries, deadline)
                    log_call(ctx, seq=seq, att=retries, alias=alias, status=err.category, call_id=err.call_id,
                             ms=int((time.monotonic() - ta) * 1000))
                    log.warning("llm call failed agent=%s purpose=%s alias=%s category=%s status=%s retry=%s wait=%s call_id=%s step=%s seq=%s",
                                ctx.agent_id, ctx.purpose, alias, err.category, err.status, retries, wait, err.call_id,
                                ctx.step_id, seq)
                    if wait is None:
                        raise err from (None if isinstance(exc, GatewayError) else exc)
                    _sleep(wait)
                    retries += 1

    @staticmethod
    def _send(client, kw: dict, use_stream: bool):
        if use_stream:
            with client.messages.stream(**kw) as st:
                msg = st.get_final_message()
                return msg, dict(st.response.headers)
        raw = client.messages.with_raw_response.create(**kw)
        return raw.parse(), dict(raw.headers)

    @staticmethod
    def _next_wait(err: GatewayError, attempt: int, deadline: float) -> float | None:
        """Seconds to wait before retrying in-call, or None to stop here (and let fallback / the task queue decide)."""
        from app.platform.model_routing import RETRY_IN_CALL

        s = get_settings()
        if err.category not in RETRY_IN_CALL or attempt >= s.llm_max_retries:
            return None
        if err.retry_after_s is not None:
            if err.retry_after_s > s.llm_retry_max_wait_s:
                return None  # long retry-after: hand it to the task queue rather than holding a worker
            wait = err.retry_after_s + random.uniform(0, 0.5)
        else:
            wait = random.uniform(0, min(s.llm_retry_max_wait_s, 1.0 * 2 ** attempt))  # exponential, full jitter
        if time.monotonic() + wait >= deadline:
            return None
        return wait

    @staticmethod
    def _result(msg, headers: dict, alias: str, retries: int, t0: float) -> LLMResult:
        h = {k.lower(): v for k, v in headers.items()}
        cost = h.get("x-litellm-response-cost")
        try:
            cost_usd = float(cost) if cost not in (None, "", "None") else None
        except ValueError:
            cost_usd = None
        return LLMResult(message=msg, alias=alias, model=h.get("x-litellm-model-name") or msg.model,
                         input_tokens=msg.usage.input_tokens, output_tokens=msg.usage.output_tokens, retries=retries,
                         duration_ms=int((time.monotonic() - t0) * 1000), call_id=h.get("x-litellm-call-id"), cost_usd=cost_usd,
                         headers={k: v for k, v in h.items() if k.startswith("x-litellm-") and "key" not in k})


_client: GatewayClient | None = None
_client_lock = threading.Lock()


def client() -> GatewayClient:
    global _client
    with _client_lock:
        if _client is None:
            _client = GatewayClient()
        return _client


def gateway_health(timeout_s: float = 3.0) -> dict:
    """Liveness/readiness of the gateway (no key needed, no model call, no tokens). Never calls /health, which
    sends a real request to every model."""
    import httpx

    s = get_settings()
    out: dict[str, Any] = {"mode": s.llm_mode, "base_url": s.litellm_base_url}
    if s.llm_mode != "gateway":
        out["status"] = "not_used"
        return out
    try:
        r = httpx.get(f"{s.litellm_base_url.rstrip('/')}/health/readiness", timeout=timeout_s)
        body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        # v1.112.1 answers {"status": "healthy", "db": "connected"}; without its DB it cannot check keys (fail closed)
        healthy = r.status_code == 200 and body.get("status") == "healthy" and body.get("db") == "connected"
        out.update(status="ok" if healthy else "degraded", http_status=r.status_code, db=body.get("db"))
    except Exception as exc:  # noqa: BLE001
        out.update(status="unreachable", error=type(exc).__name__)
    return out
