# agent-backend: AG-02 Sales & CRM + AG-04 Procurement & Supplier agents (API service)

An agentic application for a manufacturer. It covers two agents from the Manufacturing AI Agent Ecosystem playbook:

- **AG-02 Sales & CRM.** Reads customer enquiries from the sales mailbox and extracts them with sources. It identifies the customer and item, builds a quote pack from inventory, lead time and pricing, drafts the quotation PDF, and runs policy checks. It requests a hash-bound approval, sends the quote in the customer's thread, and follows up. It also tracks the pipeline and lost reasons.
- **AG-04 Procurement & Supplier.** Turns material shortages into purchase requisitions (MOQ/lot sizing) and drafts RFQs for approved suppliers. It reads supplier quotes from email, PDF and Excel with a source location for each field, and computes landed cost. It scores and compares suppliers without hiding any quote. Selection, the PO and its sending each go through an approval. It then tracks confirmation and manages delays.

A cross-agent workflow (XWF-01) connects them with a single trace ID. In the Chapter 13 scenario, a customer asks for 500 pcs and 300 are in stock. The 200-piece shortage needs 168 kg of billet, of which 100 kg is available, so a PR is raised for 100 kg. The RFQ goes to suppliers and three quotes come back (email, PDF and Excel). SUP-011 is recommended at 93.81. The PO for ₹34,692 is approved and sent, the supplier confirms an ETA of 17-Dec, and a later delay notice starts WF-04.

> **Development status.** The backend and UI run and are covered by 132 automated tests on PostgreSQL (including 7 concurrency tests and 51 database tests) (see `docs/implementation/testing-status.md`). Peer agents AG-03/AG-05/AG-08, the ERP and the CRM are **development stubs or fixtures**. Mail runs through a **simulator** by default. The default LLM provider is a **deterministic fixture** (rule-based extractors). Before production you need live adapters (DP-01…DP-03), an identity provider (DP-04), the signed approval matrix (DP-06) and the open questions answered. It is not production-ready yet.

## Services

This is the **backend service**: the REST API (`/api/v1`), the background workers and scheduler, PostgreSQL migrations and the
agents. The operator console is a separate repository and service, **agent-frontend**. It serves the React UI and reverse-proxies
`/api`, `/healthz` and `/readyz` to this service, so the browser stays same-origin and the session cookie and CSRF header work
unchanged. See ADR-015 in `docs/architecture/architecture-decisions.md`.

| Service | Repository | Runs | Port (local) |
|---|---|---|---|
| API + workers | agent-backend (this) | `uvicorn app.main:app` / `docker compose up` | 8000 |
| Console | agent-frontend | `npm run dev` (Vite proxy) / nginx container | 5173 / 8080 |
| Database | - | PostgreSQL 16+ | 5432 (local) or 5433 (compose) |

## Quick start (local)

```bash
python -m venv .venv
.venv/Scripts/pip install -r requirements-dev.txt        # Linux/macOS: .venv/bin/pip
npm install                                               # git hooks (Husky): pre-commit ruff, pre-push full checks
cp .env.example .env                                      # set SECRET_KEY, the database URLs, DEMO_PASSWORD
```
**PostgreSQL only.** Use an existing server, or Docker. On an existing server, run the SQL in
`deploy/postgres/initdb/01-roles-and-databases.sh` as the superuser. It creates the roles `agents_migrator`, `agents_app` and
`agents_readonly`, and the databases `manufacturing_agents` and `manufacturing_agents_test`. With Docker, `docker compose up -d db`
does the same on first start, on port 5433. Then:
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
docker compose up --build     # db (PostgreSQL 16) -> migrate (one-shot, agents_migrator) -> api (agents_app) on 127.0.0.1:8000
```
Then run agent-frontend with `API_UPSTREAM=http://host.docker.internal:8000`.

## Using Claude as the LLM
Two ways, both switched in `.env` with no code change (`LLM_PROVIDER=fixture` switches back):
- **Claude API:** `LLM_PROVIDER=anthropic`, `ANTHROPIC_API_KEY`.
- **Microsoft Foundry:** deploy Claude Opus 5.5 and Claude Haiku 5.5 in a Foundry resource, then set `LLM_PROVIDER=foundry`, `ANTHROPIC_FOUNDRY_API_KEY`, `ANTHROPIC_FOUNDRY_RESOURCE` (the resource name), and `LLM_MODEL_STRONG` / `LLM_MODEL_FAST` to the two deployment names.

Tests always use the fixture provider. To measure real accuracy: `python -m app.platform.skill_eval --yes` (spends tokens).
Details for either provider: The defaults are `claude-opus-5-5` for extraction and `claude-haiku-5-5` for classification. A daily budget cap (`LLM_DAILY_BUDGET_INR`) stops calls once it is reached. Outputs are validated against Pydantic schemas, and every number is checked against the source text. Consider OQ-18 (data residency for drawings and customer data) before enabling it.

## Documentation
`docs/analysis` (requirements, RTM), `docs/architecture` (HLD/LLD, ADRs), `docs/database` (architecture, ERD, data dictionary,
security, migrations, seeds, backup), `docs/implementation` (progress, next steps, testing status).
