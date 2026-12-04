# LangChain + LiteLLM implementation: closure report

Date: 04-Dec-2026. Stage closed on your acceptance of C2-D1 / C2-R1. **No further framework changes** without a
demonstrated technical defect or a business requirement.

## 1. What is accepted and closed

| # | Item | State | Evidence |
|---|---|---|---|
| A-1 | `QuoteExtractionLLM` (model-facing: 14 fields + locators, all required, `""` = not stated, 0 optional / 0 union parameters). `to_canonical()` is deterministic and maps to the unchanged `QuoteExtraction` (45 optional / 28 union, code-side only). | **Accepted** | `app/agents/procurement/extraction.py`; `tests/test_quote_schema.py` (lossless round trip) |
| A-2 | SKL-PR-02 **2.0.0** (major bump, caller `major=2`, schema `quote-extraction-llm.schema.json`) | **Accepted** | `skills/supplier-quote-extraction/SKILL.md`; `skills check` 0 errors |
| A-3 | Native structured output kept: `ProviderStrategy(schema, strict=True)` on LangChain, `output_format` on the SDK path. No "JSON in text" fallback. | **Retained** | `lc_runtime.py`, `llm.py` |
| A-4 | SDK rollback kept: `LLM_RUNTIME=sdk` | **Retained** | full suite on both runtimes (below) |
| A-5 | Mandatory schema-complexity regression tests: every runtime skill's `output_model` stays within ≤ 24 optional / ≤ 16 union parameters; v2 = (0, 0) pinned | **Retained, mandatory** | `tests/test_quote_schema.py` (10 tests) |
| A-6 | Gateway (LiteLLM 1.112.1, loopback, Haiku 5.5 + Sonnet 5.5 only), guardrails ADR-024, attribution tags, budgets and limits | **Closed** (live-verified in C2 and C2-R1) | `c2-live-validation-report.md`, `c2r1-revalidation-report.md` |

Last full offline runs (04-Dec-2026, PostgreSQL test DB, mock LLM, 0 tokens):
- LangChain runtime: **362 passed, 16 skipped**, in 14 min 53 s;
- SDK runtime: **362 passed, 24 skipped**, in 12 min 54 s.

The skips are the gateway-harness and live tests, which need their environment switches.

Live spend over the whole stage:
- C2: USD 0.061;
- C2-R1: USD 0.125;
- all temporary keys revoked.

## 2. Multi-line extraction instruction and its coverage

**Instruction** (SKL-PR-02 2.0.0, "Instructions"):

> If the document quotes several lines, take the values of the line for the item this quotation answers (the RFQ
> item named in the content). Do not add values from other lines together; if that line cannot be identified, leave
> the line values empty and add `line_item` to `missing_fields`.

**What it guarantees:**
- The quote's unit price, qty and line-specific values come from the RFQ item's line only.
- Order-level amounts (freight "all lines", GST "all lines", grand total) are **not** attributed to the item.

**What it does not do:** capture discounts, other lines or order-level charges. That is a contract limit, see §5 R-1/R-2.

| Coverage | Test | Result |
|---|---|---|
| Offline, every run | `tests/test_quote_schema.py::test_multiline_pdf_and_excel_fixtures_parse_with_locators`: fixtures `pdf_quote_multiline()` (billet = line 2 of 3; discount line; order-level freight, GST, grand total 61,614.00) and `xlsx_quote_multiline()` (billet = row 6; item-specific freight 2,500, GST 5,418, total 35,518) parse into the v2 schema with locators | pass |
| Live, C2-R1 R1-02 (PDF) | Sonnet 5.5 | pass: 100 kg, 281.00 INR, 9 days, 30 days credit, valid 2026-12-20. Grand total, order freight and GST **not** taken. Other lines' rates not taken. |
| Live, C2-R1 R1-03 (Excel) | Sonnet 5.5 | pass: 100 / 276 / freight 2,500 / GST 5,418 / total 35,518 / 10 days / 45 days credit / 2027-01-05 / spec `partial`; locators `Quote!D6`, `Quote!B10` |

## 3. Chapter 13: integrated validation gap (recorded, not complete)

The Chapter 13 scenario ran live in R1-07 up to the PO confirmation. The final WF-04 delay step did not run inside the
live scenario: the temporary key's 10 rpm limit stopped it. Its model calls passed separately:
- R1-05: classification and ETA;
- R1-08: ETA on both runtimes.

Its deterministic steps pass offline every run.

**Status: integrated validation gap.** The gap is recorded in `testing-status.md` and the RTM (PR-FR-24). The plan to
close it is `chapter13-delay-revalidation-plan.md`: Option A, at most 4 Haiku calls, about USD 0.003, stop USD 0.02. It
needs separate spend approval.

## 4. Updated production-readiness matrix (04-Dec-2026)

| Area | Status | Condition to move up |
|---|---|---|
| Gateway: aliases, keys, limits, budgets, guardrails, accounting | **Ready** | — |
| LangChain runtime with SDK rollback | **Ready** | — |
| Structured-output schemas (all skills within limits) | **Ready** (regression test mandatory) | — |
| AG-02 classification, enquiry extraction, reply intent | **Ready for supervised pilot** | Pilot profile (environment plan §6) |
| AG-04 single-item supplier quotes (e-mail, PDF, Excel) | **Ready for supervised pilot** | Same |
| AG-04 quotes with discounts, several lines or shared charges | **Not ready: unsafe to rank** (design D-1 … D-5) | Phase 0 guard (approval), then design phases 1–3 and business decisions Q-1 … Q-15 |
| AG-04 delay chain (WF-04) with live models | **Model parts verified; integrated gap open** | Chapter 13 Option A run |
| Model-call attribution per call | **Per step today; per call by tags** | Attribution design, Option A |
| Running API on :8000 | **Live Outlook polling + real send enabled** | Environment plan §2 (your approval and restart) |
| Live pilot | **Not started** | S-1, S-2, pilot checklist, separate database |
| AG-00 master agent | **Design only; blocked** | BRD (A-AG00-1) |
| Unsupervised production | **No** | All of the above, plus a pilot period with monitoring |

## 5. Open decisions, risks and blockers

### Decisions requested

| Id | Decision | Document |
|---|---|---|
| S-1 | Apply the four `.env` changes; you restart the API | `environment-safety-plan.md` |
| S-2 | A separate database for any live pilot | same |
| S-3 | Let APR-2026-0301 expire on 10-Dec-2026 via JOB-05 as designed | same |
| C13 | Chapter 13 Option A (stop USD 0.02, ceiling USD 0.05, Haiku-only temporary key) | `chapter13-delay-revalidation-plan.md` |
| SQ-0 | Phase 0 interim fail-safe guard for supplier quotes (no contract change) | `supplier-quotation-enhancement-design.md` §7 |
| SQ-Q1 … Q15 | Business rules: multi-item RFQs, line mapping, discounts, allocation, tax (OQ-15), UoM, rounding, comparison basis, review exclusion, several attachments | same §4 and §15 |
| MA-1 | Model-call attribution Option A: tags plus one nullable `agent_runs.step_id` column | `model-call-attribution-design.md` |

### Risks

| Id | Risk | Status |
|---|---|---|
| R-1 | Discounts and multi-item quotes are not in the contract | Design submitted. Until it is implemented: **D-2**, a discount is ignored silently. |
| R-2 | Order-level charges on multi-line quotes | **Corrected:** the C2-R1 report said such quotes go to review. Reading `capabilities.py:424` shows they are `accepted_for_comparison` with the charge missing, so landed cost is understated and the quote is ranked (**D-1**). Phase 0 closes this. |
| R-2b | Quote UoM never checked against the RFQ (**D-3**); a quantity basis mismatch does not block ranking (**D-4**) | Phase 0 closes this |
| R-3 | Running API: real mailbox polling and real sending | Plan ready (S-1) |
| R-4 | Multi-round step attribution | Design ready (MA-1) |
| R-5 | First-use schema compile latency | Mitigated by the mandatory schema test |
| R-6 | APR-2026-0301 expires automatically on 10-Dec-2026 | Decision S-3 |

### Blockers

- **AG-00:** the BRD is missing (A-AG00-1). AG-00 stays at design. There will be no implementation, LangGraph
  orchestration, LangSmith or conversation memory.
- **Live ERP:** DP-02 / OQ-03 / OQ-08 (unchanged).

### Correction to the C2-R1 report

§8 called PID 5108 the "reloader". The API runs without `--reload`. The two PIDs are the venv launcher and the
interpreter, as is usual for a Windows venv. A `.env` change therefore needs a manual restart.
