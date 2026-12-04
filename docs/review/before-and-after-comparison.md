# Before-and-after comparison

_Review date: 04-Dec-2026. "Before" counts were taken from the repositories on this date; the method is shown for each so they can be re-run. "After" is the proposed optimised application (PROPOSED, pending approval)._

## 1. Counts

| Item | Before | After | Change | How "before" was counted |
|---|---|---|---|---|
| Business agents (live) | 2 (AG-02, AG-04) | 2 | — | `app/agents/{sales,procurement}` |
| Stub peer agents | 3 (AG-03, AG-05, AG-08) | 3 | — | `agents/stubs/peers.py` |
| Agent capabilities (registered) | 27 (AG-02 9, AG-04 14, stubs 4) | 27 | — | `@capability(` occurrences |
| Model calls (LLM-backed skills) | 6 skills, 7 call sites | 6 / 7 | — | `skills.structured(` sites |
| Runtime skills | 18 | 13 | −5 | `skills/*/SKILL.md` |
| Development skills (Claude Code; not product) | 12 | 12 | — | `.claude/skills/*/SKILL.md` |
| Registered agent tools | 13 (8 LLM-kind, 3 code, 2 exec) | 4 | −9 | `@tool(` in `agents/tool_registry.py` |
| Tools actually called in production code | 2 (+2 exec guards) | 2 (+2) | — | `tools.call(` sites |
| Tools offered to a model at runtime | 0 | 0 | — | no `tools=` on any model call |
| MCP tools | 0 built (6 proposed in ID §15.7) | 0 | — | no MCP module or dependency |
| Business workflows | 3 (WF-01 16 steps, WF-02 16, WF-04 3) | 3 | — | `define("WF-…")` |
| Frontend guarded routes | 49 | 36 | −13 | `r(`/`g(` in `router.tsx` |
| Frontend route entries incl. login, index, 404, legacy redirects | 60 | 47 permanent (36 + login, index, 404 + 8 existing redirects) and 13 temporary redirects for one release | −13 (−21 once all redirects are retired) | `router.tsx` |
| Page-level components | 48 | 37 | −11 | `features/**/pages/*.tsx` (excl. tests) |
| Sidebar items (all roles) | 29 | 16 (17 in dev) | −13 | `NAV` in `constants/screens.ts` |
| Sidebar items for a sales executive | 13 | 7 | −6 | permission filter |
| Sidebar items for a purchase executive | 14 | 7 | −7 | permission filter |
| API endpoints | 99 (96 router + 3 app) | 102 | +3 | `@router.<verb>` / `@app.<verb>` |
| Database tables | 54 in 9 schemas | 55 | +1 | `TABLE_SCHEMAS` in `app/db.py` |
| Alembic revisions | 10 | 11 | +1 | `migrations/versions` |
| Background jobs | 11 (JOB-02…08, 10…13) | 11 (JOB-05 and JOB-08 extended) | — | `JOBS` in `platform/scheduler.py` |
| Runtime services (local) | 4: API (with workers + scheduler), frontend nginx, PostgreSQL, LiteLLM gateway; + 1 one-shot migrate | Same | — | compose files, gateway README |
| Cloud resources (GCP, prepared) | 1 Cloud Run service (3 containers), 2 Cloud Run jobs, Cloud SQL, GCS bucket, Secret Manager, Artifact Registry, budget | Same | — | `gcp-infra/terraform/environments/prod` |

## 2. Why each significant change

| Change | Why it is safe | Why it is needed |
|---|---|---|
| Sidebar 29 → 16; routes 49 → 36 | Every removed page's function moves to a named tab, view, panel or dialog (`optimized-navigation.md` §2); no API is removed | Four pages duplicate another page's data; the implementation document itself specifies UI-SA-07, UI-PR-11 and UI-PR-14 as panels/filters; users get 7 items instead of 13–14 |
| Tools 13 → 4 | The 9 removed tools are never called in production code | They imply capabilities the agents do not use and widen the allowlist shown to operators |
| Skills 18 → 13 | Merges only templates, guardrails and one taxonomy; the six model prompts are unchanged | Fewer packages for business owners to sign and version |
| API +3 net | Additive; one deprecated alias | Closes documented gaps: dashboard aggregates (P-05), supplier reminders/follow-ups (PR-BR-07, WF-04) |
| Tables +1 | Additive migration, no backfill | Reminder and delay follow-up drafts must be stored to be reviewed and sent |
| No change to agents, workflows, jobs count or infrastructure | — | The backend is already right-sized: LLM only for classification/extraction, deterministic code elsewhere, a DB-backed queue instead of a broker |

## 3. What did **not** shrink, and why

A lower count is not the goal. Kept despite looking "big":
- **Three human gates in WF-02** (RFQ send, selection, PO issue): all are P-04 §2 actions.
- **54 → 55 tables:** none is dead; 13 master-data tables are projections the stubs need until ERP/CRM adapters exist.
- **Approval engine, audit chain, execution service, emergency stop:** mandatory governance (P-02 §7–8, P-04).
- **LiteLLM gateway:** it is the boundary that keeps the provider key out of the application.
