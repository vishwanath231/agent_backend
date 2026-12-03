# Schema inventory

What exists in `manufacturing_agents` at revision `0009_fk_indexes`. Counts were taken from the live
database by `backend/scripts/verify_database.py` on 2026-12-03.

| Object | Count |
|---|---|
| Schemas (application) | 9 (+ `public` for `alembic_version` only) |
| Tables | 54 |
| Primary keys | 54 |
| Foreign keys | 63 (29 of them cross schemas); every FK column is indexed (16.4, revision 0009) |
| Unique constraints | 27 (+ partial unique index `uq_procurement_requirements_dedupe_open`) |
| CHECK constraints | 94 |
| `jsonb` columns | 52 |
| `numeric` columns | 63 |
| Triggers | 2 (`trg_audit_log_immutable`, `trg_artifact_snapshots_immutable`) |
| Float, `money`, `json` or naive timestamp columns | 0 |

## Tables by schema

| Schema | Tables |
|---|---|
| identity | users, user_sessions |
| master_data | items, stock_balances, bom_lines, routings, price_list, fx_rates, customers, customer_contacts, suppliers, supplier_items, purchase_history, quality_incidents, material_shortages |
| sales | enquiries, enquiry_lines, opportunities, quotations, quotation_lines, followups |
| procurement | procurement_requirements, purchase_requisitions, pr_lines, rfqs, rfq_suppliers, supplier_quotations, comparisons, comparison_rows, purchase_orders, po_lines, po_confirmations, delay_records, supplier_performance |
| governance | approvals, artifact_snapshots, policies |
| agent_runtime | tasks, workflows, agent_runs, tool_calls, agent_controls, skill_controls, skill_executions, job_locks |
| integration | mail_messages, conversation_threads, events, executions, idempotency_keys |
| platform | notifications, artifacts, sequences |
| audit | audit_log |

Column-level detail: data-dictionary.md (generated). Relationships: erd.md (generated).

## Notable indexes (beyond PK/FK/unique)

| Index | Serves |
|---|---|
| `agent_runtime.ix_tasks_queue (status, priority, not_before)` | worker claim query |
| `agent_runtime.ix_tasks_lease (lease_expires_at) WHERE status='in_progress'` | lease recovery job |
| `integration.ix_events_pending (occurred_at) WHERE NOT dispatched AND NOT dead_letter` | outbox dispatcher |
| `governance.ix_governance_approvals_status (status, action)` | approval queue |
| `procurement.ix_..._rfqs_status (status, due_date)` | RFQ due/overdue jobs |
| `master_data.ix_..._purchase_history_item_id (item_id, po_date DESC)` | last purchase price, OTD |
| `audit.ix_audit_audit_log_entity_type (entity_type, entity_id)`, `ix_audit_audit_log_ts` | audit trail per record, time range |
| `platform.ix_notifications_unread (role, user_id) WHERE NOT read` | notification badge |
| `procurement.uq_procurement_requirements_dedupe_open (dedupe_key) WHERE status='open'` | IN-BR-06 dedupe |

## CHECK constraint families

- Non-negative money and quantities, positive line quantities and versions.
- Totals foot: `quotations.grand_total = subtotal + tax_total`; `purchase_orders.grand_total = subtotal + freight + tax_total`.
- Scale: `scale(amount) <= 2` on totals and line amounts, `scale(unit_price) <= 4`.
- Enumerations where the value set is fixed in the documents and the code: approval status, action and band; task
  status; execution status; opportunity stage (with `lost` requiring `lost_reason`); requirement status and demand
  type; shortage demand status; item type; make or buy; `data_mode`; mail direction and mailbox; audit actor type.
  Other workflow statuses are enforced by the application state machines, so values added there do not need a
  migration.
- Formats: ISO currency `^[A-Z]{3}$`, GSTIN `^[0-9]{2}[A-Z0-9]{13}$`, SHA-256 lengths of 64.
- Ranges: GST 0–100, scrap 0–<100, supplier advance 0–100, validity ranges.
