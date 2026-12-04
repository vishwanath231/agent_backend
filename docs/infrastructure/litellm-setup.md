# LiteLLM gateway: setup and operation

For infrastructure administrators. Architecture: [../architecture/llm-gateway.md](../architecture/llm-gateway.md).
The gateway is a **separate project**, `../litellm-gateway/`, run **without Docker**: a Python process from its own `.venv`, started by `run-local.sh` and listening on `127.0.0.1:4000` only. It has its own `.env` (the upstream key, the master key, the gateway DB password), plus `config.yaml`, `keys.yaml` and `scripts/`. The app's `.env` holds only `LLM_MODE`, `LITELLM_BASE_URL` and its agent keys.

**One database, no Redis** (user decision, 03-Dec-2026):
- The gateway stores its keys, teams and spend logs in schema `litellm` of the app's own database `manufacturing_agents`. It connects as role `litellm_gateway`, which owns that schema and has no rights on the nine business schemas.
- Rate-limit counters are kept in memory by **one** gateway process, with one worker. They are exact, but they reset when the gateway restarts. Never start a second gateway process for the same keys: each would count separately.

**Unless a command says otherwise, run it in `../litellm-gateway`.**

## 0. Prerequisites
- Python 3.12+ and the local PostgreSQL the app uses (`127.0.0.1:5432`, database `manufacturing_agents` already migrated).
- Superuser (or `CREATEROLE`) credentials, **once**, to create the gateway's role and schema.
- The upstream key: Microsoft Foundry (current setup) or an Anthropic API key.
- Installation of the gateway's `.venv` (LiteLLM 1.112.1, Prisma client, `prometheus_client`): see `../litellm-gateway/README.md`.

## 1. Secrets
```bash
cp .env.example .env
python scripts/generate_secrets.py --write .env --backend-env ../agent-backend/.env   # never overwrites a value
```
- This generates `LITELLM_MASTER_KEY`, the five virtual keys (sales, procurement, dev, eval, admin), and `LITELLM_DB_PASSWORD`.
- `--backend-env` copies **only** the sales, procurement, eval and dev keys into `agent-backend/.env`.
- Then set the upstream key (see 1b) and the three `CLAUDE_*_MODEL` ids by hand. Set the limits as described in [llm-rate-limits.md](llm-rate-limits.md).
- Neither `.env` is ever committed.

## 1b. Upstream: Anthropic API or Microsoft Foundry
The gateway reaches Claude in one of two ways, selected by `LLM_UPSTREAM` in `.env`. The app, the agent keys, the aliases and the limits do not change.

| `LLM_UPSTREAM` | Settings | LiteLLM provider | Request goes to |
|---|---|---|---|
| `anthropic` (default) | `ANTHROPIC_API_KEY` (and optionally `ANTHROPIC_API_BASE`) | `anthropic` | `https://api.anthropic.com/v1/messages` |
| `foundry` | `ANTHROPIC_FOUNDRY_API_KEY` plus `ANTHROPIC_FOUNDRY_RESOURCE` (the resource name), or `ANTHROPIC_FOUNDRY_BASE_URL` | `azure_ai` | `https://<resource>.services.ai.azure.com/anthropic/v1/messages` (`x-api-key`) |

With `foundry`:
- The `CLAUDE_*_MODEL` values are your Foundry **deployment names**. This project uses two deployments: `claude-haiku-5-5` (`fast-model`) and `claude-sonnet-5-5` (`standard-model` **and** `reasoning-model`). Opus 5.5 is not used (user decision 04-Dec-2026).
- Rate limits are the **Foundry deployments' quotas**, not the Anthropic Console's. Set `LLM_PROVIDER_*` from the Foundry portal ([llm-rate-limits.md](llm-rate-limits.md)).
- Use the resource's "Keys and Endpoint" key. The other endpoints the portal lists are not used: the *project* endpoint (`…/api/projects/<project>`) and the *Azure OpenAI* endpoint (`….openai.azure.com/openai/v1`) do not serve Claude through the Anthropic Messages API.
- **Model check without the gateway running:**
  `bash -c '. scripts/load-env.sh && PYTHONUTF8=1 .venv/Scripts/python scripts/verify_models.py --probe'`
- `verify_models.py` tries the free Models API first. Foundry does not offer it (measured on this resource: HTTP 404 with a valid key), so the result there is `UNVERIFIED`. `verify_models.py --probe` then sends one `max_tokens=1` request per alias, a few tokens in total; run it with approval.
- **Verified:** the whole `tests/gateway` suite passes with the harness in Foundry mode (`HARNESS_UPSTREAM=foundry`; the mock serves `/anthropic/v1/messages`). On the real resource, `verify_models.py --probe` succeeded on 03-Dec-2026: `fast-model` answered from `claude-haiku-5-5`, and `standard-model` and `reasoning-model` from `claude-opus-5-5`.

## 2. Gateway role and schema (once, as the superuser; never drops anything)
```bash
export LITELLM_DB_PASSWORD="$(grep '^LITELLM_DB_PASSWORD=' .env | cut -d= -f2)"
read -rsp "PostgreSQL superuser password: " PGPASSWORD; echo; export PGPASSWORD
PATH="/c/Program Files/PostgreSQL/18/bin:$PATH" PGHOST=127.0.0.1 PGPORT=5432 PGUSER=postgres \
  sh scripts/init-litellm-db.sh
unset PGPASSWORD LITELLM_DB_PASSWORD
```
The script, in `manufacturing_agents` (`LITELLM_APP_DB`):
- creates role `litellm_gateway`: no superuser, no createdb, no createrole, connection limit 20;
- creates schema `litellm`, owned by that role, and revokes `PUBLIC` access to it;
- sets the role's `search_path` to `litellm`;
- revokes everything the role might hold on the nine business schemas;
- is safe to re-run: a second run only re-applies the password and the grants.

On the first start, LiteLLM creates its ~120 tables in schema `litellm` (Prisma migrations, run as the owner). Measured on a test database: 122 tables in the named schema, none in `public`. The app's Alembic and `verify_database.py` look only at the app's nine schemas, so `litellm` is never reported as drift. The harness's init step checks that `litellm_gateway` cannot read a business table.

## 3. Start
```bash
./run-local.sh            # foreground; first start applies the migrations (~8 min on Windows), later starts ~4 min
./provision-keys.sh       # second terminal, once readiness is healthy: "created"/"updated"/"unchanged" per identity
```
- Readiness: `curl -s http://127.0.0.1:4000/health/readiness` → `{"status":"healthy","db":"connected"}`.
- Migrations: `run-local.sh` applies LiteLLM's Prisma migrations only when schema `litellm` is still empty, or with `--migrate` (do this after a LiteLLM upgrade). Otherwise it sets `DISABLE_SCHEMA_UPDATE=True`, because `prisma migrate deploy` takes about 3 minutes on Windows even when nothing is pending.
- Then, in `../agent-backend`, set `LLM_MODE=gateway` and `LITELLM_BASE_URL=http://127.0.0.1:4000` in `.env` and start the API. With the default `LLM_MODE=mock`, the app makes no model calls.
- **API in Docker** (`docker compose up` in agent-backend): the `api` container uses `LITELLM_DOCKER_BASE_URL` (default `http://host.docker.internal:4000`). The gateway must then listen where the Docker VM can reach it (`LITELLM_HOST` in the gateway's `.env`). Never bind it to a public interface.
- **No-spend run:** start `mock-anthropic/server.py` and set `LLM_UPSTREAM=anthropic`, `ANTHROPIC_API_BASE` to the mock and a dummy `ANTHROPIC_API_KEY`. The mock receives that key, so never combine it with a real one.

## 4. Verify (free: no tokens)
```bash
./provision-keys.sh --check                                                # exit 1 on drift
curl -s http://127.0.0.1:8000/api/v1/llm/gateway -b <session cookie>      # (app) mode, health, routing, limits
```
- Never call LiteLLM's `/health`: it sends a real request to every model. The app uses `/health/readiness`.
- An optional live smoke test (2 fast-model calls, under USD 0.01) needs explicit approval:
  ```bash
  # in ../agent-backend:
  LITELLM_LIVE_SMOKE=I_APPROVE_SPEND LITELLM_TEST_BASE_URL=http://127.0.0.1:4000 LITELLM_LIVE_DEV_KEY=... pytest tests/gateway/test_live_smoke.py
  ```

## 5. Routine operations

| Task | How |
|---|---|
| Change a model | edit `CLAUDE_*_MODEL`, restart `run-local.sh`, run `verify_models.py --probe` |
| Change a limit/budget | edit `.env`, `./provision-keys.sh` (updates in place) |
| Rotate an agent key | new value in **both** `.env` files (clear it in both and re-run `generate_secrets.py --backend-env`), run the provisioner, restart the app's `api`. The provisioner creates the new key **before** deleting the old one, so there is no gap. |
| Rotate the master key | change `LITELLM_MASTER_KEY`, restart `run-local.sh`; virtual keys are unaffected |
| Rotate the provider key | change `ANTHROPIC_FOUNDRY_API_KEY` (or `ANTHROPIC_API_KEY`), restart `run-local.sh`; nothing else changes |
| Emergency stop | console **Pause agent** (app-side, enforced before every model call). Hard stop: stop `run-local.sh` (Ctrl+C); all calls then fail as `gateway_unavailable` and tasks wait. |
| Key expiry | agent keys 90 days, dev/eval/admin 30 days (`*_KEY_TTL`). Rotate before expiry; an expired key fails as `LLM_NOT_AUTHORISED`, which is not retried. |

## 6. Test harness (CI / development)
`docker-compose.test.yml` is the only use of Docker, and it is for testing only. It runs the pinned LiteLLM image (same version) with one worker and no Redis, the mock upstream and the provisioner, against a throw-away PostgreSQL. That PostgreSQL has a `manufacturing_agents` database with schema `litellm`, initialised twice by the same init script (which proves idempotence), and the init step also checks the isolation. Fixed, test-only secrets.
```bash
docker compose -f docker-compose.test.yml -p llmgw-test up -d --wait       # HARNESS_UPSTREAM=foundry emulates Foundry
(cd ../agent-backend && LITELLM_TEST_BASE_URL=http://127.0.0.1:4400 .venv/Scripts/python -m pytest tests/gateway -q)   # 17 tests, 0 tokens
docker compose -f docker-compose.test.yml -p llmgw-test down
```

## 7. Upgrading LiteLLM
1. Pick a release and read its security advisories. v1.112.1 was chosen because every advisory listed on GitHub at the time is fixed in 1.111.0 or later.
2. `pip install "litellm[proxy]==<new>"` in the gateway `.venv`, then re-run `prisma generate` (README). Update the image digest in `docker-compose.test.yml`.
3. Start once with `./run-local.sh --migrate`.
4. Run the harness suite and the load test.

Re-check after any upgrade:
- `/health/readiness` shape;
- the `x-litellm-*` response headers;
- `litellm_metadata.tags` → `request_tags`;
- the 429 `retry-after` behaviour;
- the `/metrics/` path.

## 8. Guardrails (ADR-024)
Configured in `config.yaml` (`guardrails:`), code in `guardrails/`:
- `injection.py`: the prompt-injection screen;
- `injection-patterns.yaml`: a copy of SKL-PL-01's patterns, which `agent-backend/tests/test_guardrails.py` keeps identical;
- `keep_tools.py`: keeps `strict` tool schemas intact.

All four are global and load at start-up.
```bash
# list them (admin; free)
curl -s -H "Authorization: Bearer $LITELLM_MASTER_KEY" http://127.0.0.1:4000/guardrails/list
```
Every response names the guardrails that ran in `x-litellm-applied-guardrails`.
- **Check that they work without spending:** send requests that are blocked *before* the provider: a fake key, an injection inside `<untrusted_email>`, an unknown tool. Each returns 400 with `x-litellm-response-cost: 0`.
- **Where masking is proven:** only in the harness (`tests/gateway/test_guardrails_gateway.py`), because a masked request reaches the provider.
- **Change a pattern:** edit `config.yaml`, restart `run-local.sh`, then run the harness suite and the false-positive check (`plan-langchain-guardrails.md`, step A3).
- **Change the tool allowlist:** it must list exactly the app's kind=LLM tools; `tests/test_guardrails.py` fails otherwise.
- **Turn one guardrail off in an emergency:** set its `default_on: false` and restart. It is then skipped for every request. Record the change: it weakens ADR-024.

## 9. Model-step runtime and rollback (ADR-023)
The app chooses how it runs a model step; the gateway is the same either way.

| `LLM_RUNTIME` (agent-backend `.env`) | Model step | Use |
|---|---|---|
| `langchain` (default) | LangChain `create_agent` + app middleware (`app/platform/lc_runtime.py`) | normal operation |
| `sdk` | the original Anthropic-SDK loop (`llm._call_sdk`) | comparison, rollback |

Both runtimes use the same SDK client, virtual keys, gateway, retries, limits and records. Any other value is refused at start-up.

**Rollback** (no data migration, no gateway change):
1. Set `LLM_RUNTIME=sdk` in `agent-backend/.env`.
2. Restart the API process (and the workers, if run separately). The runtime is read at start-up.
3. Check: `GET /api/v1/llm/stats` keeps counting calls; `agent_runs` rows look the same (the runtime is not recorded on the row).

To remove the LangChain packages as well, also uninstall `langchain`, `langchain-anthropic`, `langchain-core`, `langgraph`, `langgraph-checkpoint`, `langgraph-prebuilt`, `langgraph-sdk` and `langsmith`, and drop the two pins from `requirements.txt`. `LLM_RUNTIME=sdk` never imports them.

**Gateway guardrails rollback:** revert `config.yaml` to the commit before ADR-024 (or set each guardrail's `default_on: false`) and restart `run-local.sh`. The app keeps working: without guardrail blocks, the `guardrail_blocked` path is simply never taken.

## 10. Admin UI (loopback only)
The LiteLLM admin UI is enabled at **http://127.0.0.1:4000/ui** (`LITELLM_ADMIN_UI=true` in the gateway's `.env`).
- **Login:** user `admin` (`UI_USERNAME`), password `UI_PASSWORD` from `litellm-gateway/.env` (generated; read it there, it is never printed). The master key is not accepted.
- **Refusals:** `run-local.sh` refuses to start with the UI on if `LITELLM_HOST` is not `127.0.0.1`, or if `UI_PASSWORD` is empty.
- **Turn it off:** set `LITELLM_ADMIN_UI=false` and restart `run-local.sh`.
- **Rotate the UI password:** clear `UI_PASSWORD` in `.env`, run `python scripts/generate_secrets.py --write .env`, restart.
- **What you can do there:**
  - see keys, teams, spend and logs;
  - see the configured guardrails;
  - edit keys and teams. The UI has full admin rights, so make lasting changes in `keys.yaml` and apply them with `./provision-keys.sh`; `./provision-keys.sh --check` reports anything changed by hand.
  - Models come from `config.yaml` only (`store_model_in_db: false`).
