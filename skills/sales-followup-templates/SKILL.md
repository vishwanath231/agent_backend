---
id: SKL-SA-06
name: sales-followup-templates
version: 1.0.0
description: Quotation follow-up drafts for the first and the final scheduled reminder (policy offsets, default T+3 and T+7 business days), written in the customer's thread and sent only by the salesperson.
kind: template
agents: [AG-02]
requirement_ids: [SA-FR-17, SA-FR-19, SA-BR-05, OQ-16]
owner: Sales Head
bindings:
  - capability: SALES.FOLLOWUP_DRAFT
templates: [templates/followup_subject.txt, templates/followup_first.txt, templates/followup_final.txt]
---
# Follow-up templates (SKL-SA-06)

## Objective
Have a polite, correct follow-up ready on the due day (OUT-SA-06) so the salesperson only reviews and
sends it; the wording never adds a price, discount or date that is not on the sent quotation.

## Triggers
SALES.FOLLOWUP_DRAFT, enqueued by JOB-02 when a scheduled follow-up (`followups.due_date`) is due.

## Preconditions
The quotation is `sent`; the follow-up is `scheduled` (a customer reply cancels pending follow-ups).

## Inputs
Code-computed values: `contact_first_name`, `quotation_id`, `sent_on`, `valid_until`.

## Instructions
`followup_first.txt` is used for every scheduled follow-up except the last; `followup_final.txt` for the
last offset in `policies.quotation.followup_offsets_bd`. The subject comes from `followup_subject.txt`
and keeps the quotation number so the reply threads correctly. Placeholders are filled by code only.

## Business rules
- SA-BR-05: follow-ups go in the same thread as the quotation.
- OQ-16: follow-ups are never sent automatically; the salesperson's Send is the approval.
- SA-FR-19: a reply from the customer cancels pending follow-ups.

## Allowed tools
None.

## Prohibited actions
Sending; offering discounts or new dates; mentioning internal cost or margin.

## Approval requirements
The salesperson sends the draft from the Follow-ups page (`/sales/followups/{id}/send`); the execution
service sends it once (idempotent key per follow-up).

## Expected output
`followups.draft_subject` and `followups.draft_body`.

## Exception handling
Missing value → `TEMPLATE_VALUE_MISSING`; the follow-up stays `scheduled` and the operator is notified through the failed task.

## Examples
- T+3 for QUO-2026-0142 sent 04-Dec-2026 → first-reminder wording asking whether clarification or a revision is needed.
- T+7 → final-reminder wording mentioning the validity date.
