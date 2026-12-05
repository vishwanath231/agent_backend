# Supplier quotation enhancement: discounts, charges and multi-item quotations (DESIGN, not implemented)

Status:
- **Revision 2, 04-Dec-2026.**
- **Phase 0 (SQ-0) is implemented and approved**: §7.1. **v3 (Phases 1–4) is PROPOSED and needs separate approval.**
- Nothing of v3 is implemented: no SKL-PR-02 3.0.0, no line or adjustment tables, no allocation.

Owners of the business decisions:
- Purchase Manager;
- Finance Head, for tax, allocation and rounding.

The proposed answers in §4A are **proposals for their confirmation, not approved commercial requirements.**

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

**Phase 0 (SQ-0) closed D-1 to D-5 on 04-Dec-2026 without a contract change.** It was approved and implemented,
and failing regression tests were written first. See §7.1.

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

## 4A. Proposed business decisions: matrix for Purchase Manager and Finance Head confirmation

These answers were proposed by the reviewer on 04-Dec-2026. **They are proposals, not approved commercial policy.**

How the system behaves until an answer is confirmed:
- each policy switch stays unset, and the quote goes to review (§7);
- confirming an answer turns on the matching switch (`policies.py`, versioned, audited);
- the code never guesses a value.

| Q | Proposed answer | Owner | Policy switch (v3) | Until confirmed |
|---|---|---|---|---|
| Q-1 | Multi-line supplier **documents** first. Multi-item **RFQs** in a later phase (Phase 4). | Purchase Manager | — (scope) | One-item RFQs only |
| Q-2 | Item identity only by exact internal item code, or by a **verified** supplier-item mapping (`supplier_items`, maintained by master data). Ambiguous or unverified identity → review. | Purchase Manager, master-data owner | `quote_item_identity = exact_or_verified` | `LINE_UNMAPPED` → review |
| Q-3 | Explicit, unconditional line discounts are deducted **before tax**, subject to the approved tax rule (Q-7) and stacking rule. | Purchase Manager, Finance Head | `quote_line_discount = before_tax`; `quote_discount_stacking` (unset) | `DISCOUNT_UNSUPPORTED` / `DISCOUNT_STACKED` |
| Q-4 | Header discount allocated by **eligible net line value** (lines the discount covers, after their line discounts). | Finance Head | `quote_header_discount_basis = eligible_net_value` | `SHARED_CHARGE_UNALLOCATED` |
| Q-5 | Conditional discounts (cash, early payment, volume) shown separately, never deducted. If the **base price itself** depends on an unmet condition, ranking is blocked. | Finance Head | built in (no switch) | `DISCOUNT_CONDITIONAL` (blocking when the base price depends on it) |
| Q-6 | Compare at the **RFQ-required quantity**. | Purchase Manager | `quote_compare_qty_basis = rfq_qty` | `QTY_BASIS_MISMATCH` |
| Q-7 | Economic landed cost **excludes confirmed recoverable** taxes and **includes non-recoverable** taxes, per Finance policy. This answers OQ-15 and replaces AS-19's blanket exclusion only when confirmed. | Finance Head | `quote_tax_treatment` (per tax type: recoverable / non_recoverable) | AS-19 as today, plus `TAX_UNCLEAR` for tax types not listed |
| Q-8 | Shared freight uses an **explicitly approved, charge-specific** allocation basis (for example value, quantity or weight per charge kind). | Finance Head | `quote_charge_allocation = {freight: <basis>, packing: <basis>, …}` | `SHARED_CHARGE_UNALLOCATED` |
| Q-9 | Mandatory charges enter landed cost according to an **approved charge classification**. | Finance Head | `quote_charge_kinds = {kind: mandatory/optional/excluded}` | `CHARGE_UNCLASSIFIED` |
| Q-10 | UoM conversion only with **verified item-master conversion factors**. | Master-data owner | needs a conversion table (master data, not in scope of AG-04) | `UOM_MISMATCH` |
| Q-11 | Existing `Decimal` precision (amounts 2 dp, unit prices 4 dp, ROUND_HALF_UP) and the ₹1 footing tolerance stay **provisional** until Finance confirms them. | Finance Head | `footing_tolerance_inr` (exists); `quote_round_off_accept` (unset) | Provisional values used; stated round-off lines → review |
| Q-12 | Per-line comparison by default; a complete-basket comparison later (Phase 4). | Purchase Manager | `quote_basket_view` (off) | Per line |
| Q-13 | The PO shows gross price, discount and net price. | Purchase Manager | PO template (v3, Phase 2) | PO shows the net price as reviewed |
| Q-14 | Authorised exclusion from a comparison, with a mandatory reason and audit evidence. The quote stays visible as "excluded". | Purchase Manager | permission `procurement.exclude_quote` (PROPOSED) | No exclusion: the recommendation waits (SQ-0) |
| Q-15 | Explicit attachment authority. Ambiguous or conflicting priced documents → review. | Purchase Manager | `quote_attachment_authority` (e.g. `single_priced_document`) | Several priced documents → review |

Confirmation record: who, when, the policy version, and a link to this matrix row. A change later is a new policy version
(S-5 scheduled activation, as for other policies). Pending approvals derived under the old version are re-derived as
today.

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

These rules are matching, not commercial policy (proposed Q-2). They are applied in order, and the first unique match
wins:
1. `our_item_code` equals the RFQ line's `item_id`.
2. `supplier_part_no` equals a **verified** supplier part number in `supplier_items`. Verified means set by master data
   and audited, not learnt from previous quotes.
3. Otherwise there is no automatic mapping. The reason is `LINE_UNMAPPED`, or `LINE_AMBIGUOUS` when there is more than
   one candidate.

**Identity is validated for single-line documents too (revision 2).** A one-line quote is no longer mapped just because
it has one line: the supplier may have quoted a different grade or item. If neither rule 1 nor rule 2 matches, the
line goes to review. The reviewer's mapping decision can be stored as a verified supplier-item mapping only by the
master-data owner, never automatically.

**No fuzzy description matching is proposed.** A model or similarity guess would decide which price is compared, so a
human maps the line on the review screen. The decision is recorded and audited. Description similarity may be shown
as a *hint* in the UI only.

### 6.4 Deterministic computation (PROPOSED order; policy points marked)

All arithmetic uses `Decimal` (`core/money.py`):
- amounts are 2 dp and unit prices 4 dp, ROUND_HALF_UP, as today. These are provisional values (Q-11).
- No step uses a float, and no value comes from the model except the extracted, grounded source numbers.

**Revision 2 order.** Identity and the quantity/price basis are settled **before** any value is computed. Per mapped
line ℓ:

| Step | Computation | Policy point (unset → review) |
|---|---|---|
| 0 Grounding | Every number used below must be grounded in the source with a locator (`grounding.py`). An ungrounded value is dropped → `UNGROUNDED_VALUE`. | — |
| 1 Identity | §6.3; no mapping → stop for ℓ | Q-2 |
| 2 UoM | Continue only if `uom_ℓ = rfq_uom` or a verified conversion factor exists. Conversion is applied to qty and price before step 3. | Q-10 → `UOM_MISMATCH` |
| 3 Quantity basis | Compared quantity `q* = RFQ qty` (proposed Q-6). If the quote's quantity ≠ `q*` and no price applies at `q*` → `QTY_BASIS_MISMATCH`. | Q-6 |
| 4 Price at `q*` | If slabs exist for ℓ, select the slab containing `q*`; none → `PRICE_BREAK_NO_SLAB`. Otherwise use the line's unit price (MOQ above `q*` → `QTY_BASIS_MISMATCH`). | Q-6 |
| 5 Gross | `gross_ℓ = q* × price_ℓ` (2 dp). Check the stated `amount_ℓ` when the quote is for `q*`; a difference above the tolerance → `LINE_AMOUNT_MISMATCH`. | — |
| 6 Line discounts | Unconditional `percent` = `gross_ℓ × pct / 100`; `amount` = as stated; `per_unit` = value × `q*`. Deducted before tax (proposed Q-3). Several discounts on one line → `DISCOUNT_STACKED` until a stacking rule exists. | Q-3 |
| 7 Line charges | Line-scoped packing, loading or insurance per the charge classification | Q-9 |
| 8 Shared amounts | Header discounts are allocated by eligible net line value (proposed Q-4). Order-level charges are allocated by their charge-specific approved basis (Q-8). Allocation precision: §6.4.1. | Q-4, Q-8 |
| 9 FX | Dated rate (PR-BR-05) applied to every amount of the quote | missing → `FX_MISSING` |
| 10 Three figures | §6.4.2: net line value, invoice total, economic landed cost | Q-7 |
| 11 Footing | Rebuild the stated subtotal and total from the extracted components, compared within `footing_tolerance_inr`. A stated round-off is accepted only under Q-11. | PR-BR-09, Q-11 |

#### 6.4.1 Allocation precision and rounding residuals (PROPOSED, for Finance confirmation under Q-11)

The steps below are arithmetic that make the allocated parts add up exactly to the stated amount. **The basis itself
(value, quantity, weight) is never chosen by code**: it comes from Q-4 / Q-8.

1. Compute each line's share `s_ℓ = A × b_ℓ / Σb` exactly in `Decimal`. A is the stated shared amount and b is the
   approved basis value of eligible lines.
2. Round each share to the paisa (2 dp, ROUND_HALF_UP).
3. Residual `r = A − Σ round(s_ℓ)`. It is at most ±0.01 × (number of lines − 1). Assign it to the line with the
   **largest basis value** (ties: the lowest line reference), so that `Σ allocated = A` exactly.
4. The trace records: A, the basis per line, the unrounded share, the rounded share, the residual, and the line that
   received it.
5. A residual larger than the number of lines × 0.01 is impossible by construction. If it happens it is a defect →
   `ALLOCATION_ERROR` (review), never silently absorbed.

Per-unit figures are derived **after** allocation (`landed_unit = landed_line / q*`, 4 dp). They are never allocated
directly, so line totals stay exact.

#### 6.4.2 Tax treatment, invoice total and economic landed cost are three different figures

| Figure | Definition | Used for |
|---|---|---|
| Net line value | gross − line discounts − allocated header discounts (before tax, charges excluded) | PO line net price (Q-13 also shows gross and discount) |
| **Invoice total** | net values + all charges + **all** taxes, as the supplier will invoice. Must foot to the stated total (PR-BR-09). | Footing; payment, cash-flow and approval amount (`amount` on AP-SUP-SELECT / AP-PO-ISSUE as today) |
| **Economic landed cost** | net value + mandatory charges (Q-9) + **non-recoverable** taxes only (proposed Q-7); recoverable taxes excluded | Comparison and ranking (PR-BR-04 "per policy"); price score |

Every figure keeps its components (PR-BR-04 "show components"). The comparison row shows the economic landed cost and
the invoice total side by side. Until Q-7 is confirmed, AS-19 applies as today (all GST excluded). Any tax type not
covered raises `TAX_UNCLEAR`.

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

### 7.1 Phase 0 (SQ-0): implemented 04-Dec-2026

`app/agents/procurement/quote_guard.py` (guard `SQ0/1`). Reasons are stored in the existing `supplier_quotations.conflicts`
(no migration), as `{code, blocking, guard, fingerprint, field, values, note, locator[, resolved]}`.

| Code | Detects (deterministic) |
|---|---|
| `DISCOUNT_UNSUPPORTED` | "discount", "rebate"; abbreviations "disc. n %", "trade/cash/special/spl/addl/volume/qty disc"; "less n %". Zero forms are ignored ("Discount: Nil", "0 %", "no discount"). |
| `SHARED_CHARGE_UNALLOCATED` | Multi-line document (≥ 2 priced lines, or the model reported `line_item` missing) with a charge that says "all lines / whole order / lump sum / overall…" or does not name the RFQ item's distinctive word |
| `CHARGE_UNCLASSIFIED` | A charge (freight, transport, packing, P&F, forwarding, insurance, loading, handling, "… charges") that is a percentage, unquantified ("extra", "at actuals", "to pay"), not captured in the extracted values, or more than one non-freight kind (the v2 contract has one `other_charges`). "Included / Nil / free" are ignored. |
| `UOM_MISMATCH` | Extracted UoM ≠ RFQ UoM after normalisation (kg/kgs, MT/tonne, nos/pcs…), or a price "per <unit>" in another unit |
| `QTY_BASIS_MISMATCH` | Quoted qty ≠ RFQ qty; MOQ, minimum order, slabs, "and above", "or more", ranges such as "100-499 kg" |
| `MULTI_LINE_DOCUMENT` | Informational, not blocking: the comparison row is flagged `multi_line_document` |

Enforcement points:
- extraction (`PRC.EXTRACT_QUOTE`);
- every comparison build and recompute, which revalidates **all** quotes, including those accepted before SQ-0;
- the review PATCH (guard reasons survive a review, and a reason is cleared only by an explicit `resolve` with a note,
  audited as `supplier_quotation.review_resolved`);
- the selection API (`QUOTE_NEEDS_REVIEW`);
- the AP-SUP-SELECT and AP-PO-ISSUE approve decisions (`approvals.before_approve` hooks);
- `PRC.DRAFT_PO`.

A selected quote is frozen (`QUOTE_FROZEN`) against review edits.

Effects on the comparison:
- A quote that needs review stays visible (PR-BR-01) but gets no score, no rank and no recommendation flag.
- It does not set the price benchmark.
- The recommendation is withheld while any quote of the RFQ needs review.

Historical comparison hashes and approval snapshots are unchanged: the payload format is not altered, and only rebuilt
comparisons carry the new row data.

**Known limitations of keyword detection.** False positives only cost a review; false negatives are the residual risk.
- Terms not in the vocabulary, other languages, or terms only in images (scanned PDFs already go to review) are not
  seen.
- "Discount already included in the price" is still flagged (false positive): the reviewer resolves it with a reason.
- A charge line that names the item in an unexpected way may be judged shared (false positive) or, rarely, specific.
- Distinctive item words are derived from the item master text. An item described only by generic words on every
  line makes every charge "shared" (fail-safe).
- Price-unit detection needs a number before "per <unit>" or "/<unit>".
- Excel rows are rebuilt from cell order. Merged cells or values in unusual columns may hide a line.
- The guard cannot tell which of several discounts applies to the RFQ line: it flags all of them.

These limits are why v3 moves the terms into the extraction contract (§6), with the guard kept as a safety net.

### 7.1a SQ0/2: resolution only with corrected commercial evidence (implemented 05-Dec-2026, owner-approved)

The acceptance review found that a reason could be cleared with a written note only (KL-01), that editing the extracted
quantity or unit made a field-based reason disappear, and that a resolved quotation's values could be changed afterwards.
SQ0/2 (`quote_guard.py`, `PATCH /procurement/supplier-quotations/{id}`):

| Rule | Behaviour | Refusal code |
|---|---|---|
| Evidence required | `resolve` needs `evidence` (pdf with text layer, xlsx, txt or eml, ≤ 10 MB), stored as artifact `sq_review_evidence` (procurement.read only) | `EVIDENCE_REQUIRED`, `EVIDENCE_TYPE`, `EVIDENCE_UNREADABLE` |
| New evidence | not the quotation's own source document or text | `EVIDENCE_IS_SOURCE` |
| Corrections per code | discount: net unit price; UoM: unit = RFQ unit + price; quantity: qty = RFQ qty + price; charge: the charge amount | `CORRECTION_REQUIRED`, `CORRECTION_NOT_RFQ_BASIS` |
| Grounded | each corrected number of the reason in the evidence (other corrections in the evidence or the source); the unit word in the evidence | `EVIDENCE_MISMATCH` |
| Reason | note of at least 5 characters (also for every plain correction) | `REASON_REQUIRED` |
| Sticky reasons | a blocking reason raised once stays (`carried`) until resolved; only a new supplier quotation starts afresh | — |
| Bound resolution | `values_hash` over unit price, qty, unit, currency, freight, other charges, tax, total; a later change voids it (`void_resolutions`, audit `supplier_quotation.resolution_voided`); note-only resolutions from SQ0/1 are void | — |
| Approval integrity | the AP-SUP-SELECT package lists the resolutions (who, when, evidence, corrected values); approval hooks and PO draft re-check | `QUOTE_NEEDS_REVIEW` |

The review screen (UI-PR-07) shows the reasons, resolutions and voided resolutions, and offers "Resolve with evidence".
Authorised exclusion (Q-14) is not available: no approved policy.

### 7.2 Commercial corrections supersede affected approvals (revision 2)

Approvals stay bound to artifact id, version and hash (CLAUDE.md rule 3). In v3, any commercial correction that changes
a value used by a pending approval supersedes that approval. Commercial corrections are:
- a reviewer's value correction;
- a line mapping;
- an allocation choice;
- a resolution;
- an exclusion;
- a policy-version change that alters a computed figure.

The effect:
- The quote's computation trace gets a new version, and the comparison is rebuilt (new content hash).
- A pending AP-SUP-SELECT on the old hash becomes `superseded`, with the reason and a link to the correction.
- A pending AP-PO-ISSUE on a PO drafted from that quote is superseded, and the PO draft is regenerated.

Phase 0 already prevents the unsafe cases by freezing the selected quote and by revalidating at both approval decisions.
v3 adds automatic supersession so a correction need not wait for a rejection.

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
pattern. v2 stays in git history. Rollback = revert the commit.

**Historical provenance (revision 2).** Each quotation keeps, permanently:
- `contract_version` (1, 2 or 3);
- `skill_version` (e.g. `SKL-PR-02@2.0.0`), already recorded per model step in `agent_runs.skills`;
- the guard version (`SQ0/1`) of its review reasons;
- the formula id (`quote_calc/1`) and the policy versions of its computation trace.

A record is never rewritten to a newer contract. Re-extraction under v3 creates a **new** quotation that supersedes the
old one (the existing "revised quotation" path), so the old record, its approvals and its audit trail stay as they were.

**Legacy revalidation before ranking.** v1/v2 quotes are not computed by `quote_calc`. Before any new ranking they pass
the SQ-0 guard (in force today), using the identity and UoM checks that v2 data allows. A legacy quote with unresolved
reasons is shown and not ranked, exactly as in Phase 0.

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
| 0 | Interim guard (§7.1). **Done 04-Dec-2026 (SQ-0)**, 26 regression tests | — |
| 1 | `quote_calc.py` + policy keys (all unset) + gate + trace; v3 skill and schema; R1–R4, R6–R7 | Approval; Q-2, Q-15 |
| 2 | Review screen and comparison UI (agent-frontend); approval snapshot; PO lines | Phase 1 |
| 3 | Policies switched on as the business answers Q-3 … Q-13 | Business decisions |
| 4 | Multi-item RFQs (R5, per-line comparison, basket) | Q-1 = yes, Q-12 |

## 15. Decisions requested

- Confirmation, or correction, of each proposed answer in §4A by the named owner (Purchase Manager, Finance Head,
  master-data owner).
- Separate approval of v3 Phases 1–4 (§14). The design is ready; nothing of v3 will be implemented before that
  approval.

## 16. Revision log

| Rev | Date | Change |
|---|---|---|
| 1 | 04-Dec-2026 | First design (gap analysis, contracts, gate, migration, tests) |
| 2 | 04-Dec-2026 | Phase 0 implemented (§7.1). Added: the proposed decision matrix (§4A); item identity validated for single-line documents (§6.3); identity, UoM and quantity/price-break basis settled before gross (§6.4); allocation precision and residuals (§6.4.1); invoice total vs economic landed cost vs tax (§6.4.2); supersession of approvals by commercial corrections (§7.2); historical provenance and legacy revalidation (§10) |
