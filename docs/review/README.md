# Requirements, architecture and application review — 04-Dec-2026

An independent review of the AG-02 / AG-04 application against the original playbooks (`playbook-pdf/`) and the implementation document. **Analysis only: no code, database, UI or source document was changed.** Recommendations take effect only after the decisions in `final-validated-scope.md` §6 are made.

## Read in this order

| # | Document | Answers |
|---|---|---|
| 1 | [final-validated-scope.md](final-validated-scope.md) | What the application should be; decisions needed |
| 2 | [before-and-after-comparison.md](before-and-after-comparison.md) | Measured counts now vs proposed |
| 3 | [implementation-optimization-plan.md](implementation-optimization-plan.md) | Staged work, effort, risk, verification |
| 4 | [requirements-audit.md](requirements-audit.md) | Business requirements with sources, users, classification |
| 5 | [feature-validation-matrix.md](feature-validation-matrix.md) | KEEP / SIMPLIFY / MERGE / REMOVE / DEFER / ADD per feature |
| 6 | [missing-requirements.md](missing-requirements.md) | Documented requirements not met, and defects |
| 7 | [frontend-screen-audit.md](frontend-screen-audit.md) | Every screen: needed? where should it live? |
| 8 | [optimized-navigation.md](optimized-navigation.md) | Proposed sidebar and sitemap |
| 9 | [agent-capability-review.md](agent-capability-review.md) | What each agent does; where the LLM is (and is not) used |
| 10 | [skills-and-tools-inventory.md](skills-and-tools-inventory.md) | Runtime skills, tools, MCP |
| 11 | [workflow-review.md](workflow-review.md) | WF-01, WF-02, WF-04 step by step |
| 12 | [database-and-api-review.md](database-and-api-review.md) | 54 tables, 99 endpoints |
| 13 | [architecture-review.md](architecture-review.md) | Services and infrastructure |
| 14 | [security-and-governance-review.md](security-and-governance-review.md) | Controls kept; findings F-01…F-11 |

## Main conclusions

1. **The agents are right-sized.** The model is used only for classification and extraction (6 skills); everything else is deterministic code, as P-10 §4 requires. No agent, workflow or job should be removed.
2. **The UI is over-built.** 29 sidebar items mirror the implementation document's screen IDs one-for-one; four pages duplicate another page's data. Proposed: 16 items (7 per typical user), with no capability lost.
3. **Some unused registrations remain:** 9 of 13 tools are never called, and 5 runtime skills can be merged.
4. **Real gaps are small but important:** no SLA tracking, supplier reminders and delay follow-ups cannot be sent, follow-up emails have no approval record, an event-handler defect on order confirmation, incomplete daily summaries, and dashboard counts that are wrong at volume.

The requirements traceability matrix (`docs/analysis/requirements-traceability.md`) has a new section linking each requirement to these decisions.
