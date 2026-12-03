---
name: agent-evaluation
description: Measure AG-02/AG-04 model-backed skills (classification, enquiry and quotation extraction, reply intent, ETA) with the skill eval runner, on the fixture provider or, with explicit approval, the Claude provider. Use when changing a runtime skill, a schema, the model, or before enabling LLM_PROVIDER=anthropic.
---
# Agent evaluation

Runner: `python -m app.platform.skill_eval [--skill SKL-SA-02] [--json] [--yes]` (from `backend/`). Datasets: `backend/skills/*/examples/eval.jsonl`. Thresholds: `eval.min_accuracy` in each SKILL.md; every `critical` case must pass.

Steps
1. Fixture provider (default, free): run all; it validates the pipeline (skills + gateway + grounding) but is rule-based — its scores say nothing about model quality.
2. Claude provider: needs the user's approval for spend (OQ-18/19). Set `LLM_PROVIDER=anthropic`, `ANTHROPIC_API_KEY`, a low `LLM_DAILY_BUDGET_INR`, use a scratch `DATA_DIR`, run with `--yes`. Report accuracy, failures, and cost from `agent_runs`.
3. Add cases from real (anonymised) mail before trusting a number: complete, missing qty, multi-line, two contacts, target price, deviations, injection.
4. Compare against the previous skill version; a drop below the threshold blocks the change.
5. Record executed results only in `docs/implementation/testing-status.md`.

Never put customer data in the repo unanonymised; never run the Claude provider in CI without approval.
