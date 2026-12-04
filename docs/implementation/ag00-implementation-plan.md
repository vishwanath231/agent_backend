# AG-00 Master Agent: implementation plan and acceptance criteria

**Status:** PROPOSED. **Not started.** Gated on separate approval of:
1. the AG-00 BRD reconciliation (needs the original BRD, D-2);
2. `ag00-authorization-design.md`;
3. this plan.

**Architecture (approved decisions D-1, D-4, D-5, D-6):**
- deterministic routing;
- no conversation memory;
- the existing workflow engine, task bus, scheduler, approvals and audit;
- a separate gateway key.

**Restrictions (§D):** no LangGraph orchestration, no checkpointers, no LangSmith, no autonomous supervisor or agent mesh, no new infrastructure, no change to deterministic business logic.

## Scope (provisional Phase 1)
The five read-only intents I-01…I-05 of `ag00-brd-reconciliation.md` §2 over AG-02 and AG-04. Not in scope: reports, attention ranking, overview, other departments, conversation memory.

## Milestones
| # | Deliverable | Content (no business-logic change) | Acceptance criteria | Tests |
|---|---|---|---|---|
| M0 | Gate | AG-00 BRD obtained and reconciled; intents, SLAs and OUT-M-01 confirmed; authorisation design and P-10 amendment approved | written approvals | — |
| M1 | Shared scope + query capabilities | `app/core/scope.py` (the sales row-scope predicate and field masks, moved from `api/sales.py` and used by both REST and queries, with REST behaviour unchanged); 5–6 `query=True` L4 capabilities (§2 of the reconciliation) over the existing list services; `OnBehalfOf` builder + seal; enqueue and execution checks E3/E4 | REST responses byte-identical before and after (existing tests unchanged and green); query results equal the REST list for the same user | existing API suites; new scope tests 1–5 (authorization design §8) |
| M2 | AG-00 package | `app/agents/master/`:<br>• intent skill SKL-MS-01 (closed catalogue, `fast-model`, `allowed_tools: []`, eval set);<br>• routing table (versioned data in code);<br>• generic workflow `MWF-QUERY` (plan → fan-out → `WaitTasks(SLA)` → consolidate → respond or clarify);<br>• deterministic consolidation with sources, gaps and conflicts;<br>• audit events;<br>• start-up check E8 | routing evals 100 % on the labelled set; 0 non-query tasks created by injection questions; consolidation equals the children's values exactly; conflict fixture shows both values | unit + `test_postgres` concurrency for `MWF-QUERY`; routing evals (fixture provider); harness tests through the gateway (mock upstream) on both runtimes |
| M3 | Gateway identity (D-6) | `keys.yaml` entry `ag00-master`:<br>• agent_id AG-00, team member;<br>• models `[fast-model]` (intent; optional wording);<br>• rpm 20, tpm 40k, max_parallel 4;<br>• daily budget USD 1.00, expiry 90 d;<br>• tags `agent:AG-00`.<br>App identity `AG-00` → `LITELLM_MASTER_AGENT_API_KEY` (agent key only, never the master key) | key provisioned with `--check` 0 drift; AG-00 calls attributed in `agent_runs` and in the spend log; AG-00 cannot call `standard-model` or tools | harness: key limits and model refusal |
| M4 | API + UI | `POST /api/v1/master/questions` (`master.ask`, CSRF); `GET /master/questions/{id}` (requester or `audit.read`); SSE progress; Agent-monitor redaction E6. agent-frontend: chat panel showing agents asked, task ids, gaps, conflicts, sources; pin to dashboard (P-05 §5.2) | first token (plan + task ids) p95 < 5 s on the Chapter 13 data with the fixture provider; RBAC tests 1–3, 6 | API tests; Playwright mock flow + axe; first-token timing test |
| M5 | Verification | UAT on the Chapter 13 data for I-01…I-05 with each role; security tests 1–10; a live check of SKL-MS-01 on Haiku within an approved budget (≈ USD 0.02) | all acceptance criteria of `ag00-authorization-design.md` §8 pass; UAT signed (Sales Head, Purchase Manager, Management) | full regression on both runtimes; live check (separate approval) |

## Effort (indicative)
M1 1 week · M2 1.5 weeks · M3 1 day · M4 1 week · M5 0.5 week. **About 4.5 weeks after M0.**

## Phase 1 acceptance criteria (summary)
1. Each of I-01…I-05 is answered on the Chapter 13 data with sources, task ids, agents asked, and gaps for missing or simulated departments.
2. Results per user equal what the same user sees in the specialist screens: rows and fields, including masking.
3. No privilege escalation, cross-user or cross-agent leakage, unauthorised capability, or external execution (security tests 1–10).
4. Conflicts are shown with both sources; nothing is averaged or chosen.
5. A specialist timeout gives a partial answer within the SLA.
6. The whole flow is traceable: parent → workflow → children, with one trace id, audit events and gateway attribution under `agent:AG-00`.
7. First token p95 < 5 s; 50 concurrent users on the fixture provider without lost tasks.
8. The full backend and frontend regression is green on both runtimes; no business-logic change.
