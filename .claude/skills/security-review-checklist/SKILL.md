---
name: security-review-checklist
description: Security review for this repo - prompt injection, approval bypass, tool/skill privilege, secrets, RBAC/row-level access, external sends and file handling (P-09 §3, SA-FR-28, PR-FR-31). Use before enabling a real mailbox, SMTP, the Claude provider, or merging changes to approvals, execution, tools or skills.
---
# Security review checklist

Untrusted content (P-09 §3)
- All email/attachment/supplier text passes through `llm.wrap()`; prompts include SKL-PL-01/02 (`build_prompt` order); `grounding.suspected_instructions` backstop is applied and alerts are visible.
- Red-team: add an injection case to the skill's `examples/eval.jsonl` (`critical: true`) and a TestClient test showing no price/approval/send change.

Authority
- Approvals: hash + version bound, no self-approval, role matrix by band; the model never decides; emails saying "approved" have no effect.
- `execution.py` is the only external writer; `MAIL_MODE=smtp` requires `ALLOW_EXTERNAL_SEND=true`; emergency stop blocks sends.
- Tools: no SQL/shell/HTTP/file tools; EXEC tools refuse non-execution callers; skills cannot list EXEC tools or tools outside the agent allowlist (`skills check`). Guardrail skills cannot be disabled.

Platform
- Secrets only from environment (`.env` never committed); no secrets in prompts, logs or artifacts.
- RBAC + row-level isolation; cost/AR masked; CSRF on mutations; session TTL; login rate limit/lockout.
- Attachments served as downloads with `nosniff`; size limits; AV scanning still open (DP-16).
- LLM budget cap (`LLM_DAILY_BUDGET_INR` and policy, stricter wins); provider opt-in only (OQ-18).

Output: findings with exploit scenario, impact and fix; do not weaken a control for a demo.
