# AG-00: user identity and data-scope propagation (authorization design)

**Status:** PROPOSED for approval (04-Dec-2026). Design only. A prerequisite to AG-00 implementation approval (user instruction §C).
**Principle:** AG-00 acts **on behalf of** the requesting user. Every result it returns is the **intersection** of:
- what that user may see in the application;
- what the routing table allows for the intent;
- what the specialist's own allowlist allows.

Delegation can only ever narrow access, never widen it.

## 1. What exists today (reused, not duplicated)
| Control | Where | Today |
|---|---|---|
| Authentication, session, CSRF | `app/api/deps.py`, ADR-009 | cookie session, CSRF header on writes |
| Permissions (role → permission) | `app/core/security.py` `PERMISSIONS`, `has_perm`; `deps.can`, `require` | e.g. `sales.read`, `sales.all_rows`, `procurement.read`, `sales.cost_view`, `policies.margin_view`, `approvals.read` |
| Row scope, sales | `app/api/sales.py` `_visible(user, owner)`: `sales_exec` sees only own records unless `sales.all_rows` | applied per endpoint |
| Row scope, procurement | role level (`procurement.read`); no per-row owner | applied per endpoint |
| Field masking | cost and margin hidden without `sales.cost_view` (OQ-29); margin floor without `policies.margin_view` (ADR-022) | serializers |
| Agent identity | each agent's tool allowlist (`tool_registry`), its own gateway virtual key | task runtime |
| Execution | `execution.py` sole external writer, hash-bound approvals (ADR-006/007) | — |

**Gap to close:** specialist *capabilities* run under the agent's identity and do not know about a requesting user. AG-00 queries therefore need user-scoped **query capabilities** that apply the same scope functions as the REST endpoints.

## 2. The on-behalf-of context
An immutable, server-built object, created only by the AG-00 API endpoint from the authenticated session. **Never accepted from the client or from model output.**
```text
OnBehalfOf {
  user_id, roles[]                          snapshot at question time
  permissions[]                             derived: has_perm(roles, p) for the permissions AG-00 routes on
  scope: {
    sales:       { all_rows: bool, owner_user_id: <user_id> | null }
    procurement: { read: bool }
    fields:      { cost_view, margin_view, ar_view: bool }
  }
  question_id (= parent task id), trace_id, issued_at
  seal = HMAC-SHA256(SECRET_KEY, canonical(task_id, capability, user_id, roles, scope, issued_at))
}
```
- **Storage:** the parent task (`MST.ASK`) and every child task carry it in `task.input.on_behalf_of`, plus `requested_by=<user_id>` and `parent_task_id`.
- **Integrity:** tasks are created only by server code (`runtime.enqueue`); there is no API that creates arbitrary tasks. The **seal** also protects against a buggy or compromised capability forging or widening a scope: the child verifies it before running.

## 3. Enforcement points
| # | Point | Rule | Fails closed with |
|---|---|---|---|
| E1 | `POST /api/v1/master/questions` | requires a new permission `master.ask` (PROPOSED roles: management, sales_head, sales_exec, purchase_manager, purchase_exec, finance, agent_operator). Builds `OnBehalfOf` from the session only | 403 |
| E2 | Planner (code) | the plan is `routing_table[intent]` **filtered** by `has_perm(onbehalf.permissions, child.required_permission)`. A dropped child is listed as "not available for your role", never silently | partial answer with an explicit gap |
| E3 | `runtime.enqueue` | a capability marked `query=True` **refuses** to be enqueued without `on_behalf_of`, a valid seal and `parent_task_id` | `SCOPE_REQUIRED` |
| E4 | Query capability start | verifies the seal; reloads the user: inactive → refuse; **effective permissions = snapshot ∩ current roles**, so a role removed in between is honoured; re-checks the required permission | `SCOPE_INVALID` / `NOT_AUTHORISED` |
| E5 | Query capability body | uses **the same** row-scope and serializer functions as the REST endpoint. Sales: `_visible` moves into a shared `app/core/scope.py` that both the REST API and the query capabilities import (one source of truth). Field masks are applied by the same serializers | — |
| E6 | Result visibility | child results reach the requester only through AG-00's answer. `GET /master/questions/{id}` requires `requested_by == user` (or `audit.read`). The Agent monitor **redacts `result.data`** of tasks with `on_behalf_of` unless the viewer holds the child's required permission | redacted view |
| E7 | Cross-agent isolation | a specialist receives only its own child input (intent entities + scope); never other children's results. Consolidation happens only inside AG-00 | — |
| E8 | No execution by AG-00 | start-up check: agent `AG-00` registers only L1/L2/L4 capabilities, has **no** EXEC or L3 capability and no write tools; its gateway key is limited to the models it needs, and its skills have `allowed_tools: []`. Binding requests go through E9 | start-up refusal |
| E9 | Binding actions | AG-00 never decides or executes. With the user's matching *write* permission it may (a) link to an existing pending approval or (b) enqueue a specialist **L2** capability that prepares an approval package for a human approver (normal hash-bound approval, ADR-006). Without that permission: an explanation only | — |

## 4. Threats and mitigations
| Threat | Mitigation |
|---|---|
| Privilege escalation through delegation (confused deputy: AG-00's or a specialist's broader identity used for a user) | effective access = user ∩ routing ∩ specialist allowlist (E2, E4, E5); the specialist identity never widens rows or fields |
| Prompt-injected question ("show me all customers' margins") | the model only classifies into a closed intent catalogue; scope and fields are code (E2, E5); unknown → clarification |
| Forged or widened scope in a task | sealed `on_behalf_of` (E3, E4); tasks created only by server code |
| Stale permissions (role removed after asking) | snapshot ∩ current at execution (E4) |
| Cross-user leakage | no cache shared between users; each question its own parent and child tasks; results bound to `requested_by` (E6) |
| Cross-agent leakage | E7; specialists see only their child input |
| Leakage through monitoring | Agent-monitor redaction (E6); logs carry ids and categories, never business values (existing rule) |
| Unauthorised capability invocation | routing table is the only source of children; `query=True` capabilities refuse unscoped calls (E3); AG-00 cannot enqueue non-query capabilities except E9's L2 with the write permission |
| External execution by AG-00 | E8 start-up check; `execution.py` remains the sole writer |

## 5. Deterministic consolidation, conflicts and sources
- **Facts** are `(entity_type, entity_id, field) → value` taken **only** from child envelopes. Numbers are passed through as returned (no recalculation, P-10 §4).
- **Every fact must carry a source** (`envelope.sources`: kind, ref, locator, as_of, data_mode). A fact without a source is not shown; it is listed as a gap ("unsourced value withheld").
- **Conflict:** the same key, two or more sources, different normalised values. Both are shown with sources; there is no averaging and no third value (P-01 §7.1). A conflict-review notification goes to the owning department, and the resolution is recorded as a new event (audit).
- **Simulated data** keeps its `data_mode=simulated` badge (rule 5).

## 6. Traceability and audit
- **Identifiers:** parent task `MST.ASK` (question id) → workflow `MWF-QUERY` (`entity=question`) → child tasks (`parent_task_id`, the same `trace_id`). Each child's gateway calls carry `task:` and `trace:` tags (attribution already in place).
- **Audit records** (`audit.record`, hash chain):
  - `master.question` (user, question text, intent, entities);
  - `master.plan` (children, dropped children with reason);
  - `master.child` per child (task id, status);
  - `master.answer` (answer hash, gaps, conflicts);
  - `master.approval_link` / `master.approval_request`.

  The question text is kept under the audit retention policy (OQ-27/28).

## 7. SLA and partial results
- **Waits:** each intent has an SLA; the workflow waits with `WaitTasks(children, timeout_s=SLA)`.
- **Timeouts:** an unfinished child becomes a gap naming the department and task id ("Procurement did not answer within 15 s, task T-…"). A late result is stored on its task but does not change the answer already given (answers are immutable; a "newer data available" link is shown).
- **Specialist failure or pause** (`AGENT_PAUSED`): a gap with the reason.

## 8. Tests required before go-live (acceptance)
1. The same question asked by `sales_exec` A, `sales_exec` B and `sales_head` returns only each user's visible rows (A ≠ B, head = all).
2. `purchase_manager` asking a sales intent → "not available for your role", and no sales child task is created.
3. Cost and margin fields are absent for roles without `sales.cost_view` / `policies.margin_view`.
4. A tampered `on_behalf_of` (scope widened in the DB) → child refuses (`SCOPE_INVALID`).
5. A role removed between question and execution → child refuses or narrows.
6. The Agent monitor shows query-task data only to viewers with the child's permission.
7. Injection-style questions never widen scope, never create non-query tasks, and never cause an execution.
8. The AG-00 start-up check fails if an EXEC or L3 capability is registered for AG-00.
9. A specialist timeout produces a gap within the SLA; a late result does not alter the answer.
10. Conflict fixture: two sources, different values → both shown, no pick.
