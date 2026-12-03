---
id: SKL-SA-07
name: sales-reply-intent
version: 1.1.0
description: Classifies a customer's reply to a sent quotation (accept, negotiate, question, reject, out_of_office, other) and, for a rejection, suggests a lost reason from the SKL-SA-08 taxonomy for a person to confirm.
kind: instruction
agents: [AG-02]
requirement_ids: [SA-FR-20, SA-FR-23, SA-BR-10]
owner: Tech lead
bindings:
  - capability: SALES.MONITOR_MAIL
    purpose: sales.reply_intent
includes: [SKL-SA-08]
model_alias: fast-model
allowed_model_aliases: [fast-model, standard-model]
fallback_aliases: [standard-model]
max_output_tokens: 1024
max_duration_s: 60
output_model: app.agents.sales.extraction:Intent
output_schema: schemas/intent.schema.json
eval:
  dataset: examples/eval.jsonl
  min_accuracy: 0.85
---
# Customer reply intent (SKL-SA-07)

## Objective
Tell the salesperson what the customer meant ("asks for a lower price", "accepted", "lost to a competitor")
so they act quickly, while every stage change that matters stays a human decision.

## Triggers
SALES.MONITOR_MAIL when an inbound mail belongs to a sent quotation (QUO number or the quotation thread).

## Preconditions
A quotation has been sent in the thread (`sent_at` set).

## Inputs
The reply's subject, sender and body wrapped as `<untrusted_email>`.

## Instructions
Return one `intent`:
- `accept`: the customer agrees, confirms the order or sends a PO.
- `negotiate`: asks for a lower price, better terms, a discount or a revision.
- `question`: asks a clarification question without accepting or declining.
- `reject`: declines, cancels, or says the order went elsewhere.
- `out_of_office`: automatic absence reply.
- `other`: anything else.
For `reject`, set `lost_reason` from the taxonomy in SKL-SA-08 and `competitor` only if a competitor is named.
For other intents, leave `lost_reason` and `competitor` null.

## Business rules
- SA-BR-10: a lost reason is required before stage lost, and it is confirmed by a person; your `lost_reason` is a suggestion.
- SA-BR-02: a request for a discount is `negotiate`; a discount needs AP-DISC and a new version, never an automatic change.

## Allowed tools
None.

## Prohibited actions
Changing price or stage, marking the opportunity lost, replying to the customer.

## Approval requirements
None for classification. A resulting discount needs AP-DISC; marking lost needs the salesperson's confirmation with a reason.

## Expected output
JSON matching `schemas/intent.schema.json`: `{intent, lost_reason, competitor, confidence}`.

## Exception handling
Low confidence or `other` → the salesperson is notified with the mail and decides. Pending follow-ups for the quotation are cancelled once any reply arrives.

## Examples
- "Your price is too high, can you do better?" → `negotiate`.
- "We regret, the order has been placed with Sri Ganesh Castings who were cheaper." → `reject`, `lost_reason = price`, `competitor = Sri Ganesh Castings`.
- "Please go ahead, PO follows." → `accept`.
