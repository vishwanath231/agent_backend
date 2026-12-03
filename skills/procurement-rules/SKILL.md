---
id: SKL-PR-01
name: procurement-rules
version: 1.0.0
description: AG-04 business rules PR-BR-01..10 and the WF-02 sourcing rules, composed into every AG-04 model prompt so supplier-facing extraction stays consistent with what code enforces.
kind: rules
agents: [AG-04]
always_include_for: [AG-04]
requirement_ids: [PR-BR-01, PR-BR-02, PR-BR-03, PR-BR-04, PR-BR-05, PR-BR-06, PR-BR-07, PR-BR-08, PR-BR-09, PR-BR-10]
owner: Purchase Manager
required: true
---
# Procurement rules (SKL-PR-01)

## Objective
Give every AG-04 model call the same statement of the procurement rules. The arithmetic and the gates
(landed cost, footing, scoring, eligibility, PO = selection) are code; the model maps supplier text only.

## Triggers
Composed automatically into every AG-04 prompt (supplier mail classification, quotation extraction, ETA extraction).

## Preconditions
None.

## Inputs
None of its own.

## Instructions
Map what the supplier wrote. Do not compute totals, landed cost, scores, conversions or dates. Report
deviations and missing items explicitly so the comparison stays honest.

## Business rules
- PR-BR-01: the comparison shows every quotation received; a dearer quote is never hidden.
- PR-BR-02: never recommend on price alone; scoring weights are policy (OQ-14).
- PR-BR-03: a specification deviation must be explicit (`spec_match` = partial or N with the stated deviation).
- PR-BR-04: landed cost = price + freight + other charges (+ non-recoverable taxes per policy), computed by code with components shown.
- PR-BR-05: currency is converted only with a dated rate; otherwise it is a gap.
- PR-BR-06: an unapproved supplier goes through the exception path; it is never the default recommendation.
- PR-BR-07: reminders stay in the same RFQ thread.
- PR-BR-08: PO lines must equal the approved comparison selection.
- PR-BR-09: extracted totals that do not foot are a conflict for a person, never silently corrected.
- PR-BR-10: an ETA later than the committed date starts WF-04 (delay management).

## Allowed tools
None.

## Prohibited actions
Awarding business, adding or approving suppliers, issuing POs, computing or correcting supplier totals.

## Approval requirements
AP-RFQ-SEND, AP-SUP-SELECT and AP-PO-ISSUE are opened by code and decided by people.

## Expected output
No output of its own; it shapes the output of the bound AG-04 skill.

## Exception handling
Rule changes are pull requests that bump this skill's version and are approved by the Purchase Manager.

## Examples
- A quote PDF states "Rate 279/kg, freight 2,500, GST 18%" with no total: map the three values with locators; `total` stays null and is listed missing. Code foots and computes landed cost.
- "Mill test certificate not included": `spec_match = partial`, `spec_deviation` quotes the sentence.
