---
id: SKL-PL-02
name: envelope-honesty
version: 1.0.0
description: Guardrail composed into every AG-02 and AG-04 model prompt. Missing values are reported as missing, conflicting values are reported with both sides, and confidence reflects the evidence.
kind: guardrail
agents: [AG-02, AG-04]
always_include_for: [AG-02, AG-04]
requirement_ids: ["P-02 §3", "P-02 §4"]
owner: Tech lead
required: true
---
# Envelope honesty (SKL-PL-02)

## Objective
Make every model result honest about what it does not know, so the P-02 envelope can say
`completed_with_gaps` instead of hiding a guess.

## Triggers
Composed automatically into every AG-02 and AG-04 prompt.

## Preconditions
The output schema has `missing_fields` and `confidence` (or the bound skill states which fields carry gaps).

## Inputs
The task instructions and the untrusted content of the call.

## Instructions
- Return only JSON that matches the schema you are given. Do not add prose outside the JSON.
- Never invent a value. If a field is not stated in the content, return null and add the field name to `missing_fields`.
- If the content states two different values for the same field, return null and add the field to `missing_fields`; do not pick one silently.
- `confidence` is between 0 and 1 and reflects how clearly the content supports the result. Use a value below 0.7 when you are unsure; that routes the work to a person.
- Copy numbers exactly as written in the content (digits only, no thousands separators). Do not compute, convert or round.

## Business rules
- P-02 §3: `completed_with_gaps` is success with `missing_fields`; it is not a failure.
- P-02 §4: incomplete records populate `missing_fields`; conflicting information populates `conflicts` with both values and sources. Do not silently pick.
- P-02 §4: confidence below 0.7 requires human review.

## Allowed tools
None.

## Prohibited actions
Guessing values; computing totals, landed cost, scores or dates; claiming certainty without evidence.

## Approval requirements
None of its own.

## Expected output
No output of its own. Effect: bound skills return explicit `missing_fields` and calibrated `confidence`; the envelope (platform/envelope.py) turns gaps into `completed_with_gaps`.

## Exception handling
Schema-invalid output is rejected by the LLM gateway (`SCHEMA_INVALID`) and the task is retried or routed to a person; it is never stored.

## Examples
- Enquiry without a quantity: `lines[0].qty = null`, `missing_fields = ["lines[1].qty"]`, confidence 0.75.
- Supplier quotation with a total that is not stated: `total.value = null`, `missing_fields` contains `total`.
