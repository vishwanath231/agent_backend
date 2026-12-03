# Integration contracts

## REST API (`/api/v1`, JSON, problem+json errors)
Auth: `POST /auth/login` returns `{user, csrf_token}` and sets cookie `sid`. All writes need the `X-CSRF-Token` header. Updates to versioned records need `If-Match: <row_version>` (428 if missing, 412 if stale). `Idempotency-Key` is honoured on `POST /sales/enquiries/{id}/quote-pack` and `POST /procurement/requisitions`.

| Area | Endpoints |
|---|---|
| Sales | `GET/PATCH /sales/enquiries[/{id}]`, `POST /sales/enquiries/{id}/quote-pack`, `/reextract`; `GET/PATCH /sales/quotations[/{id}]`, `POST …/submit`, `…/retry-send`, `GET …/pdf`; `GET /sales/customers[/{id}]`, `POST …/credit-override`; `GET /sales/opportunities`, `POST …/{id}/stage`; `GET /sales/followups`, `POST …/{id}/send`; `GET /sales/reports/{pipeline\|pending_quotes\|lost_analysis\|repeat_customers\|activity}` |
| Procurement | `GET /procurement/shortages`; `GET/POST/PATCH /procurement/requisitions`; `GET /procurement/suppliers[/{id}]`; `GET /procurement/rfqs[/{id}]`, `POST/DELETE …/suppliers`, `POST …/submit-send`, `…/retry-send`, `…/close-collection`; `GET/PATCH /procurement/supplier-quotations[/{id}]`; `GET /procurement/comparisons/{id}`, `POST …/selection` (409 `DEMAND_PROVISIONAL`), `…/recompute`; `GET /procurement/purchase-orders[/{id}]`, `GET …/pdf`, `POST …/retry-send`, `…/confirmation`, `…/grn` (simulated); `GET /procurement/delays[/{id}]`; `GET /procurement/reports/{pending\|supplier_performance\|price_variation\|expected_deliveries}` |
| Approvals | `GET /approvals?status=&mine=`, `GET /approvals/{id}` (ten-section package; cost masked without `sales.cost_view`), `POST /approvals/{id}/decision {decision, reason, artifact_hash}`, `POST /approvals/delegate` |
| Platform | `POST /mail/inbound`, `/mail/inbound/eml` (development/demo only); `GET /mail/messages[/{id}]`, `/threads/{id}`, `/artifacts/{id}`; `GET /agents`, `POST /agents/{id}/pause\|resume`, `POST /emergency-stop`; `GET /tasks[/{id}]`, `/workflows[/{id}]`, `/traces/{trace_id}`, `/events`, `/stream` (SSE); `GET/PUT /policies[/{key}]`; `GET /audit`, `/audit/verify`, `/audit/{entity}/history`; `GET /notifications`, `POST …/{id}/read`; `GET /metrics`; `POST /dev/run-job/{id}` (development only) |
| Ops | `GET /healthz`, `/readyz`, `/metrics` (Prometheus text; bind internally) |

## Agent request/response (P-02)
A task's `input` is a JSON object. Its `result` is the envelope `{task_id, agent_id, capability, status (completed|completed_with_gaps|failed|blocked|waiting_approval), summary, data, missing_fields[], conflicts[], confidence, sources[{kind, ref, locator, as_of, data_mode}], next_actions[], error{code, message, retryable}, data_mode, as_of}`.

## Events (outbox)
| Event | Producer | Dedupe key | Consumers |
|---|---|---|---|
| `mail.received` | platform | provider message id | SALES.MONITOR_MAIL / PRC.MONITOR_MAIL by mailbox |
| `enquiry.created` | AG-02 | enquiry id | (audit / dashboards) |
| `shortage.identified` | AG-03 stub | item\|plant\|demand_ref\|need_by | PRC.HANDLE_PR |
| `order.confirmed` | AG-02 | enquiry id | AG-04: demand → confirmed; signal `demand.confirmed:{enq}` |
| `approval.pending` | platform | approval id | notifications |
| `quotation.approved`, `quotation.sent`, `opportunity.lost` | AG-02 | quotation / opportunity id | dashboards, audit |
| `rfq.sent`, `supplier.quote.received`, `comparison.ready`, `po.approved`, `po.sent` | AG-04 | entity id (+ version) | dashboards, audit |
| `workflow.finished` | platform | workflow id | dashboards |
| `po.confirmed` (first confirmation), `po.eta_changed` (later ETA mails) | AG-04 | po\|eta | dashboards |
| `grn.posted` | stores (simulated) | po\|grn | PO received; signal `po.closed:{po}` |
| `agent.exception` | runtime | task id | notifications |

## External adapters
| Adapter | Mode now | Live contract (to build) |
|---|---|---|
| Mail inbound | Simulator API and .eml upload; Outlook through Microsoft Graph when connected (PROPOSED, JOB-01, `platform/outlook.py`) | IMAP/Gmail with least-privilege OAuth (DP-03) |
| Mail outbound | Simulator outbox; SMTP or Outlook (Graph) if `MAIL_MODE=smtp\|outlook` and `ALLOW_EXTERNAL_SEND=true`, only to `MAIL_ALLOWED_RECIPIENTS` | Same provider as inbound; thread headers preserved |
| ERP | Fixture (`SIM-ERP-*` reference) | PO create, GRN, stock, BOM, purchase history (DP-02) |
| CRM | None (app DB) | Opportunity sync (DP-01) |
| LLM | Fixture, or Anthropic Messages API (`messages.parse`) | Model choice OQ-19; data residency OQ-18 |
