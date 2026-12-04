# Workflow review

_Review date: 04-Dec-2026. Files read: `app/agents/sales/wf01.py`, `app/agents/procurement/workflows.py`, `app/platform/workflow.py`, `app/agents/subscriptions.py`, `app/platform/scheduler.py`. Sources: P-07 p1–5, AG-02 §7.3/§11 p3–6, AG-04 §11 p4, P-11 §12 p5–6._

Three workflows are built, each a directed graph of steps in code (P-07 §7 "a directed graph of capabilities, not a hidden prompt"). No LLM orchestrates any workflow.

## 1. WF-01 Customer enquiry → quotation sent → follow-up (Phase 1 slice, P-07 §2)

| P-07 step | Actor | Code step(s) | Type | Human gate |
|---|---|---|---|---|
| 1 Capture (Marketing) | AG-01 | `SALES.MONITOR_MAIL` creates the enquiry (P-08 §3.1 step 2 allows Sales to capture) | Integration + LLM classify | — |
| 2 Structured enquiry | AG-02 | `extract`, `identify`, `check_info` | LLM extraction + deterministic match | Missing info → enquiry `needs_info` |
| 3 Availability | AG-03 stub | `avail` | Peer (deterministic) | — |
| 4 Shortage → supply options | AG-04 | `supply`, `supply_options` | Peer | — |
| 5 Lead time | AG-05 stub | `leadtime` | Peer | — |
| 6 Cost / price | AG-08 stub | `price` | Peer | — |
| 7 Consolidated pack | (AG-00) | `draft`, `policy` | Deterministic | — |
| 8 Approve | Human | `await_approval`, `after_approval`, `revise_wait` | Approval engine | AP-QUO-SEND (+ AP-DISC, AP-DEL-COMMIT) |
| 9 Send | AG-02 | `send` | Execution service | — (uses approval) |
| 10 Follow-up | AG-02 | `after_send`, `closed` + JOB-02 | Scheduled template drafts | Salesperson send (OQ-16) |

**Assessment.** 16 steps for 10 business steps. The extra steps are waits and revision loops, which the engine needs to persist state. No redundant agent calls. Peers run sequentially as P-01 §7 "sequential pipeline" describes.

**Simplification options:**
- Steps 3, 5 and 6 could run **in parallel** (lead time needs the shortage quantity, so only `price` can run alongside `leadtime`). Gain: seconds on stubs, more with live agents. **Defer** until live peers exist and latency is measured against the 4-business-hour SLA.
- **Missing:** the SLA clock (WF-01 §2.4: 15 min to structured enquiry, 4 business hours to pack, 4 hours approval, 15 min send). `sla_due_at` is never set (see missing-requirements.md M-01).

## 2. WF-02 Shortage → RFQ → comparison → PO (P-07 §3)

| P-07 step | Code step(s) | Type | Human gate |
|---|---|---|---|
| 1–3 Shortage calc, PR draft | AG-03 stub `INV.SHORTAGE_CALC` → event → `PRC.HANDLE_PR` | Deterministic | Purchase executive may also create PR manually |
| 4 Approved suppliers + last prices | `suppliers` | Deterministic | — |
| 5 RFQ drafts | `rfq_draft`, `rfq_confirm` | Template | Purchase executive confirms supplier list |
| 6 AP-RFQ-SEND | `rfq_approval` | Approval | Purchase Manager (OQ-10: always) |
| 7 Send, collect, extract | `rfq_send`, `collect` + PRC.MONITOR_MAIL / EXTRACT_QUOTE | Integration + LLM extraction | Parse failures → human review |
| 8 Compare + recommend | `compare` | Deterministic | — |
| 9 AP-SUP-SELECT | `selection`, `selection_approval` | Approval | Purchase Manager (B3 for exceptions) |
| 10 PO draft | `po_draft`, `po_revise` | Template | — |
| 11 AP-PO-ISSUE | `po_approval`, `po_approval_again` | Approval | Purchase Manager / Finance by band |
| 12 Send PO, track | `po_send`, `track` | Execution + tracking | — |
| 13–14 GRN, stock update | `grn.posted` subscription (simulated) | Event | Stores |

**Assessment.** Follows P-07 exactly and keeps every control. Three human gates (RFQ send, selection, PO issue) are all documented in P-04 §2 — none can be removed. `rfq_confirm` is an extra human step (confirm supplier list before the RFQ approval). It is useful because the executive can add/remove suppliers, but it means the executive confirms and then the manager approves the same list.

**PROPOSED simplification (needs Purchase Manager decision, OQ-10):** if OQ-10 is answered "RFQ send is L4 for approved-supplier lists", `rfq_approval` is skipped for all-approved lists and `rfq_confirm` becomes the only gate. Until then, keep both.

**Missing:** reminders (JOB-03) never reach the supplier (no send path) — M-02.

## 3. WF-04 Supplier delay (P-07 §5)

| P-07 step | Code | Gap |
|---|---|---|
| 1 Delay record | `start_delay` (from confirmation with later date, or JOB-04 missed ETA) | — |
| 2 Supplier thread | Delay record holds the PO thread | — |
| 3 Affected materials / cover days | `PRC.DELAY_MANAGE` lists the PO lines (`procurement/capabilities.py:673-690`) | **Remaining cover days are not computed**; there is no AG-03 call. Acceptable with a stub, but state it as a gap in the pack (M-08) |
| 4 Affected orders | Same capability: enquiry/sales order via the PR's `demand_ref`; sales owner notified | No AG-05 call; only the one demand the PR was raised for is found, not every order using the material (gap until AG-03/AG-05 are live) |
| 5 Follow-up draft | Template SKL-PR-08 rendered into `delay_records.followup_draft` | **Stored, but there is no way to send it** (M-03) |
| 6 Business impact | Deterministic pack (no AG-00) | — |
| 7 Alternative sourcing (AP-SUP-SELECT) | Not wired; a person can start a new PR/RFQ by hand | Acceptable (P-07 says "if required") |
| 8 Monitor until GRN | `monitor` waits for `po.closed`; `d_done` | — |

**Assessment.** Three engine steps are enough. Add the follow-up send; do not add automatic alternative sourcing.

## 4. WF-05 and WF-03

Not built and correctly out of scope: WF-05 needs AG-01, WF-03 needs AG-05/06/09.

## 5. Step classification summary

| Can be… | Steps |
|---|---|
| Automatic (L4) | mail classify, enquiry capture, supplier-mail routing, daily reports, supplier performance recompute, approval expiry, lease recovery |
| Asynchronous (queued task) | every capability; peers; extraction; sends |
| Parallel | WF-01 `price` with `leadtime` (deferred); RFQ sends per supplier (already one execution per supplier) |
| Deterministic | matching, availability, PR sizing, landed cost, scoring, policy checks, approvals, idempotent sends, reports |
| LLM | classification ×3, extraction ×2, reply intent, ETA extraction (7 call sites across 6 model skills) |
| Consolidated | PRC.RECOMMEND_SUPPLIER already inside PRC.COMPARE; RFQ supplier confirmation could merge with RFQ approval only if OQ-10 changes |
| Removed | none — every step maps to a documented step or a necessary wait |
| Deferred | WF-01 parallel peers, WF-04 automatic alternative sourcing, WF-03, WF-05 |

## 6. Failure handling (verified by tests named in the RTM)

Peer unavailable → `completed_with_gaps`, no promised date (`fail::peer_unavailable`); send failure → same execution key retried, one email (`fail::send_failure_retry`); duplicate mail/event → suppressed; supplier no response → comparison still lists them (`fail::no_response`); totals that do not foot → conflict + human queue (`fail::totals_mismatch`); emergency stop blocks execution (`fail::emergency_stop`). Untested: approval expiry, delegation, scheduler jobs, AP-DEL-COMMIT, AP-DISC, credit hold, FX, unapproved-supplier selection (next-steps.md item 3).
