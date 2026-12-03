---
id: SKL-PR-04
name: rfq-templates
version: 1.0.0
description: Supplier RFQ email subject and body (what to quote, delivery, reply-by date, mandatory terms) filled only with values from the RFQ record; sent after AP-RFQ-SEND by the execution service.
kind: template
agents: [AG-04]
requirement_ids: [PR-FR-09, PR-FR-10, PR-BR-03, PR-BR-07]
owner: Purchase Manager (DP-13 official templates pending)
bindings:
  - capability: PRC.DRAFT_RFQ
templates: [templates/rfq_subject.txt, templates/rfq_email.txt]
approval_actions: [AP-RFQ-SEND]
---
# RFQ templates (SKL-PR-04)

## Objective
Ask every supplier for the same, complete set of information (price, freight, taxes, lead time, terms,
validity, deviations) so their quotes can be compared fairly and footed (OUT-PR-03).

## Triggers
PRC.DRAFT_RFQ (one draft per approved supplier) and the purchase executive adding an exceptional supplier
on the RFQ page (same renderer, same skill).

## Preconditions
A validated PR and an RFQ record with item, quantity, UOM, need-by and reply-by date.

## Inputs
Code-computed values: `rfq_id`, `supplier_name`, `item_id`, `spec`, `qty`, `uom`, `delivery_place`, `need_by`, `reply_by`.

## Instructions
Placeholders are filled by `skills.render()`. The body always asks for unit price, freight, taxes, other
charges, lead time, payment terms, validity, currency and any deviation from the specification, and asks
the supplier to reply in the same thread.

## Business rules
- PR-BR-03: the RFQ asks for deviations explicitly so they cannot be hidden.
- PR-BR-07: replies and reminders stay in the RFQ thread.
- OQ-10: every RFQ send needs AP-RFQ-SEND.

## Allowed tools
None.

## Prohibited actions
Mentioning target prices, competitor prices or budgets; sending; adding unapproved suppliers without a recorded exception reason.

## Approval requirements
AP-RFQ-SEND binds the RFQ id, version and a hash over the supplier list and these rendered emails; any
edit creates a new hash and needs a new approval.

## Expected output
`rfq_suppliers.email_subject` and `rfq_suppliers.email_body` per supplier.

## Exception handling
Missing value → `TEMPLATE_VALUE_MISSING`; the RFQ is not drafted and the task fails visibly.

## Examples
- RFQ-2026-0121 to Nilgiri Alloys: subject "RFQ RFQ-2026-0121 - ALU-6063-BILLET 100 kg"; body asks for the full term set and reply by 09-Dec-2026.
