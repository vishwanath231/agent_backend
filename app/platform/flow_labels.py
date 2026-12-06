"""Plain-language wording for the Agent Flow screens (simplified business view).

Wording only: every relationship shown on the screens is read from the code by ``flow_catalog``. Each key below must
name a real agent, capability, workflow step, event, wait key, tool or approval action, and every workflow step and
capability must have a label: ``tests/test_flow_catalog.py`` checks both, so wording can never describe a step, branch
or connection that the code does not have. Capability outcomes cite an ``evidence`` string that must occur in that
capability's own code (handler or the agent helpers it calls).
"""
from __future__ import annotations

AGENTS: dict[str, dict[str, str]] = {
    "AG-02": {"label": "Sales assistant", "purpose": "Reads customer enquiries from the sales mailbox, identifies the customer and items, "
              "collects stock, lead time and price from the connected interfaces, drafts quotations for approval, sends approved "
              "quotations and drafts follow-ups."},
    "AG-04": {"label": "Procurement assistant", "purpose": "Turns material shortages into purchase requisitions, drafts RFQs, reads and "
              "checks supplier quotations, compares eligible quotations, prepares supplier selection and purchase orders for approval, "
              "and tracks confirmations and delays."},
    "AG-03": {"label": "Inventory interface", "purpose": "Restricted standalone interface (simulated peer): stock position and shortage "
              "from application-maintained master data. Missing or stale stock is reported as unavailable, never invented."},
    "AG-05": {"label": "Production planning interface", "purpose": "Restricted standalone interface (simulated peer): standard production "
              "duration from routings. In standalone operation no production date is calculated; a person confirms it."},
    "AG-08": {"label": "Finance interface", "purpose": "Restricted standalone interface (simulated peer): cost sheet and price-list price "
              "with the margin check. An incomplete or stale cost basis gives no price."},
}

CAPABILITIES: dict[str, dict[str, str]] = {
    # AG-02 Sales & CRM
    "SALES.MONITOR_MAIL": {"title": "Read sales mail", "summary": "Classifies each sales-mailbox email and opens an enquiry, or routes replies, orders and complaints."},
    "SALES.EXTRACT_ENQUIRY": {"title": "Extract the enquiry", "summary": "AI extraction of customer, items, quantities and dates, grounded in the email."},
    "SALES.IDENTIFY_CUSTOMER": {"title": "Identify the customer", "summary": "Matches the customer in master data."},
    "SALES.DRAFT_QUOTATION": {"title": "Draft the quotation", "summary": "Builds the quotation from stock, lead time and price results; gaps stay visible."},
    "SALES.SUBMIT_APPROVAL": {"title": "Commercial checks and approval request", "summary": "Runs credit, discount and delivery checks and opens the approval that is needed."},
    "SALES.SEND_QUOTATION": {"title": "Send the approved quotation", "summary": "The execution service sends exactly the approved version."},
    "SALES.FOLLOWUP_DRAFT": {"title": "Draft a follow-up", "summary": "Drafts a quotation follow-up for a person to approve."},
    "SALES.SEND_FOLLOWUP": {"title": "Send an approved follow-up", "summary": "Sends a follow-up after its approval."},
    "SALES.REPORT_PIPELINE": {"title": "Daily pipeline report", "summary": "Daily sales pipeline summary for the Sales Head."},
    "SALES.LOST_ANALYSIS": {"title": "Lost-order analysis", "summary": "Classifies the reason a quotation was lost."},
    # AG-04 Procurement & Supplier
    "PRC.HANDLE_PR": {"title": "Raise a purchase requisition", "summary": "Creates and validates a requisition from a shortage or a request."},
    "PRC.SUPPLIER_LOOKUP": {"title": "Look up approved suppliers", "summary": "Approved suppliers, performance and last prices for the item."},
    "PRC.SUPPLY_OPTIONS": {"title": "Supply options for Sales", "summary": "Supplier options and lead times for a raw-material shortage."},
    "PRC.DRAFT_RFQ": {"title": "Draft the RFQ", "summary": "Drafts the request for quotation for the selected suppliers."},
    "PRC.SEND_RFQ": {"title": "Send the approved RFQ", "summary": "The execution service sends the approved RFQ to each supplier."},
    "PRC.REMIND_SUPPLIER": {"title": "Draft supplier reminders", "summary": "Drafts reminders to suppliers who have not replied."},
    "PRC.MONITOR_MAIL": {"title": "Read purchase mail", "summary": "Classifies purchase-mailbox email and routes quotations and confirmations."},
    "PRC.EXTRACT_QUOTE": {"title": "Read a supplier quotation", "summary": "AI extraction with grounding, footing, landed cost and the SQ-0 guard."},
    "PRC.COMPARE": {"title": "Compare quotations", "summary": "Scores eligible quotations and recommends a supplier."},
    "PRC.DRAFT_PO": {"title": "Draft the purchase order", "summary": "PO lines equal the approved selection; requests PO approval."},
    "PRC.SEND_PO": {"title": "Send the approved PO", "summary": "The execution service sends the approved purchase order."},
    "PRC.TRACK_CONFIRM": {"title": "Track PO confirmation", "summary": "Records supplier confirmations and ETAs; a late ETA starts the delay workflow."},
    "PRC.DELAY_MANAGE": {"title": "Prepare the delay pack", "summary": "Affected materials and orders, supplier follow-up draft, notifications."},
    "PRC.REPORT_DAILY": {"title": "Daily procurement report", "summary": "Pending RFQs and purchase orders for the Purchase Manager."},
    "PRC.SEND_SUPPLIER_FOLLOWUP": {"title": "Send an approved supplier follow-up", "summary": "Sends a supplier follow-up after its approval."},
    # Restricted standalone interfaces (simulated peers)
    "INV.CHECK_AVAILABILITY": {"title": "Check stock availability", "summary": "Available stock and shortage for one item."},
    "INV.SHORTAGE_CALC": {"title": "Calculate material shortage", "summary": "Explodes the BOM for a finished-good shortage and raises raw-material shortages."},
    "PRD.LEADTIME_ESTIMATE": {"title": "Estimate lead time", "summary": "Standard production duration; no date in standalone operation."},
    "FIN.PRICE_QUOTE": {"title": "Cost and price", "summary": "Cost sheet and price with the margin check."},
}

# Decisions inside a capability (not workflow steps). `evidence` must occur in the capability's code.
CAPABILITY_OUTCOMES: dict[str, list[dict[str, str]]] = {
    "SALES.SUBMIT_APPROVAL": [
        {"when": "Blocked: no recipient, nothing priced, or credit hold", "then": "Stops for a person (Finance override for credit)", "evidence": "credit_hold"},
        {"when": "Discount or delivery commitment outside policy", "then": "Opens AP-DISC or AP-DEL-COMMIT first", "evidence": "AP-DISC"},
        {"when": "Checks pass", "then": "Opens AP-QUO-SEND", "evidence": "AP-QUO-SEND"},
    ],
    "PRC.EXTRACT_QUOTE": [
        {"when": "Quotation eligible", "then": "Accepted for comparison", "evidence": "accepted_for_comparison"},
        {"when": "Held by the SQ-0 guard, conflicting totals or missing information", "then": "Evidence-based review in the purchase queue", "evidence": "quote_review"},
        {"when": "Document cannot be read", "then": "Parse failure goes to the purchase queue, never skipped", "evidence": "parse_failed"},
        {"when": "All suppliers replied", "then": "Signals that quotation collection is complete", "evidence": "rfq.quotes_complete"},
    ],
    "PRC.HANDLE_PR": [
        {"when": "Requisition valid", "then": "Starts WF-02 (shortage to purchase order)", "evidence": "WF-02"},
        {"when": "Information missing", "then": "Purchase Executive notified to complete it", "evidence": "pr_needs_info"},
    ],
    "PRC.TRACK_CONFIRM": [
        {"when": "ETA later than the committed date", "then": "Starts WF-04 (supplier delay)", "evidence": "WF-04"},
        {"when": "Supplier confirms", "then": "PO confirmed", "evidence": "po.confirmed"},
    ],
    "PRC.DELAY_MANAGE": [
        {"when": "Delayed material feeds a customer order", "then": "Sales owner notified of the supplier delay", "evidence": "supply_delay"},
    ],
    "SALES.MONITOR_MAIL": [
        {"when": "New customer enquiry", "then": "Opens an enquiry and starts WF-01", "evidence": "WF-01"},
        {"when": "Complaint", "then": "Sales Head notified", "evidence": "complaint"},
    ],
}

WORKFLOWS: dict[str, dict[str, str]] = {
    "WF-01": {"title": "Enquiry to quotation to order", "summary": "Sales assistant: from a customer enquiry to an approved, sent quotation and the customer's decision."},
    "WF-02": {"title": "Material shortage to purchase order", "summary": "Procurement assistant: from a requisition to RFQ, comparison, selection, purchase order and goods receipt."},
    "WF-04": {"title": "Supplier delay", "summary": "Procurement assistant: a late ETA becomes a delay pack, sales notification and follow-up until the material arrives."},
}

CROSS_AGENT: dict[str, dict[str, str]] = {
    "XWF-01": {"title": "Chapter 13: Sales and Procurement",
               "summary": "A customer enquiry whose stock is short: the sales assistant quotes while the procurement assistant buys the "
                          "missing material. They are connected only through queued peer requests and domain events."},
}

STEPS: dict[str, dict[str, dict[str, str]]] = {
    "WF-01": {
        "extract": {"label": "Extract enquiry details", "description": "Reads the enquiry email and attachments into a structured enquiry."},
        "identify": {"label": "Identify the customer", "description": "Matches the customer in master data (GSTIN, email, phone, name)."},
        "check_info": {"label": "Check required information", "description": "Lines need an item and a quantity; otherwise the enquiry waits for a person."},
        "avail": {"label": "Check stock availability", "description": "Asks the inventory interface for stock and shortage per line."},
        "supply": {"label": "Check for shortage", "description": "Lines with a shortage get a material calculation; others skip it."},
        "supply_options": {"label": "Find supply options", "description": "Asks the procurement assistant for supplier options for short raw material."},
        "leadtime": {"label": "Estimate lead time", "description": "Asks the production interface where availability is known; no date is invented."},
        "price": {"label": "Price the lines", "description": "Asks the finance interface for cost and price per line."},
        "draft": {"label": "Draft the quotation", "description": "Builds the quotation; any gaps stay visible."},
        "policy": {"label": "Run commercial checks", "description": "Credit, discount and delivery checks; requests the approval that is needed."},
        "await_approval": {"label": "Wait for approval", "description": "A person decides. A blocked quotation waits for a person to revise it."},
        "after_approval": {"label": "Route after approval", "description": "A send approval goes to sending; a discount or delivery approval returns to the checks."},
        "revise_wait": {"label": "Wait for revision", "description": "After a rejection or change request, a person revises the quotation."},
        "send": {"label": "Send the quotation", "description": "The execution service sends exactly the approved version."},
        "after_send": {"label": "Check the send", "description": "A failed send waits for a retry; otherwise the workflow waits for the customer's decision."},
        "closed": {"label": "Order won or lost", "description": "The opportunity closed as won or lost."},
    },
    "WF-02": {
        "suppliers": {"label": "Look up suppliers", "description": "Approved suppliers for the requisition's item."},
        "rfq_draft": {"label": "Draft the RFQ", "description": "RFQ drafted for the approved suppliers."},
        "rfq_confirm": {"label": "Confirm suppliers and submit", "description": "A purchase executive confirms the supplier list and submits it for approval."},
        "rfq_approval": {"label": "Wait for RFQ approval", "description": "AP-RFQ-SEND decided by an authorised person."},
        "rfq_send": {"label": "Send the RFQ", "description": "The execution service sends the approved RFQ."},
        "collect": {"label": "Collect quotations", "description": "A failed send waits for a retry; otherwise quotations are collected until all reply or the due date."},
        "compare": {"label": "Compare quotations", "description": "Eligible quotations are scored; quotations held by the SQ-0 guard are never scored."},
        "selection": {"label": "Select a supplier", "description": "A person selects; blocked while the customer demand is provisional."},
        "selection_approval": {"label": "Wait for selection approval", "description": "AP-SUP-SELECT decided by an authorised person."},
        "po_draft": {"label": "Draft the purchase order", "description": "PO lines equal the approved selection."},
        "po_approval": {"label": "Wait for PO approval", "description": "AP-PO-ISSUE decided by an authorised person."},
        "po_revise": {"label": "Wait for PO revision", "description": "After a rejection, the purchase order waits for a revision."},
        "po_approval_again": {"label": "Wait for PO re-approval", "description": "The revised purchase order needs approval again."},
        "po_send": {"label": "Send the purchase order", "description": "The execution service sends the approved purchase order."},
        "track": {"label": "Track delivery", "description": "A failed send waits for a retry; otherwise the workflow waits for goods receipt."},
        "done": {"label": "Goods received", "description": "Goods receipt posted; the requisition is closed."},
    },
    "WF-04": {
        "pack": {"label": "Prepare the delay pack", "description": "Affected materials and orders, supplier follow-up draft, notifications."},
        "monitor": {"label": "Monitor until receipt", "description": "Waits until the delayed purchase order is received."},
        "d_done": {"label": "Material received", "description": "The delay record is closed."},
    },
}

# Branch wording, keyed "WF:step:kind:target" (target "" for Finish). Unlisted branches use the default wording.
BRANCHES: dict[str, str] = {
    "WF-01:check_info:human:check_info": "No usable line: wait for missing details",
    "WF-01:check_info:goto:avail": "Information complete",
    "WF-01:supply:goto:leadtime": "Stock available (no shortage)",
    "WF-01:supply:tasks:supply_options": "Stock short: calculate material",
    "WF-01:supply_options:goto:leadtime": "No raw-material shortage",
    "WF-01:supply_options:tasks:leadtime": "Raw material short: supply options",
    "WF-01:policy:finish:": "Quotation draft missing: failed",
    "WF-01:await_approval:approved:after_approval": "Approval granted",
    "WF-01:await_approval:rejected:revise_wait": "Approval rejected or changes requested",
    "WF-01:await_approval:human:policy": "Blocked (credit hold, nothing priced): revise",
    "WF-01:after_approval:goto:send": "Send approval granted",
    "WF-01:after_approval:goto:policy": "Discount or delivery approved: check again",
    "WF-01:revise_wait:human:policy": "Quotation revised",
    "WF-01:after_send:human:send": "Send failed: retry",
    "WF-01:after_send:event:closed": "Sent: wait for order or loss",
    "WF-02:rfq_approval:approved:rfq_send": "RFQ approved",
    "WF-02:rfq_approval:rejected:rfq_confirm": "RFQ rejected: confirm again",
    "WF-02:collect:human:rfq_send": "Send failed: retry",
    "WF-02:collect:event:compare": "All replied or due date passed",
    "WF-02:selection_approval:approved:po_draft": "Selection approved",
    "WF-02:selection_approval:rejected:selection": "Selection rejected: select again",
    "WF-02:po_approval:approved:po_send": "PO approved",
    "WF-02:po_approval:rejected:po_revise": "PO rejected",
    "WF-02:po_approval:finish:": "PO draft failed",
    "WF-02:po_approval_again:approved:po_send": "PO approved",
    "WF-02:po_approval_again:rejected:po_revise": "PO rejected again",
    "WF-02:track:human:po_send": "Send failed: retry",
    "WF-02:track:event:done": "Sent: wait for goods receipt",
}

WAIT_KEYS: dict[str, str] = {
    "enquiry.updated": "A person adds the missing enquiry details",
    "quotation.revised": "A person revises the quotation (or Finance overrides credit)",
    "quotation.retry_send": "A person retries the quotation send",
    "opportunity.closed": "The opportunity is marked won or lost",
    "rfq.submitted": "A person confirms suppliers and submits the RFQ",
    "rfq.retry_send": "A person retries the RFQ send",
    "rfq.quotes_complete": "All suppliers replied, collection closed, or due date passed",
    "comparison.selected": "A person selects a supplier",
    "po.revised": "A person revises the purchase order",
    "po.retry_send": "A person retries the purchase-order send",
    "po.closed": "Goods receipt posted for the purchase order",
}

EVENTS: dict[str, str] = {
    "mail.received": "Email received",
    "enquiry.created": "Enquiry created",
    "quotation.approved": "Quotation approved",
    "quotation.sent": "Quotation sent",
    "order.confirmed": "Customer order confirmed",
    "opportunity.lost": "Opportunity lost",
    "shortage.identified": "Material shortage identified",
    "rfq.sent": "RFQ sent",
    "supplier.quote.received": "Supplier quotation received",
    "comparison.ready": "Comparison ready",
    "po.approved": "Purchase order approved",
    "po.sent": "Purchase order sent",
    "po.confirmed": "Purchase order confirmed",
    "po.eta_changed": "Supplier ETA changed",
    "grn.posted": "Goods receipt posted",
    "approval.pending": "Approval requested",
    "agent.exception": "Agent exception",
    "workflow.finished": "Workflow finished",
}

APPROVALS: dict[str, str] = {
    "AP-QUO-SEND": "Send quotation to the customer",
    "AP-DISC": "Discount outside policy",
    "AP-DEL-COMMIT": "Delivery commitment",
    "AP-FUP-SEND": "Send quotation follow-up",
    "AP-RFQ-SEND": "Send RFQ to suppliers",
    "AP-SUP-SELECT": "Supplier selection",
    "AP-PO-ISSUE": "Issue purchase order",
    "AP-SUP-FUP-SEND": "Send supplier follow-up",
}

TOOLS: dict[str, str] = {
    "TL-PL-03": "Reads one conversation thread (messages, subject, direction).",
    "TL-PL-04": "Sends one approved email. Only the execution service may call it, after the approval and send-window checks.",
    "TL-SA-01": "Finds the customer by GSTIN, email, phone or name.",
    "TL-SA-02": "Recent quotations of a customer.",
    "TL-SA-05": "Matches enquiry text, code or drawing references to an item.",
    "TL-SA-06": "Item description, unit and specification.",
    "TL-SA-11": "Runs the commercial policy checks on a quotation (credit, discount, delivery).",
    "TL-PR-01": "Approved suppliers for an item.",
    "TL-PR-02": "Supplier on-time delivery and quality incidents.",
    "TL-PR-03": "Last purchase price of an item from a supplier.",
    "TL-PR-09": "Dated FX rate for a currency (no rate is never replaced by a guess).",
    "TL-PR-11": "Supplier scoring weights from the policy.",
    "TL-PR-14": "ERP purchase-order creation. Not applicable: no ERP is connected.",
}

API: dict[str, str] = {
    "patch_enquiry": "Person edits the enquiry",
    "quote_pack": "Person requests the quote pack",
    "patch_quotation": "Person edits the quotation",
    "submit_quotation": "Person submits the quotation",
    "retry_send": "Person retries the quotation send",
    "credit_override": "Finance overrides the credit hold",
    "set_stage": "Person marks the opportunity won or lost",
    "reextract": "Person re-runs extraction",
    "create_pr": "Person raises a requisition",
    "patch_pr": "Person edits the requisition",
    "submit_rfq": "Person confirms suppliers and submits the RFQ",
    "retry_rfq": "Person retries the RFQ send",
    "close_collection": "Person closes quotation collection",
    "select_supplier": "Person selects a supplier",
    "retry_po": "Person retries the PO send",
    "record_confirmation": "Person records a supplier confirmation",
    "grn": "Stores records the goods receipt",
    "inbound": "Email received (mailbox or simulator)",
    "inbound_eml": "Email file received",
    "request_followup_approval": "Person requests follow-up approval",
    "send_followup": "Person sends the approved follow-up",
    "request_supplier_followup_approval": "Person requests supplier follow-up approval",
    "send_supplier_followup": "Person sends the approved supplier follow-up",
    "run_job": "Operator runs a scheduled job (development only)",
}

SCHEMAS: dict[str, str] = {
    "master_data": "Master data",
    "sales": "Sales records",
    "procurement": "Procurement records",
    "governance": "Approvals and policies",
    "agent_runtime": "Agent runtime records",
    "integration": "Mail and integration records",
    "platform": "Notifications and documents",
    "identity": "Users",
    "audit": "Audit log",
}

_DEFAULT_BRANCH = {"goto": "Next", "tasks": "When the tasks finish", "approved": "Approval granted",
                   "rejected": "Approval rejected", "event": "Business event", "human": "Person acts"}


def branch_label(wf: str, step: str, b: dict) -> str:
    key = f"{wf}:{step}:{b['kind']}:{b.get('target') or ''}"
    if key in BRANCHES:
        return BRANCHES[key]
    if b["kind"] == "finish":
        return {"completed": "Finished", "failed": "Failed"}.get(b.get("status") or "", (b.get("status") or "finished").replace("_", " ").capitalize())
    if b["kind"] in {"event", "human"} and b.get("key") in WAIT_KEYS:
        return WAIT_KEYS[b["key"]]
    return _DEFAULT_BRANCH.get(b["kind"], b["kind"])


def event_label(t: str) -> str:
    return EVENTS.get(t, t)


def api_label(name: str, method: str, path: str) -> str:
    return API.get(name) or f"Console action {method} {path}"
