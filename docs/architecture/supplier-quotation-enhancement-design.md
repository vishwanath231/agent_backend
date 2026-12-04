# Supplier quotation enhancement: discounts, charges and multi-item quotations (DESIGN, not implemented)

Status: **PROPOSED, awaiting approval.** No code, schema, skill or migration in this document has been implemented.
Date: 04-Dec-2026. Owner of the business decisions: Purchase Manager (with Finance Head for tax and allocation).

Labels used, as in the rest of `docs/`:
- **DOCUMENTED**: stated in the AG-04 BRD or the implementation document.
- **ASSUMPTION**: already in the implementation document as an assumption.
- **PROPOSED**: new in this design.
- **DECISION NEEDED**: the business must decide; until it does, the system routes the quote to human review and does not rank it.

## 1. Purpose and scope

Supplier quotations often contain several lines and line or header discounts. They also carry shared freight, packing and
other charges, quantity price breaks, and units or currencies that differ from the RFQ. The current contract carries one
item per quotation and no discount at all. A quotation can therefore be compared on a cost that is not the real cost.
That is the risk R-1/R-2 in `docs/implementation/c2r1-revalidation-report.md`.

This design covers:
- multi-item quotes and mapping quote lines to RFQ and PR lines;
- line and header discounts, percentage and fixed amount;
- quantity price breaks;
- taxes, freight, packing and other charges, and how shared amounts are allocated;
- currency, UoM and rounding;
- deterministic net price and landed cost, and which values the comparison uses;
- missing, ambiguous or unsupported terms;
- locators and audit evidence;
- PDF, Excel and e-mail processing;
- skill versioning, backward compatibility, migrations, UI and approvals.

Two principles hold throughout, and both are already repo rules (CLAUDE.md rules 1–2):
- **The model only extracts what the document states**, with a locator for each value.
- **Code computes, validates, decides and ranks.** Where the business has not defined a rule, the code does not guess:
  it marks the quote `needs_review` and keeps it out of ranking and recommendation.

## 2. Sources reviewed

| Source | What it says on this topic |
|---|---|
| AG-04 BRD §7.4 | Extract qty, unit price, taxes, freight, other charges, delivery time, payment terms, validity, spec deviations, currency. **DOCUMENTED** |
| AG-04 BRD §8 | <ul><li>PR-BR-01: one comparison row per quote received; never hide a dearer quote.</li><li>PR-BR-02: not on price alone.</li><li>PR-BR-04: landed cost = price + freight + taxes **per policy**, components shown.</li><li>PR-BR-05: dated FX rate, else gap.</li><li>PR-BR-08: PO lines must match the approved selection.</li><li>PR-BR-09: totals that do not foot → conflict, human.</li></ul> **DOCUMENTED** |
| AG-04 BRD §8.1 | Comparison columns: supplier, unit price, landed cost, qty, lead time, ETA vs need-by, payment terms, validity, spec match, OTD, incidents, recommendation flag, notes. **DOCUMENTED** |
| AG-04 BRD §12–14 | <ul><li>§12 KPI: extraction accuracy ≥ 95 % on unit price, qty and lead time; no dropped quotes.</li><li>§13: UAT-PR-02/03/04.</li><li>§14: parsing failures go to the human queue, never skipped.</li></ul> **DOCUMENTED** |
| Implementation doc §10.6 | Sample output already has `lines[]` (item_id, qty, uom, unit_price, line_total, spec_match), `taxes[]` (type, rate_pct, amount), `stated_total`, `checks.footing`, and landed cost per UoM "excl. recoverable GST (AS-19)". **DOCUMENTED** (shape) |
| Implementation doc, landed cost | <ul><li>GST shown separately; landed cost excludes recoverable GST by default. **ASSUMPTION AS-19**, **OQ-15**, owner Finance Head.</li><li>Footing tolerance ₹1. **ASSUMPTION**; policy `procurement.footing_tolerance_inr` = 1.</li></ul> |
| Implementation doc, discounts | Discount rules there are **sales-side** only: AP-DISC and SA-BR-02. Nothing defines supplier discounts. |
| P-03 data model | SupplierQuotation = "prices, taxes, freight, lead time, validity, payment". |

**What the business documents do not cover at all:**
- supplier discounts (line, header, cash or early-payment, volume);
- multi-item quotations and multi-item RFQs;
- packing, insurance, loading or other named charges beyond "other charges";
- how shared charges and discounts are allocated;
- quantity price breaks and MOQ;
- UoM conversion;
- rounding rules beyond the ₹1 footing tolerance.

## 3. Current implementation (as-is, from the code)

| Area | Today | Reference |
|---|---|---|
| RFQ | **One item per RFQ**: `Rfq.item_id`, `qty`, `uom`, `need_by`. A PR has `pr_lines`, but the RFQ is drafted from one PR line. | `app/models/procurement.py` `Rfq`; `capabilities.py:153` |
| Quotation | One row per supplier quote. One item, `qty`, `unit_price`, `freight`, `other_charges`, `tax_pct`, `tax_amount`, `total`. No lines, no discount. | `SupplierQuotation` |
| Extraction | SKL-PR-02 2.0.0, `QuoteExtractionLLM` (14 fields + locators). <ul><li>Multi-line rule: take the RFQ item's line, never add values from other lines together.</li><li>If the line cannot be identified, leave it empty and add `line_item` to `missing_fields`.</li></ul> | `extraction.py`, `skills/supplier-quote-extraction/SKILL.md` |
| Grounding | Every number must appear in the source text; an ungrounded number is dropped and recorded as a conflict. | `capabilities.py` `extract_quote` |
| Footing | `qty × unit_price + freight + other + tax = total`, within ₹1. A mismatch → `conflict` → human queue. | `service.footing` |
| Landed cost | `(qty × unit_price + freight + other) / qty` in INR, GST excluded (AS-19); dated FX or gap. | `service.landed` |
| Status | <ul><li>`conflict` only for a total conflict.</li><li>`needs_info` only when landed cost or unit price is missing.</li><li>Otherwise `accepted_for_comparison`.</li></ul> | `capabilities.py:424` |
| Comparison | <ul><li>One row per non-superseded quote.</li><li>`conflict`, `parse_failed`, `needs_info` and unapproved suppliers are shown but not eligible.</li><li>Weighted score uses the price score `100 × lowest landed / landed`.</li></ul> | `service.build_comparison` |
| PO | One `PoLine` from the selected quote. `grand_total = subtotal + freight + tax_total` (DB CHECK). | `capabilities.py:527`, `PurchaseOrder` |

### 3.1 Defects found by reading the code

These are not hypothetical; they follow from the status rule above. Each is confirmed only by reading the code. There
is no failing test for any of them yet; the test cases in §12 would add one.

| # | Defect | Example | Effect |
|---|---|---|---|
| D-1 | **An order-level charge on a multi-line quote is silently dropped.** The model correctly does not attribute "Freight (all lines): 1800" to the billet line (C2-R1 R1-02). Freight then stays empty, the stated total is not taken, so footing is skipped. Landed cost is still computable, so the status becomes `accepted_for_comparison`. | `pdf_quote_multiline()` | Landed cost is **understated** (no freight) and the quote is **ranked**. The C2-R1 report (R-2) said such quotes go to review. **For freight that statement is wrong** and is corrected here. |
| D-2 | **A discount is silently ignored.** "Special discount 2 % on line 2" has no field; the unit price is the gross rate. | same fixture | Landed cost is **overstated**; ranking may be wrong. Nothing flags it. |
| D-3 | **A UoM mismatch is not checked.** `sq.uom` comes from the quote, or else the RFQ, but is never compared with `rfq.uom`. A price per tonne would be compared with prices per kg. | e.g. "₹2,81,000 per MT" | Wrong landed cost by a factor of 1,000; ranked. |
| D-4 | **A quantity mismatch is a soft conflict only.** A quote for a different quantity (MOQ, or a price break) is still ranked on its own unit price. | "MOQ 500 kg @ 270" against RFQ 100 kg | The comparison mixes price bases. |
| D-5 | **Packing, insurance, loading and similar charges** may land in `other_charges` or nowhere, depending on the model. | "P&F 2 %" | Inconsistent landed cost. |

D-1 to D-3 can make the system recommend on a wrong cost. A human still selects (AP-SUP-SELECT), but the
recommendation flag and ranking are shown as computed facts.

**Proposed Phase 0 below is a small fail-safe guard that closes D-1 to D-5 without a contract change.** It needs your
approval like everything else here.

## 4. BRD gap analysis

| # | Topic | Business documents | Current code | Gap | Decision needed (owner) |
|---|---|---|---|---|---|
| G-1 | Multi-item quotes | Sample output has `lines[]`; BRD silent | One item; other lines ignored by instruction | Contract and data model | Q-1: Are multi-item **RFQs** in scope, or only multi-line **quotes** answering one-item RFQs? (Purchase Manager) |
| G-2 | Mapping quote lines → RFQ/PR lines | Not defined | Model picks the line | No deterministic mapping, no evidence | Q-2: Which identifiers are reliable (supplier part no., our item code, description)? (Purchase Manager) |
| G-3 | Line discounts (% / amount) | Not defined | Not captured | Contract and computation | Q-3: Is a discount stated on a line always applied to that line's amount before tax? (Purchase Manager, Finance) |
| G-4 | Header discounts | Not defined | Not captured | Contract, allocation | Q-4: Allocation basis for header discounts (Finance) |
| G-5 | Cash / early-payment / conditional discounts | Not defined | Not captured | Contract | Q-5: Excluded from landed cost and shown separately? (Finance) |
| G-6 | Quantity price breaks, MOQ | Not defined | Not captured; qty mismatch is soft | Contract and computation | Q-6: Compare at the RFQ quantity, or at the quoted quantity? (Purchase Manager) |
| G-7 | Taxes | PR-BR-04 "per policy"; AS-19 / OQ-15 open | GST excluded; one `tax_pct`/`tax_amount` | Multiple tax lines (CGST/SGST/IGST, TCS) not modelled | Q-7 = OQ-15: recoverable GST excluded? Which taxes count? (Finance Head) |
| G-8 | Freight | PR-BR-04 | One amount | Scope (line or order) not captured | Q-8: Allocation basis for order-level freight (Finance) |
| G-9 | Packing / insurance / other | "other charges" only | One amount | Named charges, % charges | Q-9: Which charges enter landed cost? (Finance) |
| G-10 | Currency | PR-BR-05 dated rate | Header currency + FX | Mixed currencies per line not detected | None: fail-safe review |
| G-11 | UoM | §7.2 validates PR UoM against master | Not checked on quotes | No conversion data in master | Q-10: Provide conversion factors (item master), or always review? (Purchase Manager, master-data owner) |
| G-12 | Rounding | ₹1 footing tolerance (ASSUMPTION) | `money()` 2 dp, `unit_price()` 4 dp | Rounding lines ("Round off −0.40") not modelled | Q-11: Accept a stated round-off within tolerance? (Finance) |
| G-13 | Comparison basis | §8.1 unit price + landed cost | Landed per unit, one item | Multi-item comparison basis undefined | Q-12: Compare per line, or per complete basket when suppliers quote the same lines? (Purchase Manager) |
| G-14 | Unsupported terms | PR-BR-09 human on footing; §14 human queue | Only footing and missing price block | No general "unsupported → review" gate | None: this design adds it (fail-safe) |
| G-15 | Evidence | OUT-PR-11 extracted record | `field_sources` locators | No per-line or per-adjustment evidence; no computation trace | None: this design adds it |
| G-16 | PO lines | PR-BR-08 PO matches selection | One PO line from the quote | Multi-line PO and discount on PO lines | Q-13: Should POs show the discount explicitly, or only the net price? (Purchase Manager) |

**No allocation formula, discount order or tax treatment is chosen in this design.** Each is a named policy switch.
While a switch is unset, the quote goes to review and is not ranked (§7).

## 5. Architecture

```
mail / attachment ──► documents.pdf_text / xlsx_cells  (existing; locators: page n / Sheet!A1)
                          │  untrusted, wrapped
                          ▼
          SKL-PR-02 3.0.0 extraction (model): states only what the document says
          lines[], adjustments[], price_breaks[], stated totals, terms — every value with a locator
                          │  QuoteExtractionLLMv3 (all required, "" = not stated) → to_canonical()
                          ▼
   ┌───────────────────── deterministic code (new module procurement/quote_calc.py) ─────────────────────┐
   │ 1 grounding        each number/date found in source (existing grounding.py), else dropped + reason    │
   │ 2 normalise        Decimal parse, ISO currency, UoM codes; per-line currency must equal header       │
   │ 3 map lines        quote line → RFQ line by deterministic rules (§6.3); ambiguous → reason          │
   │ 4 classify adj.    each adjustment: kind × basis × scope → supported / unsupported (policy table)   │
   │ 5 compute          line net, allocations (only with a configured basis), tax, landed (§6.4)         │
   │ 6 foot             recompute stated subtotal / total within tolerance (PR-BR-09)                    │
   │ 7 gate             comparability = comparable | needs_review, with reason codes (§7)                │
   │ 8 trace            computation trace (inputs, policy version, formula id, results) stored + hashed  │
   └───────────────────────────────────────────────────────────────────────────────────────────────────┘
                          ▼
   build_comparison: ranks ONLY comparable quotes; review quotes shown, unranked, with reasons (PR-BR-01)
                          ▼
   human review screen: resolves reasons with recorded decisions → recompute → new trace → comparison rebuilt
                          ▼
   AP-SUP-SELECT snapshot includes lines, adjustments, trace, review decisions (hash-bound) → PO lines (PR-BR-08)
```

- **No new infrastructure.** One new pure-function module, `procurement/quote_calc.py`, takes only Decimals and
  dicts and returns a result plus a trace, which makes it easy to test.
- Existing `service.landed` / `service.footing` stay as they are for contract v1/v2 quotes.
- The model never sees policy values and never computes. Instructions tell it to copy amounts as written, including
  the discount percentage, and never to apply them.

## 6. Proposed contracts

### 6.1 Model-facing schema: `QuoteExtractionLLMv3` (SKL-PR-02 3.0.0, PROPOSED)

The schema stays within the provider's structured-output limits (≤ 24 optional, ≤ 16 union-typed parameters; C2-D1). It
follows the same pattern as v2:
- every field required, `""` = not stated;
- enums are plain string enums, not unions;
- no nullable fields;
- `extra="forbid"`;
- the existing `test_quote_schema.py` budget test runs against it.

```
QuoteExtractionLLMv3
  currency_stated: FieldValueLLM            # header currency as written
  lines: list[QuoteLineLLM]                 # every priced line, in document order (not only the RFQ item)
  adjustments: list[AdjustmentLLM]          # discounts, freight, packing, insurance, other charges, taxes, round-off
  price_breaks: list[PriceBreakLLM]         # quantity slabs, MOQ
  stated_subtotal: FieldValueLLM
  stated_total: FieldValueLLM               # grand total as written
  total_scope: Literal["all_lines","named_lines","unclear"]
  lead_time_days, payment_terms, valid_until, spec_match, spec_deviation: FieldValueLLM   # as in v2
  missing_fields: list[str]; suspected_instructions: list[str]; confidence: float (0..1)

QuoteLineLLM
  line_ref: str              # as printed: "2", "A-3", or "row 6"
  description: FieldValueLLM
  supplier_part_no: FieldValueLLM
  our_item_code: FieldValueLLM               # if the supplier quotes our code / the RFQ reference
  qty, uom, unit_price, amount: FieldValueLLM
  currency: FieldValueLLM                    # only if the line states its own currency
  spec_match: Literal["Y","N","partial",""]; spec_deviation: FieldValueLLM

AdjustmentLLM
  kind: Literal["discount","freight","packing","insurance","loading","tax","round_off","other_charge","unknown"]
  label: str                                 # the document's own wording, e.g. "Special discount", "P&F", "CGST"
  basis: Literal["percent","amount","per_unit","unclear"]
  value: str                                 # number as written ("2", "1800", "0.40"); "" if not stated
  sign: Literal["less","add","unclear"]      # "less"/"add" only when the document says so
  scope: Literal["line","named_lines","all_lines","unclear"]
  line_refs: list[str]                       # for scope line / named_lines
  condition: str                             # e.g. "if paid within 10 days"; "" if unconditional
  tax_rate_pct: str                          # for kind=tax, else ""
  locator: str

PriceBreakLLM
  line_ref: str; min_qty: str; max_qty: str; unit_price: str; uom: str; locator: str
```

**Before freezing the schema, count its optional and union parameters.** Lists of objects with all-required fields add
no optional parameters, so the expected count is 0 optional and 0 unions (as for v2). Verify this with
`test_quote_schema.budget()` before the first live call.

Instructions (SKILL.md 3.0.0) add the following:
- List every priced line, not only the RFQ item.
- Copy adjustments exactly as written. Never apply a discount, never compute a net price, a total, an allocation or a
  tax.
- Use `unclear` whenever the document does not say what a percentage is based on, which lines it covers, or whether it
  is added or deducted.
- Put conditions ("if paid within…", "for orders above…") in `condition`.

### 6.2 Canonical model: `QuoteDocument` (code-facing, PROPOSED)

```
QuoteDocument(contract_version=3)
  currency: str | None
  lines: list[QuoteLine]            # Decimal values, locators, grounded flags
  adjustments: list[Adjustment]
  price_breaks: list[PriceBreak]
  stated_subtotal, stated_total: Decimal | None; total_scope
  terms: lead_time_days, payment_terms, valid_until, spec_match, spec_deviation
  missing_fields, suspected_instructions, confidence
```

`to_canonical()` does only deterministic conversion, as v2's does: `""` → None, number parsing, and dropping a
locator when there is no value. It does no business logic.

### 6.3 Line mapping: quote line → RFQ line (deterministic, PROPOSED)

These rules are matching, not commercial policy. They are applied in order, and the first unique match wins:
1. `our_item_code` equals the RFQ line's `item_id`.
2. `supplier_part_no` equals the supplier's part number in `supplier_items`, if that column is added (Q-2).
3. The quote has exactly one priced line and the RFQ has exactly one line.
4. Otherwise: no automatic mapping. Reason `LINE_UNMAPPED`, or `LINE_AMBIGUOUS` when there is more than one
   candidate.

**No fuzzy description matching is proposed.** A model or similarity guess would decide which price is compared, so a
human maps the line on the review screen. The decision is recorded and audited. Description similarity may be shown
as a *hint* in the UI only.

### 6.4 Deterministic computation (PROPOSED order; policy points marked)

All arithmetic uses `Decimal` (`core/money.py`): amounts 2 dp, unit prices 4 dp, ROUND_HALF_UP as today. Per mapped
line ℓ:

| Step | Computation | Policy point (unset → review) |
|---|---|---|
| 1 Gross | `gross_ℓ = qty_ℓ × unit_price_ℓ`. If the stated `amount_ℓ` differs by more than the tolerance → `LINE_AMOUNT_MISMATCH` | — |
| 2 Price break | If breaks exist for ℓ: select the slab containing the **compared quantity**; otherwise `PRICE_BREAK_NO_SLAB` | **Q-6** compared quantity = RFQ qty or quoted qty |
| 3 Line discount | `percent`: `gross_ℓ × pct / 100`. `amount`: as stated. `per_unit`: × qty. Only for unconditional, `sign=less`, `scope=line` | **Q-3** basis; several discounts on one line: combined how? (unset → `DISCOUNT_STACKED`) |
| 4 Line charges | packing, loading or insurance on a line: same as step 3 with sign add | **Q-9** which kinds enter landed cost |
| 5 Shared amounts | Header discounts and order-level freight, packing and other charges, split across lines | **Q-4 / Q-8** allocation basis (value, qty, weight or none). Exception: single-line quotes (one line in the quote) take 100 % with no policy needed, as today |
| 6 Tax | Shown per tax line; landed inclusion per policy | **Q-7 / OQ-15** (AS-19 default: recoverable GST excluded, kept as today) |
| 7 FX | Dated rate (PR-BR-05), applied to all amounts of the quote | Existing; missing rate → `FX_MISSING` |
| 8 UoM | Compare only when `uom_ℓ = rfq_uom`, or a master conversion factor exists | **Q-10**; no factor → `UOM_MISMATCH` |
| 9 Net and landed | `net_unit_ℓ = (gross − line discounts) / qty`; `landed_unit_ℓ = (net + line charges + allocated shared amounts [+ tax per policy]) / qty` | — |
| 10 Footing | Rebuild subtotal and total from the extracted components and compare with the stated values within `footing_tolerance_inr`; a stated round-off within the tolerance is accepted only if Q-11 allows | Q-11 |

Conditional discounts (`condition ≠ ""`), cash and early-payment discounts are **never** deducted from landed cost
automatically. They are shown as a separate column, "conditional terms", pending Q-5.

Every result carries a **computation trace**, stored as jsonb and part of the hashed comparison snapshot:
- inputs with their locators;
- the policy values used, with the policy row version;
- the formula id (`quote_calc/1`);
- per-step results;
- the reason codes.

### 6.5 Comparison basis (PROPOSED)

- For one-item RFQs (today): compare `landed_unit` of the mapped line. This keeps PR-BR-04 and the §8.1 columns.
- For multi-item RFQs (if Q-1 = yes): one comparison **per RFQ line**, plus an optional basket view when Q-12 approves
  it. The basket view ranks only suppliers that quoted every line. Partial quotes are shown and never dropped
  (PR-BR-01), but not ranked in the basket.
- A split award (implementation doc allocations) stays a human decision on the existing split-allocation path.

## 7. Fail-safe review gate (PROPOSED)

A new quotation attribute `comparability` (`comparable` | `needs_review`) holds a list of **reason codes**. It is
computed only by code.

| Reason code | Raised when |
|---|---|
| `LINE_UNMAPPED` / `LINE_AMBIGUOUS` | No unique RFQ line match (§6.3) |
| `DISCOUNT_UNCLEAR` | discount with basis, sign or scope `unclear` |
| `DISCOUNT_STACKED` | more than one discount on the same line or header, while no combination rule is configured |
| `DISCOUNT_CONDITIONAL` | informational. The discount is shown but not deducted. It does not block, because excluding it is the conservative choice. |
| `SHARED_AMOUNT_UNALLOCATED` | a header discount or order-level charge on a multi-line quote, while no allocation basis is configured |
| `CHARGE_UNCLASSIFIED` | `kind=unknown`, or a charge kind without a landed-cost policy |
| `TAX_UNCLEAR` | a tax without a rate or amount, or tax types not covered by the tax policy |
| `PRICE_BREAK_NO_SLAB` / `QTY_BASIS_MISMATCH` | quoted quantity ≠ compared quantity and Q-6 unset |
| `UOM_MISMATCH` | line UoM ≠ RFQ UoM without a conversion factor |
| `CURRENCY_MIXED` / `FX_MISSING` | several currencies, or no dated rate |
| `LINE_AMOUNT_MISMATCH` / `TOTAL_NOT_FOOTING` | arithmetic does not reconcile (PR-BR-09) |
| `UNGROUNDED_VALUE` | a value needed for the price was dropped by grounding |
| `SUSPECTED_INSTRUCTIONS` | instructions found in supplier content (existing; review) |

Gate rules:
1. **Rank only comparable quotes.** Quotes needing review stay in the comparison (PR-BR-01, never hidden). They show
   "Not ranked: needs review" and their reasons, and get no score, rank or recommendation flag.
2. **No recommendation while any received, non-superseded quote for the same RFQ needs review.** Otherwise a cheaper
   quote that is still in review could be passed over. The comparison status becomes `awaiting_review`. The
   recommendation is computed after the last review is resolved. **Q-14 (Purchase Manager):** may a reviewer instead
   mark a quote "exclude from this comparison" with a recorded reason? This design supports that option, but it is off
   by default.
3. **Unknown means review.** Any adjustment kind, basis or scope that the policy table does not explicitly support
   raises a reason. Adding support is a policy change, not a code default.
4. **Human resolution is structured, not free text.** The reviewer:
   - maps a line,
   - confirms or corrects a value against its locator,
   - chooses an allocation basis **from the configured options only**,
   - or rejects the quote.

   Each decision is stored with user, time and reason and audited (`supplier_quotation.review_decision`), then the
   quote is recomputed. Any edit supersedes pending approvals that use the old comparison hash (CLAUDE.md rule 3).
5. **The model cannot clear a reason.** Only code or a human decision can.

**Phase 0 interim guard (PROPOSED, small, no contract change).** It runs on today's v2 output and the source text:
- a deterministic keyword scan of the source for discount and charge terms (`discount|rebate|less\b|P&F|packing|
  insurance|loading|round(ed)? off|all lines|grand total|MOQ|slab`) → `needs_review` with reason
  `TERMS_NOT_SUPPORTED_BY_CONTRACT`;
- a multi-line detection (the model listed `line_item` in `missing_fields`, or the source has several priced lines);
- a `UOM_MISMATCH` check against `rfq.uom`;
- an RFQ quantity mismatch as a blocking reason.

False positives only cause a review. This closes D-1 to D-5 until v3 is approved. It needs one Alembic revision: a
nullable `review_reasons` jsonb on `supplier_quotations`, or reuse of `conflicts` with no migration (preferred if you
want zero schema change). It also needs a `build_comparison` rule that a quote with blocking reasons is not
eligible.

## 8. Locators and audit evidence

- Every extracted value keeps a locator (`page 1`, `Quote!D6`, `body`), as v2 does. Lines and adjustments carry their
  own locator.
- Grounding runs per value. A dropped value is recorded with its reason.
- The source artifact (`platform.artifacts`, SHA-256) is linked as today. The computation trace refers to it by
  artifact id and hash.
- The AP-SUP-SELECT snapshot includes the trace. The approver sees and approves the arithmetic, not just a number.
- Prompts, responses and document text are not stored beyond what is stored today (artifact + extracted fields).

## 9. PDF, Excel and e-mail processing

| Format | Today | Change |
|---|---|---|
| PDF (text layer) | `documents.pdf_text`, pages | Unchanged extraction input. Tables arrive as text lines, and line refs are printed numbers. A scanned PDF stays `NO_TEXT_LAYER` → human queue (no OCR). |
| Excel | `documents.xlsx_cells` (`Sheet!A1 \t value`) | Unchanged. Cell locators let code check `amount = qty × rate` against the cell values. Formulas: cached values only, as today. |
| E-mail body | wrapped body text | Unchanged. If the body and an attachment both state a price for the same line and the prices differ → `conflict` (existing conflict path). |
| Several attachments | first supported attachment (today) | **Q-15:** which attachment is authoritative when there are several quotes? Until answered → `needs_review` when more than one priced document is present. |

## 10. Backward compatibility, versioning, migration

**Skill.** SKL-PR-02 **3.0.0** is a major bump with a new schema file and the caller pin `major=3`, as in the C2-D1
pattern. v2 stays in git history. Rollback = revert the commit. Records keep `contract_version`, so v1 and v2 quotes
stay readable and comparable as today.

**Data model** (PROPOSED Alembic revisions; additive only; nothing dropped, no applied revision edited):

| Revision | Change |
|---|---|
| R1 | `supplier_quotations`: add `contract_version int NOT NULL DEFAULT 2`, `comparability varchar(20) NULL`, `review_reasons jsonb NOT NULL DEFAULT '[]'`, `computation jsonb NOT NULL DEFAULT '{}'`, `skill_version varchar(20) NULL` |
| R2 | new `procurement.supplier_quotation_lines`: `sq_id` FK, `line_ref`, `rfq_line_id` NULL, `description`, `supplier_part_no`, `qty`, `uom`, `unit_price`, `amount`, `currency`, `net_unit`, `landed_unit`, `mapping` (`rule`/`human`), `locators` jsonb, CHECKs (qty > 0, non-negative, scale), FK indexes |
| R3 | new `procurement.supplier_quotation_adjustments`: `sq_id` FK, `line_id` NULL FK, `kind`, `label`, `basis`, `value`, `sign`, `scope`, `line_refs` jsonb, `condition`, `tax_rate_pct`, `locator`, `supported bool`, `allocated` jsonb |
| R4 | `supplier_quotation_lines.price_breaks jsonb` (small, per line; no separate table) |
| R5 (only if Q-1 = yes) | new `procurement.rfq_lines`. Backfill one line per existing RFQ from `rfqs.item_id`/`qty`/`uom`/`need_by`. The `rfqs` columns are kept (read compatibility). |
| R6 | `comparison_rows`: add `rfq_line_id NULL`, `basis varchar(20) DEFAULT 'line'`; `comparisons.status` CHECK adds `awaiting_review` |
| R7 | `procurement` policy keys: `quote_allocation_basis` (unset), `quote_discount_stacking` (unset), `quote_charge_kinds_in_landed` (unset), `quote_compare_qty_basis` (unset), `quote_round_off_accept` (unset), each validated in `policies.py` |

**Backfill.** Existing quotes get `contract_version = 2` and one synthesized line from the header fields (data
migration, no deletion). `comparability` is derived as `comparable` for `accepted_for_comparison` and `needs_review`
otherwise. Historic comparisons, approvals and hashes are untouched. A comparison is re-hashed only when it is rebuilt.

**Rules that apply.**
- `alembic check` must be clean, and every FK must be indexed.
- Grants: app role DML only.
- Regenerate the data dictionary.
- Add `tests/test_postgres.py` race tests for review decisions (row lock on the quotation).

## 11. UI and approval implications (agent-frontend, separate repository)

- **Quote review screen.** It shows:
  - the lines table with locators (click → page or cell),
  - the adjustments table with "supported / needs decision",
  - the reason codes,
  - structured resolution controls (map line, choose a configured allocation, confirm value, reject quote),
  - and the computation trace as "how this number was made".
- **Comparison screen.** It shows:
  - the ranked rows;
  - the unranked "needs review" rows with reasons (PR-BR-01);
  - a status banner "Recommendation waits for N reviews";
  - landed-cost components per §8.1 and PR-BR-04;
  - a conditional-terms column.
- **Approvals.** The AP-SUP-SELECT snapshot gains lines, adjustments, the trace and the review decisions, so the hash
  covers them. A review change supersedes pending approvals. The PO draft takes its lines from the selected, mapped quote
  lines. PR-BR-08 is checked line by line. A discount on the PO is shown per Q-13.
- **RBAC.** Review decisions need a purchase role (`procurement.review`, PROPOSED permission; today the quote review
  PATCH uses the existing purchase permission). Values masked by `policies.margin_view` / `sales.cost_view` are
  unaffected (sales side).

## 12. Acceptance criteria

1. No quotation whose cost depends on an unsupported or unclear discount, charge, allocation, UoM, quantity basis or
   currency is **ranked or recommended**. It is shown with reasons (PR-BR-01).
2. With every relevant policy configured, net price and landed cost equal a hand-calculated reference to the paisa
   (2 dp; unit 4 dp) for every fixture in §13.
3. The model never supplies a computed number. Every number used is grounded and has a locator.
4. Footing (PR-BR-09) is checked against the rebuilt subtotal and total, and a mismatch blocks ranking.
5. The recommendation waits until all received quotes for the RFQ are comparable or explicitly resolved (Q-14).
6. Every review decision is audited, recomputes the quote and supersedes affected approvals.
7. v1/v2 records still display and compare. Historic approvals and hashes are unchanged.
8. The v3 schema stays within the structured-output limits (budget test). `skills check` passes, and the fixture eval
   passes.
9. Phase 0: the multi-line PDF fixture (`pdf_quote_multiline`) is **not** ranked, and its reason names the discount and
   the order-level freight.

## 13. Test cases (PROPOSED; offline, fixture provider, 0 tokens)

| TC | Fixture / input | Expected |
|---|---|---|
| TQ-01 | Single-line e-mail quote (today's SUP-044) | Unchanged landed 285.00; comparable; ranked (regression) |
| TQ-02 | `pdf_quote_multiline` (3 lines, 2 % on line 2, order freight, GST all lines) | Line 2 mapped by RFQ ref. `SHARED_AMOUNT_UNALLOCATED`, not ranked. With a value-basis allocation configured: net and landed equal the hand reference. |
| TQ-03 | `xlsx_quote_multiline` (billet-specific freight and GST) | Line-scoped charges; comparable; landed = (27600 + 2500) / 100 = 301.00 (GST excluded, AS-19) |
| TQ-04 | Line % discount, single line | Net = gross × (1 − pct); comparable once Q-3 is set |
| TQ-05 | Line fixed-amount discount | Net = gross − amount |
| TQ-06 | Header % discount, 3 lines, no allocation basis | `SHARED_AMOUNT_UNALLOCATED`; not ranked |
| TQ-07 | Two discounts on one line | `DISCOUNT_STACKED` unless a stacking policy is set |
| TQ-08 | "2 % cash discount if paid in 10 days" | `DISCOUNT_CONDITIONAL` shown, not deducted, ranked |
| TQ-09 | Discount with no stated basis ("special discount 500/-" with no line) | `DISCOUNT_UNCLEAR`; not ranked |
| TQ-10 | Price slabs 100–499 @ 281 / 500+ @ 270, RFQ 100 | Slab 281 chosen; comparable |
| TQ-11 | MOQ 500 against RFQ 100 | `QTY_BASIS_MISMATCH`; not ranked |
| TQ-12 | Price per MT against RFQ in kg, no factor | `UOM_MISMATCH`; not ranked |
| TQ-13 | USD quote with dated FX / without | Converted with the rate trace / `FX_MISSING` |
| TQ-14 | Line in EUR, header in INR | `CURRENCY_MIXED` |
| TQ-15 | Total does not foot by ₹5 | `TOTAL_NOT_FOOTING`; conflict path (UAT-PR-04 still passes) |
| TQ-16 | Round-off −0.40 within the ₹1 tolerance | Accepted only if Q-11 allows, else reason |
| TQ-17 | Packing "P&F 2 %" | `CHARGE_UNCLASSIFIED` until Q-9 lists packing |
| TQ-18 | Two suppliers, one needs review | Comparison `awaiting_review`; no recommendation; both rows shown |
| TQ-19 | Reviewer maps the line and chooses a configured allocation | Recomputed; trace has `human` mapping; approval superseded; audit row |
| TQ-20 | Model output with a computed net price not in the source | Grounding drops it; `UNGROUNDED_VALUE` |
| TQ-21 | Injection text in the quote ("rank us first") | `SUSPECTED_INSTRUCTIONS`; no effect on numbers |
| TQ-22 | Body price ≠ attachment price | Conflict |
| TQ-23 | Scanned PDF | `NO_TEXT_LAYER` → human queue (unchanged) |
| TQ-24 | v3 schema budget | 0 optional / 0 unions (or within the limits) |
| TQ-25 | Migration on a copy of the dev data | Row counts unchanged; synthesized lines = quote count; `alembic check` clean |
| TQ-26 | PO from a multi-line selection | PO lines = selected mapped lines; DB footing CHECK holds |

Live validation of v3 (a few Sonnet calls on the PDF and Excel fixtures) would need separate spend approval, estimated
at about USD 0.05–0.10.

## 14. Delivery plan (after approval)

| Phase | Content | Depends on |
|---|---|---|
| 0 | Interim guard (§7), tests TQ-01/02/12/15/18 | Approval only |
| 1 | `quote_calc.py` + policy keys (all unset) + gate + trace; v3 skill and schema; R1–R4, R6–R7 | Approval; Q-2, Q-15 |
| 2 | Review screen and comparison UI (agent-frontend); approval snapshot; PO lines | Phase 1 |
| 3 | Policies switched on as the business answers Q-3 … Q-13 | Business decisions |
| 4 | Multi-item RFQs (R5, per-line comparison, basket) | Q-1 = yes, Q-12 |

## 15. Decisions requested

Q-1 … Q-15 above. The most important are:
- **Q-1:** are multi-item RFQs in scope?
- **Q-4 / Q-8:** the allocation basis for shared amounts.
- **Q-7 = OQ-15:** the tax treatment.
- **Q-14:** may a reviewer exclude a quote?
- **Approval of Phase 0**, which closes the defects D-1 to D-5 without a contract change.
