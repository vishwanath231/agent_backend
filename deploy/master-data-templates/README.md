# Master data import templates (generated from app/platform/mdm.py; no sample data)

Import in this order (references must exist first). Each file: sheet `Template` = columns, sheet `Fields` = rules.
Regenerate after a field change: see docs/operations/master-data.md.

| # | File | Type | Maintained by (permission) | Key |
|---|---|---|---|---|
| 1 | `01-items-template.xlsx` | Materials and items | `masterdata.item_write` | id |
| 2 | `02-customers-template.xlsx` | Customers | `masterdata.customer_write` | id |
| 3 | `03-customer_contacts-template.xlsx` | Customer contacts | `masterdata.customer_write` | email |
| 4 | `04-customer_credit-template.xlsx` | Customer credit | `masterdata.credit_write` | id |
| 5 | `05-suppliers-template.xlsx` | Suppliers | `masterdata.supplier_write` | id |
| 6 | `06-supplier_items-template.xlsx` | Approved supplier items | `masterdata.supplier_write` | supplier_id, item_id |
| 7 | `07-purchase_prices-template.xlsx` | Purchase price references | `masterdata.purchase_price_write` | po_ref, item_id |
| 8 | `08-stock-template.xlsx` | Inventory and stock availability | `masterdata.inventory_write` | item_id, plant |
| 9 | `09-price_list-template.xlsx` | Sales price list | `masterdata.price_write` | item_id, customer_id, currency, valid_from |
| 10 | `10-fx_rates-template.xlsx` | FX rates | `masterdata.fx_write` | currency, rate_date |
| 11 | `11-bom_lines-template.xlsx` | Bills of materials | `masterdata.bom_write` | parent_item_id, component_item_id |
| 12 | `12-routings-template.xlsx` | Routings and standard costs | `masterdata.routing_write` | item_id |
