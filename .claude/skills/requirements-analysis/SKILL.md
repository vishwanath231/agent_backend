---
name: requirements-analysis
description: Trace a feature or change in this repo back to the AG-02/AG-04 source documents (SA-FR, PR-FR, SA-BR, PR-BR, OQ, TC ids) before building it. Use when asked what a requirement says, whether something is in scope, or before starting any new capability, rule or screen.
---
# Requirements analysis (AG-02 / AG-04)

Sources, in order of authority (never modify them):
1. `AG-02_AG-04_Complete_Agent_Design_and_Implementation.docx` — the implementation document.
2. `playbook-pdf/` — program playbooks P-00…P-11 and per-agent BRDs.
3. Our derived analysis: `docs/analysis/requirements-analysis.md`, `requirements-traceability.md` (RTM), `conflicts-and-gaps.md`, `docs/implementation/open-questions.md`.

Steps
1. Extract text once into the session scratchpad (python-docx / pypdf) and grep it; do not paste whole documents into context.
2. Find the requirement row (`| SA-FR-07 |`), its business rules, outputs (OUT-*), approvals (AP-*), tests (TC-*/UAT-*) and the chapter that defines the capability.
3. Check the RTM row: status (Covered / Partial / Not built) and the test that proves it.
4. Check `open-questions.md` and `conflicts-and-gaps.md` for an OQ or C-xx default that applies.
5. Write down: requirement ids, the deterministic rules (they go in code), what the model may do (classify/extract only), approvals needed, and the acceptance tests.

Rules
- Cite ids exactly; never invent one. Anything new is labelled PROPOSED or ASSUMPTION in `docs/`.
- If the documents disagree, record a C-xx entry in `conflicts-and-gaps.md` with both sources and the default chosen.
- Update the RTM and `implementation-progress.md` when scope or status changes.
