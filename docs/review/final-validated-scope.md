# Final validated application scope (development baseline, pending approval)

_Review date: 04-Dec-2026. Status: **PROPOSED baseline** — becomes the baseline when the decisions in §6 are made. Labels: **CONFIRMED** = stated in the playbooks or an already-recorded decision; **RECOMMENDED** = this review's proposal; **ASSUMPTION** = default in use until a business owner answers._

## 1. Scope

| Item | Decision | Label |
|---|---|---|
| Live agents | AG-02 Sales & CRM, AG-04 Procurement & Supplier | CONFIRMED (OQ-32) |
| Peers | AG-03, AG-05, AG-08 as schema-valid stubs with `data_mode=simulated` | CONFIRMED (P-03 §8, P-10 §7) |
| Orchestration | Non-LLM workflow engine for WF-01, WF-02, WF-04; no Master Agent | CONFIRMED (OQ-23, ID §14.4) |
| Out of scope | AG-00 chat and NL queries, AG-01, WF-03, WF-05, external portals, payments, ERP writes until DP-02 | CONFIRMED |
| Not to be built | MCP server, vector similarity search, negotiation insight, capability-matching model, risk register | RECOMMENDED |

## 2. Business requirements and features

The requirement register is `requirements-audit.md` §4; per-feature decisions are `feature-validation-matrix.md`. Summary of the 64 implementation-document features: 53 mandatory, 3 essential supporting, 3 recommended (simplified), 2 duplicates, 2 future, 1 unnecessary. Plus 12 gaps (`missing-requirements.md` M-01…M-12) that become part of the baseline.

## 3. Agents, skills, tools, workflows

| Element | Baseline | Detail |
|---|---|---|
| AG-02 capabilities | 9 registered + WF-01 orchestration (BUILD_QUOTE_PACK) + `set_stage` (UPDATE_STAGE) | `agent-capability-review.md` §2 |
| AG-04 capabilities | 14 registered (incl. PROPOSED names PRC.MONITOR_MAIL, PRC.REPORT_DAILY) | §3 |
| LLM use | 6 model skills: 3 classifiers (fast), 2 extractors (standard), ETA extraction (fast). Nothing else calls a model | CONFIRMED by code; RECOMMENDED to keep |
| Runtime skills | 13 (after merges) | `skills-and-tools-inventory.md` §2 |
| Tools | 4 registered (TL-SA-05, TL-PR-11, TL-PL-04, TL-PR-14) | §3 |
| Workflows | WF-01 (Phase 1 slice steps 1–10), WF-02, WF-04 (+ follow-up send) | `workflow-review.md` |
| Scheduled jobs | 11; JOB-05 also checks SLAs, JOB-08 builds both agents' daily summaries, JOB-03 reminder cadence per decision | `agent-capability-review.md` §3.2 |

## 4. Frontend

Sidebar and sitemap: `optimized-navigation.md` (16 sidebar items, 36 routes). Design system unchanged (React 19, TypeScript, Tailwind 4, shadcn/ui, feature folders, shared `DataTable`/`Panel`/badges, existing sidebar theme and skeleton loaders). Technical screens (Agent monitor, AI usage, Settings, Audit) are role-restricted under "Admin".

### 4.1 Role and permission matrix (current, with RECOMMENDED changes in **bold**)

| Permission → / Role ↓ | sales.read | sales.write | sales.all_rows | cost/AR view | procurement.read | procurement.write/select | procurement.grn | approvals.decide | agents.read | agents.control / e-stop | policies.write | audit.read |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| sales_exec | ✓ | ✓ | | | | | | ✓ (band B1) | | | | |
| sales_head | ✓ | ✓ | ✓ | ✓ | | | | ✓ | ✓ | | | |
| purchase_exec | | | | | ✓ | ✓ | | ✓ (band B1) | | | | |
| purchase_manager | | | | | ✓ | ✓ | ✓ | ✓ | ✓ | | **approval-related keys, with second approver** | |
| finance | ✓ | | ✓ | ✓ (+ credit override) | ✓ | | | ✓ | | | **approval-related keys** | **✓** |
| management | ✓ | | ✓ | ✓ | ✓ | | | ✓ | ✓ | e-stop | **approval-related keys** | ✓ |
| stores / quality | | | | | ✓ | | stores ✓ | | | | | |
| agent_operator | ✓ | | ✓ | | ✓ | | | | ✓ | ✓ | | |
| platform_admin | | | | | | | | | ✓ | ✓ | ✓ (**non-approval keys only**) | ✓ |
| auditor | ✓ | | ✓ | | ✓ | | | | ✓ | | | ✓ |

Business-role access to the mail simulator (`mail.simulate`) is kept for demo/UAT builds only.

## 5. API, database, integrations, infrastructure

| Area | Baseline | Detail |
|---|---|---|
| API | 102 endpoints: + `/sales/summary`, `/procurement/summary`, supplier follow-ups (list, edit, send); report kinds `order_summary`, `performance`, `daily_summary`; `/procurement/items` deprecated; usage endpoints merged | `database-and-api-review.md` §2 |
| Database | 55 tables (+ `procurement.supplier_followups`, migration 0011); list filtering moved to SQL; trace retention after OQ-28 | §1 |
| Integrations | Mail: one provider adapter (Gmail or Microsoft Graph, per OQ-04) behind `platform/mail.py`; CRM/ERP via existing fixture contracts until DP-01/02; OIDC per DP-04 | `architecture-review.md` |
| Infrastructure | Unchanged: API + in-process workers/scheduler, PostgreSQL, frontend nginx, LiteLLM gateway; GCP Cloud Run when OQ-27 is decided | §2 |

## 6. Decisions needed from stakeholders

| # | Question | Default in use | Who decides |
|---|---|---|---|
| S-1 | Approve the screen consolidation (29 → 16 sidebar items)? | Current screens | Sales Head, Purchase Manager (as UAT owners) |
| S-2 | Customer follow-up send: is the salesperson's Send the approval (OQ-16), and must the sent body be recorded? | Send = approval, body not hashed | Sales Head |
| S-3 | Supplier reminders and delay follow-ups: send without approval (L3 by purchase executive) or with AP-RFQ-SEND-style approval? (OQ-10) | Not sendable today | Purchase Manager |
| S-4 | Reminder cadence (once before due and once on due date, vs daily) | Daily | Purchase Manager |
| S-5 | Who may change approval bands, matrix, margin, scoring weights? | Platform admin alone | Finance + management (P-04 §5.1) |
| S-6 | Is CSV export acceptable, or is XLSX required (P-05 §8)? | CSV | Sales Head, Purchase Manager |
| S-7 | Mailbox provider: Gmail or Microsoft 365 (Outlook/Graph)? | Simulator | IT (OQ-04) |
| S-8 | Send-window enforcement on? (OQ-17) | Off | Operations |
| S-9 | Management landing page: Sales overview or Approvals? | Sales overview | Management |
| S-10 | Confirm PR-FR-33, SA-FR-31 similarity and MCP are out of scope | Not built | Product owner |

### 6a. Answers received (04-Dec-2026, "Approve Validated Scope and Begin Application Optimization")

| # | Answer | How it is applied | Status |
|---|---|---|---|
| S-1 | **Approved.** Consolidate to about 16 sidebar items and about 36 routes. These are targets, not limits. Keep screen IDs in the traceability matrix, keep deep links working through redirects, and leave no orphan routes | Stage 3 | Planned |
| S-2 | **Approved.** Every external customer follow-up needs an explicit, auditable authorisation record of the exact message. No plain Send button may bypass governance | AP-FUP-SEND in the existing engine, ADR-017 | **Implemented, tested (Stage 1)** |
| S-3 | **Approved.** Explicit approval before supplier reminders and delay follow-ups unless the sources authorise auto-send. They do not (AG-04 §5, P-04 §3). Drafts may be automatic. Reuse the existing approval framework | AP-SUP-FUP-SEND, `procurement.supplier_followups`, ADR-017 | **Implemented, tested (Stage 1)** |
| S-4 | Not approved. No definitive playbook cadence | Safe default: at most one open reminder per RFQ supplier (no stacking). Each send is approved by a person, so suppliers are never chased automatically. The daily JOB-03 draft check stays | Default recorded (A-S3-2) |
| S-5 | **Approved.** Only explicitly authorised roles may change approval limits and margin policy. Admin access does not grant business-policy authority. Versioning, history, old and new values, responsible user, effective date, audit. No AI agent may change financial policies | Stage 2 item 2.10 (moved up; see plan) | Planned |
| S-6 | Not approved. P-05 §8 does not settle CSV vs XLSX | Safe default: CSV stays; XLSX deferred | Default recorded |
| S-7 | **Approved.** Outlook / Microsoft Graph. Dev/demo uses a personal Outlook account, an Entra app registration and delegated OAuth 2.0 (Mail.ReadWrite, Mail.Send, User.Read, offline_access). Tokens are encrypted at rest and renewed in the background. No Gmail. Tokens are never sent to the frontend or agents | The existing integration on branch `feat/outlook-mail` (backend 7407687, 3e04b7c, 1eae0da; frontend 9190ca1) is reused; Stage 1 builds on it. A real send still needs `ALLOW_EXTERNAL_SEND` and `MAIL_ALLOWED_RECIPIENTS` | Reused |
| S-8 | Not approved. **The playbook is definitive on the rule:** P-01 §11 "External emails send only in configured send windows unless approver overrides". Hours and queueing are OQ-17 | Stage 2: enforce in the execution service with the configured default (Mon–Sat 09:00–19:00 IST, ASSUMPTION) and an approver override. Correction to F-07: `timeutil.in_send_window` exists but is never called, so the rule is not enforced anywhere today | Planned (Stage 2) |
| S-9 | Not approved. No definitive answer | Safe default: management lands on Sales overview (current) | Default recorded |
| S-10 | Not approved | Safe default: PR-FR-33, SA-FR-31 similarity and MCP stay out of scope (deferred, Stage 5) | Default recorded |

Open questions already recorded (OQ-01, 02, 05, 06, 12, 14, 15, 18–21, 24–28) remain as in `docs/implementation/open-questions.md`.

## 7. Testing requirements

- Every UAT ID (UAT-SA-01…10, UAT-PR-01…08) and P-04 §11 tests 1–7 has an automated test or a documented manual UAT step (P-10 §9). Missing ones are listed in `missing-requirements.md` M-12 and `security-and-governance-review.md` §4.
- Honesty, approval, isolation, injection and idempotency evals per P-10 §8 (exist in mock mode; live-model run needs spend approval).
- Frontend: update `e2e/a11y.spec.ts` and the Chapter 13 E2E with the new routes; one test per merged view proving the old filter still works.
- Performance: list endpoints and summaries meet P-09 §2 (overview p95 < 3 s) with 500+ records per entity.

## 8. Acceptance criteria for this baseline

1. P-08 §3.4 Phase 1 exit criteria pass for WF-01 (with stubs) and P-08 §4 Phase 2 criteria for WF-02 (send optional where ERP write is not ready).
2. No documented capability, output or approval is lost by the screen consolidation (check against `screen-coverage.md` screen IDs → new tab/view).
3. M-01…M-12 closed or explicitly deferred by the owner named in §6.
4. Security findings F-01…F-04 closed; F-05…F-07 tracked as go-live blockers with their owners.
5. `npm run check` (backend) and `npm run check` (frontend) pass; RTM updated with test names.

## 9. Stage 2 status (04-Dec-2026, branch `feat/stage2-operations`)
- **Delivered and tested:**
  - S-5 policy governance (ADR-018);
  - SLA tracking per WF-01 §2.4, on elapsed time because no working-hours calendar is documented (ADR-019, A-S2-SLA-1…3);
  - server-side dashboard figures and the P-02 §10 daily summaries for both agents (ADR-021, A-S2-SUM-1);
  - send-window enforcement, off by default (ADR-020, S-8 / OQ-17);
  - automated UAT controls (`docs/implementation/uat-control-matrix.md`).
- **Not changed by Stage 2:**
  - the screen set (Stage 3). The only UI additions are columns, banners and an Agent monitor tab;
  - the role matrix, apart from the S-5 split (`policies.financial_write` for Finance and Management, A-S5-1);
  - real external sending. It remains off; no real email was sent.
- **Still required before production acceptance (§8):**
  - business-owner UAT sign-off on every row of the UAT control matrix. **All rows are PENDING**;
  - the owners' answers on the Stage 2 assumptions;
  - the Operations decision on send-window enforcement.
