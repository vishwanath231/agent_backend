# Supervised pilot: entry checklist, controls and validation plan (PREPARED, NOT ACTIVATED)

Status: prepared 05-Dec-2026 (Stage 13). **The pilot is not activated.** Activating it needs the owner's written decision.
Nothing in this document connects a mailbox, enables sending or spends model budget. ERP integration is not required
(owner decision 05-Dec-2026): the application runs standalone and no ERP connection is an entry requirement.

Manual UAT was **waived by owner decision**; it has **not passed**. The acceptance cases that still need human judgment,
the three that were not automated and the five that are partially automated are moved here, into the pilot. None of them
is treated as passed until a named person records the result during the pilot.

## 1. Pilot environment (prepared)

| Control | Prepared | Where |
|---|---|---|
| Separate database | A new database with its own roles' passwords. It must never be the development database (decision S-2) | `deploy/profiles/pilot.env.example` (`DATABASE_URL`), migrate job, `scripts/manage_users.py` |
| No demo data or demo users | refused by the pilot profile (`SEED_DEMO_DATA`, `DEMO_PASSWORD`) | configuration check |
| Dedicated pilot mailbox | Outlook settings for a dedicated pilot mailbox, nobody's personal mailbox; `OUTLOOK_ENABLED=false` until consent and registration | `pilot.env.example` |
| Restricted agent virtual keys | pilot keys only: team USD 5/day, USD 2/day per agent, 8 rpm, 2 parallel, expiry 30 days; no developer or evaluation budget | `deploy/profiles/pilot.gateway.env.example` → `../litellm-gateway/.env`, `./provision-keys.sh` |
| Explicit spend limits | app cap `LLM_DAILY_BUDGET_INR=500` (proposed) plus the gateway USD budgets; at 100 % calls are refused | profile + keys.yaml |
| Named users and approvers | each person has their own account (no shared password); separation of duties enforced | `manage_users.py`, user-provisioning.md |
| External sending disabled at first | `ALLOW_EXTERNAL_SEND=false` (phase 1); phase 2 needs `EXTERNAL_SEND_AUTHORIZATION` and a recipient allowlist, refused without them | configuration check |
| Emergency stop | Agent console / `POST /api/v1/emergency-stop`, plus pause per agent/capability; drilled in the rehearsal | runbook |
| Daily monitoring | `python -m app.platform.ops check` + the daily checklist | monitoring-and-alerts.md §4 |
| Human review of business outputs | every external message needs a hash-bound approval; the reviewers below check extractions, drafts and recommendations daily | §4 |
| Simulated interfaces visible | the fixture ERP reference on POs and AG-03/05/08 stay simulated, shown with the "Simulated" badge, acknowledged explicitly (`ALLOW_SIMULATED_INTEGRATIONS=true`); their inventory, pricing and master data are **not** production business data | profile |

## 2. Entry criteria (all must be met before activation)

| # | Criterion | Owner | Status |
|---|---|---|---|
| E-1 | Written owner approval of the pilot: scope, duration, participants, exit criteria | Project owner | **Open** |
| E-2 | Hosting for the pilot chosen and prepared: host, TLS certificate and domain, secret store (OQ-27) | IT | **Open** |
| E-3 | Pilot database created, migrated (`python -m app.migrate`), `verify_database.py` 16/16, first backup and restore drill passed | IT | Procedure ready (rehearsed); not executed for the pilot |
| E-4 | `python -m app.core.config check` accepted with the pilot profile; no unexpected warning | IT | Procedure ready |
| E-5 | Named pilot users and approvers provisioned (no demo users); approver delegation agreed | Sales Head, Purchase Manager, IT | **Open** (names needed) |
| E-6 | Pilot mailbox registered in Entra ID; mailbox owner's written consent; security review checklist (`.claude/skills/security-review-checklist`) executed for the live mailbox | IT, mailbox owner | **Open** |
| E-7 | Pilot gateway keys provisioned with the restricted limits; the provider key is in the gateway only; budget amounts confirmed | IT, Finance | Values proposed; amounts **open** |
| E-8 | Daily reviewer roster (who runs the checklist, who reviews outputs) and incident contact | Project owner | **Open** |
| E-9 | Emergency-stop drill performed in the pilot environment by an operator | Operator | Rehearsed in isolation; to repeat in the pilot |
| E-10 | Supplier-quotation rules Q-1…Q-15 stay blocked: quotes with unresolved SQ-0 reasons are never ranked (SQ0/2); reviewers know the "Resolve with evidence" panel | Purchase Manager | Control in place; business rules **open** |
| E-11 | Phase 2 only: written authorisation reference for external sending, the named recipient allowlist, and send window OQ-17 | Project owner, Operations | **Open** (not needed for phase 1) |

## 2a. Remaining external inputs (final, 05-Dec-2026)

Everything technical for the pilot is prepared and rehearsed. The pilot can start only when the owner supplies the
inputs below. None of them has been invented or assumed here.

| Input | Needed for | Status |
|---|---|---|
| Hosting environment for the pilot: host, TLS certificate and domain, secret store | E-2, E-3 | **Blocked** (OQ-27) |
| Pilot mailbox, its Entra ID registration and the mailbox owner's written consent | E-6 | **Blocked** |
| Named users and approvers per role, and delegation rules | E-5 | **Blocked** |
| Restricted model keys and budget amounts (values proposed in `pilot.gateway.env.example` and `pilot.env.example`) | E-7 | **Blocked** (Finance) |
| Alert recipients / on-call for exit code 2 of the ops check | E-8 | **Blocked** |
| Recovery and retention requirements (RPO/RTO, backup retention) | backup schedule | **Blocked** (OQ-28) |
| Verified business data for the pilot database (customers, contacts, credit, items, suppliers, approved items, purchase prices, stock counts, price list, FX, BOMs, routings), loaded by their owners through **Master data** import templates (`deploy/master-data-templates/`). The application now maintains it standalone; the data itself must come from the business | pilot data | **Blocked** (owner input: the data) |
| ERP integration | not required (standalone) | **Not applicable** (owner decision 05-Dec-2026) |
| Written pilot authorisation (E-1) and, for phase 2, the external-send authorisation, recipients and send window | activation | **Blocked** |

Technical pilot-rehearsal evidence, which replaces nothing a real pilot must show:
- the Stage 13 isolated rehearsal (production-hardening-report.md §6–§7);
- the real-backend browser tests against the production build (final-project-report.md §8).

## 3. Pilot validation checklist: the acceptance cases moved here (NOT passed)

The automated evidence is in `uat/AG02-AG04_Automated_Acceptance_Report.xlsx`. A named reviewer records each result during
the pilot: pass, observation or defect, with the date and a screenshot or note. Keep the record in the pilot log.

### 3.1 Cases that still need human judgment (20)

| UAT ID | Scenario | Automated coverage | What a person must judge in the pilot | Reviewer (to name) | Result |
|---|---|---|---|---|---|
| UAT-02-03 | The agent extracts the enquiry details with evidence and invents nothing | full | readability of the evidence display | Sales Executive | open |
| UAT-02-10 | The agent prepares a correct quotation and requests approval | full | layout of the generic customer PDF (OQ-02) | Sales Head | open |
| UAT-02-26 | Sales reports and CSV export | partial | usefulness of the reports; the browser-built CSV file | Sales Head | open |
| UAT-04-03 | The requisition form rejects incomplete input | full | wording of the form messages | Purchase Executive | open |
| UAT-04-30 | Procurement figures match the lists | partial | the browser-built CSV file | Purchase Manager | open |
| UAT-UI-01 | Sign in, wrong password, sign out | partial | the wrong-password message text | any user | open |
| UAT-UI-04 | Sales KPI cards match the lists | full | visual layout of the cards | Sales Head | open |
| UAT-UI-05 | Procurement KPI cards match the lists | full | visual layout of the cards | Purchase Manager | open |
| UAT-UI-06 | Find screens, records and customers | **none** | global search (Ctrl K): not automated | any user | open |
| UAT-UI-07 | Search, filters, views and sorting work | partial | column sorting | any user | open |
| UAT-UI-09 | The approval package explains the decision and is bound to one version | full | readability of the 10-section package | approvers | open |
| UAT-UI-12 | Notifications are delivered, linked and markable | partial | "Mark all read" and the unread filter | any user | open |
| UAT-UI-13 | The agent console shows queues, jobs and errors | partial | plausibility of the monitor figures | Agent Operator | open |
| UAT-UI-19 | Model usage, cost and gateway status are visible | full | presentation of the cost figures | Agent Operator, Finance | open |
| UAT-UI-23 | Clear validation and not-found messages | partial | wording of messages | any user | open |
| UAT-UI-24 | Loading, empty and failure states are clear | partial | visual quality of these states | any user | open |
| UAT-UI-26 | Money and dates are shown in the business format | partial | readability of formats on every screen | Finance | open |
| UAT-UI-27 | Light and dark themes are readable | **none** | theme readability: not automated | any user | open |
| UAT-UI-28 | The console can be used with the keyboard | partial | keyboard-only use and screen-reader experience | accessibility reviewer | open |
| UAT-UI-29 | Layouts work at common screen sizes and zoom | **none** | layout at other screen sizes and zoom levels: not automated | any user | open |

The three cases with no automation (UAT-UI-06, UAT-UI-27, UAT-UI-29) are included above, so the total is 20 cases, 3 of
them without any automated coverage.

### 3.2 Partially automated cases without a judgment question (5, non-critical UI)

| UAT ID | Scenario | What the automation does not cover | Result |
|---|---|---|---|
| UAT-UI-08 | The inbox shows what each approver must decide | no test asserts the Action filter list (OBS-03 was fixed) | open |
| UAT-UI-14 | Agent execution history is visible per task | the parent-task field is never filled (OBS-05) | open |
| UAT-UI-15 | Workflow progress is visible step by step | steps asserted at API level; the screen is covered by axe only | open |
| UAT-UI-21 | Every simulated message and thread is traceable | outbound ids asserted at API level | open |
| UAT-UI-22 | Two people editing the same record do not overwrite each other | the two-tab edit is not automated (If-Match is enforced on every edit endpoint) | open |

## 4. Daily pilot routine

1. Run the operations check and the monitoring checklist (monitoring-and-alerts.md §4). Record the JSON output.
2. **Review the business outputs.** Sample every extraction, draft quotation, RFQ, comparison and recommendation produced
   that day, comparing against the source document. Record any invented value, missed gap or wrong figure as a defect
   (severity P0–P3).
3. Review the approvals: each approval decided by a named approver, with no self-approval, and each send traceable.
4. Check costs: within the pilot budget; no orphaned gateway calls without explanation.
5. Record the validation cases from §3 checked that day.
6. **Stop rules.** Engage the emergency stop and inform the owner on:
   - any send outside the allowlist or without an approval;
   - an audit-chain alert;
   - a P0 defect;
   - a budget breach.

## 5. Exit criteria (proposed, owner to confirm)

- every §3 case recorded, with no open P0/P1 defect;
- the agreed pilot duration completed with the daily routine kept;
- no unauthorised external action, and the audit chain intact throughout;
- an emergency-stop drill and a backup restore drill done in the pilot environment;
- a written pilot report for the go/no-go decision (readiness plan phase D).
