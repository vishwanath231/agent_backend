# LiteLLM gateway: setup and operation

For infrastructure administrators. Architecture: [../architecture/llm-gateway.md](../architecture/llm-gateway.md).
The gateway is a **separate project**, `../litellm-gateway/`. It has its own `docker-compose.yml` and its own `.env` (the upstream key, the master key, the DB and Redis passwords), plus `config.yaml`, `keys.yaml`, `scripts/` and `mock-anthropic/`. The app's `.env` holds only `LLM_MODE`, `LITELLM_BASE_URL` and its agent keys. The two compose projects share the internal Docker network `llm-gateway`, and either can start first.

**Unless a command says otherwise, run it in `../litellm-gateway`.**

## 0. Prerequisites
- Docker with Compose v2.
- The existing PostgreSQL server: the one the app uses, `DB_HOST`/`DB_PORT`, default `host.docker.internal:5432`. It must accept connections from the Docker network.
- Superuser (or `CREATEROLE` + `CREATEDB`) credentials, **once**, to create the gateway's role and database.
- An Anthropic API key for the workspace whose rate limits you will configure.

## 1. Secrets
```bash
cp .env.example .env
python scripts/generate_secrets.py --write .env --backend-env ../agent-backend/.env   # never overwrites a value
```
- This generates `LITELLM_MASTER_KEY`, the five virtual keys (sales, procurement, dev, eval, admin), `LITELLM_DB_PASSWORD` and `LITELLM_REDIS_PASSWORD`.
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
- The `CLAUDE_*_MODEL` values are your Foundry **deployment names**. You need one deployment per alias (Haiku, Sonnet and Opus), or point two aliases at the same deployment deliberately.
- Rate limits are the **Foundry deployments' quotas**, not the Anthropic Console's. Set `LLM_PROVIDER_*` from the Foundry portal ([llm-rate-limits.md](llm-rate-limits.md)).
- Use the resource's "Keys and Endpoint" key. The other endpoints the portal lists are not used: the *project* endpoint (`…/api/projects/<project>`) and the *Azure OpenAI* endpoint (`….openai.azure.com/openai/v1`) do not serve Claude through the Anthropic Messages API.
- **Model check without the gateway DB** (Git Bash needs `MSYS_NO_PATHCONV=1`, or it rewrites `/etc/...` into a Windows path):
  `MSYS_NO_PATHCONV=1 docker compose run --rm --no-deps --entrypoint python litellm /etc/litellm/scripts/verify_models.py --probe`
- `verify_models.py` tries the free Models API first. Foundry does not offer it (measured on this resource: HTTP 404 with a valid key), so the result there is `UNVERIFIED`. `verify_models.py --probe` then sends one `max_tokens=1` request per alias, a few tokens in total; run it with approval.
- **Verified:** the whole `tests/gateway` suite passes with the harness in Foundry mode (`HARNESS_UPSTREAM=foundry`; the mock serves `/anthropic/v1/messages`). The real Foundry resource has only been checked for reachability: it answers 401 without a key.

## 2. Gateway database (once, on the existing server; never drops anything)
```bash
export LITELLM_DB_PASSWORD="$(grep '^LITELLM_DB_PASSWORD=' .env | cut -d= -f2)"
read -rsp "PostgreSQL superuser password: " PGPASSWORD; echo; export PGPASSWORD
PATH="/c/Program Files/PostgreSQL/18/bin:$PATH" PGHOST=127.0.0.1 PGPORT=5432 PGUSER=postgres \
  sh scripts/init-litellm-db.sh
unset PGPASSWORD LITELLM_DB_PASSWORD
```
The script:
- creates role `litellm_gateway` (no superuser, no createdb, no createrole, connection limit 40) and database `litellm_gateway` owned by it;
- revokes `PUBLIC` and the app roles' access;
- is safe to re-run. A second run only resets the password from `LITELLM_DB_PASSWORD`.

On the first start, LiteLLM creates its own tables in that database (Prisma migrations, run as the owner). The app database `manufacturing_agents` is not touched.

## 3. Start
```bash
docker compose up -d                            # litellm + litellm-redis, then litellm-provision runs once
docker compose logs litellm-provision           # "created"/"updated"/"unchanged" per identity; never prints keys
```
- Then, in `../agent-backend`, set `LLM_MODE=gateway` in `.env` and run `docker compose up -d`. Its `api` reaches `http://litellm:4000` on `llm-gateway`. With the default `LLM_MODE=mock`, the gateway runs but the app makes no model calls.
- **API on the host** (uvicorn or pytest) instead of in Docker: `cp docker-compose.override.example.yml docker-compose.override.yml`, then `docker compose up -d`. This publishes `127.0.0.1:4000` only. The app's `LITELLM_BASE_URL` is then `http://127.0.0.1:4000`.
- To exercise the whole path with **no spend**, use `docker compose --profile mock-provider up -d`, and set `ANTHROPIC_API_BASE=http://mock-anthropic:8080` and a dummy `ANTHROPIC_API_KEY`. The mock receives that key, so never combine it with a real one.

## 4. Verify (free: no tokens)
```bash
MSYS_NO_PATHCONV=1 docker compose exec litellm python /etc/litellm/scripts/verify_models.py   # Models API per alias
MSYS_NO_PATHCONV=1 docker compose run --rm litellm-provision --check                         # exit 1 on drift
curl -s http://127.0.0.1:8000/api/v1/llm/gateway -b <session cookie>      # (app) mode, health, routing, limits
```
- Never call LiteLLM's `/health`: it sends a real request to every model. The app and the compose healthcheck use `/health/readiness`.
- An optional live smoke test (2 fast-model calls, under USD 0.01) needs explicit approval:
  ```bash
  # in ../agent-backend:
  LITELLM_LIVE_SMOKE=I_APPROVE_SPEND LITELLM_TEST_BASE_URL=http://127.0.0.1:4000 LITELLM_LIVE_DEV_KEY=... pytest tests/gateway/test_live_smoke.py
  ```

## 5. Routine operations

| Task | How |
|---|---|
| Change a model | edit `CLAUDE_*_MODEL`, `docker compose up -d litellm`, run `verify_models.py` |
| Change a limit/budget | edit `.env`, `docker compose run --rm litellm-provision` (updates in place) |
| Rotate an agent key | new value in **both** `.env` files (clear it in both and re-run `generate_secrets.py --backend-env`), run the provisioner, restart the app's `api`. The provisioner creates the new key **before** deleting the old one, so there is no gap. |
| Rotate the master key | change `LITELLM_MASTER_KEY`, restart `litellm`; virtual keys are unaffected |
| Rotate the provider key | change `ANTHROPIC_FOUNDRY_API_KEY` (or `ANTHROPIC_API_KEY`), `docker compose up -d litellm`; nothing else changes |
| Emergency stop | console **Pause agent** (app-side, enforced before every model call). Hard stop: `docker compose stop litellm`; all calls then fail as `gateway_unavailable` and tasks wait. |
| Key expiry | agent keys 90 days, dev/eval/admin 30 days (`*_KEY_TTL`). Rotate before expiry; an expired key fails as `LLM_NOT_AUTHORISED`, which is not retried. |

## 6. Test harness (CI / development)
`docker-compose.test.yml` runs the real pinned image with a throw-away PostgreSQL (initialised twice by the same init script, which proves idempotency), Redis, the mock upstream and the provisioner. It uses fixed test-only secrets.
```bash
docker compose -f docker-compose.test.yml up -d --wait       # HARNESS_UPSTREAM=foundry emulates Foundry
docker compose -f docker-compose.test.yml run --rm litellm-provision
(cd ../agent-backend && LITELLM_TEST_BASE_URL=http://127.0.0.1:4400 .venv/Scripts/python -m pytest tests/gateway -q)   # 17 tests, 0 tokens
docker compose -f docker-compose.test.yml down
```
On Git Bash, prefix `docker compose run` commands that take container paths with `MSYS_NO_PATHCONV=1`.

## 7. Upgrading LiteLLM
1. Pick a release and read its security advisories. v1.112.1 was chosen because every advisory listed on GitHub at the time is fixed in 1.111.0 or later.
2. Update the digest in `docker-compose.yml` and `docker-compose.test.yml`.
3. Run the harness suite and the load test.

Re-check after any upgrade:
- `/health/readiness` shape;
- the `x-litellm-*` response headers;
- `litellm_metadata.tags` → `request_tags`;
- the 429 `retry-after` behaviour;
- the `/metrics/` path.
