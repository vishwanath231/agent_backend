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
| OQ-16 | Follow-ups without approval? | Never automatic; the salesperson's Send is the approval | `/sales/followups/{id}/send` | Sales head |
| OQ-17 | Send window | Mon–Sat 09:00–19:00 IST is defined, but **enforcement is off** by default (`enforce: false`) | `policies.send_window` | Operations |
| OQ-18 / OQ-19 | External LLM allowed for drawings/customer data; model choice | Fixture by default; Claude opt-in (Opus 5.5 extraction, Haiku 5.5 classification) | `LLM_PROVIDER` | IT security, management |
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

