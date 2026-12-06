# Environment profiles and fail-safe configuration validation

Status: implemented and tested 05-Dec-2026 (Stage 13). Nothing has been activated: the development environment is unchanged
(`LLM_MODE=mock`, `MAIL_MODE=simulator`, `OUTLOOK_ENABLED=false`, `ALLOW_EXTERNAL_SEND=false`).

## 1. Profiles

`APP_ENV` selects the profile. Only these five values are accepted. Any other value, a typo such as `prod` included, is
refused at start-up. Before this stage, an unknown value silently skipped the production checks.

| | development | test | demo | pilot | production |
|---|---|---|---|---|---|
| Purpose | local work | pytest, acceptance API | trial with synthetic data (gcp-infra, rehearsal stack) | supervised pilot | live operation |
| Template | `deploy/profiles/development.env.example` | `deploy/profiles/test.env.example` (set by `tests/conftest.py`) | `deploy/stack/rehearsal.env` | `deploy/profiles/pilot.env.example` | `deploy/profiles/production.env.example` |
| Data | Chapter 13 demo seed | `_test` DB, emptied per test | demo seed | **separate pilot DB**, no demo data | production DB, no demo data |
| Users | demo users (shared password) | demo users (test password) | demo users | provisioned with `scripts/manage_users.py` | provisioned |
| Model | `mock` | `mock` (gateway tests: Docker harness, mock upstream) | gateway (mock upstream in the rehearsal) | gateway, **restricted pilot keys** | gateway |
| Mail out | simulator | simulator | simulator | simulator; phase 2 only with written authorisation and named recipients | simulator until authorised |
| Mail in | simulator / `.eml` upload | simulator | simulator | dedicated pilot mailbox (Outlook) | connected mailbox |
| ERP, AG-03/05/08 | fixture / simulated | fixture / simulated | fixture / simulated | fixture / simulated, accepted explicitly | **refused until accepted** (`ALLOW_SIMULATED_INTEGRATIONS`) |
| API docs / OpenAPI | on | on | on | off | off |

`pilot` and `production` are the *live* profiles (`Settings.is_live`). `development`, `test` and `demo` keep the
developer conveniences (`Settings.is_dev`): the mail simulator, the `.eml` upload, `/dev/run-job` and fault injection.

## 2. Validation (`app/core/config.py` → `validate_profile`)

Run without starting anything: `python -m app.core.config check [--json]`. Exit 0 means start-up would be accepted;
exit 1 means refused. It prints the effective profile and every problem, never a secret value. The same check runs
inside `get_settings()`, so the API, the migrate job, the worker/scheduler process and every script refuse to run on a
refused profile. At start-up the API logs the effective profile (`configuration profile {...}`) and every warning.

**Every profile** refuses:
- an unknown `APP_ENV`, `MAIL_MODE` or `ERP_MODE` (`live` ERP is not implemented);
- `CORS_ORIGINS=*`;
- `MAX_REQUEST_BYTES` below 1 MiB;
- `SESSION_TTL_HOURS` below 1.

**pilot and production** also refuse:

| Setting | Refused when |
|---|---|
| `SECRET_KEY` | shorter than 32 characters, contains placeholder words, or has fewer than 10 distinct characters |
| `COOKIE_SECURE` | false (cookies over HTTPS only) |
| `SESSION_TTL_HOURS` | over 12 (re-authentication at least every 12 hours, OWASP ASVS 3.3.2) |
| `SEED_DEMO_DATA` / `DEMO_PASSWORD` | true / set (demo users and their shared password are fixture credentials) |
| `DEMO_LOGIN_EMAIL` | set (passwordless demo sign-in, `POST /api/v1/auth/demo-login`; also refused per request in these profiles) |
| `LLM_MODE` | not `gateway` (mock mode returns fixture extractions, not model output) |
| `CORS_ORIGINS` | any origin that is not https (normally empty: the console is same-origin) |
| `DATABASE_URL` | a database whose name ends in `_test` |
| `ALLOW_SIMULATED_INTEGRATIONS` | not true: the fixture ERP reference and AG-03/05/08 are simulated. It must be acknowledged explicitly. ERP integration itself is not required (owner decision 05-Dec-2026); the acknowledgement records that simulated interfaces and data are present, not that an ERP is missing |
| `ALLOW_EXTERNAL_SEND=true` | without `EXTERNAL_SEND_AUTHORIZATION` (reference of the owner's written authorisation); in **pilot** also without `MAIL_ALLOWED_RECIPIENTS` |
| `MAIL_MODE=smtp` + sending | without `SMTP_HOST` |
| `OUTLOOK_ENABLED=true` | without client id, client secret and mailbox, or with a non-https redirect URI |

They also warn on:
- external sending off ("nothing leaves the system": informational);
- an empty allowlist in production;
- `RUN_WORKERS` / `RUN_SCHEDULER` off;
- a network database host without `sslmode`;
- an empty `METRICS_TOKEN`;
- `TEST_DATABASE_URL` / `MIGRATION_DATABASE_URL` present in the API environment.

The existing refusals remain:
- a provider key given to the application (production);
- LangSmith/LangChain tracing (any profile);
- a gateway URL that points at Anthropic;
- missing agent keys in gateway mode.

**Pilot and production start-up only:** the API refuses to start while any synthetic (fixture) master data is present (Master Data import provides the business records), and when its database role is a superuser, may create
roles or databases, may CREATE in an application schema, owns application tables, or may UPDATE the audit log
(`app/platform/ops.py` → `db_role_problems`). The application must connect as `agents_app`; migrations run as
`agents_migrator` in a separate job.

## 3. New settings (all default to the safe value)

| Setting | Default | Meaning |
|---|---|---|
| `EXTERNAL_SEND_AUTHORIZATION` | empty | written authorisation reference; required with `ALLOW_EXTERNAL_SEND=true` in pilot/production |
| `ALLOW_SIMULATED_INTEGRATIONS` | false | live profiles start only when set to true (ERP and peers are simulated) |
| `MAX_REQUEST_BYTES` | 26 MiB | larger bodies → 413; bodies without a length (chunked) → 411 |
| `METRICS_TOKEN` | empty | when set, `/metrics` needs `Authorization: Bearer <token>` |
| `WORKER_SHUTDOWN_GRACE_S` | 20 | graceful shutdown wait for tasks in progress |
| `MASTER_DATA_STANDALONE` | false | standalone master-data rules in development/demo (always on in pilot/production): only active, application-maintained master records; missing or stale data is unavailable (docs/operations/master-data.md) |
| `FORWARDED_ALLOW_IPS` (uvicorn) | 127.0.0.1 in the image | proxies trusted for `X-Forwarded-For`; was `*` |
| `DEMO_LOGIN_EMAIL` | empty (off) | development/test/demo only (PROPOSED): the e-mail of ONE existing account the console signs in to without a password. See below |

**Demo sign-in (`DEMO_LOGIN_EMAIL`).** `GET /api/v1/auth/demo` tells the console whether demo sign-in is offered and for
which account (e-mail and display name only). `POST /api/v1/auth/demo-login` with `{"email": ...}` opens an ordinary
server-side session (the same session row, HttpOnly `sid` cookie, CSRF cookie, TTL and `auth.login` audit entry as a
password sign-in; the audit details carry `"method": "demo"`). Safeguards:
- refused at start-up in pilot/production (table above) and again on every request there;
- only the configured account: the e-mail in the request must match it, and the account must exist in the database, be
  active and not be locked at that moment (re-checked on every call; a deactivated account turns the feature off);
- no password is read, compared, returned or stored anywhere (the password hash is not touched);
- `Content-Type: application/json` is required, so another site cannot sign a visitor in (login CSRF); rate-limited
  like `/login` (`LOGIN_RATE_PER_MIN` per client address).

The console fills the e-mail field with that account and signs in automatically. After a user chooses **Sign out** it
stops doing so on that device (also after a reload and in other tabs). The password form stays, plus a "Continue as demo
account" button, until the next demo sign-in.

## 4. Where secrets live

| Secret | Development | Pilot / production |
|---|---|---|
| `SECRET_KEY`, DB role passwords, `METRICS_TOKEN` | `agent-backend/.env` (git-ignored) | secret store (gcp-infra: Secret Manager), injected as environment variables |
| Agent virtual keys `LITELLM_SALES_API_KEY`, `LITELLM_PROCUREMENT_API_KEY` | `.env` | secret store; pilot keys are separate and restricted (`deploy/profiles/pilot.gateway.env.example`) |
| Provider key, LiteLLM master key | `../litellm-gateway/.env` only | the gateway's secret only, never the application's |
| Outlook client secret | `.env` | secret store; it also derives the token-encryption key, so rotating it means reconnecting the mailbox |

Templates in `deploy/profiles/` contain no secret values (verified by the secret scan in the completion report).

## 5. Secret rotation (procedure; no rotation was performed in this stage)

| Secret | Steps | Effect on users |
|---|---|---|
| DB role password (`agents_app`, `agents_migrator`, `agents_readonly`, `litellm_gateway`) | `ALTER ROLE <role> PASSWORD '<new>'` as the admin → update the secret store → restart the services using it (API/worker, migrate job, gateway) | none; `/readyz` 503 until restarted with the new password |
| `SECRET_KEY` | new value in the secret store → restart the API | none functionally today (sessions are random server-side tokens). Rotate on suspicion of exposure |
| Agent virtual keys | new value in the gateway `.env` and the app's secret store → `./provision-keys.sh` → restart the API → retire the old key (keys.yaml TTL also expires them) | model calls fail with `auth` until both sides use the new key |
| LiteLLM master key, provider key | gateway `.env` only → restart the gateway → re-provision keys if the master key changed | brief gateway outage; tasks retry |
| `METRICS_TOKEN` | secret store → restart the API → update the scraper | none |
| Outlook client secret | Entra ID → secret store → restart → **reconnect the mailbox** (the token encryption key derives from it) | inbound polling pauses until reconnected |
| User passwords | `scripts/manage_users.py reset-password` (revokes the user's sessions) or the self-service change | that user signs in again |

After any rotation, run `python -m app.core.config check`, then `/readyz`, then `python -m app.platform.ops check`.
