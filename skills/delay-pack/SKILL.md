---
id: SKL-PR-08
name: delay-pack
version: 1.1.0
description: Supplier PO confirmation and ETA extraction (PO reference, confirmed flag, committed or revised date) and the WF-04 delay pack structure with the supplier recovery follow-up draft.
kind: instruction
agents: [AG-04]
requirement_ids: [PR-FR-22, PR-FR-24, PR-FR-25, PR-BR-10]
owner: Purchase Manager
bindings:
  - capability: PRC.TRACK_CONFIRM
    purpose: procurement.extract_eta
  - capability: PRC.DELAY_MANAGE
model_alias: fast-model
allowed_model_aliases: [fast-model, standard-model]
fallback_aliases: [standard-model]
max_output_tokens: 2048
max_duration_s: 60
output_model: app.agents.procurement.extraction:EtaExtraction
output_schema: schemas/eta-extraction.schema.json
templates: [templates/supplier_followup.txt]
references: [references/pack-structure.yaml]
eval:
  dataset: examples/eval.jsonl
  min_accuracy: 0.85
---
# PO confirmation, ETA and delay pack (SKL-PR-08)

## Objective
Notice a supplier slip the day the supplier writes about it, and hand Purchase and Sales one pack:
affected materials, affected customer orders, a recovery request to the supplier and the business impact
(WF-04, UAT-PR-07).

## Triggers
- PRC.TRACK_CONFIRM for mail labelled `po_confirmation` or `eta_update` (model extraction).
- PRC.DELAY_MANAGE when WF-04 starts because the ETA is later than the committed date (template and pack structure).

## Preconditions
A sent PO exists (found by PO number or by the PO thread).

## Inputs
For extraction: the supplier mail wrapped as `<untrusted_email>`. For the pack: the delay record, PO lines and linked demand (computed by code).

## Instructions
- `po_ref`: our PO number exactly as written (PO-YYYY-NNNN), else null.
- `confirmed`: true only if the supplier acknowledges, confirms or accepts the PO.
- `eta.value`: the committed or revised delivery/dispatch date as ISO `yyyy-mm-dd`, only if present in the mail; `eta.locator` is `body`.
- Do not calculate slip days or severity; code does that from the dates (OQ-25 thresholds).

## Business rules
- PR-BR-10: an ETA later than the committed date starts WF-04.
- OQ-25: severity is high when the ETA is after the need-by date, otherwise medium (code).
- The pack always contains the sections in `references/pack-structure.yaml`; a pack missing a section is refused (`DELAY_PACK_INCOMPLETE`).
- Alternative sourcing needs AP-SUP-SELECT; the pack only states that.

## Allowed tools
None.

## Prohibited actions
Changing the PO, cancelling, re-sourcing, promising the customer a new date, sending the follow-up.

## Approval requirements
None for the pack. The supplier follow-up is a draft; re-sourcing needs AP-SUP-SELECT.

## Expected output
Extraction: JSON matching `schemas/eta-extraction.schema.json`. Pack: `delay_records.affected` with the
required sections and `delay_records.followup_draft` from `templates/supplier_followup.txt`.

## Exception handling
- No grounded date → `completed_with_gaps` with `eta` missing; no delay is started on a guess.
- The same delay mail twice → one delay record (dedupe on PO + new ETA).

## Examples
- "Due to a press breakdown, delivery against PO-2026-0412 will now be on 22-Dec-2026" → `po_ref = PO-2026-0412`, `eta = 2026-12-22`; committed 17-Dec → slip 5 days, WF-04.
- "We acknowledge your PO-2026-0412 and confirm delivery on 17-Dec-2026" → `confirmed = true`, `eta = 2026-12-17`.
