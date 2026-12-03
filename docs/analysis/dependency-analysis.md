# Dependency analysis

| ID | Dependency (DOCUMENTED) | Needed for | Current handling | Status |
|---|---|---|---|---|
| DP-01 | CRM access (API, credentials, sandbox) | SA-FR-21 sync | Opportunities live in the app DB; no CRM adapter | BLOCKED (OQ-11) |
| DP-02 | ERP APIs (items, stock, BOM, routing, suppliers, history, SO/PO, GRN) | Peer stubs, PR-FR-26 | Fixture master data via `seed.py`; PO gets `SIM-ERP-<PO>`; TL-PR-14 refuses live writes | BLOCKED (OQ-03, OQ-08) |
| DP-03 | Mailbox access (least-privilege OAuth) | SA-FR-01, PR-FR-11 | Simulator and .eml upload; SMTP send only with explicit opt-in | BLOCKED (OQ-04, OQ-31) |
| DP-04 | Identity provider (OIDC), role mapping | Authentication | Local accounts (argon2, sessions, lockout) | Workaround in place |
| DP-05 | LLM provider account, API key and budget | Extraction quality | Fixture provider by default; Anthropic provider implemented with a budget cap | Needs key + OQ-18 decision |
| DP-06 | Signed approval matrix | AP-* | `policies.approval_matrix` defaults from P-04 §5.1 (AS-03 demo bands) | ASSUMPTION until signed |
| DP-07 | Rate card, BOM cost and margin policy | FIN.PRICE_QUOTE stub | Fixture routing costs and price list; minimum margin 18% | ASSUMPTION (OQ-06) |
| DP-08 | Supplier master, approved list, MOQ, performance | AG-04 | Fixture SUP-011/019/044 with history | Fixture |
| DP-09 | AG-01 Marketing handover | SA-FR-03 | Not built | BLOCKED |
| DP-10 | AG-03 Inventory capabilities | Availability and shortage | Stub in `agents/stubs/peers.py` | Simulated |
| DP-11 | AG-05 Production capabilities | Lead time | Stub (routing, Mon–Sat calendar) | Simulated |
| DP-12 | AG-08 Finance capabilities | Cost, price, credit | Stub (cost lines, price list) | Simulated |
| DP-13 | Official templates and legal text | Quotation/RFQ/PO PDFs | Generic fpdf2 templates | ASSUMPTION (OQ-02) |
| DP-14 | FX rate source | Non-INR quotes | Dated fixture rates (USD) | Fixture |
| DP-15 | Hosting environment and DNS | Deployment | Docker + compose for local/on-premise only | BLOCKED (OQ-27) |
| DP-16 | Attachment malware scanning | Inbound attachments | Size limit and content addressing only; **no AV scan** | Gap, must close before live mail |

## Internal dependency order (as built)
1. Core (config, money, time, errors, security) → DB and models → platform (ids, audit, events, runtime, workflow, approvals, execution, mail, LLM, tools)
2. Peer stubs → AG-02 capabilities and WF-01 → AG-04 capabilities and WF-02/WF-04 → subscriptions (XWF-01 glue)
3. API → UI → Docker
