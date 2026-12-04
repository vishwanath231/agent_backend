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
| OQ-17 | Send window | Mon–Sat 09:00–19:00 IST is defined, but **enforcement is off** by default (`enforce: false`) | `policies.send_window` | Operations |
| OQ-18 / OQ-19 | External LLM allowed for drawings/customer data; model choice | Mock by default; Claude only through the LiteLLM gateway (ADR-016): Haiku 5.5 classification, Sonnet 5.5 extraction, Opus 5.5 escalation (off). Email/attachment text is sent to the upstream: Anthropic's API or, with `LLM_UPSTREAM=foundry`, the Microsoft Foundry resource (`docs/infrastructure/llm-security.md`) | `LLM_MODE`, gateway `CLAUDE_*_MODEL` | IT security, management |
| OQ-20 / OQ-29 | Who sees AR, cost, margin | sales_head, finance, management | `core/security.PERMISSIONS` | Finance |
| OQ-21 | Lost-reason taxonomy | price, delivery, specification, competitor, project_cancelled, no_response, other | `sales/service.LOST_REASONS` | Sales head |
| OQ-23 | Workflow engine instead of AG-00 | Yes (ADR-003) | `platform/workflow.py` | Architecture board |
| OQ-24 | Incoming stock includes unconfirmed POs? | Only confirmed incoming by need-by | stub | Stores |
| OQ-25 | Delay severity thresholds | High if ETA past need-by, else medium | `PRC.DELAY_MANAGE` | Purchase manager |
| OQ-26 | Cost variance → re-quote? | Not implemented | — | Finance |
| OQ-27 / OQ-28 | Hosting; retention and backup | Local Docker only; minimal retention job | compose, JOB-13 | IT |
| OQ-32 | Sales + Procurement instead of Master + Sales | Built Sales + Procurement as requested | — | Reviewer |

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
- **Foundry deployments (03-Dec-2026):** the Foundry resource has `claude-haiku-5-5` and `claude-opus-5-5` deployments (Global Standard), and no Sonnet. Both are live-verified. Responses report `inference_geo: global`, so requests may be processed in any Azure region: decide whether that satisfies OQ-18 or whether a regional/data-zone deployment is needed. Until a Sonnet deployment exists, `standard-model` maps to the Opus deployment in `.env`. Quality is as before; the cost per extraction is higher. Deploying `claude-sonnet-5-5` and changing `CLAUDE_STANDARD_MODEL` needs no app change. Owner: IT; cost decision: management.
- **Data retention:** the gateway keeps spend logs (tags, tokens, cost; no prompts) in schema `litellm` of `manufacturing_agents` indefinitely. A retention period is needed (OQ-27/OQ-28). Owner: IT.


## Decisions and assumptions added on 04-Dec-2026 (Stage 1)
| ID | Question | Decision / default used | Where | Status |
|---|---|---|---|---|
| S-3 | Supplier reminders and delay follow-ups: send automatically? | No source authorises automatic sending (AG-04 §5 L2/L3; P-04 §3). Drafts are automatic, each send needs AP-SUP-FUP-SEND (purchase exec or manager) | `approval_matrix["AP-SUP-FUP-SEND"]`, `agents/procurement/supplier_followups.py` | Decided (S-3) |
| A-S3-1 | May the person who edited a supplier follow-up approve it? | **ASSUMPTION (safe default), enforced:** no. `communication_approvals.AP-SUP-FUP-SEND.requester_may_approve` is false and the editor of the current content version is recorded as `requested_for_user`, so neither the editor nor the person who requested approval can decide it (test `test_editor_cannot_approve_even_when_someone_else_requested`). An unedited agent draft may be approved by any purchase exec/manager | `supplier_followups._request`, `communication_approvals` | Purchase Manager to confirm |
| A-S3-2 | How many reminders per RFQ supplier? | **ASSUMPTION, enforced by partial unique indexes (migration 0014):** at most one *active* reminder per (RFQ, supplier) and one active follow-up per delay record. A supplier with several RFQs/POs gets one per business reference, not one in total. Sent/cancelled rows do not count, so a new reminder is possible after the previous one was sent or closed. Cadence (how many, how often) remains S-4 (not approved) | `uq_supplier_followups_open_reminder`, `uq_supplier_followups_open_delay` | Open (S-4) |
| A-S2-1 | Band for a follow-up (no amount)? | **Superseded (Stage 1 verification 2.3):** follow-ups are no longer put in an amount band. They use the dedicated `communication_approvals` policy (approvers: Sales Head; owning salesperson may approve per AG-02 §7.4 / P-04 §5.2); approvals carry `band = NULL`. The earlier B1 rows in `approval_matrix` are removed by `seed_system` only when unchanged (audited `policy.matrix_actions_moved`) | `policies.communication_rule`, `approvals.create` | Sales Head to confirm the approver list |
