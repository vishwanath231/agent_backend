---
id: SKL-PR-06
name: supplier-reminder-templates
version: 1.0.0
description: Reminder drafts for suppliers who have not answered an RFQ by its due date, written as replies in the same RFQ thread and sent only by the purchase executive.
kind: template
agents: [AG-04]
requirement_ids: [PR-FR-23, PR-BR-07]
owner: Purchase Manager
bindings:
  - capability: PRC.REMIND_SUPPLIER
templates: [templates/rfq_reminder.txt]
---
# Supplier reminder templates (SKL-PR-06)

## Objective
Chase missing quotations politely and consistently so comparisons are not delayed by silence (PR-FR-23).

## Triggers
PRC.REMIND_SUPPLIER, enqueued by WF-02 when the RFQ due date passes with suppliers still in `sent`.

## Preconditions
The RFQ is `open`; at least one supplier has not replied.

## Inputs
Code-computed values: `supplier_name`, `rfq_id`, `due_date`.

## Instructions
Render one draft per silent supplier. The subject is the original RFQ subject as a reply (set by code) so
the reminder lands in the same thread.

## Business rules
- PR-BR-07: reminders stay in the RFQ thread.
- OQ-10: nothing is sent automatically; the purchase executive reviews and sends.

## Allowed tools
None.

## Prohibited actions
Revealing other suppliers' prices or names; threatening language; sending.

## Approval requirements
None for drafting; sending is a user action through the execution service.

## Expected output
A list of drafts `{supplier_id, thread_id, subject, body}` in the capability envelope and a notification to the purchase executive.

## Exception handling
Missing value → `TEMPLATE_VALUE_MISSING`; no drafts are produced and the task fails visibly.

## Examples
- RFQ-2026-0121 due 09-Dec-2026, Palar Metals silent → "Dear Palar Metals LLP, gentle reminder: we await your quotation against RFQ-2026-0121, due 09-Dec-2026."
