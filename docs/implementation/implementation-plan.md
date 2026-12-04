# Implementation plan

| Phase | Scope | Status |
|---|---|---|
| 0 | Read the implementation document and playbooks; inventory; requirements; RTM; conflicts; ADRs | IMPLEMENTED (docs in `docs/`) |
| 1 | Shared foundation: config, money/time, security, DB/models, IDs, audit chain, envelope, events outbox, task runtime, workflow engine, approvals, execution service, mail, LLM gateway, tools, scheduler | TESTED |
| 2 | Peer stubs AG-03/05/08 (simulated) | TESTED |
| 3 | AG-02 slice: mail → enquiry → quote pack → quotation → approval → send → follow-ups → stages → reports | TESTED (core path VERIFIED in browser) |
| 4 | AG-04 slice: shortage → PR → RFQ → quotes (email/PDF/Excel) → comparison → selection → PO → confirmation → delay | TESTED |
| 5 | XWF-01 cross-agent flow, Chapter 13 scenario, failure paths (rejection, missing info, peer unavailable, send failure, duplicates, emergency stop, injection, RBAC) | TESTED |
| 6 | REST API and React UI | API TESTED; UI built, typechecked and checked by hand in a browser (no automated UI tests) |
| 7 | Alembic migrations, Docker, compose, .env.example | Migrations TESTED (upgrade and check on SQLite); Docker files written but the image is **not built** (daemon unavailable) |
| 7a | Runtime agent skills: 18 `SKILL.md` packages, registry and loader, selection, progressive prompts, per-skill tool scope, tracing, admin enable/disable, evaluation runner, Skills UI, 12 development skills in `.claude/skills` (`docs/architecture/skills-architecture.md`, ADR-012) | TESTED (26 tests; eval on fixture provider only) |
| 7b | PostgreSQL as the application database (ADR-013): compose, config, row-lock concurrency fixes, PG test run | TESTED on PostgreSQL 16 (Docker, local) |
| 7c | Review plan Stage 1 (governance and correctness: follow-up approvals, supplier follow-ups, order confirmation, finance audit read) | TESTED (branch `feat/stage1-governance`) |
| 7d | Review plan Stage 2 part 1 (policy versioning S-5, SLA, dashboard aggregates, daily summaries, send window, UAT controls; ADR-018…021) | TESTED (branch `feat/stage2-operations`); business-owner UAT PENDING; rest of Stage 2 in `docs/review/implementation-optimization-plan.md` |
| 8 | Hardening for production: live adapters, OIDC, AV scanning, multi-worker load test on PostgreSQL, Claude evaluation (incl. skill eval with `LLM_PROVIDER=anthropic`), UI tests | NOT STARTED (see `next-steps.md`) |
