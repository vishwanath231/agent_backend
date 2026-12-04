# Security and governance review

_Review date: 04-Dec-2026. Files read: `app/core/security.py`, `app/platform/{approvals,execution,controls,policies,audit,grounding}.py`, `app/api/{approvals,platform,sales}.py` (gating and mutation paths), `agent-frontend/src/constants/{screens,roles}.ts`. Sources: P-02 §7–8, P-04 (all), P-06 §2, P-09 §3._

**Principle applied:** an administrative *screen* can be merged or hidden; a security *mechanism* cannot be removed. Every control below is enforced in the backend; the UI only hides what the API would refuse anyway.

## 1. Controls that are in place and must be kept

| Control | Requirement | Evidence | Status |
|---|---|---|---|
| Argon2id passwords, server-side sessions, CSRF double-submit, login rate limit | P-09 §3 | `core/security.py` | TESTED |
| RBAC (19 permissions × 11 roles), row-level visibility for sales rows, cost/margin and AR hidden by role | P-09 §3, P-06 §2, OQ-20/29 | `PERMISSIONS`, `_visible`, `fail::rbac_cost` | TESTED |
| Approval bound to artifact id + version + SHA-256; edit supersedes; stale hash refused | P-02 §7.3, P-04 §7.7 | `approvals.decide`, `verify_for_execution` | TESTED |
| No self-approval; same person cannot approve two stages | P-04 §5.2, §9 | `approvals.py:211,217` | TESTED |
| Approver must hold the band's role (or a current delegation) | P-04 §5, §5.2 | `_user_can_act` | TESTED (delegation untested) |
| Approval expiry = min(7 days, validity) | P-04 §7 | `approvals.create`, JOB-05 | IMPLEMENTED (untested) |
| Only the execution service writes externally; idempotent `execution_key`; emergency stop and pause checked first | P-02 §8, P-04 §7 | `platform/execution.py`, EXEC tools refuse | TESTED |
| Real sends need `MAIL_MODE=smtp` **and** `ALLOW_EXTERNAL_SEND=true`; stubs never send | P-03 §8.5, P-04 §11 test 7 | config + execution | TESTED |
| Untrusted content wrapped; guardrail skill in every prompt; deterministic injection backstop raises a conflict; LLM has no write tools | P-09 §3 prompt-injection BRD | `llm.wrap`, SKL-PL-01, `grounding.suspected_instructions` | TESTED (mock and gateway-with-mock-upstream; **no live red-team**) |
| Extracted numbers must appear in the source text | P-02 §4 | `grounding.grounded` | TESTED |
| Append-only, hash-chained audit log; app DB role cannot UPDATE/DELETE it | P-04 §8 | migration 0003/0008, trigger | TESTED |
| Emergency stop, agent/capability pause with reason | ID §19.16 | `controls.py`, `/emergency-stop` | TESTED |
| Duplicate mail/event/send suppression | P-00 §8.5, P-02 §5 | idempotency keys, dedupe keys | TESTED |
| Provider key only in the gateway; app holds per-agent virtual keys | ADR-016 | `llm_client.py`, gateway README | TESTED (mock upstream) |
| Dev-only endpoints (mail simulator, run-job, fault injection) refused outside dev | — | `api/platform.py:83,327,379` | IMPLEMENTED |

## 2. Findings

| ID | Severity | Finding | Requirement | Evidence | Recommendation |
|---|---|---|---|---|---|
| F-01 | **High** | Customer follow-up emails are sent with **no approval record and no content hash**. The salesperson can edit subject and body freely; the audit entry stores the subject only | AG-02 §5 "Follow-up email to customer is L2/L3"; P-01 §4 "L3 never runs without a stored approval record"; P-04 §1 "approved actions recorded with … artifact version" | `api/sales.py:357-374` (`approval_action=None`) | Decide OQ-16. Minimum (no workflow change): store the sent body's SHA-256 and the template version in the execution and audit records. Preferred: a matrix row "follow-up send, B1, owner salesperson may approve own draft" so the existing engine records it (P-04 §5.2 allows the requester to approve when the matrix says so) |
| F-02 | **High** | Supplier reminders and WF-04 follow-ups cannot be sent at all, so suppliers are chased outside the system (untracked, unaudited email) | PR-BR-07, PRC.REMIND_SUPPLIER L2/L3, P-00 §8.5 | `procurement/capabilities.py:253-271`, screen-coverage UI-PR-12 | Add the send path through the execution service (missing-requirements M-02, M-03) |
| F-03 | Medium | The approval matrix and bands can be changed by one `platform_admin` with no second person and no `If-Match` | P-04 §5.1 "to be signed by Finance", "controlled configuration table" | `api/platform.py:323-331`, `policies.write = {platform_admin}` | For `approval_bands`, `approval_matrix`, `quotation.min_margin_pct`, `scoring_weights`: require a second approver (finance or management) or at least restrict writes to finance/management and add `If-Match`. Audit already records the change |
| F-04 | Medium | Finance cannot read the audit log | P-04 §8 "readable by Management, Finance, and IT" | `audit.read = {auditor, platform_admin, management}` | Add `finance` |
| F-05 | Medium | No SSO/MFA; local accounts with demo identities | P-09 §3 "SSO (OIDC) internal" | DP-04 | Required before go-live; not app scope creep |
| F-06 | Medium | No antivirus scan of attachments | P-03 §7 "virus scan on upload" | DP-16 | Required before real mail |
| F-07 | Medium | Send-window rule defined but **not enforced** (`enforce: false`) | P-01 §11 "External emails send only in configured send windows unless approver overrides" | OQ-17 | Needs operations decision. _Corrected 04-Dec-2026: only the helper `timeutil.in_send_window` exists; no send path calls it, so enforcement has to be added (Stage 2)._ |
| F-08 | Low | Mail simulator link appears in the sidebar of production builds for business roles (server refuses the action) | — | `screens.ts` (no environment check), `mail.simulate` includes sales/purchase roles | Hide by environment in the UI; consider removing `mail.simulate` from business roles outside demo |
| F-09 | Low | Login rate limiter is per process (in memory) | P-09 §3 | `RateLimiter` | Fine for one replica; move to DB/edge limit if several replicas run |
| F-10 | Low | Raw model traces have no 90-day purge | P-02 §15 | `j_retention` | After OQ-28, purge trace payloads (keep metadata) |
| F-11 | Info | Live Claude has not been red-teamed with the injection fixtures | P-09 §3 | testing-status.md | Run with approval for spend (next-steps item 2) |

## 3. Governance requirements and their screens

| Mechanism (keep) | Screen today | Screen after optimisation |
|---|---|---|
| Approvals, delegation, hash binding | Approvals inbox + detail | Same (top of sidebar) |
| Emergency stop, pause/resume | Admin & policies → Controls; Agent monitor | Admin → Settings → Controls (and banner) |
| Policies and approval matrix | Admin & policies → Policies | Admin → Settings → Policies (with F-03 control) |
| Audit and verification | Audit log | Admin → Audit log (+ finance) |
| Traceability (task trace, tool calls, model runs) | Agent monitor, task/trace pages | Same, operator roles only |
| Cost/margin visibility | Field-level in quote builder and approvals | Same (server-side masking) |

No security or governance mechanism is removed by any recommendation in this review.

## 4. Tests to add (P-04 §11, AG-02/AG-04 UAT)

AP-DISC (UAT-SA-04), credit hold (SA-BR-04), AP-DEL-COMMIT, follow-up send record (F-01), approval expiry, delegation, wrong-role approver for each band, unapproved-supplier selection (UAT-PR-05), policy change by a non-finance user (F-03), finance audit read (F-04).

## 5. Status after Stage 1 (04-Dec-2026, branch `feat/stage1-governance`)

| ID | Status | Evidence |
|---|---|---|
| F-01 | **Resolved.** AP-FUP-SEND approval bound to the exact message; send only after approval; full authorisation record (ADR-017) | `tests/test_followup_authorisation.py` (12 tests) |
| F-02 | **Resolved.** Supplier reminders and delay follow-ups are persisted, approved (AP-SUP-FUP-SEND) and sent once in the RFQ / PO thread | `tests/test_supplier_followups.py` (7), Chapter 13 E2E delay step |
| F-04 | **Resolved.** `finance` added to `audit.read` (read-only) | `tests/test_audit_access.py` (12) |
| F-03 | Open. Planned as Stage 2 item 2.10 (S-5 approved) | — |
| F-07 | Open. Planned for Stage 2 (P-01 §11 is definitive; window is ASSUMPTION per OQ-17) | — |

## 6. Status after Stage 2 (04-Dec-2026, branch `feat/stage2-operations`)

| ID | Status | Evidence |
|---|---|---|
| F-03 | **Resolved.** Financial policy keys need `policies.financial_write` (Finance, Management; A-S5-1), a reason, a sign-off reference and `If-Match`. Every change is an append-only version; pending approvals are re-derived. Platform admin keeps operational keys only; agents have no write path (ADR-018) | `tests/test_policy_management.py` (14) |
| F-07 | **Implemented, off by default.** The execution service defers sends outside the window, re-sends at the opening after re-validating the approval, and lets an approver (not the requester) override with a reason. Enforcement waits for Operations to confirm the OQ-17 hours (ADR-020) | `tests/test_send_window.py` (7) |
| §4 tests to add | Done except the B3 unapproved-supplier selection and per-job tests: AP-DISC, credit hold, AP-DEL-COMMIT, approval expiry, delegation, wrong-role approver, FX, PO send without approval, stub mailbox | `tests/test_uat_controls.py` (12), `docs/implementation/uat-control-matrix.md` |
