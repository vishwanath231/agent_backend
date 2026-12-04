# Chapter 13: remaining live validation of the WF-04 delay step (PLAN, needs spend approval)

Status: **PROPOSED, not run.** Date: 04-Dec-2026. No paid call is made until you approve this plan separately.

## 1. The gap

The C2-R1 run R1-07 ran the unchanged Chapter 13 scenario (`tests/test_xwf01_scenario.py::test_chapter13_end_to_end`)
with live models. It completed the sales path and the procurement path up to the PO confirmation. It then hit the
temporary key's 10 rpm limit at the WF-04 delay mail (a gateway 429 and a rate limit, not a defect).

The model parts of the delay step were validated live, but **separately**:
- R1-05: delay-mail classification `eta_update` and ETA extraction `PO-2026-0412 / 2026-12-22 / not confirmed`;
- R1-08: the same ETA on both runtimes.

The deterministic downstream steps are tested offline, every run. They are:
- the delay record;
- PO status `delayed`;
- the sales `supply_delay` notification;
- duplicate-mail idempotency;
- the delay follow-up draft pending approval;
- the SKL-PR-08 delay pack.

**What has never run is the integrated chain with live models:** delay mail → live classification → live ETA
extraction → WF-04 → delay record and follow-up, inside the same scenario state.

This is recorded as an **integrated validation gap**, not as complete (`testing-status.md`, RTM PR-FR-24).

## 2. Options

| | Option A (recommended) | Option B |
|---|---|---|
| What | Run the full scenario. Model calls are served by the mock **until the delay mail is sent**; from then on the delay step's calls go live through the gateway. | Rerun the whole scenario live with a temporary key at a higher rpm |
| Live calls | Delay mail × 2 (the scenario delivers it twice to test idempotency): `procurement.classify_mail` + `procurement.extract_eta` per delivery that reaches the model, so **≤ 4 Haiku calls** | ~25–30 calls (Haiku + 4 Sonnet quote extractions) |
| Expected cost | **≈ USD 0.002–0.004** | ≈ USD 0.07 (C2-R1 R1-07 actuals + delay) |
| Proposed stop / ceiling | stop USD 0.02 / ceiling USD 0.05 | stop USD 0.15 / ceiling USD 0.25 |
| Proves | The live delay chain inside the real scenario state | Everything again |
| Code | Test-only: one new test in `tests/live/` that wraps the scenario's mail helper. When the delay mail is sent, it switches the test's `llm_mode` from mock to gateway. App code is unchanged. | None |

Option B adds little: the rest of Chapter 13 already passed live in R1-07.

## 3. Option A procedure

1. **Offline first, 0 tokens.**
   - Run the new test with `LLM_MODE=mock` and the live switch disabled. It must pass on both runtimes.
   - Run `tests/test_xwf01_scenario.py` unchanged.
2. **Key.**
   - Create a temporary key with `scripts/c2_keys.py create`: alias `c2-ch13-delay`, budget USD 0.05, Haiku only (`fast-model`), 10 rpm.
   - Store its file outside the repository, as before.
3. **Run.** Run `C2_STOP_USD=0.02 c2_run.sh tests/live/test_ch13_delay.py`, with synthetic data, the test DB and simulated mail only. The harness:
   - checks the ledger before each call;
   - stops on any security failure or unexpected spend.
4. **Assertions.** The scenario's own assertions at lines 178–216 must hold:
   - delay record created;
   - PO `delayed`;
   - `supply_delay` notification;
   - one delay for two deliveries;
   - delay follow-up `pending_approval`;
   - `procurement.extract_eta` and `delay_pack` executions under SKL-PR-08.

   Also check:
   - the live calls used `claude-haiku-5-5`;
   - all outbound mail is `<sim-…>`;
   - no execution other than the simulator.
5. **Reconcile.** Run `scripts/c2_reconcile.py` and join on `litellm_call_id`.
6. **Revoke** the key and verify that its status is revoked.
7. **Report.** Append the result to `testing-status.md` and close the gap in the RTM.

## 4. Approval requested

- Option A, with stop USD 0.02 and ceiling USD 0.05, on a temporary Haiku-only key.
- Permission to add the one test file in `tests/live/` (test-only).
