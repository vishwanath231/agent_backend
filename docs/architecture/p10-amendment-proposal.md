# Proposed amendment to P-10 (Agent Development Handbook) §4: Master planner routing

**Status:** PROPOSED for approval (architecture board / programme owner). It follows the user decision D-1 of 04-Dec-2026: deterministic routing for AG-00.
**Original documents are not modified** (CLAUDE.md, source of truth). The amendment is recorded here, and in the AG-00 BRD once that is available.

## Current text (P-10 §4 "What the model is allowed to own vs code")
| Code must own | Model may own |
|---|---|
| RBAC and tenancy filters | **Which peer capability to request (Master planner)** |

## Proposed text
| Code must own | Model may own |
|---|---|
| RBAC and tenancy filters; **which peer capabilities a request needs (Master routing table), and whether the user may receive their results** | **Classifying a Master request into one intent of a closed, versioned catalogue, and extracting its entities (schema-validated)** |

Add to §4, after the table:
> **Master routing (amendment, 04-Dec-2026).** The Master Agent's planner is deterministic. A language model may classify a request into an intent from the approved catalogue and extract typed entities. Which specialist capabilities are invoked, with what scope, is decided by a versioned routing table in code, filtered by the requesting user's permissions. An unknown or ambiguous request leads to a clarifying question or a "not supported" answer, never to a model-composed plan. Changes to intents or routing are code changes, reviewed and covered by routing evaluations (§8).

## Rationale
1. **Authorisation:** a plan chosen by a model could request capabilities the user may not use, or combine data across scopes. Code routing filtered by permissions (`ag00-authorization-design.md` E2) prevents this by construction.
2. **Determinism and audit:** the same question gives the same plan, so routing evals (§8) become exact assertions, and the audit shows a reproducible plan.
3. **Prompt-injection resistance:** text in a question cannot add specialists or widen scope (P-09 §3).
4. **Consistency with P-01 §2:** every cross-department request stays a visible task on the bus, chosen by policy, not by inference.

## Impact
- **P-11:** MST.INTERPRET_REQUEST (L4) is unchanged in scope; MST.ROUTE_AND_ASSIGN stays L4 but is code-owned.
- **P-01 §6.1:** steps unchanged.
- **P-10 §8:** routing evals now test intent classification plus the deterministic table.
- **Cost of flexibility:** a new kind of question needs a catalogue entry (a code change) before AG-00 can answer it; it does not improvise. This is accepted as the safer trade-off for Phase 1.
