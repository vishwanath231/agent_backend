---
name: tool-development
description: Add or change a typed agent tool (TL-SA-*, TL-PR-*, TL-PL-*) in backend/app/agents/tool_registry.py with kind, effect, allowlist, timeout and retry. Use when a capability or runtime skill needs a new read or internal-write function.
---
# Tool development

Registry: `backend/app/platform/tools.py` (`@tool`, `tools.call`), entries in `backend/app/agents/tool_registry.py`. Spec: implementation doc Chapter 15 (§15.3 allowlists, §15.4 registry).

Rules
- One narrow, typed function per tool over one table or service. No generic SQL, shell, HTTP or file tools.
- `kind=LLM` (may be offered to a model; read-only), `CODE` (deterministic callers), `EXEC` (external write; only `execution.py` may run it, `caller="execution-service"`). EXEC tools must be `WRITE_EXTERNAL`.
- `agents={...}` is the allowlist; match §15.3. Set `timeout_s` and `Retry(attempts, base_s)`; raise `ToolError(code=..., extra={"retryable": ...})` with a Chapter 15 error code.
- Inside a runtime skill scope only that skill's `allowed_tools` pass; add the tool id to the skill front matter if the skill needs it, and re-run `python -m app.platform.skills check`.

Steps
1. Use the documented TL id; write the function; register with `@tool(...)`.
2. Call it with `tools.call(db, agent_id, "TL-..", task_id=..., **kwargs)` so the call is logged in `tool_calls`.
3. Tests: allowed agent succeeds, other agent gets `TOOL_NOT_ALLOWED`, skill without it gets `SKILL_TOOL_NOT_ALLOWED`.
