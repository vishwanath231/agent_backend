---
name: architecture-review
description: Review a proposed or implemented design in this repo against the ADRs and non-negotiable rules (single external writer, hash-bound approvals, deterministic logic in code, skills cannot widen permissions). Use before merging a new module, workflow, adapter or cross-agent interaction.
---
# Architecture review

Read first: `docs/architecture/architecture-decisions.md` (ADR-001…012), `system-hld.md`, `agent-architecture.md`, `skills-architecture.md`, CLAUDE.md "Non-negotiable rules".

Checklist
- **External writes** only through `app/platform/execution.py` with an `execution_key`, approval verification and emergency-stop checks. Grep for `smtplib`, `httpx.post`, new EXEC tools.
- **Agents never call each other directly**: cross-agent work goes through `runtime.enqueue` (peer task) or `events.publish` + subscriptions.
- **Workflow state** lives in `platform/workflow.py` steps (Goto/WaitTasks/WaitApproval/WaitEvent/Finish); no hidden state in module globals.
- **Approvals** bound to artifact id + version + content hash (`approvals.create` / `verify_for_execution`); an edit supersedes.
- **Deterministic logic** (quantities, prices, landed cost, scores, dates, bands) in services; model output is schema-validated and grounded (SVC-22).
- **Runtime skills** (`backend/skills`) are content; they can only narrow tools (`allowed_tools`), never grant EXEC tools or tools outside the agent allowlist; `python -m app.platform.skills check` is clean.
- **Data mode honesty**: fixture/stub data carries `data_mode=simulated`.
- **Idempotency** on inbound mail (message id), events (`dedupe_key`), tasks (`idempotency_key`) and sends.
- **Schema change** has an Alembic revision; `alembic check` clean.

Output: findings ranked by risk with file:line, the ADR or rule broken, and the smallest fix. Propose a new ADR when a decision changes.
