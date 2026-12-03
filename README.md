# agent-backend: AG-02 Sales & CRM + AG-04 Procurement & Supplier agents (API service)

An agentic application for a manufacturer. It covers two agents from the Manufacturing AI Agent Ecosystem playbook:

- **AG-02 Sales & CRM.** Reads customer enquiries from the sales mailbox and extracts them with sources. It identifies the customer and item, builds a quote pack from inventory, lead time and pricing, drafts the quotation PDF, and runs policy checks. It requests a hash-bound approval, sends the quote in the customer's thread, and follows up. It also tracks the pipeline and lost reasons.
- **AG-04 Procurement & Supplier.** Turns material shortages into purchase requisitions (MOQ/lot sizing) and drafts RFQs for approved suppliers. It reads supplier quotes from email, PDF and Excel with a source location for each field, and computes landed cost. It scores and compares suppliers without hiding any quote. Selection, the PO and its sending each go through an approval. It then tracks confirmation and manages delays.

A cross-agent workflow (XWF-01) connects them with a single trace ID. In the Chapter 13 scenario, a customer asks for 500 pcs and 300 are in stock. The 200-piece shortage needs 168 kg of billet, of which 100 kg is available, so a PR is raised for 100 kg. The RFQ goes to suppliers and three quotes come back (email, PDF and Excel). SUP-011 is recommended at 93.81. The PO for ₹34,692 is approved and sent, the supplier confirms an ETA of 17-Dec, and a later delay notice starts WF-04.

> **Development status.** The backend and UI run and are covered by 176 automated tests on PostgreSQL (including 7 concurrency tests and 51 database tests), plus 17 LLM-gateway tests against the real LiteLLM image (see `docs/implementation/testing-status.md`). Peer agents AG-03/AG-05/AG-08, the ERP and the CRM are **development stubs or fixtures**. Mail runs through a **simulator** by default. The default LLM mode is a **deterministic mock** (rule-based extractors); Claude is used through the LiteLLM gateway, verified so far against a mock upstream only (no live Anthropic key yet). Before production you need live adapters (DP-01…DP-03), an identity provider (DP-04), the signed approval matrix (DP-06) and the open questions answered. It is not production-ready yet.

## Services

This is the **backend service**: the REST API (`/api/v1`), the background workers and scheduler, PostgreSQL migrations and the
agents. The operator console is a separate repository and service, **agent-frontend**. It serves the React UI and reverse-proxies
`/api`, `/healthz` and `/readyz` to this service, so the browser stays same-origin and the session cookie and CSRF header work
unchanged. See ADR-015 in `docs/architecture/architecture-decisions.md`.

| Service | Repository | Runs | Port (local) |
|---|---|---|---|
| API + workers | agent-backend (this) | `uvicorn app.main:app` / `docker compose up` | 8000 |
| Console | agent-frontend | `npm run dev` (Vite proxy) / nginx container | 5173 / 8080 |
| Database | - | PostgreSQL 16+ (local server) | 5432 |

## Quick start (local)

```bash
python -m venv .venv
.venv/Scripts/pip install -r requirements-dev.txt        # Linux/macOS: .venv/bin/pip
npm install                                               # git hooks (Husky): pre-commit ruff, pre-push full checks
cp .env.example .env                                      # set SECRET_KEY, the database URLs, DEMO_PASSWORD
```
**PostgreSQL only**, on a local server (there is no database container). Run the SQL in
`deploy/postgres/initdb/01-roles-and-databases.sh` as the superuser. It creates the roles `agents_migrator`, `agents_app` and
`agents_readonly`, and the databases `manufacturing_agents` and `manufacturing_agents_test`. Then:
```bash
.venv/Scripts/python -m app.migrate              # alembic upgrade head (as agents_migrator)
.venv/Scripts/python scripts/seed_system.py      # policies (idempotent)
.venv/Scripts/python scripts/seed_demo.py        # demo users + Chapter 13 fixture masters (never in production)
.venv/Scripts/python scripts/verify_database.py  # 16 checks
.venv/Scripts/python -m pytest -q                # needs TEST_DATABASE_URL (database name ending in _test)
.venv/Scripts/python -m uvicorn app.main:app --port 8000
```
The API refuses to start unless the database is at the latest migration. Sessions run in UTC whatever the server's time zone.
Start agent-frontend to use the UI. Sign in with a demo user such as `sales.head@company.example` and the `DEMO_PASSWORD` you set.

## Checks and git hooks

`npm install` enables Husky. **pre-commit** runs ruff on the staged `.py` files. **pre-push** runs `npm run check`: ruff, the Alembic
drift check, the runtime skill check, and the full pytest suite on PostgreSQL. That takes about 5–7 minutes. `SKIP_PUSH_TESTS=1 git push` skips the
tests, and `HUSKY=0 git push` skips the hook. GitHub Actions (`.github/workflows/ci.yml`) runs the same checks against a PostgreSQL service
container and builds the image.

## Docker

```bash
docker compose up --build     # migrate (one-shot, agents_migrator) -> api (agents_app) on 127.0.0.1:8000
```
There is no database container: both services connect to your local PostgreSQL at `host.docker.internal:5432`
(override with `DB_HOST` / `DB_PORT`). Set `DB_APP_PASSWORD` and `DB_MIGRATOR_PASSWORD` in `.env`, and allow connections
from the Docker network in `postgresql.conf` (`listen_addresses`) and `pg_hba.conf`.
Then run agent-frontend with `API_UPSTREAM=http://host.docker.internal:8000`.

## Using Claude as the LLM (through the LiteLLM gateway)
All Claude calls go through a self-hosted **LiteLLM gateway**: one Anthropic key, held only by the gateway, and a
separate virtual key per agent with its own limits and budget. There is no direct-to-Anthropic path in the app and
no silent fallback to one. Data sent to the models leaves the premises for Anthropic's API (see
`docs/infrastructure/llm-security.md`, and OQ-18 before enabling).

```bash
cd ../litellm-gateway                     # its own project and .env (Foundry key); runs without Docker
# one-time setup in its README: .venv, .env + secrets, init-litellm-db.sh (role + schema `litellm` in manufacturing_agents)
./run-local.sh                            # 127.0.0.1:4000; one process, no Redis
./provision-keys.sh                       # second terminal, once ready
# then here: LLM_MODE=gateway and LITELLM_BASE_URL=http://127.0.0.1:4000 in .env, and start the API
```
- `LLM_MODE=mock` (default) uses deterministic rule-based extractors: no network, no cost. All unit tests use it.
- Models are addressed by alias: `fast-model` (classification), `standard-model` (RFQ/quote extraction, drafting) and
  `reasoning-model` (escalation only). Each skill declares its alias, allowed aliases, fallback and limits
  (`docs/architecture/model-routing.md`).
- Gateway tests against the pinned LiteLLM image (Docker test harness only) with a mock upstream (no tokens):
  `../litellm-gateway/docker-compose.test.yml`, then `LITELLM_TEST_BASE_URL=http://127.0.0.1:4400 pytest tests/gateway`.
- Real accuracy: `python -m app.platform.skill_eval --yes` with `LITELLM_EVAL_API_KEY` (spends tokens, needs approval).
- Claude on **Microsoft Foundry**: set `LLM_UPSTREAM=foundry`, `ANTHROPIC_FOUNDRY_API_KEY`, `ANTHROPIC_FOUNDRY_RESOURCE`, and
  the `CLAUDE_*_MODEL` values to your deployment names. It is a gateway setting; the app is unchanged.
- `LLM_PROVIDER=anthropic|foundry` (direct access from the app) were removed; the app refuses to start with them.

Setup and operation: `docs/infrastructure/litellm-setup.md`. Architecture: `docs/architecture/llm-gateway.md`.

## Documentation
`docs/analysis` (requirements, RTM), `docs/architecture` (HLD/LLD, ADRs), `docs/database` (architecture, ERD, data dictionary,
security, migrations, seeds, backup), `docs/implementation` (progress, next steps, testing status), `docs/infrastructure` (LLM gateway setup, rate limits,
security, monitoring, load testing).
