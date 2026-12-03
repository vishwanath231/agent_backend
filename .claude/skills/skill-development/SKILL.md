---
name: skill-development
description: Create or change a runtime business skill (backend/skills/<name>/SKILL.md, SKL-SA/PR/PL ids) that AG-02 or AG-04 load at runtime - prompt instructions, templates or reference data - including schema export, eval cases and version bumps. Not for .claude/skills developer skills.
---
# Runtime skill development

Read `docs/architecture/skills-architecture.md` first. Runtime skills are NOT Claude Code skills; the app loads them with `app/platform/skills.py`.

Before creating one
- It must map to a documented skill id (SKL-SA-01..08, SKL-PR-01..10, SKL-PL-01..02 in the implementation doc §6.8/§11.10/§15.2) or a justified PROPOSED id recorded in the skills inventory. One capability per skill; no duplicates.
- Decide the kind: `instruction` (model prompt, needs `model_tier`, `output_model`, purpose binding), `template` (code-filled `${name}` text, no digits), `reference` (data read by deterministic code), `rules`/`guardrail` (always included, `required: true`).

Steps
1. Folder `backend/skills/<kebab-name>/SKILL.md`, front matter per `SkillMeta`; body has all 12 sections (Objective … Examples). Only create subfolders you use, and declare every file.
2. Instruction skills: `python -m app.platform.skills export-schemas`, add `examples/eval.jsonl` (include injection and never-invent cases marked `critical`).
3. Call it from code: `skills.structured(...)`, `skills.render(...)` or `skills.execute(...)` + `reference_data(...)`.
4. `python -m app.platform.skills check` → 0 errors; `python -m app.platform.skill_eval` → PASS; `pytest -q tests/test_skills.py`.
5. Any content change bumps `version` (major for contract changes; callers pin `major=1`). Owner in front matter approves wording changes.

Never: give a skill EXEC tools, tools outside its agent allowlist, prices/discount logic, or approval decisions.
