---
name: agent-development
description: Add or change an AG-02 (sales) or AG-04 (procurement) capability, workflow step or peer interaction in backend/app/agents. Use when implementing SA-FR / PR-FR behaviour, a new @capability, or a WF-01/WF-02/WF-04 step.
---
# Agent development

Where things live
- Capabilities: `backend/app/agents/sales/capabilities.py`, `backend/app/agents/procurement/capabilities.py` (`@capability("SALES.X", "AG-02", "L1".."L4")`).
- Deterministic services: `agents/*/service.py`; workflows: `agents/sales/wf01.py`, `agents/procurement/workflows.py`; peers: `agents/stubs/peers.py` (simulated AG-03/05/08).
- Model calls: `agents/*/extraction.py` via `skills.structured(...)` only (prompt comes from a runtime skill).

Steps
1. Run the requirements-analysis skill; note autonomy level (L1 advise, L2 draft, L3 execute with approval, L4 automatic) from the doc.
2. Write the handler: read with `ctx.db`, return `ok(...)`/`fail(...)` envelopes (P-02); gaps → `missing_fields` (`completed_with_gaps`), conflicts with both values.
3. Business arithmetic in a service function with a unit test; never in a prompt.
4. Any customer/supplier text → `llm.wrap()` + a runtime skill (see skill-development). Ground numbers (`grounding.grounded`).
5. Sending/ERP: build the artifact, `approvals.create(...)`, then an L3 capability that calls `execution.execute_send(...)`.
6. Wrap skill-backed steps in `skills.execute(db, AG, "SKL-..", capability=ctx.capability, task_id=ctx.task.id)`; call tools with `tools.call`.
7. Every state change: `audit.record(...)`; events with a `dedupe_key`.
8. Tests: extend `tests/test_xwf01_scenario.py` or `tests/test_failure_paths.py`; run `pytest -q` and `ruff check app tests`.
