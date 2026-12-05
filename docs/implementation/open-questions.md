# Open questions

These are the source OQs that affect this build, with the default used so work could continue. Each default lives in a policy or constant so it can change without code edits where possible.

| OQ | Question | Default used in this build | Where | Who decides |
|---|---|---|---|---|
| OQ-01 | Approval bands and roles per plant | B1 ≤ ₹25,000; B2 ≤ ₹10,00,000; B3 above (AS-03 demo values); matrix per P-04 §5.1 | `policies.approval_bands`, `approval_matrix` | Finance + management (DP-06) |
| OQ-02 | Official templates and letterhead | Generic PDFs | `agents/render.py` | Sales/purchase heads, legal |
| OQ-04 / OQ-31 | Watched mailboxes; simulator acceptable for review? | Simulator | `MAIL_MODE` | IT, reviewer |
| OQ-05 | Validity, Incoterms, payment and delivery terms | 15 days; customer master terms; delivery from the enquiry | `policies.quotation` | Sales head |
| OQ-06 | Margin policy | Minimum margin 18%; below → AP-DISC | `policies.quotation.min_margin_pct` | Finance |
| OQ-10 | RFQ send always approved? | Yes, always AP-RFQ-SEND | `policies.procurement.rfq_send_requires_approval` | Purchase manager |
| OQ-12 | RFQ/PO before customer order confirmed? | RFQ allowed on provisional demand; selection and PO blocked until confirmed (manual PRs exempt) | `policies.procurement.po_requires_confirmed_demand` | Management |
| OQ-14 | Scoring weights | 30/20/20/15/10/5 (price, delivery, quality, spec, reliability, payment) | `policies.scoring_weights` | Purchase manager |
| OQ-15 | Recoverable GST excluded from landed cost? | Excluded | `procurement/service.landed` | Finance |
| OQ-16 | Follow-ups without approval? | **Decided (S-2, 04-Dec-2026):** never automatic; every customer follow-up needs an AP-FUP-SEND approval of the exact message (owning salesperson via `requester_may_approve`, or Sales Head) before `/sales/followups/{id}/send` (ADR-017) | `policies.approval_matrix["AP-FUP-SEND"]`, `agents/sales/followups.py` | Sales head (decided) |
| OQ-17 | Send window | Mon–Sat 09:00–19:00 IST (ASSUMPTION). **Stage 2:** the execution service now enforces it when `enforce: true` (deferral, scheduled resend, approver override); the default stays `enforce: false` until Operations switches it on through the versioned policy | `policies.send_window`, `platform/execution.py` | Operations |
| OQ-18 / OQ-19 | External LLM allowed for drawings/customer data; model choice | Mock by default; Claude only through the LiteLLM gateway (ADR-016): Haiku 5.5 classification, Sonnet 5.5 extraction and escalation (Opus 5.5 removed, user decision 04-Dec-2026) (off). Email/attachment text is sent to the upstream: Anthropic's API or, with `LLM_UPSTREAM=foundry`, the Microsoft Foundry resource (`docs/infrastructure/llm-security.md`) | `LLM_MODE`, gateway `CLAUDE_*_MODEL` | IT security, management |
| OQ-20 / OQ-29 | Who sees AR, cost, margin | sales_head, finance, management | `core/security.PERMISSIONS` | Finance |
| OQ-21 | Lost-reason taxonomy | price, delivery, specification, competitor, project_cancelled, no_response, other | `sales/service.LOST_REASONS` | Sales head |
| OQ-23 | Workflow engine instead of AG-00 | Yes (ADR-003) | `platform/workflow.py` | Architecture board |
| OQ-24 | Incoming stock includes unconfirmed POs? | Only confirmed incoming by need-by | stub | Stores |
| OQ-25 | Delay severity thresholds | High if ETA past need-by, else medium | `PRC.DELAY_MANAGE` | Purchase manager |
| OQ-26 | Cost variance → re-quote? | Not implemented | — | Finance |
| OQ-27 / OQ-28 | Hosting; retention and backup | Local Docker only; minimal retention job | compose, JOB-13 | IT |
| OQ-32 | Sales + Procurement instead of Master + Sales | Built Sales + Procurement as requested | — | Reviewer |
| C2-D1 | Supplier-quote extraction schema rejected live as too complex | **RESOLVED 04-Dec-2026:** model-facing QuoteExtractionLLM (0 optional / 0 nullable), SKL-PR-02 2.0.0, verified live (C2-R1) | — | — |
| R-1 / R-2 | Discounts, multi-item quotes and order-level charges are not in the supplier-quote contract | **Mitigated 04-Dec-2026 by SQ-0** (`quote_guard.py`): D-1…D-5 go to review, never ranked or recommended. The terms are still not computed: v3 design rev 2 is awaiting approval, and the business answers Q-1…Q-15 (proposed answers in design §4A) await Purchase Manager / Finance Head confirmation. **05-Dec-2026 SQ0/2:** a review reason is cleared only with the supplier's corrected evidence (KL-01 closed technically); authorised exclusion stays unavailable until Q-14 is decided | — | Purchase Manager, Finance Head |
| C2-D5 | `agent-backend/.env` has `LLM_MODE=gateway` and an API runs on :8000 (not started by this work) | Confirm intended: real mail would spend tokens. No calls were made during C2 (agent keys USD 0.00) | — | User |
| S-1…S-3 | Running API: real mailbox polling and real sending | **S-1 approved and applied to `.env` 04-Dec-2026** (four values). The restart is pending, by the user, and the eight checks follow it. S-2 (separate pilot DB, pilot mailbox, restricted keys, sending off at first) approved. S-3 approved: APR-2026-0301 expires on 10-Dec-2026 via JOB-05; nobody touches it | — | User |
| C13 | Chapter 13 WF-04 delay step never ran live inside the scenario | Option A approved (stop USD 0.02, ceiling USD 0.05, at most 4 Haiku calls); `tests/live/test_c13_delay.py`. Result: see `stage-sq0-ma1-c13-report.md` | — | — |
| MA-1 | Per-call model attribution (R-4) | **Implemented 04-Dec-2026**: tags step/seq/att/rt, `agent_runs.step_id` (0017), `app.llm.calls` log line, `c2_reconcile.py --steps`; verified on the gateway harness on both runtimes | — | — |
| A-AG00-1 | The AG-00 BRD (`agents/AG-00-master-agent.md`) and the OUT-M-01…10 output definitions are not in this repository | The AG-00 design (`ag00-master-agent-design.md`) uses P-00/01/02/03/05/07/08/09/10/11 and marks the gaps ASSUMPTION | — | Business / architecture board |

New questions raised during the build (PROPOSED answers in `conflicts-and-gaps.md`): C-01 promised date shown on the quote line, C-02 dispatch buffer, C-04 ETA basis, C-07 approver for unapproved-supplier selection.

**PROPOSED (03-Dec-2026): AI usage and cost API.** `GET /api/v1/usage/summary?days=` and `GET /api/v1/usage/runs` (`app/api/usage.py`) are read-only aggregates over `platform.agent_runs`, for the console's Operations & Cost screen. They are not in the implementation document's API list.
- **Access:** `agents.read`.
- **Costs:** these are the INR *estimates* recorded per call (`platform/llm.py` price table), not invoices. They are returned as 4-dp strings.
- **Grouping:** day buckets are IST calendar days. Runs are grouped per task.
- **Not available:** cache-token and per-user attribution, because `agent_runs` does not record them.
- **Owner to confirm:** who may see AI spend, and whether the estimate basis is acceptable. Owners: management, IT.

**PROPOSED (03-Dec-2026): Outlook mailbox through Microsoft Graph (B-04, DP-03, OQ-04/OQ-31).** One mailbox, connected by
an administrator with delegated OAuth (authorization code + PKCE; personal accounts use tenant `consumers`). Code:
`app/platform/outlook.py`, `app/api/mail_connections.py`, table `integration.mail_connections` (migration 0011), JOB-01.
- **Inbound:** JOB-01 reads `OUTLOOK_MAIL_FOLDER` with a Graph delta query and ingests each message's MIME through the
  existing path (`parse_eml` -> `ingest`, untrusted). Only mail received after connecting is ingested. Replies are filed
  in the mailbox of the thread they answer; new conversations go to `OUTLOOK_INBOUND_MAILBOX`.
- **Outbound:** only through `execution.py` -> `mail.send`, and only when `MAIL_MODE=outlook` AND
  `ALLOW_EXTERNAL_SEND=true`. Draft, then send, so replies keep their thread. A failed final send is `SEND_UNCERTAIN`
  and is not retried automatically.
- **New safety rule (all real adapters, SMTP included):** `MAIL_ALLOWED_RECIPIENTS`. Outside production an empty list
  refuses every real send.
- **Secrets:** the refresh token is Fernet-encrypted with a key derived from `OUTLOOK_CLIENT_SECRET`; access tokens are
  memory only; the OAuth state is single use (10 min) and stored hashed. `OUTLOOK_EMAIL` pins the account.
- **Limits:** one mailbox for both sales and purchase; attachments up to 3 MB on send (no upload sessions); polling,
  not webhooks. **Owners to confirm:** which mailboxes to watch in production (OQ-04), and whether a single shared
  mailbox is acceptable for review (OQ-31). Owners: IT, sales head, purchase manager.

**PROPOSED (03-Dec-2026): LiteLLM gateway limits, budgets and routing (ADR-016).**
- **Limits:** the gateway's rate limits and budgets in `../litellm-gateway/keys.yaml` are placeholders:
  - team 40 rpm / 60k tpm / USD 25 per day;
  - per agent 16 rpm / 24k tpm / 4 parallel / USD 10 per day.
  They must be set from the Anthropic Console limits of the account that is used. Owners: IT, finance.
- **Extraction model:** customer enquiry and supplier quote extraction moved from Opus to Sonnet (`standard-model`), with escalation to Opus off. This needs a live `skill_eval --yes` on anonymised real cases before production. Owners: sales head, purchase manager; spend approval from management.
- **Models (user decision 04-Dec-2026):** only Haiku 5.5 and Sonnet 5.5; Opus 5.5 is removed from the configuration. The Foundry resource needs a `claude-sonnet-5-5` deployment (on 03-Dec-2026 it had `claude-haiku-5-5` and `claude-opus-5-5`, Global Standard, and no Sonnet); the Opus deployment can be deleted in the Foundry portal once Sonnet is verified (C2-01). Earlier note: Both are live-verified. Responses report `inference_geo: global`, so requests may be processed in any Azure region: decide whether that satisfies OQ-18 or whether a regional/data-zone deployment is needed. Until a Sonnet deployment exists, `standard-model` maps to the Opus deployment in `.env`. Quality is as before; the cost per extraction is higher. Deploying `claude-sonnet-5-5` and changing `CLAUDE_STANDARD_MODEL` needs no app change. Owner: IT; cost decision: management.
- **Data retention:** the gateway keeps spend logs (tags, tokens, cost; no prompts) in schema `litellm` of `manufacturing_agents` indefinitely. A retention period is needed (OQ-27/OQ-28). Owner: IT.


## Decisions and assumptions added on 04-Dec-2026 (Stage 1)
| ID | Question | Decision / default used | Where | Status |
|---|---|---|---|---|
| S-3 | Supplier reminders and delay follow-ups: send automatically? | No source authorises automatic sending (AG-04 §5 L2/L3; P-04 §3). Drafts are automatic, each send needs AP-SUP-FUP-SEND (purchase exec or manager) | `approval_matrix["AP-SUP-FUP-SEND"]`, `agents/procurement/supplier_followups.py` | Decided (S-3) |
| A-S3-1 | May the person who edited a supplier follow-up approve it? | **ASSUMPTION (safe default), enforced:** no. `communication_approvals.AP-SUP-FUP-SEND.requester_may_approve` is false and the editor of the current content version is recorded as `requested_for_user`, so neither the editor nor the person who requested approval can decide it (test `test_editor_cannot_approve_even_when_someone_else_requested`). An unedited agent draft may be approved by any purchase exec/manager | `supplier_followups._request`, `communication_approvals` | Purchase Manager to confirm |
| A-S3-2 | How many reminders per RFQ supplier? | **ASSUMPTION, enforced by partial unique indexes (migration 0014):** at most one *active* reminder per (RFQ, supplier) and one active follow-up per delay record. A supplier with several RFQs/POs gets one per business reference, not one in total. Sent/cancelled rows do not count, so a new reminder is possible after the previous one was sent or closed. Cadence (how many, how often) remains S-4 (not approved) | `uq_supplier_followups_open_reminder`, `uq_supplier_followups_open_delay` | Open (S-4) |
| A-S2-1 | Band for a follow-up (no amount)? | **Superseded (Stage 1 verification 2.3):** follow-ups are no longer put in an amount band. They use the dedicated `communication_approvals` policy (approvers: Sales Head; owning salesperson may approve per AG-02 §7.4 / P-04 §5.2); approvals carry `band = NULL`. The earlier B1 rows in `approval_matrix` are removed by `seed_system` only when unchanged (audited `policy.matrix_actions_moved`) | `policies.communication_rule`, `approvals.create` | Sales Head to confirm the approver list |


## Decisions and assumptions added on 04-Dec-2026 (Stage 2)
| ID | Question | Decision / default used | Where | Status |
|---|---|---|---|---|
| S-5 | Who may change approval and financial policies? | Decided: versioned, append-only history (`governance.policy_versions`, migration 0015), validated values, reason + sign-off reference + `If-Match`, optional effective time (JOB-14). Pending approvals are re-derived when bands or matrix change. Agents and the system can never write financial keys | `platform/policies.py`, `api/platform.py`, ADR-018 | Decided (S-5) |
| A-S5-1 | Which roles hold financial policy authority? | **ASSUMPTION:** `policies.financial_write` = Finance and Management (P-04 §5.1 "to be signed by Finance"). `platform_admin` keeps `policies.write` for operational keys only (send window, SLA, LLM budget, procurement timers) | `core/security.py` | Finance + management to confirm |
| A-S2-SLA-1 | Business hours for SLAs? | **ASSUMPTION:** no working-hours calendar is documented (AS-16 gives Mon–Sat days only; OQ-17 hours are a send window, not working hours). `sla.business_calendar` is `null`, so every SLA runs on **elapsed** time and is labelled `basis: "elapsed"`. The WF-01 §2.4 "4 business hours" targets are therefore stricter than written until a calendar is set; setting one needs no code change | `policies.sla`, `core/timeutil.add_working_seconds` | Operations / Sales head |
| A-S2-SLA-2 | Which approvals carry an SLA clock? | **ASSUMPTION:** only the WF-01 §2.4 approval segment (AP-QUO-SEND, AP-DISC, AP-DEL-COMMIT, 4 h). The PO approval "4 working hours" in the implementation document is itself an ASSUMPTION and AG-04 timings are PROPOSED, so procurement approvals get no clock (reported as unavailable, not zero) | `policies.sla.approval_actions` | Purchase manager |
| A-S2-SLA-3 | Who is "the supervisor" for escalation (P-01 §9, P-02 §5)? | **ASSUMPTION:** the agent's business owner from P-01 §10: AG-02 → `sales_head`, AG-04 → `purchase_manager`. No supervisor role exists in the role model | `policies.sla.supervisor_roles` | Sales head, purchase manager |
| A-S2-SUM-1 | "Open P1/P2" in the daily summary (P-02 §10)? | **ASSUMPTION (revised 04-Dec-2026):** the platform records no P1–P4 class, so `critical_alerts.p1_p2` is **reported unavailable** with that reason, not derived. Open SLA breaches and the day's high/critical events are listed as two separate counts, never summed into one "critical" figure. KPIs needing golden-set data are reported unavailable with the reason | `platform/daily_summary.py` | Sales head, purchase manager: define a P1–P4 scheme if they want the figure |
| — | Correction | The review assumed `tasks.sla_due_at` existed but was unused. It did not exist: migration 0016 adds `sla_due_at` / `sla_breached_at` to tasks, workflows and approvals (additive, partial indexes) | `migrations/versions/0016_sla_tracking.py` | Recorded |
| S-8 | Enforce the send window? | P-01 §11 is definitive on the rule; enforcement is implemented and **off by default** (OQ-17 hours unapproved). With `enforce: true` a send outside the window is deferred (no email), re-sent at the opening after re-validating the approval, cancelled if the customer/supplier replied, and an approver (not the requester) may override with a reason | `platform/execution.py`, `POST /approvals/{id}/send-window-override`, ADR-020 | Operations to switch on |
| A-S3-UAT-SA-08 | UAT-SA-08 "Master quotes awaiting approval matches" needs a Master Agent (AG-00) dashboard | **Out of scope** (OQ-23, ADR-003: workflow engine instead of AG-00). The Master figure is reported unavailable; only the D-SAL figure (`/sales/summary`) is tested. No AG-00 is built | `docs/implementation/uat-control-matrix.md` | Sales Head: accept the D-SAL figure or keep UAT-SA-08 open |
| S3-ADM-1 | Should the platform administrator see the sales, procurement and approval modules? | **User decision (04-Dec-2026), ADR-022:** yes, read-only. `platform_admin` holds the read permissions only; every write, decision, selection, GRN, credit override and financial-policy change keeps its own permission, and policies still refuse admin approvers. The margin floor is masked unless `policies.margin_view` (Sales Head, Finance, Management, Auditor). P-04 §5.1 is unchanged: IT administers the platform, not the business | `core/security.py`, `api/platform.py`, `tests/test_operations_and_admin.py` | Decided; business owners may still narrow it |
| A-S3-OPS-1 | Provider-billed cost and per-key gateway budgets on Operations & Cost? | **ASSUMPTION:** shown as *not available*. The app records estimates (tokens × list price); the gateway's spend log and key budgets are in the `litellm` schema, which the app roles deliberately cannot read (ADR-016). Reading it needs a granted read-only view: a database change for a later stage | `GET /usage/operations` `cost.provider_reported` | Platform owner |
| A-S3-OPS-2 | System health of components outside the API process (other workers, a separate scheduler host)? | **ASSUMPTION:** health reports only what this API process observes (its own workers and scheduler, `JobLock` last runs, a DB round trip, gateway readiness without a model call, Outlook status); anything else is "not available" with a reason. No monitoring service added | `usage._health` | Platform owner |
