# Standalone master data (no ERP)

Owner decisions of 05-Dec-2026: ERP integration is not applicable, and a minimal Master Data Management module is
authorised. AG-02 and AG-04 run on business data maintained in this application. Code:
- `app/platform/mdm.py` (engine);
- `app/api/master_data.py` (API `/api/v1/master-data`);
- `app/platform/masterdata.py` (standalone guard);
- the console's **Master data** section.

## 1. What is maintained

The module reuses the existing master tables; no table was duplicated. Migration `0018` only adds an `active` status where
it was missing, and a credit-verification stamp on customers.

| Type (`/api/v1/master-data/<type>`) | Table | Used by | Maintained by (permission) | Read access |
|---|---|---|---|---|
| `customers` | master_data.customers | AG-02 matching, quotations | Sales Head (`masterdata.customer_write`) | `sales.read` |
| `customer_contacts` | master_data.customer_contacts | AG-02 matching by e-mail | Sales Head | `sales.read` |
| `customer_credit` (update only) | master_data.customers | AG-02 commercial checks | Finance (`masterdata.credit_write`) | `customer.ar_view` |
| `items` | master_data.items | AG-02 item matching; AG-04 requirements, RFQs, POs | Purchase Manager, Sales Head (`masterdata.item_write`) | `sales.read` or `procurement.read` |
| `suppliers` | master_data.suppliers | AG-04 RFQs, matching, POs | Purchase Manager (`masterdata.supplier_write`) | `procurement.read` |
| `supplier_items` | master_data.supplier_items | approved supplier list, MOQ/lot | Purchase Manager | `procurement.read` |
| `purchase_prices` | master_data.purchase_history | material cost basis, price benchmark, OTD | Purchase Manager (`masterdata.purchase_price_write`) | `procurement.read` |
| `stock` | master_data.stock_balances | availability, shortage calculation | Stores, Purchase Manager (`masterdata.inventory_write`) | `sales.read` or `procurement.read` |
| `price_list` | master_data.price_list | suggested selling price | Finance (`masterdata.price_write`) | `sales.read` |
| `fx_rates` | master_data.fx_rates | landed cost of non-INR quotes | Finance (`masterdata.fx_write`) | `sales.read` or `procurement.read` |
| `bom_lines` | master_data.bom_lines | shortage explosion, material cost | Purchase Manager (`masterdata.bom_write`) | `sales.read` or `procurement.read` |
| `routings` | master_data.routings | conversion cost; material need-by back-scheduling | Finance (`masterdata.routing_write`) | `sales.cost_view` |

**Role mapping is ASSUMPTION A-MD-1, for the owner to confirm.** Administrators, operators and auditors can read but never
change master data (ADR-022). The mapping is in `app/core/security.py`.

## 2. Capabilities, for every type

- **Browse and inspect.** List, search and filter (status and field filters). The detail view shows the values, the
  references that point at the record, and the audit history (who, when, before and after).
- **Create and edit.** Edits use `If-Match` and the key never changes.
- **Activate and deactivate.** A reason is required. There is no delete, so referenced history is kept.
- **Export and templates.** Export is CSV or XLSX, with formula-injection protection. Import templates come as XLSX (with
  a `Fields` sheet of rules) or CSV; template files are also in `deploy/master-data-templates/`.
- **Validation.** Types, ranges, formats (GSTIN, e-mail, company domain, ISO currency), required fields and referential
  integrity (the referenced record exists and is active) are checked. Rules per type:
  - stock: reserved + blocked + rejected ≤ on hand;
  - price list: no overlapping validity, INR only;
  - FX: no future dates;
  - BOM: no self-component, the parent is FG or WIP;
  - routing: only for made items;
  - purchase prices: date order.
- **Duplicate detection.** The same key, GSTIN, normalised name, supplier e-mail, item description or contact e-mail is
  refused, both against stored records and within an import file.
- **Audit.** Each change writes `masterdata.created`, `masterdata.updated`, `masterdata.activated` or
  `masterdata.deactivated`, with the changes and the source (`console`, or `import:<artifact> row <n>`). An import also
  writes `masterdata.import`, with the file name, SHA-256, counts and the stored source file.
  - Values of sensitive types (credit, prices, purchase prices, routing costs) are masked in audit views for users who may
    not read that data.
  - Customer, supplier and item changes also appear on those records' activity timelines.

## 3. Bulk import

1. **Download the template.** Fill one record per row and keep the header names. A column mapping (`{"file column":
   "field"}`) is accepted for other headings.
2. **Preview** (`POST …/import/preview`). Every row is validated against the database; nothing is written. Each row is
   marked `create`, `update`, `unchanged` or `error`, with messages.
3. **Updates are explicit.** A row whose key exists is an error unless *Update existing records* is ticked. A blank cell in
   an update keeps the stored value.
4. **Commit** (`POST …/import/commit`). It needs the same file (SHA-256 checked against the preview), `confirm=true` and
   the write permission.
   - All or nothing: one invalid row refuses the whole file, and any failure rolls back.
   - The source file is stored, and only maintainers of that type can download it.
5. **Limits.** At most 5 MB and 5,000 rows per file. CSV must be UTF-8; XLSX values are read from the first sheet.

**Initial load order:**
1. items;
2. customers;
3. customer contacts;
4. customer credit;
5. suppliers;
6. supplier items;
7. purchase prices;
8. stock;
9. price list;
10. FX rates;
11. BOMs;
12. routings.

## 4. Standalone business-data rules (pilot/production, `MASTER_DATA_STANDALONE=true` to rehearse)

- **Only maintained data counts.** Agents use only **active** records maintained in this application (`data_mode=live`).
  Synthetic or fixture rows are never used. The API **refuses to start** in pilot/production while any exist, and the ops
  check raises `SYNTHETIC_MASTER_DATA`. The demo seed is refused in every live profile.
- **Nothing is invented.** Missing or stale data gives an explicit **unavailable** result, and a person decides:

| Data | Rule in standalone mode | Effect |
|---|---|---|
| Stock | a missing record or a count older than `master_data.stock_max_age_days` (7) → unavailable, never zero | quotation shows "stock availability not available; delivery date to be confirmed"; no shortage raised |
| Production date | not calculated: there is no capacity schedule; the standard duration is shown for information only | the quotation has no promised date; the salesperson enters it, and a date beyond capacity needs AP-DEL-COMMIT |
| Selling price | only a valid (dated), active INR price list entry, or cost-plus at the approved margin policy from a **complete, current** cost basis | an incomplete or stale cost basis (missing purchase price, or one older than `procurement.price_stale_days`) gives no suggested price |
| FX | a rate older than `master_data.fx_max_age_days` (7) is not used | the supplier quote shows a gap (PR-BR-05) |
| Customer credit | not verified by Finance within `master_data.credit_max_age_days` (30) → `CREDIT_UNVERIFIED` | the send approval is blocked and Finance is notified |
| Inactive customer, supplier or item | not matched or used; an inactive supplier cannot be added to an RFQ | Sales or Purchase reviews |

The three limits form the financial policy `master_data`: PROPOSED defaults, which Finance or Management change with a
sign-off. The ops check also warns on `STOCK_COUNTS_STALE` and `CREDIT_UNVERIFIED`.

**Not provided, by scope:**
- no warehouse transactions;
- no MRP or capacity planning;
- no accounting or receivables ledger;
- no ERP synchronisation.

Stock, purchase prices and credit are maintained by their owners as verified snapshots.
