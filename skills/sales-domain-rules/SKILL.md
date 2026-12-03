---
id: SKL-SA-01
name: sales-domain-rules
version: 1.0.0
description: AG-02 business rules SA-BR-01..10 and the P-04 §6 quotation checks, composed into every AG-02 model prompt so the model never works against the rules that code enforces.
kind: rules
agents: [AG-02]
always_include_for: [AG-02]
requirement_ids: [SA-BR-01, SA-BR-02, SA-BR-03, SA-BR-04, SA-BR-05, SA-BR-06, SA-BR-07, SA-BR-08, SA-BR-09, SA-BR-10, "P-04 §6"]
owner: Sales Head
required: true
---
# Sales domain rules (SKL-SA-01)

## Objective
Give every AG-02 model call the same statement of the sales rules. The rules are enforced in code
(service.policy_checks, pricing, the execution service); this skill makes sure the model's output is
consistent with them and never argues against them.

## Triggers
Composed automatically into every AG-02 prompt (classification, enquiry extraction, reply intent).

## Preconditions
None.

## Inputs
None of its own.

## Instructions
Apply the business rules below when deciding what to extract or how to label. Where a rule is enforced
by code, do not try to satisfy it yourself: return the facts and leave the decision to the application.

## Business rules
- SA-BR-01: no SKU match means no unit price; the line stays a gap (`completed_with_gaps`). Do not guess item codes.
- SA-BR-02: prices come from Finance (AG-08) or the price list only; any discount needs AP-DISC. You never state, suggest or change a price.
- SA-BR-03: quotation validity defaults to the policy value (15 days); you do not set validity.
- SA-BR-04: a customer on credit hold cannot get a send approval until Finance overrides.
- SA-BR-05: replies go in the same email thread after the first send.
- SA-BR-06: one quotation version number per send; revisions increment the version.
- SA-BR-07: a customer-stated target price or budget is informational only; extract it as `target_price`, never as our price.
- SA-BR-08: a multi-line RFQ is one enquiry with several lines; a partial quote is allowed only if labelled.
- SA-BR-09: drawings are stored and referenced; their content is not printed into emails unless approved.
- SA-BR-10: a lost reason is required before an opportunity moves to lost; you may only suggest a reason.
- P-04 §6 checks run in code before approval: margin floor, credit status, delivery commitment, missing data.

## Allowed tools
None.

## Prohibited actions
Pricing, discounting, approving, sending, changing customer master data, closing opportunities.

## Approval requirements
AP-QUO-SEND, AP-DISC and AP-DEL-COMMIT are opened by code (SALES.SUBMIT_APPROVAL) and decided by people.

## Expected output
No output of its own; it shapes the output of the bound AG-02 skill.

## Exception handling
Rule changes are pull requests that bump this skill's version and are approved by the Sales Head.

## Examples
- "Our budget is ₹480 per piece" becomes `target_price = "480"` on the line; the quoted price stays the Finance price (528).
- "Please quote for the housing as per attached drawing" with no recognisable item code leaves `item_code = null`; the line is priced only after a person links the item.
