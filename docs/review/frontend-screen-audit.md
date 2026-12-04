# Frontend screen audit (agent-frontend)

_Review date: 04-Dec-2026. Files read: `src/app/router/router.tsx`, `src/constants/screens.ts`, `src/constants/roles.ts`, all 48 `features/**/pages/*.tsx` (headers, data hooks, tabs, actions), `docs/screen-coverage.md`. The frontend lives in a separate repository; this review is filed with the backend's other analysis documents._

## 1. Headline findings

1. **The screen list was copied from the implementation document's screen IDs one-for-one into the sidebar.** The document itself says several of these are panels or filters, not pages: UI-SA-07 "as a panel in the 360 page and quote builder (no separate stock screen)" (`ID §7.2`), UI-PR-11 "a panel inside UI-PL-03", UI-PR-14 "the AG-04 filter of D-AGT" (`ID §12.1`). The build gave UI-SA-07 and UI-PR-14 their own sidebar entries anyway.
2. **29 sidebar items** (10 Sales, 12 Procurement, 7 Platform). A sales executive sees 10 Sales items plus Approvals and Notifications. A purchase executive sees 12 Procurement items. Several are the same list filtered differently.
3. **Four standalone pages duplicate another page's data:**
   - Sales "RFQ management" (`sales/rfqs`) is the enquiry list filtered to open statuses (`rfq-management-page.tsx` uses `useEnquiries`, rows open `/sales/enquiries/:id`).
   - Procurement "Execution history" (`procurement/executions`) is Agent Monitor's Tasks + Workflows tabs filtered to AG-04.
   - Procurement "Quotation comparisons" list (`procurement/comparisons`) is the RFQ list filtered to RFQs that have a comparison (`comparisons-page.tsx:22`).
   - Procurement "Communications" (`procurement/communications`) and the unlisted "Mailboxes" page (`platform/mail`) both list mail messages from the same `useMailMessages` hook.
4. **One page has an N+1 load pattern:** Sales "Inventory availability" fetches the enquiry list and then each enquiry's detail separately (up to 25 requests, `inventory-page.tsx`) to rebuild a panel that already exists in the Enquiry 360.
5. **Dashboard KPIs are counted in the browser from capped lists** (`sales-dashboard-page.tsx:48` `page_size: 100`; quotations and follow-ups use the API default of 50). Past those sizes the KPI cards show wrong numbers with no warning. This contradicts P-05 §4 "every widget shows as-of time" and the "numbers from the API" rule in the frontend CLAUDE.md.
6. Design quality is good: shared components (`DataTable`, `Panel`, `MetricCard`, `StatusBadge`, `SimulatedBadge`, `UntrustedText`, skeletons, empty and error states) are used consistently; untrusted text is rendered as text; approval screens send the artifact hash. **Keep the design system; reduce the navigation.**

## 2. Screen-by-screen decisions

Columns follow the review brief. "Freq." = how often the primary user opens it (D daily, W weekly, R rarely).

### 2.1 Sales & CRM

| Current screen (route) | Requirement ID | User role | Freq. | Decision | Proposed location | Reason |
|---|---|---|---|---|---|---|
| Overview `/sales` | UI-SA-01, D-SAL (P-05 §3) | Sales exec, Sales Head, Mgmt | D | **Keep as standalone page** | Sales → Overview | Landing page (P-05 §2). Feed KPI cards from a server summary endpoint |
| Customer enquiries `/sales/enquiries` | UI-SA-02, P-05 §5.1 "enquiries received today" | Sales exec | D | **Keep** | Sales → Enquiries | Primary work queue |
| RFQ management `/sales/rfqs` | UI-SA-03 (the doc defines UI-SA-03 as the *Enquiry/RFQ 360*, not a list) | Sales exec | D | **Merge into another page** | Enquiries: "Open RFQs" saved view (status filter + quote-by sort + the five stage counts) | Same data and same row target as Enquiries |
| Enquiry 360 `/sales/enquiries/:id` | UI-SA-03, P-05 §8 | Sales exec | D | **Keep** (record detail) | — | Hub of WF-01. Add tabs: Extraction · Quote pack (with availability panel) · Email thread · Activity |
| Customers `/sales/customers` | UI-SA-04, OUT-SA-02 | Sales exec, Head | W | **Keep** | Sales → Customers | — |
| Customer 360 `/sales/customers/:id` | UI-SA-04 | Sales | W | **Keep** (record detail) | — | Add Activity tab |
| Opportunities `/sales/opportunities` | UI-SA-05, SALES.UPDATE_STAGE | Sales exec, Head | D | **Keep** | Sales → Pipeline | Stage changes, lost reason (SA-BR-10) |
| Quotations `/sales/quotations` | UI-SA-06 | Sales exec, Head | D | **Keep** | Sales → Quotations | Add views: Draft · Awaiting approval · Awaiting customer · **Follow-ups due** |
| Quote builder `/sales/quotations/:id` | UI-SA-06, OUT-SA-03 | Sales exec | D | **Keep** (record detail) | — | Add tabs: Follow-ups (drafts + send) · Activity |
| Inventory availability `/sales/inventory` | UI-SA-07 (doc: panel only) | Sales exec | R | **Remove duplicate** | Panel in Enquiry 360 "Quote pack" tab and in the quote builder (exists) | Spec says panel; page is an N+1 rebuild of the same data; Inventory owns stock screens (AG-03) |
| Communications `/sales/communications` | UI-SA-08, OUT-SA-06 | Sales exec | D | **Convert to tab** | Quotations → "Follow-ups due" view; drafts edited and sent from the quotation's Follow-ups tab (dialog) | A follow-up belongs to one quotation; the salesperson needs the quote and thread beside it |
| Activity `/sales/activity` | UI-SA-09, P-05 §8 "360 page shows timeline" | Sales | R | **Convert to tab** | Activity tab on Enquiry, Quotation and Customer 360 (shared `Timeline` component exists) | The page asks the user to type a record ID; P-05 §8 puts the timeline on the record |
| Reports `/sales/reports` | UI-SA-10, OUT-SA-07…11 | Sales Head, Mgmt | W | **Keep** | Sales → Reports | Add order summary (OUT-SA-09) and cycle time (OUT-SA-11) |

### 2.2 Procurement & Supplier

| Current screen (route) | Requirement ID | User role | Freq. | Decision | Proposed location | Reason |
|---|---|---|---|---|---|---|
| Overview `/procurement` | UI-PR-01, D-PRC | Purchase exec, Manager | D | **Keep** | Procurement → Overview | Server summary endpoint for KPIs |
| Material shortages `/procurement/shortages` | UI-PR-02, P-05 §5.1 "materials to purchase" | Purchase exec, Stores | D | **Convert to tab** | Requisitions → "Shortages" tab ("Create PR" action stays) | Shortage → PR is one intake queue; both lists are short and worked together |
| Purchase requisitions `/procurement/requisitions[/:id]` | UI-PR-03, OUT-PR-07 | Purchase exec | D | **Keep** | Procurement → Requisitions (tabs: Shortages · Requisitions) | — |
| Suppliers `/procurement/suppliers` | UI-PR-04, OUT-PR-01 | Purchase | W | **Keep** | Procurement → Suppliers | — |
| Supplier 360 `/procurement/suppliers/:id` | UI-PR-05, OUT-PR-02/06 | Purchase, Quality | W | **Keep** (record detail) | — | Add "Emails" tab (supplier threads) |
| RFQs `/procurement/rfqs` | UI-PR-06, OUT-PR-03/09 | Purchase exec | D | **Keep** | Procurement → RFQs (views: Open · **Quotes to review** · **Ready to select** · Closed) | Hub of WF-02 |
| RFQ detail `/procurement/rfqs/:id` | UI-PR-06 | Purchase exec | D | **Keep** (record detail) | — | Tabs: Suppliers & send · Supplier quotes · Comparison · Emails · Activity |
| Supplier quotations `/procurement/quotations` (list) | UI-PR-07, PR-FR-13 | Purchase exec | D | **Merge into another page** | RFQs → "Quotes to review" view; RFQ detail → "Supplier quotes" tab | The review queue is a filter; the quote belongs to its RFQ |
| Supplier quotation review `/procurement/quotations/:id` | UI-PR-07, OUT-PR-11 | Purchase exec | D | **Keep** (record detail) | Reached from the RFQ | Source vs extracted review needs room |
| Comparisons list `/procurement/comparisons` | UI-PR-08 | Purchase | W | **Remove duplicate** | RFQs → "Ready to select" view | RFQ list filtered by `comparison_id` |
| Comparison `/procurement/comparisons/:id` | UI-PR-08, OUT-PR-04 | Purchase exec, Manager | D | **Keep** (record detail) | Linked from RFQ "Comparison" tab | Core decision screen |
| Selection `/procurement/selection[/:id]` | UI-PR-09, AP-SUP-SELECT | Purchase exec | D | **Convert to dialog** | "Select supplier" action on the Comparison page (reason, exception reason, confirm) | Selection is one decision taken while looking at the comparison; a second page repeats the table |
| Purchase orders `/procurement/purchase-orders[/:id]` | UI-PR-10, OUT-PR-08 | Purchase, Stores | D | **Keep** | Procurement → Purchase orders (views: Open · **Late / delays** · All) | — |
| PO tracking `/procurement/tracking` | UI-PR-12, OUT-PR-10 | Purchase exec | D | **Convert to tab** | Purchase orders → "Open" and "Late / delays" views | Same POs, different filter |
| Delay detail `/procurement/delays/:id` | UI-PR-12, WF-04 | Purchase exec, Manager | W | **Keep** (record detail) | Linked from PO and the delays view | Add "Send follow-up" (M-03) |
| Supplier communications `/procurement/communications` | UI-PR-13, PR-BR-07 | Purchase | R | **Convert to tab** | "Emails" tab on RFQ, PO and Supplier 360; full mailbox stays at Platform → Mailbox (not in sidebar) | Thread is useful next to its record |
| Execution history `/procurement/executions` | UI-PR-14 (doc: "AG-04 filter of D-AGT") | Operator, Manager | R | **Remove duplicate** | Agent Monitor with `?agent=AG-04` | Exactly the Agent Monitor tables |
| Reports `/procurement/reports` | OUT-PR-02, 05, 06, 09, 10 | Purchase Manager | W | **Keep** | Procurement → Reports | — |
| PO approval panel | UI-PR-11 | Approver | D | **Keep** (already inside approval detail) | — | Correct as built |

### 2.3 Platform

| Current screen (route) | Requirement ID | User role | Freq. | Decision | Proposed location | Reason |
|---|---|---|---|---|---|---|
| Login `/login` | UI-PL-01 | All | D | **Keep** | — | Demo identities shown only in dev/demo |
| Approvals `/platform/approvals[/:id]` | UI-PL-02/03, D-APR | All approvers | D | **Keep**, move to the top of the sidebar | "Approvals" (first item, badge count) | The approver's only screen (P-01 §3.1) |
| Agent monitor `/platform/agents` (+ task, workflow, trace) | UI-PL-04, D-AGT | Operator, Admin, Mgmt | D (ops) | **Restrict to specific roles** | Admin → Agent monitor (tabs: Agents · Tasks · Workflows · Events · Jobs · **AI usage**) | Technical detail stays out of business users' navigation (brief §11) |
| Operations & cost `/platform/operations` | PROPOSED (not in spec) | Operator, Mgmt | W | **Merge into another page** | Agent monitor → "AI usage" tab | Same audience as Agent monitor. **Superseded 04-Dec-2026 (ADR-022):** restored as its own Admin screen; aggregates there, single executions on the Agent monitor |
| Audit log `/platform/audit` | UI-PL-05, P-04 §8 | Auditor, Mgmt, Finance | R | **Restrict to specific roles** | Admin → Audit log | Add Finance (P-04 §8) |
| Admin & policies `/platform/admin` (+ skill detail) | UI-PL-06 | Platform admin | R | **Move to admin settings** | Admin → Settings (tabs: Controls · Policies · Skills · Users) | Keep emergency stop reachable for `emergency_stop` holders |
| Notifications `/platform/notifications` | UI-PL-07, P-01 §9 | All | D (via bell) | **Convert to contextual action** | Top-bar bell (exists) with "View all"; remove sidebar item | Bell already shows the feed |
| Mail simulator `/platform/mail-simulator` | UI-PL-08 (demo) | Demo users | R | **Restrict** — dev/demo builds only | Admin → Mail simulator, hidden when `!is_dev` | Server already refuses outside dev; the link should not show |
| Mailboxes / message / thread `/platform/mail…` | (no screen ID) | Sales, Purchase | R | **Keep, not in sidebar** | Reached from "Emails" tabs and "View all mail" links | Needed to check mails classified as noise (P-03 §4.1) |

## 3. Other UI findings (brief §11)

| Finding | Where | Fix |
|---|---|---|
| KPI counts from capped lists | Sales and Procurement overviews | `GET /sales/summary`, `GET /procurement/summary` returning counts + `as_of` |
| N+1 requests | Inventory availability page | Removed with the page |
| Duplicate KPI rows | Sales "RFQ management" has its own 5 KPI cards next to the dashboard's 5 | Removed with the page; keep counts as filter chips |
| Technical vocabulary shown to business users | "Execution history", capability codes (`PRC.*`), `AP-SUP-SELECT` in page text and search keywords | Keep codes in Agent Monitor and in a details/tooltip line; use business words in headings ("Supplier selection approval") |
| Legacy redirect routes | 8 in `router.tsx:151-158` | Keep for links already in notifications and audit entries; remove after one release |
| Follow-up drafts editable as free text, sent without a stored approval | Communications page → `POST /followups/{id}/send` | See security review F-01 |
| Export is CSV; P-05 §8 asks XLSX | Reports, audit | Needs validation (CSV may be enough) |
| Missing states | None found: every list page uses `DataTable` with loading, empty and error states | — |
| Placeholder actions | None found | — |

## 4. Counts

| Item | Now | Proposed |
|---|---|---|
| Sidebar items (all roles, production build) | 29 | 16 (17 in dev with Mail simulator) |
| Sidebar items seen by a sales executive | 13 (10 Sales + Approvals + Notifications + Mail simulator, which `screens.ts` shows in every build because `mail.simulate` includes `sales_exec`) | 7 (Approvals + 6 Sales) |
| Sidebar items seen by a purchase executive | 14 (11 Procurement + Approvals + Notifications + Mail simulator) | 7 (Approvals + 6 Procurement) |
| Guarded application routes | 49 | 36 (13 removed paths become redirects for one release) |
| Page-level components | 48 | 37 (the tables/forms of the shortages, selection, PO-tracking, follow-up, activity and operations pages are reused as tab, view or dialog components) |

The detailed sitemap is in `optimized-navigation.md`. No documented capability is lost: every removed page's function moves to a named tab, view, panel or dialog.
