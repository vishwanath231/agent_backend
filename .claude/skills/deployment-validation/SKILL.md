---
name: deployment-validation
description: Validate a local or demo deployment of this app (Docker image, compose, migrations, readiness, safe external-write settings, runtime skill check) without deploying to external servers or creating paid cloud resources.
---
# Deployment validation (local / demo only)

Never deploy to external production servers or create paid cloud resources; that needs explicit authorisation.

Checks
1. Config: `.env` from `.env.example`; `SECRET_KEY` set; `APP_ENV=demo` or `production`; `MAIL_MODE=simulator` and `ALLOW_EXTERNAL_SEND=false` unless real sending is authorised; `LLM_PROVIDER=fixture` unless OQ-18 is approved; `SEED_DEMO_DATA=false` for anything shared.
2. Build: `docker compose up --build` (Docker Desktop must be running); image runs as non-root, data in the volume, port bound to 127.0.0.1.
3. Start-up: `python -m app.migrate` ran (alembic head), log shows no `runtime skill check` errors (outside dev the app refuses to start on skill errors), `GET /readyz` → ready.
4. Smoke: sign in, mail simulator enquiry → enquiry, quotation pending approval; `/api/v1/skills` lists 18 skills, no discovery errors; `/metrics` shows no tool errors.
5. Safety: emergency stop blocks a send; outbound mail lands in the simulator outbox.
6. Record what was actually run (and what was not, e.g. Docker unavailable) in `docs/implementation/testing-status.md`.
