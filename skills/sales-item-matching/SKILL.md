---
id: SKL-SA-04
name: sales-item-matching
version: 1.0.0
description: Product synonym and alloy/temper vocabulary used by the deterministic item matcher (SVC-20) to map a customer's product text to an item code, plus the rules for leaving an honest gap when nothing matches.
kind: reference
agents: [AG-02]
requirement_ids: [SA-FR-07, SA-FR-08, SA-BR-01]
owner: Sales + tech lead
bindings:
  - capability: SALES.EXTRACT_ENQUIRY
allowed_tools: [TL-SA-05]
references: [references/vocabulary.yaml]
---
# Item matching vocabulary (SKL-SA-04)

## Objective
Map "6063-T6 extruded housing, 120 mm" to the right item code when the evidence is clear, and leave the
line unpriced when it is not (JR-SA-07), using a vocabulary the Sales team can maintain without code changes.

## Triggers
SALES.EXTRACT_ENQUIRY, after extraction: each line is matched inside this skill's scope with
`items.search` (TL-SA-05).

## Preconditions
Extracted lines exist (`product_text`, optional `item_code`, `specifications`, `drawing_refs`).

## Inputs
Line text, customer item code if stated, drawing references.

## Instructions
The matcher (app/agents/matching.py) applies, in order: exact item code → drawing reference → item
aliases → token overlap on the description after rewriting with `references/vocabulary.yaml`
(synonyms to a canonical word, alloy prefixes such as "AA6063" to "6063", tempers such as "T-6" to "t6").
A token match below 0.5 overlap is no match.

## Business rules
- SA-BR-01: no match means no item id, no price and a `lines[N].item_id` gap; a person links the item.
- SA-FR-08: a UOM that differs from the item master is reported as a conflict, not converted.
- Vocabulary entries must be unambiguous: one alternative word maps to exactly one canonical word.

## Allowed tools
TL-SA-05 `items.search` (read-only). Any other tool call inside this skill is refused with `SKILL_TOOL_NOT_ALLOWED`.

## Prohibited actions
Creating items, editing the item master, pricing, guessing an item when overlap is weak.

## Approval requirements
None. Matching is L1; a person can relink the item on the enquiry before the quotation is approved.

## Expected output
Per line: `item_id` or null, `match_confidence`, method (code, drawing_ref, alias, description, none).

## Exception handling
No match → gap listed on the enquiry and the quotation line shows "TBC". Vocabulary file invalid → the
skill check fails in CI (`python -m app.platform.skills check`).

## Examples
- "Aluminum motor casing 120 mm, AA6063 T-6" → canonical tokens {aluminium, motor, housing, 120, mm, 6063, t6} → ALU-HSG-120.
- "Brass bush 20 mm" → no item above threshold → no price; `lines[1].item_id` missing.
