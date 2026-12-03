---
id: SKL-PR-05
name: po-templates
version: 1.0.0
description: Purchase order cover email (subject and body) sent with the approved PO PDF, filled only with the PO number, version, supplier name and quotation reference.
kind: template
agents: [AG-04]
requirement_ids: [PR-FR-19, PR-FR-21, PR-BR-08]
owner: Purchase Manager
bindings:
  - capability: PRC.SEND_PO
templates: [templates/po_subject.txt, templates/po_email.txt]
approval_actions: [AP-PO-ISSUE]
---
# PO templates (SKL-PR-05)

## Objective
Send the approved PO with a short, standard cover note that asks the supplier to acknowledge and confirm
the delivery date, without restating any amount that could disagree with the PDF.

## Triggers
PRC.SEND_PO after AP-PO-ISSUE is approved (`po.approved` event).

## Preconditions
The PO is `approved`; the PDF artifact exists. The execution service re-verifies the approval.

## Inputs
Code-computed values: `po_id`, `version`, `supplier_name`, `quotation_ref`.

## Instructions
Placeholders are filled by `skills.render()`. The body refers to the attached PO and the supplier's
quotation reference and asks for acknowledgement with the delivery date. Amounts are only in the PDF.

## Business rules
- PR-BR-08: the PO (PDF) equals the approved selection; the email adds no commercial terms.
- PR-BR-07: the email goes in the RFQ thread with the supplier when one exists (set by code).

## Allowed tools
None.

## Prohibited actions
Stating amounts, discounts or dates in the email; sending without the execution service.

## Approval requirements
AP-PO-ISSUE (band by PO value) bound to PO id, version and content hash; the execution key is
`PO_SEND|po_id|supplier_id|version` so it is sent once.

## Expected output
Subject and body passed to the execution service with the PO PDF attachment.

## Exception handling
Missing value → `TEMPLATE_VALUE_MISSING`, nothing sent; send failures are retried by the execution service and then notified.

## Examples
- PO-2026-0412 v1 to Nilgiri Alloys against SQ-2026-0001 → "Purchase Order PO-2026-0412 (v1)"; body asks for acknowledgement and delivery date.
