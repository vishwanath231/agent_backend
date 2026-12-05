# Production-readiness assessment and deployment plan (PROPOSED, nothing deployed)

Revised 05-Dec-2026 after **Stage 13, technical production hardening**. The final consolidated assessment for Stages 14–16
is `final-project-report.md` §11; the rows below remain the detailed matrix. The report is
`production-hardening-report.md`; the first version of this plan, dated 05-Dec-2026, preceded Stage 13.

**Verdict: NOT production-ready.**
- Automated tests passing, the hardening and the isolated rehearsal do not make it production-ready.
- Production is blocked by owner decisions (hosting, identity, RPO/RTO, mailbox consent, approvers, budgets) and by
  external dependencies (an independent business-data source, peer agents, supplier-quotation rules).
- ERP integration is **not required**: owner decision 05-Dec-2026, standalone operation (R-12 N/A).
- Manual UAT was waived by owner decision. It has **not** passed. The remaining human-judgment cases are moved to the
  supervised pilot.

Nothing has been deployed. No pilot has been activated, no mailbox connected, no paid model call made, no real send and
no ERP connection.

Classification:
- **Ready**: in place and verified (test or rehearsal evidence).
- **Not Ready**: technical work remains.
- **Blocked**: waits on an owner decision or an external dependency.
- **N/A**: not applicable.

## 1. Readiness matrix

| # | Requirement | Status | Evidence (05-Dec-2026) | Remaining | Resolved by |
|---|---|---|---|---|---|
| R-1a | Reproducible deployment configuration | **Ready** | Images pinned by base digest. Python deps pinned to the tested set (`constraints.txt`, Python 3.14 = tested). One-shot migrate job, readiness-gated start order. Full stack rehearsed in isolation (`deploy/stack/`): 21/21 rehearsal, 26/26 production-profile and 5/5 flow checks | none for the configuration itself | n/a |
| R-1b | Production hosting (platform, sizing, network, domain, TLS) | **Blocked** | Options documented: gcp-infra (trial-sized) or one company server with Docker (deployment-runbook.md §9) | Hosting choice, region and budget (OQ-27), then sizing, TLS terminator, domain, DB tier with PITR | Owner + IT |
| R-2a | Environment profiles and fail-safe validation | **Ready** | 5 profiles; `validate_profile` + `python -m app.core.config check`. Live profiles refuse demo data and passwords, mock model output, insecure cookies, weak secrets, unauthorised sends, unaccepted simulated integrations and a schema-owner DB role. 22 configuration tests; refusals shown in the production-profile check | none | n/a |
| R-2b | Secret store and rotation on the target | **Not Ready** | Templates hold no secrets; secret scan clean; rotation steps documented (environment-profiles.md §5) | Wire the chosen platform's secret store; first rotation drill | IT (after R-1b) |
| R-3 | Database backup and restoration | **Ready** (procedure) / **Not Ready** (schedule) | `scripts/db_backup.py`: snapshot-consistent dump + manifest, restore only into a new DB, faithful-restore verify. Drill 10/10 with files; dev-DB copy 9/9 including the approval digests; `verify_database.py` 16/16 on the restore | Scheduled backups, retention, PITR, off-site copy on the target | IT; owner: retention/RPO (OQ-28) |
| R-4 | Disaster recovery | **Blocked** | Restore procedure proven | RPO/RTO targets, second zone/region decision, failover runbook and drill | Owner (OQ-28), then IT |
| R-5 | Application monitoring | **Ready** (signals) / **Not Ready** (routing) | `/readyz` (DB, schema, workers, scheduler → 503), `/metrics` (+13 gauges, token), `python -m app.platform.ops check` (21 alert codes incl. `GATEWAY_DOWN`, `AUDIT_CHAIN_BROKEN`), JOB-15 daily audit verification, gateway reconciliation found the 2 orphaned calls of the kill drill | Schedule the check on the host, deliver its exit code 2 to a person | IT; owner: who is on call |
| R-6 | Error reporting and operational alerts | **Not Ready** | In-app notifications (task failures, SLA, dead letters, audit break) and alert conditions with troubleshooting (monitoring-and-alerts.md) | Paging/on-call channel | Owner + IT |
| R-7a | Authentication and authorisation (local accounts) | **Ready** | Argon2id; server-side sessions ≤ 12 h; CSRF in constant time; secure cookies enforced in live profiles; lockout audited; no account enumeration by timing; password rules; self-service change (revokes other sessions); provisioning/leaver CLI with separation of duties; every `/api` route needs a session (inventory of all 118 routes, 46 of them mutating); CSRF on every mutation; RBAC verified in the rehearsal | none technical | n/a |
| R-7b | Enterprise identity (SSO) and named approvers | **Blocked** | Not assumed; local accounts work | IdP decision (DP-04); named users and approvers | Owner, IT, Sales Head, Purchase Manager, Finance |
| R-8 | Live mailbox security | **Blocked** | Outlook integration off; `.eml` upload now gated like the simulator; external send needs an authorisation reference and an allowlist (pilot) | Security review checklist for the live mailbox, mailbox-owner consent, pilot mailbox, send window (OQ-17) | Owner, IT, mailbox owner |
| R-9 | Gateway budgets and rate limits | **Ready** (technical) | Per-key budgets, rpm and parallel limits (keys.yaml); pilot values proposed (`pilot.gateway.env.example`) | Amounts | Finance |
| R-10 | Worker and scheduler reliability | **Ready** | Graceful shutdown (connection drain 15 s, task grace 20 s). Hard kill mid-model-call: leases expired, JOB-12 re-queued both tasks, completed on attempt 2, no duplicates. DB outage → 503, then self-recovery in 2 s. Separate worker/scheduler process rehearsed. `SCHEDULER_DOWN` / `QUEUE_STALLED` alerts | none for one instance; multi-instance needs the split mode (available) | n/a |
| R-11 | Emergency stop and rollback | **Ready** | Emergency-stop drills in both rehearsal profiles. Application rollback to the previous release (9 s) and roll-forward (11 s) with data intact. Migration round trip on a restored copy. `LLM_RUNTIME=sdk` rollback kept | Repeat on the target platform | IT (after R-1b) |
| R-12 | Live ERP integration | **N/A** | Owner decision 05-Dec-2026: AG-02 and AG-04 run standalone. The fixture ERP reference on POs and the simulated interfaces stay for development and testing; live profiles still acknowledge them (`ALLOW_SIMULATED_INTEGRATIONS`) | none: not a pilot or production entry requirement | n/a |
| R-13 | Supplier-quotation commercial policy | **Blocked** (computing) / **Ready** (safety) | SQ0/2 evidence-based review unchanged; unresolved commercial terms never ranked | Q-1…Q-15, v3 | Finance Head, Purchase Manager, master-data owner |
| R-14 | Supervised pilot | **Blocked** (prepared) | Pilot profile, restricted keys, entry checklist with 11 criteria, daily routine, exit criteria, validation checklist of 25 deferred cases (pilot-entry-checklist.md) | Owner approval and entry criteria E-1, E-2, E-5…E-8 | Owner |
| R-15 | Peer agents AG-03, AG-05, AG-08 | **Blocked** | Simulated, labelled, explicitly accepted per environment | Real agents or systems | Programme scope |
| R-16 | Business acceptance | **Not Ready** | Automated acceptance 96 full + 15 partial; manual UAT waived (not passed) | 20 human-judgment cases (3 without automation) + 5 partial UI cases, in the pilot | Owner, business users |
| R-17 | Dependency vulnerability management | **Not Ready** | pip-audit: backend 77 and gateway 144 packages, 0 known vulnerabilities. npm production deps: 1 high (zod 3, client-side form validation only, not reachable by an attacker). npm dev deps: vitest/tinypool critical, never shipped. Base images pinned | Upgrade zod 4 (+ resolvers) and vitest 5 with a regression; set a recurring audit | Engineering |
| R-18 | Independent business-data source (customers, materials, suppliers, inventory, pricing) | **Ready** (technical: standalone Master Data module, 05-Dec-2026) / **Blocked** (the verified data itself: owner input) | Master Data module (`docs/operations/master-data.md`): maintenance, validation, duplicate and referential checks, previewed all-or-nothing import, export, templates, audit, over the existing tables (migration 0018). Standalone guard: agents use only active maintained records; missing or stale stock/FX/credit/cost is unavailable, production dates are never invented; live profiles refuse synthetic data at start-up. Verified by tests/test_master_data.py (full AG-02/AG-04 workflow on imported data only) | The business must load its verified data (customers, items, suppliers, stock counts, prices, FX, credit, BOMs, routings) through the templates | Master-data owner, Sales Head, Purchase Manager, Finance, Stores |
| R-19 | Transport security (HTTPS, DB TLS) | **Not Ready** | The app enforces Secure cookies and sends HSTS; nginx sends HSTS; the configuration check warns on a network DB host without `sslmode` | TLS terminator and certificate; `sslmode=verify-full` or a private network on the target | IT (after R-1b) |
| R-20 | Security headers, request limits, API surface | **Ready** | CSP, XFO, nosniff, Referrer-Policy, Permissions-Policy, COOP, Cache-Control no-store; 413/411 body limits; OpenAPI/docs off in live profiles and never proxied; `/metrics`, `/readyz` not proxied | none | n/a |
| R-21 | Audit integrity | **Ready** | Append-only triggers; hash chain; JOB-15 daily verification with notification; the tamper test detects a break; restore preserves the chain | none | n/a |

**Summary.**
- **Ready:** R-1a, R-2a, R-3 (procedure), R-5 (signals), R-7a, R-9, R-10, R-11, R-13 (safety), R-20, R-21.
- **Not Ready:** R-2b, R-3 (schedule), R-5 (routing), R-6, R-16, R-17, R-19.
- **Blocked:** R-1b, R-4, R-7b, R-8, R-13 (computing), R-14, R-15, R-18 (data load only; the maintenance module is Ready).
- **N/A:** R-12 (live ERP integration: not required, owner decision 05-Dec-2026).

## 2. Technical work still possible without a business decision

1. Dependency upgrades with a full regression: zod 4 with @hookform/resolvers in the console, and vitest 5. Then set up a
   recurring `pip-audit` / `npm audit` (R-17).
2. Optional: an idle-session timeout tied to user activity, if IT policy requires one. The current 12 h absolute limit
   meets OWASP ASVS L2 3.3.2.
3. Optional: run the operations check from CI or the host scheduler once the host exists.

Everything else in Not Ready depends on the hosting decision (R-1b) or on an owner decision.

## 3. Decisions that need a business owner

| Decision | Owner | Unblocks |
|---|---|---|
| Hosting platform, region, monthly budget (OQ-27) | Management, IT | R-1b, R-2b, R-3 schedule, R-11 on target, R-19 |
| RPO / RTO, retention (OQ-28) | Management, IT | R-3, R-4 |
| Identity provider / SSO (DP-04) or local accounts; named users and approvers | IT, Sales Head, Purchase Manager, Finance | R-7b, R-14 |
| On-call / alert recipient | Management, IT | R-5, R-6 |
| Pilot approval, scope, duration, participants, exit criteria | Project owner | R-14 |
| Pilot mailbox and owner consent; send window (OQ-17); external-send authorisation and recipients (phase 2) | IT, Operations, mailbox owner | R-8 |
| Gateway and app budget amounts (pilot and production) | Finance | R-9 values |
| Independent business-data source and maintenance procedure (customer, material, supplier, inventory, pricing) | Master-data owner, business owners | R-18 |
| Supplier-quotation rules Q-1…Q-15 (incl. Q-14 exclusion), v3 | Finance Head, Purchase Manager, master-data owner | R-13 |
| Acceptance of the deferred cases (in the pilot) | Owner, business users | R-16 |

## 4. Plan

| Phase | Content | Exit criterion | Status |
|---|---|---|---|
| A. Technical hardening | Profiles and validation, authentication/authorisation, secrets, deployment configuration, backup/restore, monitoring, reliability, rehearsal | Ready rows above with evidence | **Done 05-Dec-2026** except R-17 upgrades and target-platform items |
| B. Business decisions | §3 | Written decisions in `open-questions.md` | Open |
| C. Supervised pilot | pilot-entry-checklist.md: separate DB, pilot mailbox, restricted keys, sending off, then allowlisted recipients only with authorisation; daily review; deferred validation cases | Pilot exit criteria, no open P0/P1 | Prepared, **not activated** |
| D. Production go / no-go | Owner reviews A–C evidence | Signed go decision | Not started |

Operational routine once live: monitoring-and-alerts.md §4 (daily), plus a weekly restore sample and a monthly access
review.
