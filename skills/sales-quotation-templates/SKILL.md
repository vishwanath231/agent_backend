---
id: SKL-SA-05
name: sales-quotation-templates
version: 1.0.0
description: Customer-facing quotation text - cover email, partial-quotation note, commercial notes and exclusions - filled only with values computed by code (quotation id, version, validity, contact name).
kind: template
agents: [AG-02]
requirement_ids: [SA-FR-15, SA-FR-17, SA-BR-05, SA-BR-06, SA-BR-08, SA-BR-09]
owner: Sales Head (DP-13 official templates pending)
bindings:
  - capability: SALES.DRAFT_QUOTATION
  - capability: SALES.SEND_QUOTATION
templates: [templates/cover_email.txt, templates/partial_note.txt, templates/notes.txt, templates/exclusions.txt]
approval_actions: [AP-QUO-SEND]
---
# Quotation templates (SKL-SA-05)

## Objective
Keep every customer-facing quotation sentence in one versioned place owned by the Sales Head, and make
sure the wording can never introduce a number that is not on the approved quotation (JR-SA-17, TC-SA-21).

## Triggers
SALES.DRAFT_QUOTATION (notes, exclusions) and SALES.SEND_QUOTATION (cover email) inside this skill's scope.

## Preconditions
A quotation draft exists. For the cover email, the version has an approved AP-QUO-SEND (checked by the
execution service, not by this skill).

## Inputs
Values computed by code: `contact_first_name`, `quotation_id`, `version`, `valid_until`, `partial_note`.

## Instructions
Templates use `${name}` placeholders filled by `skills.render()` with code-computed values. A missing value
is an error (`TEMPLATE_VALUE_MISSING`), never a blank. Templates contain no digits of their own: every
number in the text comes from the quotation record. `partial_note.txt` is inserted only when the quotation
is partial (SA-BR-08).

## Business rules
- SA-BR-05: the cover email is sent in the customer's thread (the mail adapter sets the thread; the template does not).
- SA-BR-06: the subject and body name the version being sent.
- SA-BR-08: a partial quotation is labelled as partial.
- SA-BR-09: drawings are referenced by number only; drawing content is not printed into the email.

## Allowed tools
None. Rendering is deterministic string substitution.

## Prohibited actions
Stating prices, discounts or delivery dates in free text; promising anything not on the quotation PDF; sending.

## Approval requirements
The rendered cover email is sent only by the execution service with a valid AP-QUO-SEND bound to the
quotation id, version and content hash.

## Expected output
Plain text for `quotations.notes`, `quotations.exclusions` and the cover email body.

## Exception handling
Missing value → the capability fails with `TEMPLATE_VALUE_MISSING` and the task is retried or routed to the
operator; nothing is sent. Template changes are versioned and reviewed by the Sales Head (OQ-02 / DP-13).

## Examples
- `cover_email.txt` with `quotation_id=QUO-2026-0142`, `version=1`, `valid_until=18-Dec-2026` → "Please find attached our quotation QUO-2026-0142 (version 1) valid until 18-Dec-2026."
- A quotation with an unidentified line → `partial_note.txt` is added: items marked TBC will follow.
