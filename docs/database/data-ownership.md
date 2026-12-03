# Data ownership and cross-agent relationships

## Who writes what

| Schema / table | Written by | Read by | System of record |
|---|---|---|---|
| `master_data.*` (except shortages) | fixture ERP/CRM adapters (seed, `ERP_MODE=fixture`) | both agents, peer stubs | ERP/CRM (DP-01/DP-02). Here: projections, `data_mode=simulated` until a live adapter exists. |
| `master_data.material_shortages` | AG-03 stub (`agents/stubs/peers.py`) | AG-04 | AG-03 (inventory agent, simulated) |
| `sales.*` | AG-02 capabilities and sales API routes | AG-02, approvals, AG-04 (demand reference only) | this app |
| `procurement.*` | AG-04 capabilities and procurement API routes | AG-04, approvals, AG-02 (supply status) | this app (PO is posted to ERP only through the execution service) |
| `governance.approvals` | approval engine (`platform/approvals.py`) only | API, workflows | this app |
| `governance.artifact_snapshots` | approval engine on request; never updated | approval UI, audit | this app (immutable) |
| `governance.policies` | system seed; admin API (audited old/new) | rules in code | this app |
| `agent_runtime.*` | runtime, workflow engine, LLM gateway, skills registry, scheduler | operators, metrics | this app |
| `integration.mail_messages`, `conversation_threads` | mail adapter (ingest), execution service (sent copies) | agents | mailbox (here: simulator) |
| `integration.events` | `events.publish` (outbox) | dispatcher, subscriptions | this app |
| `integration.executions` | `platform/execution.py` only (the sole external writer) | API, audit | this app |
| `platform.artifacts` | document service (uploads, generated PDFs) | agents, UI | file store under `DATA_DIR`, metadata here |
| `platform.sequences` | `ids.next_id` (atomic upsert) | n/a | this app |
| `audit.audit_log` | `audit.record` only (append) | auditors, admin | this app (append-only) |

## Document entities (Ch 16.3) and their tables

| 16.3 | Entity in the document | Table(s) here |
|---|---|---|
| .1 | customers | `master_data.customers` |
| .2 | customer_contacts | `master_data.customer_contacts` |
| .3 | mail_messages | `integration.mail_messages` |
| .4 | conversation_threads | `integration.conversation_threads` |
| .5 | enquiries | `sales.enquiries` |
| .6 | enquiry_lines | `sales.enquiry_lines` |
| .7 | opportunities | `sales.opportunities` |
| .8 | quotations | `sales.quotations`; approved/sent versions in `governance.artifact_snapshots` |
| .9 | quotation_lines | `sales.quotation_lines` |
| .10 | followups | `sales.followups` |
| .11 | items | `master_data.items` (+ `bom_lines`, `routings`, `price_list`, `fx_rates`: fixture inputs for the AG-03/AG-05/AG-08 stubs and pricing) |
| .12 | stock_balances | `master_data.stock_balances` |
| .13 | material_shortages | `master_data.material_shortages` |
| .14 | suppliers | `master_data.suppliers` |
| .15 | supplier_items | `master_data.supplier_items` |
| .16 | purchase_history | `master_data.purchase_history` (+ `quality_incidents`, input to scoring) |
| .17 | supplier_performance | `procurement.supplier_performance` |
| .18 | procurement_requirements | `procurement.procurement_requirements` (added by this work) |
| .19 | purchase_requisitions | `procurement.purchase_requisitions` |
| .20 | pr_lines | `procurement.pr_lines` |
| .21 | rfqs / rfq_suppliers | `procurement.rfqs`, `procurement.rfq_suppliers` |
| .22 | supplier_quotations (+ lines) | `procurement.supplier_quotations`. Lines are not a separate table: each RFQ is for one item (`rfqs.item_id`), so a supplier quotation carries one priced line in its own columns. A multi-item RFQ would need a `supplier_quotation_lines` table (gap, see next-steps). |
| .23 | comparisons / comparison_rows | `procurement.comparisons`, `procurement.comparison_rows` |
| .24 | purchase_orders (+ po_lines) | `procurement.purchase_orders`, `procurement.po_lines` |
| .25 | po_confirmations / delay_records | `procurement.po_confirmations`, `procurement.delay_records` |
| .26 | approvals | `governance.approvals` |
| .27 | executions | `integration.executions` |
| .28 | workflows / tasks / agent_runs / tool_calls | `agent_runtime.workflows`, `tasks`, `agent_runs`, `tool_calls` (+ `skill_executions`, `agent_controls`, `skill_controls`, `job_locks`) |
| .29 | events | `integration.events` |
| .30 | notifications | `platform.notifications` |
| .31 | artifacts | `platform.artifacts` |
| .32 | audit_log | `audit.audit_log` |
| .33 | users / roles / policies | `identity.users` (roles as JSON on the user, as in the document), `governance.policies` |

Platform tables that the document does not list separately: `identity.user_sessions`, `platform.sequences` (the ID
sequence table that 16.4 describes), `integration.idempotency_keys` (API idempotency, P-05) and
`governance.artifact_snapshots` (immutable approved versions).

## Cross-agent chain (Chapter 13, XWF-01)

```
sales.enquiries (ENQ) ──< sales.enquiry_lines
   │ source_message_id → integration.mail_messages (unique: one enquiry per message)
   │ demand_ref = ENQ id
   ▼
master_data.material_shortages (SHT, AG-03 stub; demand_status provisional → confirmed)
   ▼ shortage_id
procurement.procurement_requirements (REQ; open → converted; dedupe_key unique while open)
   ▼ requirement_id                     (requirement.pr_id points back)
procurement.purchase_requisitions (PR) ──< pr_lines
   ▼ pr_id
procurement.rfqs (RFQ) ──< rfq_suppliers → master_data.suppliers
   ▼ rfq_id
procurement.supplier_quotations (SQ; source_message_id / source_artifact_id → integration / platform)
   ▼
procurement.comparisons (CMP) ──< comparison_rows → supplier_quotations
   ▼ selected quotation (AP-SUP-SELECT approval)
procurement.purchase_orders (PO) ──< po_lines; comparison_id, supplier_quotation_id, pr_id, approval_id
   ▼
procurement.po_confirmations, delay_records

Every approval → governance.approvals → snapshot_id → governance.artifact_snapshots
Every state change → audit.audit_log (append-only); one trace_id across both agents (TC-MA-01)
```

Confirming the customer order (`sales_order.confirmed` event) moves the shortage, PR and requirement demand to
`confirmed` (OQ-12). Only then are supplier selection and PO issue unlocked.
