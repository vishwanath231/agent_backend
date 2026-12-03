# LLM gateway security

## What leaves the premises
**The models are not on-premise.** LiteLLM runs on your infrastructure, but inference runs at the configured upstream (`LLM_UPSTREAM`):
- `anthropic`: Anthropic's API (`api.anthropic.com`).
- `foundry`: Claude deployed in your Microsoft Foundry resource (`<resource>.services.ai.azure.com`). Microsoft's and Anthropic's terms for Foundry apply, and the data region follows the resource's deployment type.

Every model call sends the following to that upstream over TLS:

- the system prompt (skill text, guardrails, business rules), and
- the untrusted content being processed, i.e. the inbound **customer and supplier email text and extracted attachment text**: names, addresses, part numbers, quantities, prices, delivery terms.

Under Anthropic's commercial terms, API inputs and outputs are not used for model training by default. Retention and data-residency terms are contractual; confirm them for your account before production (**OQ-18**, data residency for drawings and customer data, is still open).

**What does not leave:**
- master data, ERP data and approval records, except text quoted in an email;
- computed prices, scores and decisions (computed in code);
- secrets and keys other than the provider key on its own connection;
- the gateway's attribution tags. LiteLLM keeps `litellm_metadata` and does not forward it (verified).

## Secrets: who holds what

| Secret | Held by | Never in |
|---|---|---|
| `ANTHROPIC_API_KEY` / `ANTHROPIC_FOUNDRY_API_KEY` | the gateway process only (`../litellm-gateway/.env`). `resolve-env.sh` keeps only the resolved key in the process environment. | app, frontend, logs, `migrate`, `provision-keys.sh`, DB. Production start-up of the app refuses either key. |
| `LITELLM_MASTER_KEY` | the gateway process, `provision-keys.sh`, infrastructure admins | app (`api` gets it empty), any agent credential (the provisioner refuses an agent key equal to it) |
| Agent virtual keys (sales, procurement) | `api` (each process uses one per agent) | frontend, API responses (`/api/v1/llm/gateway` shows only `configured: true/false`), logs (`redact()`) |
| Dev / eval keys | developers / `skill_eval --yes` | the runtime `api` service |
| Admin-ops key | monitoring | it can call no model and no key/team/user/config route (`allowed_routes`) |
| `LITELLM_DB_PASSWORD` (role `litellm_gateway`) | the gateway process (inside its DB URL only; `run-local.sh` unsets the variable) | app |

- Keys come only from the environment (`.env`, never committed). `generate_secrets.py` creates them with `secrets.token_urlsafe` and never prints them.
- The provisioner identifies keys by SHA-256 token and never logs values.
- The app's `.env` holds no gateway secret except its agent keys; `generate_secrets.py --backend-env` copies nothing else.

## Network
- The gateway runs natively on the host and listens on **`127.0.0.1:4000` only** (`LITELLM_HOST`). It is not published on any interface, and never on `0.0.0.0`.
- The **frontend cannot reach LiteLLM.** It proxies only `/api`, `/healthz` and `/readyz` to the API. The app's `LITELLM_BASE_URL` must not be `api.anthropic.com` (start-up check).
- LiteLLM's admin UI is disabled (`DISABLE_ADMIN_UI=True`); usage is shown in the app's console instead.
- Outbound connections: only the configured upstream (Foundry or Anthropic) and the local PostgreSQL. **Production:** add a host firewall egress rule for these, and use TLS to PostgreSQL if it is not local.

## Database isolation (one database for app and gateway)
- The gateway connects as role `litellm_gateway`: no superuser, createdb or createrole; connection limit 20.
  - It owns schema `litellm` in `manufacturing_agents`, and its `search_path` is `litellm`.
  - It holds no privilege on the nine business schemas. `init-litellm-db.sh` revokes any that exist.
- `PUBLIC` has no access to schema `litellm`, so `agents_app`, `agents_migrator` and `agents_readonly` cannot read the gateway's keys or spend logs.
- Verified:
  - LiteLLM put all 122 of its tables in the named schema and none in `public`;
  - the harness init proves that `litellm_gateway` can create in `litellm` but cannot read `sales`.
- Trade-off of the shared database: a database restore, or a server outage, affects app and gateway together. Back up `manufacturing_agents` as a whole.

## Authorisation
- Every request needs a virtual key. Unknown keys get 401 and disallowed aliases get 403 (verified), before anything reaches the provider.
- Agent keys cannot call `/key/*`, `/team/*` or other admin routes (verified).
- Allowed aliases per key are the hard boundary: the dev key has no `reasoning-model`, and the admin key has no models. A skill's declared fallback cannot widen it.
- Keys expire: agents after 90 days; dev, eval and admin after 30 days.

## Logging and storage (no sensitive content)
- **LiteLLM:**
  - `turn_off_message_logging: true`, `store_prompts_in_spend_logs: false`, `redact_messages_in_exceptions: true`.
  - Spend logs hold tags, token counts, cost, model and timing, with prompt and response stored as `{}` (verified: a marker string in the prompt was absent from the spend log).
- **App:**
  - `agent_runs` holds ids, alias, model, tokens, cost, status, error category and gateway call id. No prompt or response text.
  - Failure logs carry agent, purpose, alias, category, status, retry and call id.
  - Exception messages pass through `redact()` (`sk-…`, `Bearer …` and 64-hex values are masked).
- `/metrics` exposes labels for agent, alias, model, status and category only.
- **Not stored anywhere:** model "thinking" or private reasoning. Extended thinking is not enabled, and outputs are schema-constrained JSON.

## Content safety (unchanged by the gateway)
- Untrusted text is wrapped (`<untrusted_…>`) and treated as data (rule 2).
- Tools offered to the model are typed, allowlisted per agent and per skill. Their arguments are validated (`extra=forbid`) and the call is refused after two denials.
- The model cannot approve, send, or change prices or permissions. Only `platform/execution.py` writes externally.
- Model output is schema-validated and every number is grounded in the source.

## Supply chain
- LiteLLM is pinned to `1.112.1` (pip); the test-harness image is pinned by **digest**.
- LiteLLM v1.112.1 includes the fixes for every GitHub security advisory published for LiteLLM up to selection (all fixed in 1.111.0 or later). Re-check advisories before each upgrade.
- Telemetry is off (`LITELLM_TELEMETRY=False`), and the model price map comes from the installed package (`LITELLM_LOCAL_MODEL_COST_MAP=True`): the gateway makes no outbound call except to the configured upstream.
