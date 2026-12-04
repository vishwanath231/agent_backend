# Optimised navigation and sitemap (PROPOSED)

_Review date: 04-Dec-2026. Basis: `frontend-screen-audit.md`. Principles: one sidebar item per **work queue or record type**, not per screen ID; record details hold their related information as tabs (P-05 §8 "every list row opens the entity 360; 360 page shows timeline"); technical screens only for roles that run the platform._

## 1. Sidebar (role-filtered)

```
Approvals  (badge: waiting for me)                 approvers: sales_exec/head, purchase_exec/manager, finance, management

SALES & CRM                                        sales roles, management, finance (read)
  Overview                                         D-SAL
  Enquiries                                        views: New · Needs info · Open RFQs · All
  Quotations                                       views: Draft · Awaiting approval · Awaiting customer · Follow-ups due · All
  Pipeline                                         opportunities by stage
  Customers
  Reports                                          pipeline · pending · lost · repeat/high-value · order summary · performance · daily summary

PROCUREMENT                                        purchase roles, stores, quality, management, finance (read)
  Overview                                         D-PRC
  Requisitions                                     tabs: Shortages · Requisitions
  RFQs                                             views: Open · Quotes to review · Ready to select · Closed
  Purchase orders                                  views: Open · Late / delays · All
  Suppliers
  Reports                                          pending RFQ/PO · supplier performance · price variation · expected deliveries · daily summary

ADMIN                                              operators, platform admin, auditors, management (by permission)
  Agent monitor                                    tabs: Agents · Tasks · Workflows · Events · Jobs · AI usage
  Audit log
  Settings                                         tabs: Controls (emergency stop, pause) · Policies · Skills · Users
  Mail simulator                                   dev/demo builds only

Top bar: global search · notification bell (View all → /platform/notifications) · system status · user menu
```

**16 items** in production (17 with the simulator), against 29 today. Typical users see 7.

## 2. Sitemap (36 guarded routes)

| Route | Screen | Tabs / views / dialogs | Source of removed screens |
|---|---|---|---|
| `/sales` | Sales overview | — | |
| `/sales/enquiries` | Enquiries | views (see above) | ← `/sales/rfqs` |
| `/sales/enquiries/:id` | Enquiry 360 | Extraction · Quote pack (availability panel) · Email thread · Activity | ← `/sales/inventory`, `/sales/activity` |
| `/sales/quotations` | Quotations | views incl. Follow-ups due | ← `/sales/communications` |
| `/sales/quotations/:id` | Quote builder | Lines · PDF · Follow-ups (edit + send dialog) · Activity | ← `/sales/communications` |
| `/sales/opportunities` | Pipeline | stage dialog (lost reason) | |
| `/sales/customers` | Customers | | |
| `/sales/customers/:id` | Customer 360 | Profile · Quotations · Activity | ← `/sales/activity` |
| `/sales/reports` | Sales reports | report picker | |
| `/procurement` | Procurement overview | | |
| `/procurement/requisitions` | Requisitions | Shortages · Requisitions; "Create PR" dialog | ← `/procurement/shortages` |
| `/procurement/requisitions/:id` | Requisition | | |
| `/procurement/rfqs` | RFQs | views incl. Quotes to review, Ready to select | ← `/procurement/quotations`, `/procurement/comparisons` |
| `/procurement/rfqs/:id` | RFQ | Suppliers & send · Supplier quotes · Comparison · Reminders · Emails · Activity | ← `/procurement/communications` |
| `/procurement/quotations/:id` | Supplier quotation review | | |
| `/procurement/comparisons/:id` | Comparison | "Select supplier" dialog | ← `/procurement/selection[/:id]` |
| `/procurement/purchase-orders` | Purchase orders | views incl. Late / delays | ← `/procurement/tracking` |
| `/procurement/purchase-orders/:id` | Purchase order | Lines · PDF · Confirmation/GRN · Emails · Activity | |
| `/procurement/delays/:id` | Delay pack | "Send follow-up" (new, approval-gated) | |
| `/procurement/suppliers` | Suppliers | | |
| `/procurement/suppliers/:id` | Supplier 360 | Scorecard · Items · Emails · Activity | ← `/procurement/communications` |
| `/procurement/reports` | Procurement reports | | |
| `/platform/approvals`, `/:id` | Approval inbox, detail | AP-PO-ISSUE panel etc. | |
| `/platform/agents` + `tasks/:id`, `workflows/:id`, `traces/:id` | Agent monitor | AI usage tab; `?agent=AG-04` filter | ← `/procurement/executions`, `/platform/operations` |
| `/platform/audit` | Audit log | | |
| `/platform/admin`, `admin/skills/:id` | Settings | | |
| `/platform/notifications` | All notifications | (from bell) | |
| `/platform/mail`, `mail/threads/:id`, `mail/:id` | Mailbox, thread, message | (not in sidebar) | |
| `/platform/mail-simulator` | Mail simulator | dev/demo only | |

## 3. Role landing (unchanged logic, P-05 §2)

| Role | Lands on |
|---|---|
| Sales executive / Sales Head | `/sales` |
| Purchase executive / Purchase Manager / Stores / Quality | `/procurement` |
| Management | `/sales` (consider `/platform/approvals` if management mainly approves — confirm) |
| Finance | `/platform/approvals` |
| Agent operator / Platform admin | `/platform/agents` |
| Auditor | `/platform/audit` |

## 4. Migration notes

- Old routes become `<Navigate>` redirects carrying their filter (e.g. `/procurement/tracking` → `/procurement/purchase-orders?view=open`) so links already stored in notifications and audit entries keep working. Remove them after one release.
- `constants/screens.ts` keeps every documented screen ID as metadata on the tab/view that now hosts it, so `screen-coverage.md` traceability is preserved (screen ID → route + tab).
- `e2e/a11y.spec.ts` and the Chapter 13 E2E must be updated in the same change.
