# Entity-relationship diagram

Generated from `app.models` by `backend/scripts/gen_data_dictionary.py`. One diagram per area; tables are
named `schema__table` (Mermaid identifiers cannot contain dots). Only key columns are shown;
see data-dictionary.md for every column.

## Sales flow and its references

```mermaid
erDiagram
  identity__users {
    varchar id PK
  }
  master_data__fx_rates {
    integer id PK
  }
  master_data__items {
    varchar id PK
  }
  master_data__suppliers {
    varchar id PK
  }
  identity__user_sessions {
    varchar id PK
    varchar user_id FK
  }
  master_data__bom_lines {
    integer id PK
  }
  master_data__customers {
    varchar id PK
  }
  master_data__material_shortages {
    varchar id PK
  }
  master_data__price_list {
    integer id PK
  }
  master_data__purchase_history {
    integer id PK
  }
  master_data__quality_incidents {
    varchar id PK
  }
  master_data__routings {
    varchar item_id PK
  }
  master_data__stock_balances {
    integer id PK
  }
  master_data__supplier_items {
    integer id PK
  }
  master_data__customer_contacts {
    integer id PK
  }
  sales__enquiries {
    varchar id PK
    varchar customer_id FK
    varchar owner_user_id FK
    varchar source_message_id FK
  }
  sales__enquiry_lines {
    integer id PK
    varchar enquiry_id FK
    varchar item_id FK
  }
  sales__opportunities {
    varchar id PK
    varchar enquiry_id FK
    varchar customer_id FK
  }
  sales__quotations {
    varchar id PK
    varchar enquiry_id FK
    varchar customer_id FK
    varchar pdf_artifact_id FK
    varchar approval_id FK
  }
  sales__followups {
    varchar id PK
    varchar quotation_id FK
  }
  sales__quotation_lines {
    integer id PK
    varchar quotation_id FK
    varchar item_id FK
  }
  identity__users ||--o{ identity__user_sessions : "user_id"
  master_data__items ||--o{ master_data__bom_lines : "parent_item_id"
  master_data__items ||--o{ master_data__bom_lines : "component_item_id"
  identity__users ||--o{ master_data__customers : "owner_user_id"
  master_data__items ||--o{ master_data__material_shortages : "item_id"
  master_data__items ||--o{ master_data__price_list : "item_id"
  master_data__suppliers ||--o{ master_data__purchase_history : "supplier_id"
  master_data__items ||--o{ master_data__purchase_history : "item_id"
  master_data__suppliers ||--o{ master_data__quality_incidents : "supplier_id"
  master_data__items ||--o{ master_data__routings : "item_id"
  master_data__items ||--o{ master_data__stock_balances : "item_id"
  master_data__items ||--o{ master_data__supplier_items : "item_id"
  master_data__suppliers ||--o{ master_data__supplier_items : "supplier_id"
  master_data__customers ||--o{ master_data__customer_contacts : "customer_id"
  identity__users ||--o{ sales__enquiries : "owner_user_id"
  master_data__customers ||--o{ sales__enquiries : "customer_id"
  sales__enquiries ||--o{ sales__enquiry_lines : "enquiry_id"
  master_data__items ||--o{ sales__enquiry_lines : "item_id"
  sales__enquiries ||--o{ sales__opportunities : "enquiry_id"
  master_data__customers ||--o{ sales__opportunities : "customer_id"
  sales__enquiries ||--o{ sales__quotations : "enquiry_id"
  master_data__customers ||--o{ sales__quotations : "customer_id"
  sales__quotations ||--o{ sales__followups : "quotation_id"
  sales__quotations ||--o{ sales__quotation_lines : "quotation_id"
  master_data__items ||--o{ sales__quotation_lines : "item_id"
```

## Procurement flow and its references

```mermaid
erDiagram
  master_data__fx_rates {
    integer id PK
  }
  master_data__items {
    varchar id PK
  }
  master_data__suppliers {
    varchar id PK
  }
  master_data__bom_lines {
    integer id PK
  }
  master_data__customers {
    varchar id PK
  }
  master_data__material_shortages {
    varchar id PK
  }
  master_data__price_list {
    integer id PK
  }
  master_data__purchase_history {
    integer id PK
  }
  master_data__quality_incidents {
    varchar id PK
  }
  master_data__routings {
    varchar item_id PK
  }
  master_data__stock_balances {
    integer id PK
  }
  master_data__supplier_items {
    integer id PK
  }
  procurement__supplier_performance {
    varchar supplier_id PK
  }
  master_data__customer_contacts {
    integer id PK
  }
  procurement__procurement_requirements {
    varchar id PK
    varchar shortage_id FK
    varchar item_id FK
  }
  procurement__purchase_requisitions {
    varchar id PK
    varchar requirement_id FK
    varchar shortage_id FK
  }
  procurement__pr_lines {
    integer id PK
    varchar pr_id FK
    varchar item_id FK
  }
  procurement__rfqs {
    varchar id PK
    varchar pr_id FK
    varchar item_id FK
    varchar approval_id FK
  }
  procurement__comparisons {
    varchar id PK
    varchar rfq_id FK
  }
  procurement__rfq_suppliers {
    integer id PK
    varchar rfq_id FK
    varchar supplier_id FK
  }
  procurement__supplier_quotations {
    varchar id PK
    varchar rfq_id FK
    varchar supplier_id FK
    varchar source_message_id FK
    varchar source_artifact_id FK
    varchar item_id FK
  }
  procurement__comparison_rows {
    integer id PK
    varchar comparison_id FK
    varchar supplier_quotation_id FK
    varchar supplier_id FK
  }
  procurement__purchase_orders {
    varchar id PK
    varchar supplier_id FK
    varchar comparison_id FK
    varchar supplier_quotation_id FK
    varchar pr_id FK
    varchar approval_id FK
    varchar pdf_artifact_id FK
  }
  procurement__delay_records {
    varchar id PK
    varchar po_id FK
  }
  procurement__po_confirmations {
    integer id PK
    varchar po_id FK
    varchar source_message_id FK
  }
  procurement__po_lines {
    integer id PK
    varchar po_id FK
    varchar item_id FK
  }
  procurement__supplier_followups {
    varchar id PK
    varchar supplier_id FK
    varchar rfq_id FK
    varchar po_id FK
    varchar delay_id FK
    varchar approval_id FK
    varchar execution_id FK
  }
  master_data__items ||--o{ master_data__bom_lines : "parent_item_id"
  master_data__items ||--o{ master_data__bom_lines : "component_item_id"
  master_data__items ||--o{ master_data__material_shortages : "item_id"
  master_data__items ||--o{ master_data__price_list : "item_id"
  master_data__suppliers ||--o{ master_data__purchase_history : "supplier_id"
  master_data__items ||--o{ master_data__purchase_history : "item_id"
  master_data__suppliers ||--o{ master_data__quality_incidents : "supplier_id"
  master_data__items ||--o{ master_data__routings : "item_id"
  master_data__items ||--o{ master_data__stock_balances : "item_id"
  master_data__items ||--o{ master_data__supplier_items : "item_id"
  master_data__suppliers ||--o{ master_data__supplier_items : "supplier_id"
  master_data__suppliers ||--o{ procurement__supplier_performance : "supplier_id"
  master_data__customers ||--o{ master_data__customer_contacts : "customer_id"
  master_data__material_shortages ||--o{ procurement__procurement_requirements : "shortage_id"
  master_data__items ||--o{ procurement__procurement_requirements : "item_id"
  procurement__procurement_requirements ||--o{ procurement__purchase_requisitions : "requirement_id"
  master_data__material_shortages ||--o{ procurement__purchase_requisitions : "shortage_id"
  procurement__purchase_requisitions ||--o{ procurement__pr_lines : "pr_id"
  master_data__items ||--o{ procurement__pr_lines : "item_id"
  procurement__purchase_requisitions ||--o{ procurement__rfqs : "pr_id"
  master_data__items ||--o{ procurement__rfqs : "item_id"
  procurement__rfqs ||--o{ procurement__comparisons : "rfq_id"
  procurement__rfqs ||--o{ procurement__rfq_suppliers : "rfq_id"
  master_data__suppliers ||--o{ procurement__rfq_suppliers : "supplier_id"
  master_data__suppliers ||--o{ procurement__supplier_quotations : "supplier_id"
  master_data__items ||--o{ procurement__supplier_quotations : "item_id"
  procurement__rfqs ||--o{ procurement__supplier_quotations : "rfq_id"
  procurement__comparisons ||--o{ procurement__comparison_rows : "comparison_id"
  master_data__suppliers ||--o{ procurement__comparison_rows : "supplier_id"
  procurement__supplier_quotations ||--o{ procurement__comparison_rows : "supplier_quotation_id"
  procurement__comparisons ||--o{ procurement__purchase_orders : "comparison_id"
  procurement__supplier_quotations ||--o{ procurement__purchase_orders : "supplier_quotation_id"
  master_data__suppliers ||--o{ procurement__purchase_orders : "supplier_id"
  procurement__purchase_requisitions ||--o{ procurement__purchase_orders : "pr_id"
  procurement__purchase_orders ||--o{ procurement__delay_records : "po_id"
  procurement__purchase_orders ||--o{ procurement__po_confirmations : "po_id"
  procurement__purchase_orders ||--o{ procurement__po_lines : "po_id"
  master_data__items ||--o{ procurement__po_lines : "item_id"
  master_data__suppliers ||--o{ procurement__supplier_followups : "supplier_id"
  procurement__purchase_orders ||--o{ procurement__supplier_followups : "po_id"
  procurement__rfqs ||--o{ procurement__supplier_followups : "rfq_id"
  procurement__delay_records ||--o{ procurement__supplier_followups : "delay_id"
```

## Governance, integration, runtime and audit

```mermaid
erDiagram
  agent_runtime__agent_controls {
    varchar scope PK
  }
  agent_runtime__agent_runs {
    integer id PK
  }
  agent_runtime__job_locks {
    varchar job_id PK
  }
  agent_runtime__skill_controls {
    varchar skill_id PK
  }
  agent_runtime__skill_executions {
    integer id PK
  }
  agent_runtime__tasks {
    varchar id PK
  }
  agent_runtime__tool_calls {
    integer id PK
  }
  agent_runtime__workflows {
    varchar id PK
  }
  audit__audit_log {
    integer id PK
  }
  governance__artifact_snapshots {
    integer id PK
  }
  governance__policies {
    varchar key PK
  }
  governance__policy_versions {
    integer id PK
  }
  identity__users {
    varchar id PK
  }
  integration__conversation_threads {
    varchar id PK
  }
  integration__events {
    varchar id PK
  }
  integration__idempotency_keys {
    varchar key PK
  }
  integration__mail_connections {
    varchar provider PK
  }
  platform__artifacts {
    varchar id PK
  }
  platform__notifications {
    integer id PK
  }
  platform__sequences {
    varchar prefix PK
    integer year PK
  }
  governance__approvals {
    varchar id PK
    integer snapshot_id FK
  }
  identity__user_sessions {
    varchar id PK
    varchar user_id FK
  }
  integration__mail_messages {
    varchar id PK
    varchar thread_id FK
  }
  integration__executions {
    varchar id PK
    varchar approval_id FK
  }
  governance__artifact_snapshots ||--o{ governance__approvals : "snapshot_id"
  identity__users ||--o{ identity__user_sessions : "user_id"
  integration__conversation_threads ||--o{ integration__mail_messages : "thread_id"
  governance__approvals ||--o{ integration__executions : "approval_id"
```
