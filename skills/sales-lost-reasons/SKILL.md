---
id: SKL-SA-08
name: sales-lost-reasons
version: 1.0.0
description: The lost-reason taxonomy (OQ-21) with definitions. Included into the reply-intent prompt and used to group the lost-opportunity analysis; the code enum must equal this taxonomy.
kind: reference
agents: [AG-02]
requirement_ids: [SA-FR-23, SA-BR-10, OQ-21]
owner: Sales Head
bindings:
  - capability: SALES.LOST_ANALYSIS
references: [references/taxonomy.yaml]
---
# Lost-reason taxonomy (SKL-SA-08)

## Objective
One shared, closed list of reasons why an opportunity is lost, so suggestions, confirmations and the
lost analysis (OUT-SA-10) all use the same words.

## Triggers
Included into SKL-SA-07 prompts; SALES.LOST_ANALYSIS runs inside this skill's scope.

## Preconditions
None.

## Inputs
None of its own; `references/taxonomy.yaml` is the machine-readable list.

## Instructions
Use exactly one of these lost reasons:
- `price`: the customer found our price too high or bought cheaper.
- `delivery`: our delivery date did not meet their need.
- `specification`: we could not meet the specification, drawing or quality requirement.
- `competitor`: the order went to a named competitor for reasons other than price or delivery.
- `project_cancelled`: the customer's project or requirement was cancelled or dropped.
- `no_response`: the customer stopped responding after follow-ups.
- `other`: none of the above; the salesperson adds a note.

## Business rules
- SA-BR-10: a person confirms the reason before stage lost.
- OQ-21: the taxonomy is a default awaiting the Sales Head's confirmation; it changes only by a new version of this skill and of `sales/service.LOST_REASONS` together (a test checks they are equal).

## Allowed tools
None.

## Prohibited actions
Adding reasons outside the list; closing opportunities.

## Approval requirements
None.

## Expected output
None of its own. SALES.LOST_ANALYSIS returns counts per reason with the source opportunities.

## Exception handling
A reason outside the list is rejected by the API (`lost_reason` validation) and by the Intent schema.

## Examples
- "Placed with another vendor at a lower rate" → `price`.
- "The project has been put on hold indefinitely" → `project_cancelled`.
