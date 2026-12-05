# Data dictionary

Generated from `app.models` by `backend/scripts/gen_data_dictionary.py`; do not edit by hand.
Types are PostgreSQL types (`numeric` = exact decimal, `jsonb`, `timestamp with time zone`).

## Schema `identity`

### `identity.user_sessions`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | varchar(80) | no | PK |
| `user_id` | varchar(32) | no | FK -> `identity.users.id` |
| `csrf_token` | varchar(80) | no |  |
| `created_at` | timestamp with time zone | no |  |
| `expires_at` | timestamp with time zone | no |  |
| `ip` | varchar(64) | yes |  |
| `revoked` | boolean | no |  |

- index `ix_identity_user_sessions_user_id` (user_sessions.user_id)

### `identity.users`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | varchar(32) | no | PK |
| `email` | varchar(200) | no | unique |
| `name` | varchar(200) | no |  |
| `roles` | jsonb | no |  |
| `password_hash` | varchar(300) | no |  |
| `active` | boolean | no |  |
| `failed_logins` | integer | no |  |
| `locked_until` | timestamp with time zone | yes |  |
| `delegate_to` | varchar(32) | yes |  |
| `delegate_until` | timestamp with time zone | yes |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |

## Schema `master_data`

### `master_data.bom_lines`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | integer | no | PK |
| `parent_item_id` | varchar(40) | no | FK -> `master_data.items.id` |
| `component_item_id` | varchar(40) | no | FK -> `master_data.items.id` |
| `usage_per_unit` | numeric | no |  |
| `scrap_pct` | numeric | no |  |
| `active` | boolean | no |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |
| `external_ref` | varchar(80) | yes |  |
| `source_system` | varchar(30) | no |  |
| `as_of` | timestamp with time zone | no |  |
| `data_mode` | varchar(10) | no |  |

- check `ck_bom_lines_usage_positive`: `usage_per_unit > 0`
- check `ck_bom_lines_data_mode`: `data_mode IN ('live', 'simulated')`
- check `ck_bom_lines_scrap_pct_range`: `scrap_pct >= 0 AND scrap_pct < 100`
- index `ix_master_data_bom_lines_parent_item_id` (bom_lines.parent_item_id)
- index `ix_master_data_bom_lines_component_item_id` (bom_lines.component_item_id)

### `master_data.customer_contacts`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | integer | no | PK |
| `customer_id` | varchar(40) | no | FK -> `master_data.customers.id` |
| `name` | varchar(200) | no |  |
| `email` | varchar(200) | no | unique |
| `phone` | varchar(40) | yes |  |
| `is_primary` | boolean | no |  |
| `active` | boolean | no |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |
| `external_ref` | varchar(80) | yes |  |
| `source_system` | varchar(30) | no |  |
| `as_of` | timestamp with time zone | no |  |
| `data_mode` | varchar(10) | no |  |

- check `ck_customer_contacts_data_mode`: `data_mode IN ('live', 'simulated')`
- index `ix_master_data_customer_contacts_customer_id` (customer_contacts.customer_id)

### `master_data.customers`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | varchar(40) | no | PK |
| `name` | varchar(300) | no |  |
| `gstin` | varchar(20) | yes | unique |
| `domain` | varchar(120) | yes |  |
| `phone` | varchar(40) | yes |  |
| `city` | varchar(80) | yes |  |
| `owner_user_id` | varchar(32) | yes | FK -> `identity.users.id` |
| `credit_hold` | boolean | no |  |
| `credit_override_until` | date | yes |  |
| `outstanding_ar` | numeric | no |  |
| `payment_terms` | varchar(100) | no |  |
| `segment` | varchar(40) | yes |  |
| `active` | boolean | no |  |
| `credit_verified_at` | timestamp with time zone | yes |  |
| `credit_verified_by` | varchar(64) | yes |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |
| `external_ref` | varchar(80) | yes |  |
| `source_system` | varchar(30) | no |  |
| `as_of` | timestamp with time zone | no |  |
| `data_mode` | varchar(10) | no |  |

- unique (source_system, external_ref)
- check `ck_customers_outstanding_ar_non_negative`: `outstanding_ar >= 0`
- check `ck_customers_gstin_format`: `gstin IS NULL OR gstin ~ '^[0-9]{2}[A-Z0-9]{13}$'`
- check `ck_customers_data_mode`: `data_mode IN ('live', 'simulated')`
- index `ix_master_data_customers_domain` (customers.domain)
- index `ix_master_data_customers_owner_user_id` (customers.owner_user_id)

### `master_data.fx_rates`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | integer | no | PK |
| `currency` | varchar(3) | no |  |
| `rate_to_inr` | numeric | no |  |
| `rate_date` | date | no |  |
| `source` | varchar(60) | no |  |
| `active` | boolean | no |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |
| `external_ref` | varchar(80) | yes |  |
| `source_system` | varchar(30) | no |  |
| `as_of` | timestamp with time zone | no |  |
| `data_mode` | varchar(10) | no |  |

- unique (currency, rate_date)
- check `ck_fx_rates_data_mode`: `data_mode IN ('live', 'simulated')`
- check `ck_fx_rates_rate_positive`: `rate_to_inr > 0`
- check `ck_fx_rates_currency_iso`: `currency ~ '^[A-Z]{3}$'`

### `master_data.items`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | varchar(40) | no | PK |
| `description` | varchar(300) | no |  |
| `item_type` | varchar(10) | no |  |
| `uom` | varchar(10) | no |  |
| `make_or_buy` | varchar(5) | no |  |
| `spec` | text | yes |  |
| `drawing_ref` | varchar(60) | yes |  |
| `aliases` | jsonb | no |  |
| `hsn` | varchar(20) | yes |  |
| `gst_pct` | numeric | no |  |
| `active` | boolean | no |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |
| `external_ref` | varchar(80) | yes |  |
| `source_system` | varchar(30) | no |  |
| `as_of` | timestamp with time zone | no |  |
| `data_mode` | varchar(10) | no |  |

- unique (source_system, external_ref)
- check `ck_items_gst_pct_range`: `gst_pct >= 0 AND gst_pct <= 100`
- check `ck_items_data_mode`: `data_mode IN ('live', 'simulated')`
- check `ck_items_item_type`: `item_type IN ('FG', 'RM', 'WIP')`
- check `ck_items_make_or_buy`: `make_or_buy IN ('make', 'buy')`

### `master_data.material_shortages`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | varchar(40) | no | PK |
| `item_id` | varchar(40) | no | FK -> `master_data.items.id` |
| `plant` | varchar(10) | no |  |
| `required_qty` | numeric | no |  |
| `available_qty` | numeric | no |  |
| `incoming_qty` | numeric | no |  |
| `shortage_qty` | numeric | no |  |
| `uom` | varchar(10) | no |  |
| `need_by` | date | yes |  |
| `demand_ref` | varchar(60) | yes |  |
| `demand_status` | varchar(20) | no |  |
| `reason` | text | yes |  |
| `calculation` | jsonb | no |  |
| `status` | varchar(20) | no |  |
| `dedupe_key` | varchar(200) | no | unique |
| `data_mode` | varchar(10) | no |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |

- check `ck_material_shortages_demand_status`: `demand_status IN ('provisional', 'confirmed', 'cancelled')`
- check `ck_material_shortages_data_mode`: `data_mode IN ('live', 'simulated')`
- check `ck_material_shortages_qty_non_negative`: `required_qty >= 0 AND available_qty >= 0 AND incoming_qty >= 0 AND shortage_qty >= 0`
- index `ix_master_data_material_shortages_item_id` (material_shortages.item_id)

### `master_data.price_list`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | integer | no | PK |
| `item_id` | varchar(40) | no | FK -> `master_data.items.id` |
| `customer_id` | varchar(40) | yes |  |
| `unit_price` | numeric | no |  |
| `currency` | varchar(3) | no |  |
| `valid_from` | date | no |  |
| `valid_to` | date | yes |  |
| `active` | boolean | no |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |
| `external_ref` | varchar(80) | yes |  |
| `source_system` | varchar(30) | no |  |
| `as_of` | timestamp with time zone | no |  |
| `data_mode` | varchar(10) | no |  |

- check `ck_price_list_unit_price_non_negative`: `unit_price >= 0`
- check `ck_price_list_currency_iso`: `currency ~ '^[A-Z]{3}$'`
- check `ck_price_list_validity_range`: `valid_to IS NULL OR valid_to >= valid_from`
- check `ck_price_list_data_mode`: `data_mode IN ('live', 'simulated')`
- index `ix_master_data_price_list_item_id` (price_list.item_id)

### `master_data.purchase_history`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | integer | no | PK |
| `supplier_id` | varchar(40) | no | FK -> `master_data.suppliers.id` |
| `item_id` | varchar(40) | no | FK -> `master_data.items.id` |
| `po_ref` | varchar(40) | no |  |
| `po_date` | date | no |  |
| `qty` | numeric | no |  |
| `unit_price` | numeric | no |  |
| `currency` | varchar(3) | no |  |
| `due_date` | date | yes |  |
| `received_date` | date | yes |  |
| `active` | boolean | no |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |
| `external_ref` | varchar(80) | yes |  |
| `source_system` | varchar(30) | no |  |
| `as_of` | timestamp with time zone | no |  |
| `data_mode` | varchar(10) | no |  |

- unique (po_ref, item_id)
- check `ck_purchase_history_currency_iso`: `currency ~ '^[A-Z]{3}$'`
- check `ck_purchase_history_qty_positive`: `qty > 0`
- check `ck_purchase_history_data_mode`: `data_mode IN ('live', 'simulated')`
- check `ck_purchase_history_unit_price_non_negative`: `unit_price >= 0`
- index `ix_master_data_purchase_history_supplier_id` (purchase_history.supplier_id)
- index `ix_master_data_purchase_history_item_id` (purchase_history.item_id, po_date DESC)

### `master_data.quality_incidents`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | varchar(40) | no | PK |
| `supplier_id` | varchar(40) | no | FK -> `master_data.suppliers.id` |
| `item_id` | varchar(40) | yes |  |
| `incident_date` | date | no |  |
| `status` | varchar(20) | no |  |
| `summary` | text | yes |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |
| `external_ref` | varchar(80) | yes |  |
| `source_system` | varchar(30) | no |  |
| `as_of` | timestamp with time zone | no |  |
| `data_mode` | varchar(10) | no |  |

- check `ck_quality_incidents_data_mode`: `data_mode IN ('live', 'simulated')`
- index `ix_master_data_quality_incidents_supplier_id` (quality_incidents.supplier_id)

### `master_data.routings`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `item_id` | varchar(40) | no | PK, FK -> `master_data.items.id` |
| `capacity_per_day` | numeric | no |  |
| `setup_days` | integer | no |  |
| `queue_days` | integer | no |  |
| `machine_cost_per_unit` | numeric | no |  |
| `labour_cost_per_unit` | numeric | no |  |
| `overhead_per_unit` | numeric | no |  |
| `material_cost_basis_qty` | numeric | yes |  |
| `active` | boolean | no |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |
| `external_ref` | varchar(80) | yes |  |
| `source_system` | varchar(30) | no |  |
| `as_of` | timestamp with time zone | no |  |
| `data_mode` | varchar(10) | no |  |

- check `ck_routings_data_mode`: `data_mode IN ('live', 'simulated')`
- check `ck_routings_capacity_positive`: `capacity_per_day > 0`
- check `ck_routings_costs_non_negative`: `machine_cost_per_unit >= 0 AND labour_cost_per_unit >= 0 AND overhead_per_unit >= 0`

### `master_data.stock_balances`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | integer | no | PK |
| `item_id` | varchar(40) | no | FK -> `master_data.items.id` |
| `plant` | varchar(10) | no |  |
| `on_hand` | numeric | no |  |
| `reserved` | numeric | no |  |
| `blocked` | numeric | no |  |
| `rejected` | numeric | no |  |
| `active` | boolean | no |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |
| `external_ref` | varchar(80) | yes |  |
| `source_system` | varchar(30) | no |  |
| `as_of` | timestamp with time zone | no |  |
| `data_mode` | varchar(10) | no |  |

- unique (item_id, plant)
- check `ck_stock_balances_data_mode`: `data_mode IN ('live', 'simulated')`
- check `ck_stock_balances_qty_non_negative`: `on_hand >= 0 AND reserved >= 0 AND blocked >= 0 AND rejected >= 0`

### `master_data.supplier_items`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | integer | no | PK |
| `supplier_id` | varchar(40) | no | FK -> `master_data.suppliers.id` |
| `item_id` | varchar(40) | no | FK -> `master_data.items.id` |
| `approved_for_item` | boolean | no |  |
| `lead_time_days` | integer | yes |  |
| `moq` | numeric | yes |  |
| `lot_size` | numeric | yes |  |
| `active` | boolean | no |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |
| `external_ref` | varchar(80) | yes |  |
| `source_system` | varchar(30) | no |  |
| `as_of` | timestamp with time zone | no |  |
| `data_mode` | varchar(10) | no |  |

- unique (supplier_id, item_id)
- check `ck_supplier_items_moq_positive`: `moq IS NULL OR moq > 0`
- check `ck_supplier_items_lead_time_non_negative`: `lead_time_days IS NULL OR lead_time_days >= 0`
- check `ck_supplier_items_data_mode`: `data_mode IN ('live', 'simulated')`
- check `ck_supplier_items_lot_size_positive`: `lot_size IS NULL OR lot_size > 0`
- index `ix_master_data_supplier_items_item_id` (supplier_items.item_id)

### `master_data.suppliers`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | varchar(40) | no | PK |
| `name` | varchar(300) | no |  |
| `approved` | boolean | no |  |
| `email` | varchar(200) | no |  |
| `domain` | varchar(120) | yes |  |
| `gstin` | varchar(20) | yes |  |
| `payment_terms_days` | integer | yes |  |
| `advance_pct` | numeric | yes |  |
| `city` | varchar(80) | yes |  |
| `active` | boolean | no |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |
| `external_ref` | varchar(80) | yes |  |
| `source_system` | varchar(30) | no |  |
| `as_of` | timestamp with time zone | no |  |
| `data_mode` | varchar(10) | no |  |

- unique (source_system, external_ref)
- check `ck_suppliers_gstin_format`: `gstin IS NULL OR gstin ~ '^[0-9]{2}[A-Z0-9]{13}$'`
- check `ck_suppliers_data_mode`: `data_mode IN ('live', 'simulated')`
- check `ck_suppliers_advance_pct_range`: `advance_pct IS NULL OR (advance_pct >= 0 AND advance_pct <= 100)`
- check `ck_suppliers_payment_terms_non_negative`: `payment_terms_days IS NULL OR payment_terms_days >= 0`
- index `ix_master_data_suppliers_domain` (suppliers.domain)

## Schema `sales`

### `sales.enquiries`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | varchar(40) | no | PK |
| `status` | varchar(30) | no |  |
| `customer_id` | varchar(40) | yes | FK -> `master_data.customers.id` |
| `customer_text` | varchar(300) | yes |  |
| `contact_name` | varchar(200) | yes |  |
| `contact_email` | varchar(200) | yes |  |
| `owner_user_id` | varchar(32) | yes | FK -> `identity.users.id` |
| `source_message_id` | varchar(40) | yes | FK -> `integration.mail_messages.id`, unique |
| `thread_id` | varchar(40) | yes |  |
| `delivery_place` | varchar(200) | yes |  |
| `incoterms` | varchar(20) | yes |  |
| `need_by` | date | yes |  |
| `quote_by` | date | yes |  |
| `repeat_flag` | boolean | no |  |
| `missing_fields` | jsonb | no |  |
| `conflicts` | jsonb | no |  |
| `confidence` | numeric | yes |  |
| `sources` | jsonb | no |  |
| `extraction` | jsonb | no |  |
| `match_method` | varchar(30) | yes |  |
| `workflow_id` | varchar(40) | yes |  |
| `trace_id` | varchar(40) | yes |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |

- index `ix_sales_enquiries_customer_id` (enquiries.customer_id)
- index `ix_sales_enquiries_trace_id` (enquiries.trace_id)
- index `ix_sales_enquiries_owner_user_id` (enquiries.owner_user_id)

### `sales.enquiry_lines`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | integer | no | PK |
| `enquiry_id` | varchar(40) | no | FK -> `sales.enquiries.id` |
| `line_no` | integer | no |  |
| `item_id` | varchar(40) | yes | FK -> `master_data.items.id` |
| `product_text` | text | no |  |
| `specifications` | text | yes |  |
| `drawing_refs` | jsonb | no |  |
| `qty` | numeric | yes |  |
| `uom` | varchar(10) | yes |  |
| `target_price` | numeric | yes |  |
| `match_confidence` | numeric | yes |  |
| `availability` | jsonb | no |  |
| `leadtime` | jsonb | no |  |
| `pricing` | jsonb | no |  |
| `supply` | jsonb | no |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |

- unique (enquiry_id, line_no)
- check `ck_enquiry_lines_qty_positive`: `qty IS NULL OR qty > 0`
- check `ck_enquiry_lines_target_price_non_negative`: `target_price IS NULL OR target_price >= 0`
- index `ix_sales_enquiry_lines_enquiry_id` (enquiry_lines.enquiry_id)
- index `ix_sales_enquiry_lines_item_id` (enquiry_lines.item_id)

### `sales.followups`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | varchar(40) | no | PK |
| `quotation_id` | varchar(40) | no | FK -> `sales.quotations.id` |
| `quotation_version` | integer | no |  |
| `due_date` | date | no |  |
| `kind` | varchar(10) | no |  |
| `status` | varchar(20) | no |  |
| `draft_subject` | varchar(500) | yes |  |
| `draft_body` | text | yes |  |
| `content_version` | integer | no |  |
| `owner_user_id` | varchar(40) | yes |  |
| `approval_id` | varchar(40) | yes |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |

- unique (quotation_id, quotation_version, kind)
- check `ck_followups_content_version_positive`: `content_version >= 1`
- index `ix_sales_followups_quotation_id` (followups.quotation_id)

### `sales.opportunities`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | varchar(40) | no | PK |
| `enquiry_id` | varchar(40) | no | FK -> `sales.enquiries.id`, unique |
| `customer_id` | varchar(40) | yes | FK -> `master_data.customers.id` |
| `stage` | varchar(20) | no |  |
| `value` | numeric | yes |  |
| `currency` | varchar(3) | no |  |
| `owner_user_id` | varchar(40) | yes |  |
| `lost_reason` | varchar(30) | yes |  |
| `lost_detail` | text | yes |  |
| `competitor` | varchar(200) | yes |  |
| `customer_po_ref` | varchar(80) | yes |  |
| `sales_order_ref` | varchar(40) | yes |  |
| `stage_history` | jsonb | no |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |

- check `ck_opportunities_value_non_negative`: `value IS NULL OR value >= 0`
- check `ck_opportunities_stage`: `stage IN ('new', 'qualified', 'quoted', 'negotiation', 'won', 'lost')`
- check `ck_opportunities_currency_iso`: `currency ~ '^[A-Z]{3}$'`
- check `ck_opportunities_lost_requires_reason`: `stage <> 'lost' OR lost_reason IS NOT NULL`
- index `ix_sales_opportunities_customer_id` (opportunities.customer_id)

### `sales.quotation_lines`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | integer | no | PK |
| `quotation_id` | varchar(40) | no | FK -> `sales.quotations.id` |
| `line_no` | integer | no |  |
| `item_id` | varchar(40) | yes | FK -> `master_data.items.id` |
| `description` | text | no |  |
| `qty` | numeric | yes |  |
| `uom` | varchar(10) | yes |  |
| `unit_price` | numeric | yes |  |
| `amount` | numeric | yes |  |
| `gst_pct` | numeric | no |  |
| `promised_date` | date | yes |  |
| `earliest_finish` | date | yes |  |
| `gap` | text | yes |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |

- unique (quotation_id, line_no)
- check `ck_quotation_lines_amount`: `amount IS NULL OR (amount >= 0 AND scale(amount) <= 2)`
- check `ck_quotation_lines_gst_pct_range`: `gst_pct >= 0 AND gst_pct <= 100`
- check `ck_quotation_lines_unit_price`: `unit_price IS NULL OR (unit_price >= 0 AND scale(unit_price) <= 4)`
- check `ck_quotation_lines_qty_positive`: `qty IS NULL OR qty > 0`
- index `ix_sales_quotation_lines_item_id` (quotation_lines.item_id)
- index `ix_sales_quotation_lines_quotation_id` (quotation_lines.quotation_id)

### `sales.quotations`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | varchar(40) | no | PK |
| `version` | integer | no |  |
| `enquiry_id` | varchar(40) | no | FK -> `sales.enquiries.id` |
| `customer_id` | varchar(40) | yes | FK -> `master_data.customers.id` |
| `contact_email` | varchar(200) | yes |  |
| `status` | varchar(30) | no |  |
| `currency` | varchar(3) | no |  |
| `subtotal` | numeric | no |  |
| `tax_total` | numeric | no |  |
| `grand_total` | numeric | no |  |
| `validity_days` | integer | no |  |
| `valid_until` | date | yes |  |
| `payment_terms` | varchar(200) | yes |  |
| `delivery_terms` | varchar(200) | yes |  |
| `notes` | text | yes |  |
| `exclusions` | text | yes |  |
| `drawing_refs` | jsonb | no |  |
| `gaps` | jsonb | no |  |
| `partial` | boolean | no |  |
| `internal` | jsonb | no |  |
| `policy_flags` | jsonb | no |  |
| `salesperson_id` | varchar(40) | yes |  |
| `content_hash` | varchar(64) | yes |  |
| `pdf_artifact_id` | varchar(40) | yes | FK -> `platform.artifacts.id` |
| `approval_id` | varchar(40) | yes | FK -> `governance.approvals.id` |
| `sent_at` | timestamp with time zone | yes |  |
| `sent_message_id` | varchar(250) | yes |  |
| `workflow_id` | varchar(40) | yes |  |
| `revision_history` | jsonb | no |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |

- check `ck_quotations_totals_foot`: `grand_total = subtotal + tax_total`
- check `ck_quotations_totals_non_negative`: `subtotal >= 0 AND tax_total >= 0 AND grand_total >= 0`
- check `ck_quotations_validity_positive`: `validity_days > 0`
- check `ck_quotations_totals_scale`: `scale(subtotal) <= 2 AND scale(tax_total) <= 2 AND scale(grand_total) <= 2`
- check `ck_quotations_currency_iso`: `currency ~ '^[A-Z]{3}$'`
- check `ck_quotations_version_positive`: `version >= 1`
- index `ix_sales_quotations_pdf_artifact_id` (quotations.pdf_artifact_id)
- index `ix_sales_quotations_customer_id` (quotations.customer_id)
- index `ix_sales_quotations_enquiry_id` (quotations.enquiry_id)
- index `ix_sales_quotations_approval_id` (quotations.approval_id)

## Schema `procurement`

### `procurement.comparison_rows`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | integer | no | PK |
| `comparison_id` | varchar(40) | no | FK -> `procurement.comparisons.id` |
| `supplier_quotation_id` | varchar(40) | no | FK -> `procurement.supplier_quotations.id` |
| `supplier_id` | varchar(40) | yes | FK -> `master_data.suppliers.id` |
| `eligible` | boolean | no |  |
| `ineligible_reason` | text | yes |  |
| `scores` | jsonb | no |  |
| `total_score` | numeric | yes |  |
| `rank` | integer | yes |  |
| `recommended` | boolean | no |  |
| `columns` | jsonb | no |  |
| `risk_flags` | jsonb | no |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |

- index `ix_procurement_comparison_rows_comparison_id` (comparison_rows.comparison_id)
- index `ix_procurement_comparison_rows_supplier_id` (comparison_rows.supplier_id)
- index `ix_procurement_comparison_rows_supplier_quotation_id` (comparison_rows.supplier_quotation_id)

### `procurement.comparisons`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | varchar(40) | no | PK |
| `rfq_id` | varchar(40) | no | FK -> `procurement.rfqs.id`, unique |
| `status` | varchar(20) | no |  |
| `weights` | jsonb | no |  |
| `recommended_supplier_id` | varchar(40) | yes |  |
| `recommendation_reasons` | jsonb | no |  |
| `selected_supplier_id` | varchar(40) | yes |  |
| `selected_quotation_id` | varchar(40) | yes |  |
| `selection_reason` | text | yes |  |
| `selection_approval_id` | varchar(40) | yes |  |
| `content_hash` | varchar(64) | yes |  |
| `as_of` | timestamp with time zone | yes |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |

### `procurement.delay_records`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | varchar(40) | no | PK |
| `po_id` | varchar(40) | no | FK -> `procurement.purchase_orders.id` |
| `committed_date` | date | yes |  |
| `new_eta` | date | yes |  |
| `slip_days` | integer | no |  |
| `severity` | varchar(10) | no |  |
| `status` | varchar(20) | no |  |
| `affected` | jsonb | no |  |
| `followup_draft` | text | yes |  |
| `workflow_id` | varchar(40) | yes |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |

- index `ix_procurement_delay_records_po_id` (delay_records.po_id)

### `procurement.po_confirmations`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | integer | no | PK |
| `po_id` | varchar(40) | no | FK -> `procurement.purchase_orders.id` |
| `kind` | varchar(20) | no |  |
| `eta` | date | yes |  |
| `source_message_id` | varchar(40) | yes | FK -> `integration.mail_messages.id` |
| `source_text` | text | yes |  |
| `recorded_by` | varchar(40) | yes |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |

- index `ix_procurement_po_confirmations_source_message_id` (po_confirmations.source_message_id)
- index `ix_procurement_po_confirmations_po_id` (po_confirmations.po_id)

### `procurement.po_lines`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | integer | no | PK |
| `po_id` | varchar(40) | no | FK -> `procurement.purchase_orders.id` |
| `line_no` | integer | no |  |
| `item_id` | varchar(40) | no | FK -> `master_data.items.id` |
| `description` | text | no |  |
| `qty` | numeric | no |  |
| `uom` | varchar(10) | no |  |
| `unit_price` | numeric | no |  |
| `amount` | numeric | no |  |
| `gst_pct` | numeric | no |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |

- unique (po_id, line_no)
- check `ck_po_lines_gst_pct_range`: `gst_pct >= 0 AND gst_pct <= 100`
- check `ck_po_lines_unit_price`: `unit_price >= 0 AND scale(unit_price) <= 4`
- check `ck_po_lines_qty_positive`: `qty > 0`
- check `ck_po_lines_amount`: `amount >= 0 AND scale(amount) <= 2`
- index `ix_procurement_po_lines_po_id` (po_lines.po_id)
- index `ix_procurement_po_lines_item_id` (po_lines.item_id)

### `procurement.pr_lines`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | integer | no | PK |
| `pr_id` | varchar(40) | no | FK -> `procurement.purchase_requisitions.id` |
| `item_id` | varchar(40) | yes | FK -> `master_data.items.id` |
| `item_text` | text | yes |  |
| `spec` | text | yes |  |
| `shortage_qty` | numeric | yes |  |
| `qty` | numeric | yes |  |
| `uom` | varchar(10) | yes |  |
| `need_by` | date | yes |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |

- check `ck_pr_lines_shortage_non_negative`: `shortage_qty IS NULL OR shortage_qty >= 0`
- check `ck_pr_lines_qty_positive`: `qty IS NULL OR qty > 0`
- index `ix_procurement_pr_lines_item_id` (pr_lines.item_id)
- index `ix_procurement_pr_lines_pr_id` (pr_lines.pr_id)

### `procurement.procurement_requirements`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | varchar(40) | no | PK |
| `shortage_id` | varchar(40) | yes | FK -> `master_data.material_shortages.id` |
| `item_id` | varchar(40) | yes | FK -> `master_data.items.id` |
| `plant` | varchar(10) | no |  |
| `qty` | numeric | yes |  |
| `uom` | varchar(10) | yes |  |
| `need_by` | date | yes |  |
| `demand_ref` | varchar(60) | yes |  |
| `demand_type` | varchar(20) | no |  |
| `status` | varchar(20) | no |  |
| `dedupe_key` | varchar(200) | no |  |
| `pr_id` | varchar(40) | yes |  |
| `trace_id` | varchar(40) | yes |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |

- check `ck_procurement_requirements_demand_type`: `demand_type IN ('provisional', 'confirmed')`
- check `ck_procurement_requirements_qty_positive`: `qty IS NULL OR qty > 0`
- check `ck_procurement_requirements_status`: `status IN ('open', 'converted', 'cancelled')`
- index `ix_procurement_procurement_requirements_shortage_id` (procurement_requirements.shortage_id)
- index `ix_procurement_procurement_requirements_trace_id` (procurement_requirements.trace_id)
- unique index `uq_procurement_requirements_dedupe_open` (procurement_requirements.dedupe_key) where `status = 'open'`
- index `ix_procurement_procurement_requirements_pr_id` (procurement_requirements.pr_id)
- index `ix_procurement_procurement_requirements_item_id` (procurement_requirements.item_id)
- index `ix_procurement_procurement_requirements_demand_ref` (procurement_requirements.demand_ref)

### `procurement.purchase_orders`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | varchar(40) | no | PK |
| `version` | integer | no |  |
| `status` | varchar(20) | no |  |
| `supplier_id` | varchar(40) | no | FK -> `master_data.suppliers.id` |
| `comparison_id` | varchar(40) | no | FK -> `procurement.comparisons.id` |
| `supplier_quotation_id` | varchar(40) | no | FK -> `procurement.supplier_quotations.id` |
| `pr_id` | varchar(40) | no | FK -> `procurement.purchase_requisitions.id` |
| `currency` | varchar(3) | no |  |
| `subtotal` | numeric | no |  |
| `freight` | numeric | no |  |
| `tax_total` | numeric | no |  |
| `grand_total` | numeric | no |  |
| `payment_terms` | varchar(200) | yes |  |
| `delivery_place` | varchar(200) | yes |  |
| `need_by` | date | yes |  |
| `committed_date` | date | yes |  |
| `eta` | date | yes |  |
| `content_hash` | varchar(64) | yes |  |
| `approval_id` | varchar(40) | yes | FK -> `governance.approvals.id` |
| `pdf_artifact_id` | varchar(40) | yes | FK -> `platform.artifacts.id` |
| `sent_at` | timestamp with time zone | yes |  |
| `sent_message_id` | varchar(250) | yes |  |
| `thread_id` | varchar(40) | yes |  |
| `erp_ref` | varchar(40) | yes |  |
| `workflow_id` | varchar(40) | yes |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |

- check `ck_purchase_orders_version_positive`: `version >= 1`
- check `ck_purchase_orders_totals_foot`: `grand_total = subtotal + freight + tax_total`
- check `ck_purchase_orders_totals_non_negative`: `subtotal >= 0 AND freight >= 0 AND tax_total >= 0 AND grand_total >= 0`
- check `ck_purchase_orders_currency_iso`: `currency ~ '^[A-Z]{3}$'`
- check `ck_purchase_orders_totals_scale`: `scale(subtotal) <= 2 AND scale(freight) <= 2 AND scale(tax_total) <= 2 AND scale(grand_total) <= 2`
- index `ix_procurement_purchase_orders_approval_id` (purchase_orders.approval_id)
- index `ix_procurement_purchase_orders_pr_id` (purchase_orders.pr_id)
- index `ix_procurement_purchase_orders_comparison_id` (purchase_orders.comparison_id)
- index `ix_procurement_purchase_orders_eta` (purchase_orders.eta)
- index `ix_procurement_purchase_orders_supplier_id` (purchase_orders.supplier_id)
- index `ix_procurement_purchase_orders_supplier_quotation_id` (purchase_orders.supplier_quotation_id)
- index `ix_procurement_purchase_orders_pdf_artifact_id` (purchase_orders.pdf_artifact_id)
- index `ix_procurement_purchase_orders_status` (purchase_orders.status)

### `procurement.purchase_requisitions`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | varchar(40) | no | PK |
| `status` | varchar(20) | no |  |
| `source` | varchar(20) | no |  |
| `requirement_id` | varchar(40) | yes | FK -> `procurement.procurement_requirements.id` |
| `shortage_id` | varchar(40) | yes | FK -> `master_data.material_shortages.id` |
| `demand_ref` | varchar(60) | yes |  |
| `demand_status` | varchar(20) | no |  |
| `plant` | varchar(10) | no |  |
| `reason` | text | yes |  |
| `calculation` | jsonb | no |  |
| `missing_fields` | jsonb | no |  |
| `validation` | jsonb | no |  |
| `requested_by` | varchar(40) | yes |  |
| `dedupe_key` | varchar(200) | yes | unique |
| `workflow_id` | varchar(40) | yes |  |
| `trace_id` | varchar(40) | yes |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |

- check `ck_purchase_requisitions_source`: `source IN ('shortage', 'manual')`
- check `ck_purchase_requisitions_demand_status`: `demand_status IN ('provisional', 'confirmed', 'cancelled')`
- index `ix_procurement_purchase_requisitions_requirement_id` (purchase_requisitions.requirement_id)
- index `ix_procurement_purchase_requisitions_trace_id` (purchase_requisitions.trace_id)
- index `ix_procurement_purchase_requisitions_shortage_id` (purchase_requisitions.shortage_id)

### `procurement.rfq_suppliers`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | integer | no | PK |
| `rfq_id` | varchar(40) | no | FK -> `procurement.rfqs.id` |
| `supplier_id` | varchar(40) | no | FK -> `master_data.suppliers.id` |
| `status` | varchar(20) | no |  |
| `email_subject` | varchar(500) | yes |  |
| `email_body` | text | yes |  |
| `thread_id` | varchar(40) | yes |  |
| `sent_message_id` | varchar(250) | yes |  |
| `sent_at` | timestamp with time zone | yes |  |
| `reminders_sent` | integer | no |  |
| `exception_reason` | text | yes |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |

- unique (rfq_id, supplier_id)
- index `ix_procurement_rfq_suppliers_rfq_id` (rfq_suppliers.rfq_id)
- index `ix_procurement_rfq_suppliers_supplier_id` (rfq_suppliers.supplier_id)

### `procurement.rfqs`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | varchar(40) | no | PK |
| `pr_id` | varchar(40) | no | FK -> `procurement.purchase_requisitions.id` |
| `status` | varchar(20) | no |  |
| `version` | integer | no |  |
| `due_date` | date | yes |  |
| `item_id` | varchar(40) | yes | FK -> `master_data.items.id` |
| `qty` | numeric | yes |  |
| `uom` | varchar(10) | yes |  |
| `need_by` | date | yes |  |
| `spec` | text | yes |  |
| `delivery_place` | varchar(200) | no |  |
| `approval_id` | varchar(40) | yes | FK -> `governance.approvals.id` |
| `content_hash` | varchar(64) | yes |  |
| `workflow_id` | varchar(40) | yes |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |

- check `ck_rfqs_version_positive`: `version >= 1`
- check `ck_rfqs_qty_positive`: `qty IS NULL OR qty > 0`
- index `ix_procurement_rfqs_status` (rfqs.status, rfqs.due_date)
- index `ix_procurement_rfqs_item_id` (rfqs.item_id)
- index `ix_procurement_rfqs_pr_id` (rfqs.pr_id)
- index `ix_procurement_rfqs_approval_id` (rfqs.approval_id)

### `procurement.supplier_followups`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | varchar(40) | no | PK |
| `kind` | varchar(20) | no |  |
| `supplier_id` | varchar(40) | no | FK -> `master_data.suppliers.id` |
| `rfq_id` | varchar(40) | yes | FK -> `procurement.rfqs.id` |
| `po_id` | varchar(40) | yes | FK -> `procurement.purchase_orders.id` |
| `delay_id` | varchar(40) | yes | FK -> `procurement.delay_records.id` |
| `sequence` | integer | no |  |
| `subject` | varchar(500) | no |  |
| `body` | text | no |  |
| `attachments` | jsonb | no |  |
| `thread_id` | varchar(40) | yes |  |
| `in_reply_to` | varchar(250) | yes |  |
| `content_version` | integer | no |  |
| `status` | varchar(20) | no |  |
| `approval_id` | varchar(40) | yes | FK -> `governance.approvals.id` |
| `execution_id` | varchar(40) | yes | FK -> `integration.executions.id` |
| `sent_at` | timestamp with time zone | yes |  |
| `dedupe_key` | varchar(200) | no | unique |
| `trace_id` | varchar(40) | yes |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |

- check `ck_supplier_followups_sent_has_execution`: `status <> 'sent' OR (execution_id IS NOT NULL AND sent_at IS NOT NULL)`
- check `ck_supplier_followups_kind_valid`: `kind IN ('rfq_reminder', 'delay_followup')`
- check `ck_supplier_followups_content_version_positive`: `content_version >= 1`
- check `ck_supplier_followups_target_present`: `(kind = 'rfq_reminder' AND rfq_id IS NOT NULL) OR (kind = 'delay_followup' AND po_id IS NOT NULL AND delay_id IS NOT NULL)`
- check `ck_supplier_followups_status_valid`: `status IN ('drafted', 'pending_approval', 'approved', 'changes_requested', 'rejected', 'sent', 'failed', 'cancelled')`
- check `ck_supplier_followups_sequence_positive`: `sequence >= 1`
- index `ix_procurement_supplier_followups_approval_id` (supplier_followups.approval_id)
- index `ix_procurement_supplier_followups_execution_id` (supplier_followups.execution_id)
- unique index `uq_supplier_followups_open_reminder` (supplier_followups.rfq_id, supplier_followups.supplier_id) where `kind = 'rfq_reminder' AND status IN ('drafted', 'pending_approval', 'approved', 'changes_requested', 'rejected', 'failed')`
- index `ix_procurement_supplier_followups_rfq_id` (supplier_followups.rfq_id)
- index `ix_procurement_supplier_followups_delay_id` (supplier_followups.delay_id)
- index `ix_procurement_supplier_followups_status` (supplier_followups.status)
- unique index `uq_supplier_followups_open_delay` (supplier_followups.delay_id) where `kind = 'delay_followup' AND status IN ('drafted', 'pending_approval', 'approved', 'changes_requested', 'rejected', 'failed')`
- index `ix_procurement_supplier_followups_supplier_id` (supplier_followups.supplier_id)
- index `ix_procurement_supplier_followups_po_id` (supplier_followups.po_id)
- index `ix_procurement_supplier_followups_trace_id` (supplier_followups.trace_id)

### `procurement.supplier_performance`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `supplier_id` | varchar(40) | no | PK, FK -> `master_data.suppliers.id` |
| `otd_pct` | numeric | yes |  |
| `on_time` | integer | no |  |
| `due` | integer | no |  |
| `incidents_12m` | integer | no |  |
| `open_incidents` | integer | no |  |
| `delay_repeats` | integer | no |  |
| `computed_at` | timestamp with time zone | yes |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |

### `procurement.supplier_quotations`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | varchar(40) | no | PK |
| `rfq_id` | varchar(40) | yes | FK -> `procurement.rfqs.id` |
| `supplier_id` | varchar(40) | yes | FK -> `master_data.suppliers.id` |
| `status` | varchar(30) | no |  |
| `source_type` | varchar(10) | no |  |
| `source_message_id` | varchar(40) | yes | FK -> `integration.mail_messages.id` |
| `source_artifact_id` | varchar(40) | yes | FK -> `platform.artifacts.id` |
| `item_id` | varchar(40) | yes | FK -> `master_data.items.id` |
| `qty` | numeric | yes |  |
| `uom` | varchar(10) | yes |  |
| `unit_price` | numeric | yes |  |
| `currency` | varchar(3) | yes |  |
| `freight` | numeric | yes |  |
| `other_charges` | numeric | yes |  |
| `tax_amount` | numeric | yes |  |
| `tax_pct` | numeric | yes |  |
| `total` | numeric | yes |  |
| `lead_time_days` | integer | yes |  |
| `payment_terms` | varchar(200) | yes |  |
| `credit_days` | integer | yes |  |
| `advance_pct` | numeric | yes |  |
| `valid_until` | date | yes |  |
| `spec_match` | varchar(10) | yes |  |
| `spec_deviation` | text | yes |  |
| `landed_unit_cost` | numeric | yes |  |
| `landed_components` | jsonb | no |  |
| `field_sources` | jsonb | no |  |
| `missing_fields` | jsonb | no |  |
| `conflicts` | jsonb | no |  |
| `confidence` | numeric | yes |  |
| `reviewed_by` | varchar(40) | yes |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |

- check `ck_supplier_quotations_source_type`: `source_type IN ('email', 'pdf', 'xlsx')`
- check `ck_supplier_quotations_currency_iso`: `currency IS NULL OR currency ~ '^[A-Z]{3}$'`
- check `ck_supplier_quotations_qty_positive`: `qty IS NULL OR qty > 0`
- check `ck_supplier_quotations_amounts_non_negative`: `(unit_price IS NULL OR unit_price >= 0) AND (freight IS NULL OR freight >= 0) AND (other_charges IS NULL OR other_charges >= 0) AND (tax_amount IS NULL OR tax_amount >= 0) AND (total IS NULL OR total >= 0)`
- index `ix_procurement_supplier_quotations_status` (supplier_quotations.status)
- index `ix_procurement_supplier_quotations_supplier_id` (supplier_quotations.supplier_id)
- index `ix_procurement_supplier_quotations_item_id` (supplier_quotations.item_id)
- index `ix_procurement_supplier_quotations_source_message_id` (supplier_quotations.source_message_id)
- index `ix_procurement_supplier_quotations_rfq_id` (supplier_quotations.rfq_id)
- index `ix_procurement_supplier_quotations_source_artifact_id` (supplier_quotations.source_artifact_id)

## Schema `governance`

### `governance.approvals`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | varchar(40) | no | PK |
| `action` | varchar(30) | no |  |
| `status` | varchar(30) | no |  |
| `band` | varchar(4) | yes |  |
| `amount` | numeric | yes |  |
| `currency` | varchar(3) | no |  |
| `artifact_type` | varchar(40) | no |  |
| `artifact_id` | varchar(40) | no |  |
| `artifact_version` | integer | no |  |
| `artifact_hash` | varchar(64) | no |  |
| `package` | jsonb | no |  |
| `required_roles` | jsonb | no |  |
| `stage` | integer | no |  |
| `requested_by` | varchar(40) | no |  |
| `requested_for_user` | varchar(40) | yes |  |
| `decisions` | jsonb | no |  |
| `expires_at` | timestamp with time zone | yes |  |
| `decided_at` | timestamp with time zone | yes |  |
| `execution_status` | varchar(30) | yes |  |
| `workflow_id` | varchar(40) | yes |  |
| `related` | jsonb | no |  |
| `trace_id` | varchar(40) | yes |  |
| `snapshot_id` | integer | yes | FK -> `governance.artifact_snapshots.id` |
| `policy_versions` | jsonb | no |  |
| `sla_due_at` | timestamp with time zone | yes |  |
| `sla_breached_at` | timestamp with time zone | yes |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |

- check `ck_approvals_action`: `action IN ('AP-QUO-SEND', 'AP-DISC', 'AP-DEL-COMMIT', 'AP-RFQ-SEND', 'AP-SUP-SELECT', 'AP-PO-ISSUE', 'AP-FUP-SEND', 'AP-SUP-FUP-SEND')`
- check `ck_approvals_band`: `band IS NULL OR band IN ('B1', 'B2', 'B3')`
- check `ck_approvals_amount_non_negative`: `amount IS NULL OR amount >= 0`
- check `ck_approvals_currency_iso`: `currency ~ '^[A-Z]{3}$'`
- check `ck_approvals_status`: `status IN ('pending', 'approved', 'rejected', 'changes_requested', 'expired', 'cancelled')`
- check `ck_approvals_hash_length`: `length(artifact_hash) = 64`
- index `ix_governance_approvals_status` (approvals.status, approvals.action)
- index `ix_governance_approvals_artifact_id` (approvals.artifact_id)
- index `ix_governance_approvals_trace_id` (approvals.trace_id)
- index `ix_governance_approvals_snapshot_id` (approvals.snapshot_id)
- index `ix_approvals_sla_open` (approvals.sla_due_at) where `status = 'pending' AND sla_due_at IS NOT NULL AND sla_breached_at IS NULL`

### `governance.artifact_snapshots`

Immutable copy of the exact artifact content an approval was requested for (content_hash = approvals.artifact_hash).

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | integer | no | PK |
| `artifact_type` | varchar(40) | no |  |
| `artifact_id` | varchar(40) | no |  |
| `artifact_version` | integer | no |  |
| `content_hash` | varchar(64) | no |  |
| `payload` | jsonb | no |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | no |  |
| `trace_id` | varchar(40) | yes |  |

- unique (artifact_type, artifact_id, content_hash)
- check `ck_artifact_snapshots_version_positive`: `artifact_version >= 1`
- check `ck_artifact_snapshots_hash_length`: `length(content_hash) = 64`
- index `ix_governance_artifact_snapshots_artifact_type` (artifact_snapshots.artifact_type, artifact_snapshots.artifact_id, artifact_snapshots.artifact_version)

### `governance.policies`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `key` | varchar(80) | no | PK |
| `value` | jsonb | no |  |
| `description` | text | yes |  |
| `version` | integer | no |  |
| `effective_from` | timestamp with time zone | yes |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |

- check `ck_policies_version_positive`: `version >= 1`

### `governance.policy_versions`

Append-only policy history (S-5, JR-SEC-05). UPDATE/DELETE rejected by trigger; runtime role has SELECT, INSERT only.

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | integer | no | PK |
| `key` | varchar(80) | no |  |
| `version` | integer | no |  |
| `value` | jsonb | no |  |
| `effective_from` | timestamp with time zone | no |  |
| `reason` | text | no |  |
| `sign_off_ref` | varchar(200) | yes |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | no |  |

- unique (key, version)
- check `ck_policy_versions_version_positive`: `version >= 1`
- check `ck_policy_versions_reason_present`: `length(trim(reason)) > 0`
- index `ix_governance_policy_versions_key` (policy_versions.key)

## Schema `agent_runtime`

### `agent_runtime.agent_controls`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `scope` | varchar(80) | no | PK |
| `paused` | boolean | no |  |
| `reason` | text | yes |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |

### `agent_runtime.agent_runs`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | integer | no | PK |
| `task_id` | varchar(40) | yes |  |
| `agent_id` | varchar(10) | yes |  |
| `purpose` | varchar(60) | no |  |
| `provider` | varchar(30) | no |  |
| `model` | varchar(60) | no |  |
| `prompt_hash` | varchar(64) | no |  |
| `input_tokens` | integer | no |  |
| `output_tokens` | integer | no |  |
| `cost_inr` | numeric | no |  |
| `latency_ms` | integer | no |  |
| `status` | varchar(20) | no |  |
| `error` | text | yes |  |
| `trace_id` | varchar(40) | yes |  |
| `skills` | jsonb | yes |  |
| `model_alias` | varchar(40) | yes |  |
| `skill_id` | varchar(12) | yes |  |
| `correlation_id` | varchar(60) | yes |  |
| `gateway_call_id` | varchar(64) | yes |  |
| `route` | varchar(20) | yes |  |
| `routed_from` | varchar(40) | yes |  |
| `retries` | integer | no |  |
| `error_category` | varchar(40) | yes |  |
| `step_id` | varchar(36) | yes |  |
| `created_at` | timestamp with time zone | no |  |

- check `ck_agent_runs_retries`: `retries >= 0`
- check `ck_agent_runs_route`: `route IS NULL OR route IN ('primary', 'fallback', 'escalation')`
- index `ix_agent_runtime_agent_runs_step_id` (agent_runs.step_id)
- index `ix_agent_runtime_agent_runs_task_id` (agent_runs.task_id)
- index `ix_agent_runs_created_at` (agent_runs.created_at)
- index `ix_agent_runtime_agent_runs_skill_id` (agent_runs.skill_id)

### `agent_runtime.job_locks`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `job_id` | varchar(20) | no | PK |
| `locked_by` | varchar(80) | yes |  |
| `locked_until` | timestamp with time zone | yes |  |
| `last_run_at` | timestamp with time zone | yes |  |
| `last_status` | varchar(20) | yes |  |
| `last_detail` | text | yes |  |

### `agent_runtime.skill_controls`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `skill_id` | varchar(12) | no | PK |
| `enabled` | boolean | no |  |
| `reason` | text | yes |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |

### `agent_runtime.skill_executions`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | integer | no | PK |
| `skill_id` | varchar(12) | no |  |
| `skill_name` | varchar(60) | no |  |
| `skill_version` | varchar(20) | no |  |
| `skill_hash` | varchar(64) | no |  |
| `included` | jsonb | no |  |
| `agent_id` | varchar(10) | no |  |
| `capability` | varchar(60) | yes |  |
| `purpose` | varchar(60) | yes |  |
| `task_id` | varchar(40) | yes |  |
| `workflow_id` | varchar(40) | yes |  |
| `trace_id` | varchar(40) | yes |  |
| `provider` | varchar(30) | yes |  |
| `model` | varchar(60) | yes |  |
| `llm_calls` | integer | no |  |
| `tools_invoked` | jsonb | no |  |
| `tools_denied` | jsonb | no |  |
| `input_tokens` | integer | no |  |
| `output_tokens` | integer | no |  |
| `duration_ms` | integer | no |  |
| `status` | varchar(20) | no |  |
| `error_code` | varchar(40) | yes |  |
| `created_at` | timestamp with time zone | no |  |

- index `ix_agent_runtime_skill_executions_trace_id` (skill_executions.trace_id)
- index `ix_agent_runtime_skill_executions_agent_id` (skill_executions.agent_id)
- index `ix_agent_runtime_skill_executions_skill_id` (skill_executions.skill_id)
- index `ix_agent_runtime_skill_executions_task_id` (skill_executions.task_id)
- index `ix_agent_runtime_skill_executions_created_at` (skill_executions.created_at)

### `agent_runtime.tasks`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | varchar(40) | no | PK |
| `agent_id` | varchar(10) | no |  |
| `capability` | varchar(60) | no |  |
| `status` | varchar(30) | no |  |
| `priority` | integer | no |  |
| `input` | jsonb | no |  |
| `result` | jsonb | yes |  |
| `error` | jsonb | yes |  |
| `attempts` | integer | no |  |
| `max_attempts` | integer | no |  |
| `not_before` | timestamp with time zone | yes |  |
| `lease_owner` | varchar(80) | yes |  |
| `lease_expires_at` | timestamp with time zone | yes |  |
| `timeout_s` | integer | no |  |
| `deadline_at` | timestamp with time zone | yes |  |
| `idempotency_key` | varchar(200) | yes | unique |
| `workflow_id` | varchar(40) | yes |  |
| `workflow_step` | varchar(60) | yes |  |
| `parent_task_id` | varchar(40) | yes |  |
| `requested_by` | varchar(40) | yes |  |
| `trace_id` | varchar(40) | yes |  |
| `started_at` | timestamp with time zone | yes |  |
| `finished_at` | timestamp with time zone | yes |  |
| `sla_due_at` | timestamp with time zone | yes |  |
| `sla_breached_at` | timestamp with time zone | yes |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |

- check `ck_tasks_status`: `status IN ('created', 'assigned', 'in_progress', 'retry_wait', 'blocked', 'waiting_peer', 'waiting_approval', 'completed', 'completed_with_gaps', 'failed', 'rejected', 'cancelled')`
- check `ck_tasks_attempts`: `attempts >= 0 AND max_attempts >= 1`
- index `ix_tasks_sla_open` (tasks.sla_due_at) where `sla_due_at IS NOT NULL AND sla_breached_at IS NULL`
- index `ix_agent_runtime_tasks_trace_id` (tasks.trace_id)
- index `ix_tasks_queue` (tasks.status, tasks.priority, tasks.not_before)
- index `ix_tasks_lease` (tasks.lease_expires_at) where `status = 'in_progress'`
- index `ix_agent_runtime_tasks_workflow_id` (tasks.workflow_id)

### `agent_runtime.tool_calls`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | integer | no | PK |
| `task_id` | varchar(40) | yes |  |
| `agent_id` | varchar(10) | yes |  |
| `tool_id` | varchar(20) | no |  |
| `tool_name` | varchar(80) | no |  |
| `status` | varchar(20) | no |  |
| `error_code` | varchar(40) | yes |  |
| `attempts` | integer | no |  |
| `latency_ms` | integer | no |  |
| `input_digest` | varchar(64) | yes |  |
| `trace_id` | varchar(40) | yes |  |
| `created_at` | timestamp with time zone | no |  |

- index `ix_agent_runtime_tool_calls_task_id` (tool_calls.task_id)

### `agent_runtime.workflows`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | varchar(40) | no | PK |
| `definition` | varchar(20) | no |  |
| `status` | varchar(30) | no |  |
| `current_step` | varchar(60) | yes |  |
| `state` | jsonb | no |  |
| `steps` | jsonb | no |  |
| `trace_id` | varchar(40) | no |  |
| `parent_workflow_id` | varchar(40) | yes |  |
| `entity_type` | varchar(40) | yes |  |
| `entity_id` | varchar(40) | yes |  |
| `wait_kind` | varchar(20) | yes |  |
| `wait_key` | varchar(200) | yes |  |
| `wake_at` | timestamp with time zone | yes |  |
| `sla_due_at` | timestamp with time zone | yes |  |
| `sla_breached_at` | timestamp with time zone | yes |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |

- index `ix_workflows_sla_open` (workflows.sla_due_at) where `sla_due_at IS NOT NULL AND sla_breached_at IS NULL`

## Schema `integration`

### `integration.conversation_threads`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | varchar(40) | no | PK |
| `mailbox` | varchar(20) | no |  |
| `subject` | varchar(500) | no |  |
| `party_type` | varchar(10) | yes |  |
| `party_id` | varchar(40) | yes |  |
| `root_message_id` | varchar(250) | yes |  |
| `last_message_id` | varchar(250) | yes |  |
| `entity_type` | varchar(40) | yes |  |
| `entity_id` | varchar(40) | yes |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |

- unique (mailbox, root_message_id)
- index `ix_integration_conversation_threads_party_id` (conversation_threads.party_id)

### `integration.events`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | varchar(40) | no | PK |
| `event_type` | varchar(60) | no |  |
| `occurred_at` | timestamp with time zone | no |  |
| `producer` | varchar(20) | no |  |
| `workflow_id` | varchar(40) | yes |  |
| `trace_id` | varchar(40) | yes |  |
| `severity` | varchar(10) | no |  |
| `dedupe_key` | varchar(250) | no | unique |
| `entity_type` | varchar(40) | yes |  |
| `entity_id` | varchar(40) | yes |  |
| `entity_version` | integer | yes |  |
| `data_mode` | varchar(10) | no |  |
| `data` | jsonb | no |  |
| `dispatched` | boolean | no |  |
| `dispatch_attempts` | integer | no |  |
| `next_attempt_at` | timestamp with time zone | yes |  |
| `dead_letter` | boolean | no |  |
| `last_error` | text | yes |  |

- index `ix_events_pending` (events.occurred_at) where `dispatched = false AND dead_letter = false`
- index `ix_integration_events_event_type` (events.event_type)
- index `ix_integration_events_entity_type` (events.entity_type, events.entity_id)

### `integration.executions`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | varchar(40) | no | PK |
| `execution_key` | varchar(250) | no | unique |
| `action_type` | varchar(40) | no |  |
| `approval_id` | varchar(40) | yes | FK -> `governance.approvals.id` |
| `artifact_id` | varchar(40) | no |  |
| `artifact_version` | integer | no |  |
| `recipient` | varchar(200) | no |  |
| `status` | varchar(20) | no |  |
| `attempts` | integer | no |  |
| `provider_message_id` | varchar(200) | yes |  |
| `target_mode` | varchar(20) | no |  |
| `error` | text | yes |  |
| `trace_id` | varchar(40) | yes |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |

- check `ck_executions_attempts`: `attempts >= 0`
- check `ck_executions_status`: `status IN ('pending', 'sent', 'failed', 'blocked')`
- index `ix_integration_executions_approval_id` (executions.approval_id)

### `integration.idempotency_keys`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `key` | varchar(200) | no | PK |
| `request_hash` | varchar(64) | no |  |
| `status_code` | integer | no |  |
| `response` | jsonb | no |  |
| `created_at` | timestamp with time zone | no |  |

### `integration.mail_connections`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `provider` | varchar(20) | no | PK |
| `status` | varchar(20) | no |  |
| `account_email` | varchar(200) | yes |  |
| `refresh_token_enc` | text | yes |  |
| `folder_id` | varchar(300) | yes |  |
| `delta_link` | text | yes |  |
| `connected_at` | timestamp with time zone | yes |  |
| `connected_by` | varchar(32) | yes |  |
| `last_sync_at` | timestamp with time zone | yes |  |
| `last_error` | text | yes |  |
| `oauth_state_hash` | varchar(64) | yes |  |
| `oauth_verifier_enc` | text | yes |  |
| `oauth_user_id` | varchar(32) | yes |  |
| `oauth_expires_at` | timestamp with time zone | yes |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |

- check `ck_mail_connections_status`: `status IN ('pending', 'connected', 'error', 'disconnected')`

### `integration.mail_messages`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | varchar(40) | no | PK |
| `provider_message_id` | varchar(250) | no | unique |
| `mailbox` | varchar(20) | no |  |
| `direction` | varchar(10) | no |  |
| `thread_id` | varchar(40) | yes | FK -> `integration.conversation_threads.id` |
| `in_reply_to` | varchar(250) | yes |  |
| `from_addr` | varchar(250) | no |  |
| `to_addrs` | jsonb | no |  |
| `cc_addrs` | jsonb | no |  |
| `subject` | varchar(500) | no |  |
| `body_text` | text | no |  |
| `attachment_ids` | jsonb | no |  |
| `received_at` | timestamp with time zone | no |  |
| `classification` | varchar(30) | yes |  |
| `classification_confidence` | numeric | yes |  |
| `party_type` | varchar(10) | yes |  |
| `party_id` | varchar(40) | yes |  |
| `linked_entity_type` | varchar(40) | yes |  |
| `linked_entity_id` | varchar(40) | yes |  |
| `source` | varchar(20) | no |  |
| `processed` | boolean | no |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |

- check `ck_mail_messages_direction`: `direction IN ('in', 'out')`
- check `ck_mail_messages_mailbox`: `mailbox IN ('sales', 'purchase')`
- index `ix_integration_mail_messages_thread_id` (mail_messages.thread_id)
- index `ix_integration_mail_messages_party_id` (mail_messages.party_id)
- index `ix_integration_mail_messages_received_at` (mail_messages.received_at)

## Schema `platform`

### `platform.artifacts`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | varchar(40) | no | PK |
| `kind` | varchar(40) | no |  |
| `filename` | varchar(250) | no |  |
| `content_type` | varchar(100) | no |  |
| `sha256` | varchar(64) | no |  |
| `size` | integer | no |  |
| `storage_path` | varchar(400) | no |  |
| `entity_type` | varchar(40) | yes |  |
| `entity_id` | varchar(40) | yes |  |
| `party_id` | varchar(40) | yes |  |
| `classification` | varchar(20) | no |  |
| `created_at` | timestamp with time zone | no |  |
| `created_by` | varchar(64) | yes |  |
| `updated_at` | timestamp with time zone | no |  |
| `updated_by` | varchar(64) | yes |  |
| `row_version` | integer | no |  |

- check `ck_artifacts_sha256_length`: `length(sha256) = 64`
- check `ck_artifacts_size_non_negative`: `size >= 0`
- index `ix_platform_artifacts_sha256` (artifacts.sha256)
- index `ix_platform_artifacts_entity_id` (artifacts.entity_id)

### `platform.notifications`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | integer | no | PK |
| `user_id` | varchar(40) | yes |  |
| `role` | varchar(40) | yes |  |
| `kind` | varchar(40) | no |  |
| `title` | varchar(300) | no |  |
| `body` | text | yes |  |
| `link` | varchar(300) | yes |  |
| `dedupe_key` | varchar(250) | yes | unique |
| `read` | boolean | no |  |
| `created_at` | timestamp with time zone | no |  |

- index `ix_platform_notifications_user_id` (notifications.user_id)
- index `ix_platform_notifications_role` (notifications.role)
- index `ix_notifications_unread` (notifications.role, notifications.user_id) where `read = false`

### `platform.sequences`

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `prefix` | varchar(10) | no | PK |
| `year` | integer | no | PK |
| `value` | integer | no |  |

## Schema `audit`

### `audit.audit_log`

Append-only, hash-chained (prev_hash -> hash). UPDATE/DELETE rejected by trigger; runtime role has SELECT, INSERT only.

| Column | Type | Null | Key / reference |
|---|---|---|---|
| `id` | integer | no | PK |
| `ts` | timestamp with time zone | no |  |
| `actor` | varchar(40) | no |  |
| `actor_type` | varchar(10) | no |  |
| `action` | varchar(80) | no |  |
| `entity_type` | varchar(40) | yes |  |
| `entity_id` | varchar(40) | yes |  |
| `details` | jsonb | no |  |
| `trace_id` | varchar(40) | yes |  |
| `ip` | varchar(64) | yes |  |
| `prev_hash` | varchar(64) | no |  |
| `hash` | varchar(64) | no |  |

- check `ck_audit_log_actor_type`: `actor_type IN ('user', 'agent', 'system')`
- index `ix_audit_audit_log_ts` (audit_log.ts)
- index `ix_audit_audit_log_trace_id` (audit_log.trace_id)
- index `ix_audit_audit_log_entity_type` (audit_log.entity_type, audit_log.entity_id)
- index `ix_audit_audit_log_entity_id` (audit_log.entity_id)
