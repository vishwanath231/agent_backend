# Completion report: S-1…S-3, SQ-0, C13, MA-1, v3 design revision (04-Dec-2026)

Scope: the approvals of 04-Dec-2026 (A–G).
- Nothing was pushed, merged into a shared branch or deployed.
- No v3 or AG-00 code was written.
- The only paid calls were the approved C13 calls.

## 1. Environment safety (S-1, S-2, S-3)

| Step | Result |
|---|---|
| `.env` change | **Applied.** `MAIL_MODE=simulator`, `ALLOW_EXTERNAL_SEND=false`, `OUTLOOK_ENABLED=false`, `LLM_MODE=mock`. A diff against the backup shows exactly these 4 lines changed and no key added or removed. Credentials, the Outlook settings and the Outlook connection row are untouched. |
| Process-environment overrides | **None.** No such variable in the Windows user or machine environment, the shell profiles, the VS Code terminal settings or this shell. The API's parent is a VS Code Git Bash terminal. |
| Active tasks before the restart | **None in flight**: 19 completed, 1 completed_with_gaps, 1 waiting_approval (TSK-2026-0000015, untouched) |
| Baseline (read-only) | tasks 21; approvals 1; audit_log 77 (ids 1–77); executions 0; agent_runs 3; mail_messages 2. APR-2026-0301 is pending (row_version 1, artifact_hash `8076f023…6002`, expires 10-Dec-2026 14:15 IST). QUO-2026-0142 is pending_approval (version 1, row_version 2, same content hash). |
| Merge + migration | Done by the user: `feat/langchain-guardrails` fast-forwarded to `f817500`; development database at `0017_agent_run_step_id` (head) |
| Restart | Done by the user: new API process started 04-Dec-2026 22:50:59 IST (PIDs 33108/29164) |
| V-1 health | `/healthz` 200 ok; `/readyz` 200 ready (database at head) |
| V-2 system/info | `mail_mode: simulator`, `llm_mode: mock`, `llm_provider: fixture`, `erp_mode: fixture`, `emergency_stop: false` |
| V-3 llm/gateway | 200, `mode: mock`, nothing in flight |
| V-4 JOB-01 | `ok`, **"outlook not enabled"**: the real mailbox is no longer polled (first run after the restart, 22:51 IST) |
| V-5 counts | tasks 21, approvals 1, executions 0, agent_runs 3, mail 2. Unchanged; nothing deleted. audit_log 77 → 79: the two new rows are only `auth.login` for the operator and auditor sessions used for these checks. |
| V-6 protected items | TSK-2026-0000015 `waiting_approval` (rv 1); APR-2026-0301 `pending` (rv 1, hash `8076f023…6002`); QUO-2026-0142 `pending_approval` (rv 2, same hash). Identical to the baseline. |
| V-7 audit chain | `/audit/verify`: intact, no bad id |
| V-8 gateway spend | ag02-sales and ag04-procurement: total spend 0.0, 0 calls today, 0 since the restart |

**Result: real mailbox polling, real external sending and paid model calls are all disabled on the running API.** Tasks, approvals and audit history are preserved.

- **S-2** (separate pilot database, pilot mailbox, restricted keys, sending disabled at first) is recorded as a
  standing condition.
- **S-3:** APR-2026-0301 is left to expire through JOB-05. It was not approved, sent, cancelled, extended or edited.

## 2. SQ-0: defect reproduction, fixes and regression results

**Failing tests first.** `tests/test_sq0_guard.py` has 26 tests. Against the unchanged code, 19 failed and 7 passed
(the normal-quotation cases):
- D-2 discount (incl. "Less: 3% trade disc.", "Disc. 2.5%", "Cash discount 1%", "Rebate") → `accepted_for_comparison`,
  scored 94.73
- D-1 multi-line PDF with "Freight (all lines)" and a discount (recorded C2-R1 R1-02 extraction) → accepted, ranked
- D-3 price per MT and qty 0.1 MT against an RFQ in kg → accepted
- D-4 qty 500 / MOQ / price slabs against an RFQ of 100 → accepted (only a soft note)
- D-5 two non-freight charges, "P&F: 2%", "Loading charges: 400", "Freight: extra at actuals" → accepted
- a legacy accepted quote is not revalidated; its selection is accepted (HTTP 200); its approval and PO draft proceed

**Fix:** `app/agents/procurement/quote_guard.py` (deterministic, no model). Reason codes:
- blocking: `DISCOUNT_UNSUPPORTED`, `SHARED_CHARGE_UNALLOCATED`, `CHARGE_UNCLASSIFIED`, `UOM_MISMATCH`,
  `QTY_BASIS_MISMATCH`;
- informational: `MULTI_LINE_DOCUMENT`.

They are stored in the existing `conflicts` list, so no migration was needed.

Enforcement points:
- extraction;
- every comparison build and recompute, which revalidates all quotes, including legacy ones;
- the review PATCH: guard reasons survive the review, and are cleared only by an explicit `resolve` with a note,
  audited as `supplier_quotation.review_resolved`;
- the selection API;
- the AP-SUP-SELECT and AP-PO-ISSUE approve decisions, through the new `approvals.before_approve` hook;
- `PRC.DRAFT_PO`.

A selected quote is frozen against review edits (`QUOTE_FROZEN`).

Effects on the comparison:
- A quote that needs review is shown but not scored or ranked, and it never sets the price benchmark.
- The recommendation is withheld while any quote of the RFQ needs review.
- The payload format is unchanged, so historical comparison hashes and approval snapshots still verify.

No commercial formula was added: the guard never applies a discount, allocates a charge or converts a unit.

**After the fix:**

| Suite | Result |
|---|---|
| `tests/test_sq0_guard.py` | **26 passed** |
| Full backend, LangChain runtime | **388 passed, 0 failed**, 75 skipped (the gateway-harness and paid live tests, which need their switches; run separately below) |
| Full backend, SDK runtime | **388 passed, 0 failed**, 75 skipped (clean rerun) |
| Gateway harness (real LiteLLM, mock upstream, 0 tokens), LangChain / SDK | **48 passed, 2 skipped** each (the 2 skips are live smoke) |
| `alembic check` (test DB at 0017) | no new operations |
| `skills check` | 18 skills, 0 errors |
| ruff | clean |
| Frontend (agent-frontend, unchanged) | lint and typecheck clean; vitest 100/100; Playwright mock 112 passed, 15 skipped, 1 failed. The failure (`a11y` UI-PR-09 comparison page) passed in 6 of 6 reruns: a known flake. `build` was not run, so the `dist/` of a running frontend was not overwritten. |

**Run incidents** (my process, not product defects):
- A targeted run had 7 errors "database at 0016, app needs 0017", because I added the migration file while it ran.
- The first SDK full run had 2 failures and 6 errors in `tests/database`: a deadlock with an `alembic check` I ran
  against the test database at the same time.

Both are resolved by the clean runs above: `tests/database` rerun alone passed 51/51, and the clean full SDK rerun
passed 388/388.

## 3. Previously accepted quotations: impact assessment

| Where | Result |
|---|---|
| Development database (`manufacturing_agents`), read-only assessment (READ ONLY transaction) | **0 supplier quotations** exist, so no accepted quote is affected and nothing needs revalidation today |
| C2 / C2-R1 live extractions | They ran in the test database, which is emptied per test. On their recorded outputs: R1-02 (multi-line PDF) **would now be blocked** (discount + shared freight); R1-03 (multi-line Excel, billet-specific charges) passes and is flagged `multi_line_document`. |
| Chapter 13 fixtures (SUP-011 PDF, SUP-044 e-mail, SUP-019 Excel) | Unaffected: the scenario's scores (93.81 / 63.73 / 80.00) and the recommendation are unchanged on both runtimes |
| Mechanism for future legacy quotes | Every comparison build revalidates (audited `supplier_quotation.revalidated`, human queue). Selection, approval and PO draft re-check. Covered by tests. |

## 4. Chapter 13: integrated live validation (C13, Option A)

| Item | Result |
|---|---|
| Offline first | Full suite and harness (above). C13 rehearsal against the harness gateway with replayed fixture answers: **passed, exactly 4 gateway calls**, 0 tokens |
| Live run | `tests/live/test_c13_delay.py`, runner with only the temporary key, LangChain runtime. Before the delay mail, everything ran on the mock model (10 fixture runs). The two deliveries of the delay mail went live. **Passed.** |
| WF-04 integration (the scenario's own assertions) | One delay record for the PO, slip 5 days, severity high. PO status `delayed`. Sales `supply_delay` notification. The **second delivery created no second delay**. The supplier follow-up is a draft `pending_approval` in the PO thread and was not sent before approval; after approval it went once through the simulator. **SKL-PR-08** executions `procurement.extract_eta` and `delay_pack` are present, and all skill executions are ok. |
| Model calls | **4 live calls**, all `claude-haiku-5-5` (`fast-model`), all ok: `procurement.classify_mail` ×2 (1,935 in / 87 out each) and `procurement.extract_eta` ×2 (2,184 / 58 each). Every other run was a fixture. Hard cap of 4 not reached. No retries, fallback or escalation. |
| Safety | All outbound mail went through the simulator (`<sim-…>`); all executions in simulator mode; synthetic data; test database |

## 5. Actual token consumption and expenditure

| | Value |
|---|---|
| Tokens (gateway spend log) | **8,238 input + 290 output** (4 calls) |
| Spend, gateway | **USD 0.000969** |
| Spend, app ledger (recorded) | **USD 0.000969**; conservative table estimate USD 0.000968 |
| Against the controls | expected USD 0.003; stop USD 0.02; ceiling USD 0.05; at most 4 calls. **All respected.** |
| Reconciliation, by call id (C2 mode) | 4/4 matched; no token or cost mismatch; no gateway-billed call unknown to the app; no prompt or response in the spend log |
| Reconciliation, by step (MA-1) | 4 steps × 1 call (seq 1, att 0, `rt:langchain`, each with its own task); **0 orphaned calls, 0 app rows without a call, 0 mismatches** |

## 6. Temporary key revocation

Key `c13-delay`:
- Haiku only (`fast-model`), max budget USD 0.05, 10 rpm, 1 parallel request, 24 h expiry;
- created with the master key in a separate process, its value written only to a scratch file and never printed.

**Revoked:** the gateway answered `200, deleted 1`, the revoked key now gets **HTTP 401**, and the scratch key file was
deleted.

## 7. Model-call attribution (MA-1)

Implemented as approved (Option A); details in `../architecture/model-call-attribution-design.md` §7.

| Part | Implementation |
|---|---|
| Tags | `step:<uuid>`, `seq:<call number>`, `att:<retry attempt>`, `rt:<runtime>` on every gateway attempt, on both runtimes |
| Column | `agent_runtime.agent_runs.step_id varchar(36) NULL`, indexed. Migration **`0017_agent_run_step_id`**, additive, no backfill. `correlation_id` is unchanged. |
| Log line | Logger `app.llm.calls`, one line per attempt with ids, counts, cost, latency and status, and no content |
| Reconciliation | `scripts/export_attribution.py` (read-only export) and `../litellm-gateway/scripts/c2_reconcile.py --steps` |

Verified on the harness (both runtimes):
- multiple tool rounds;
- retries;
- fallback;
- escalation;
- 4 concurrent tasks;
- a failed request;
- a guardrail block;
- an orphaned billed call (the process interrupted before the app row was written);
- log lines with no content.

Verified live in C13 (§5).

Tables, dependencies and services: none new.

## 8. Supplier quotation v3: revised design

`../architecture/supplier-quotation-enhancement-design.md`, **revision 2.** v3 is not implemented. It adds:
- §4A, the decision matrix;
- §6.3, item identity validated also for single-line documents;
- §6.4, identity, UoM and quantity/price-break basis settled before gross value;
- §6.4.1, allocation precision and rounding residual;
- §6.4.2, invoice total vs tax treatment vs economic landed cost;
- §7.1, Phase 0 as built and the limitations of keyword detection;
- §7.2, supersession of approvals by commercial corrections;
- §10, historical provenance and legacy revalidation.

## 9. Business policy decisions still needing confirmation

All of Q-1 … Q-15 (design §4A). They are proposed answers, **not approved policy**:

| Owner | Questions |
|---|---|
| Purchase Manager | Q-1 scope, Q-2 identity, Q-6 quantity basis, Q-12 comparison, Q-13 PO display, Q-14 exclusion, Q-15 attachments |
| Finance Head | Q-3 line discounts before tax, Q-4 header-discount allocation, Q-5 conditional discounts, Q-7 = OQ-15 tax treatment, Q-8 freight allocation, Q-9 charge classification, Q-11 precision and tolerance |
| Master-data owner | Q-2 verified supplier-item mapping, Q-10 UoM conversion factors |

## 10. Production-readiness matrix (updated)

| Area | Status |
|---|---|
| Gateway, LangChain runtime + SDK rollback, schemas | **Ready** (unchanged) |
| AG-02 extraction, classification, intent | **Ready for supervised pilot** |
| AG-04 single-item quotes | **Ready for supervised pilot** |
| AG-04 quotes with discounts, several lines, shared or unclassified charges, other UoM or quantity basis | **Safe: held for review, never ranked** (SQ-0). **Not computed** until v3 is approved and the business answers are confirmed. |
| AG-04 WF-04 delay chain with live models | **Verified end to end** (C13) |
| Model-call attribution per call | **Ready** (MA-1, verified live and on the harness) |
| Running API on :8000 | **Safe and verified** (V-1…V-8): simulator mail, no mailbox polling, no external send, mock models; running SQ-0 + MA-1 code |
| Live pilot | Not started. S-2 conditions apply. |
| AG-00 | Design only; blocked on its BRD |
| Unsupervised production | No |

## 11. Changes, commits, migration, rollback, deviations, risks

**Commits (local only; not pushed).**

| Repository | Branch | Commit | Content |
|---|---|---|---|
| agent-backend | `feat/langchain-guardrails` | `dbbe1e5` | SQ-0, MA-1, C13 test, docs |
| agent-backend | same | `f817500` | this report, testing status, RTM |
| agent-backend | same | `df1d39a` | S-1 verification results (V-1…V-8) |
| litellm-gateway | its current branch | `7958e2d` | `c2_reconcile.py` by step; `c2_keys.py` Haiku-only options |

The work was done on branch `sq0-ma1` in a temporary worktree `../agent-backend-wt`. The user fast-forwarded
`feat/langchain-guardrails` to it. The worktree and the branch were then removed (fully merged, nothing lost), and so
was the worktree's copy of `.env`.

The local `.env` change is not committed (`.env` is ignored).

**Changed files (agent-backend, `dbbe1e5`):**
- `app/agents/procurement/quote_guard.py` (new)
- `app/agents/procurement/capabilities.py`
- `app/agents/procurement/service.py`
- `app/api/procurement.py`
- `app/platform/approvals.py`
- `app/platform/llm.py`
- `app/platform/llm_client.py`
- `app/platform/lc_runtime.py`
- `app/models/platform.py`
- `migrations/versions/0017_agent_run_step_id.py` (new)
- `scripts/export_attribution.py` (new)
- `tests/test_sq0_guard.py` (new)
- `tests/gateway/test_attribution_gateway.py` (new)
- `tests/live/test_c13_delay.py` (new)
- `tests/live/conftest.py` (test-only `allow_fixture`; evidence adds `step_id`)
- `tests/test_lc_runtime.py` (the parity test compares tags except `step:` / `rt:`, and asserts the MA-1 tags)
- `CLAUDE.md` (SQ-0 rule)
- docs: the two design documents, RTM, open questions, data dictionary

**Migration.**
- `0017_agent_run_step_id`: `ADD COLUMN step_id varchar(36) NULL` + index. Additive, no backfill, no data change.
- Applied to the **test** database (automatically, by the test harness).
- Applied to the **development** database by the user (`python -m app.migrate`); current revision `0017_agent_run_step_id` (head).
- Downgrade drops only that index and column.

**Rollback.**
- SQ-0: revert the app changes of `dbbe1e5` (`git revert`, not a history rewrite). Stored guard reasons are plain `conflicts` entries and stay readable.
- MA-1: revert the code. The column can stay (nullable) or be removed with `python -m app.migrate downgrade 0016_sla_tracking`.
- S-1: restore the four `.env` lines from the backup, then restart.

**Deviations.**
1. **The merge into `agent-backend` and the development-database migration were not done by me.** (The user then did both, see §1.) The tool permission
   system refused the combined "fast-forward merge + `python -m app.migrate`" command, and I did not work around it.
   - C13 ran from the worktree against the test database before the merge.
2. SQ-0 marks a quote that needs review with the existing status `conflict` and withholds the recommendation with the
   comparison status `ready` + a reason. No new status value was added, so no migration.
3. The development work was done in a separate git worktree, so that a restart of the running API could never load
   half-finished code.

**Unresolved risks.**
- **R-1:** keyword detection has false negatives (design §7.1 limitations). Only v3 removes this.
- APR-2026-0301 expires on 10-Dec-2026 as designed.
- One flaky frontend a11y test (passes on rerun).
