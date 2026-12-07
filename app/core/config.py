"""Application settings. All secrets come from the environment; nothing is hardcoded."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env",), env_prefix="", extra="ignore")

    # development | test | demo | pilot | production (docs/operations/environment-profiles.md). pilot and production are
    # the "live" profiles: validate_profile() refuses demo data, fixture credentials, mock model output, insecure cookies
    # and unauthorised external sends there. Any other value is refused (a typo must not skip the production checks).
    app_env: str = Field("development", description="development | test | demo | pilot | production")
    # PostgreSQL only (ADR-013/014). Runtime identity = least-privilege application role (DML, no DDL):
    #   DATABASE_URL=postgresql+psycopg://agents_app:<pw>@localhost:5432/manufacturing_agents
    # Migrations run as the schema-owner role: MIGRATION_DATABASE_URL (falls back to DATABASE_URL).
    database_url: str = ""
    migration_database_url: str = ""
    test_database_url: str = ""  # pytest and skill_eval only; the database name must end in _test
    database_pool_size: int = 10  # development values: size from web + worker threads and max_connections
    database_max_overflow: int = 10
    database_pool_timeout: int = 30
    database_pool_recycle: int = 1800
    # Run `alembic upgrade head` (behind an advisory lock) at start-up. Off in compose, where a one-shot `migrate`
    # service does it; on for single-process local development if you want it.
    migrate_on_start: bool = False
    data_dir: Path = BACKEND_DIR / "data"
    secret_key: str = Field("", description="Session signing secret. Required outside development/test.")

    # Execution safety. Outbound mail goes to the in-app simulator outbox unless this is "smtp"
    # AND allow_external_send is true. No real external writes happen by default.
    mail_mode: str = "simulator"  # simulator | smtp | outlook
    allow_external_send: bool = False
    # pilot/production: ALLOW_EXTERNAL_SEND=true is refused unless this names the owner's written authorisation (e.g. a
    # change or approval reference). It is reported (never a secret) in /system/info and the configuration check.
    external_send_authorization: str = ""
    # Recipients an external send may reach: comma-separated addresses and/or "@domain" entries. Outside production an
    # external send (smtp/outlook) is refused while this is empty, so a dev run cannot mail real customers or suppliers.
    mail_allowed_recipients: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from_sales: str = "sales@company.example"
    smtp_from_purchase: str = "purchase@company.example"
    # Outlook / Microsoft Graph mailbox (PROPOSED, B-04 / DP-03), delegated OAuth for one account (e.g. outlook.com with
    # tenant "consumers"). Inbound: JOB-01 polls OUTLOOK_MAIL_FOLDER for mail that arrives after connecting. Outbound
    # goes through Graph only when MAIL_MODE=outlook AND ALLOW_EXTERNAL_SEND=true. The refresh token is stored encrypted.
    outlook_enabled: bool = False
    outlook_client_id: str = ""
    outlook_client_secret: SecretStr = SecretStr("")
    outlook_tenant_id: str = "consumers"
    outlook_authority: str = ""  # default https://login.microsoftonline.com/<tenant>
    outlook_redirect_uri: str = "http://localhost:8000/auth/outlook/callback"
    outlook_graph_base_url: str = "https://graph.microsoft.com/v1.0"
    outlook_scopes: str = "User.Read Mail.ReadWrite Mail.Send"  # offline_access is always added (refresh token)
    outlook_email: str = ""  # the account that must sign in; another account is refused
    outlook_mail_folder: str = "inbox"  # well-known name (inbox) or the display name of a top-level folder
    outlook_inbound_mailbox: str = "sales"  # sales|purchase for new conversations; replies follow their thread
    outlook_poll_seconds: int = 60
    # true = JOB-01 (Outlook poll) runs only while a signed-in console has its notification stream open in this process
    # (Cloud Run request-based CPU: polling starts when someone opens the app and stops when the last one closes it).
    # Needs the scheduler in the API process (RUN_SCHEDULER=true). Other jobs are unaffected.
    mail_poll_requires_presence: bool = False
    frontend_url: str = "http://localhost:5173"  # where the OAuth callback returns the browser

    erp_mode: str = "fixture"  # fixture only: the live adapter is not implemented (DP-01/DP-02), so "live" is refused
    # pilot/production: the ERP adapter is a fixture and peer agents AG-03/05/08 are simulated stubs. Start-up is refused
    # until this is set to true, so a live profile can never run on simulated integrations by accident.
    allow_simulated_integrations: bool = False
    # Standalone master data mode (app/platform/masterdata.py): only active, application-maintained records drive the
    # agents; missing or stale data is reported as unavailable. Always on in pilot/production; true here = rehearse it.
    master_data_standalone: bool = False

    # LLM access (docs/architecture/llm-gateway.md). Two modes, chosen explicitly:
    #   mock    = deterministic fixture extractors, no network, no key (development, tests, demos)
    #   gateway = Claude through the internal LiteLLM gateway, authenticated with the calling agent's VIRTUAL key.
    # There is no direct-to-Anthropic path: the provider key lives only in the gateway container, and a gateway
    # failure is an error, never a silent switch to another route.
    llm_mode: str = ""  # mock | gateway ("" = derived from the deprecated LLM_PROVIDER, see _check_llm)
    # Runtime of one model step (ADR-023): langchain (LangChain create_agent + app middleware) | sdk (the original
    # Anthropic-SDK loop, kept for comparison and rollback). Same gateway, key, limits and records either way.
    llm_runtime: str = "langchain"
    llm_provider: str = ""  # DEPRECATED: fixture -> LLM_MODE=mock; anthropic/foundry are refused (use the gateway)
    litellm_base_url: str = "http://127.0.0.1:4000"
    litellm_sales_api_key: SecretStr = SecretStr("")        # AG-02 virtual key
    litellm_procurement_api_key: SecretStr = SecretStr("")  # AG-04 virtual key
    litellm_eval_api_key: SecretStr = SecretStr("")         # skill_eval --yes
    litellm_dev_api_key: SecretStr = SecretStr("")          # developer smoke tests
    llm_request_timeout_seconds: float = 120.0  # per HTTP attempt; the gateway's own upstream timeout is 110 s
    llm_max_retries: int = 2                    # in-call retries of transient failures (the ONLY retrying layer below the task)
    llm_retry_max_wait_s: float = 30.0          # a longer retry-after is handed to the task queue instead of sleeping
    llm_max_concurrency_per_agent: int = 4      # concurrent model calls per agent per process (admission control)
    llm_admission_wait_s: float = 20.0          # wait for a slot, then back-pressure (task retried later)
    llm_fallback_enabled: bool = True           # only fallbacks a skill declares, and only to a stronger alias
    llm_escalation_enabled: bool = False        # low-confidence escalation to reasoning-model (off until evaluated)
    usd_inr_rate: float = 84.0                  # converts the gateway's USD cost to INR for the budget cap
    llm_daily_budget_inr: float = 2000.0
    # Present only to detect a provider key handed to the APPLICATION by mistake (refused in production).
    anthropic_api_key: SecretStr = SecretStr("")
    anthropic_foundry_api_key: SecretStr = SecretStr("")

    # Runtime business skills (SKL-*): provider-independent SKILL.md folders loaded by app/platform/skills.py.
    skills_dir: Path = BACKEND_DIR / "skills"

    # Workers
    run_workers: bool = True
    worker_count: int = 2
    worker_poll_s: float = 0.5
    # Fairness: at most this many tasks of ONE agent in progress per claim decision (0 = worker_count - 1, min 1),
    # so a procurement backlog always leaves a worker for sales and vice versa.
    worker_max_inflight_per_agent: int = 0
    run_scheduler: bool = True
    # Graceful shutdown: how long stop() waits for tasks in progress to finish. A task still running after that keeps its
    # lease and is re-queued by JOB-12 when the lease expires (execution keys make the retry safe).
    worker_shutdown_grace_s: float = 20.0

    # Security
    session_ttl_hours: int = 12
    login_rate_per_min: int = 5
    api_rate_per_min: int = 600
    lockout_failures: int = 5
    cookie_secure: bool = False
    cors_origins: str = "http://localhost:5173"
    # Largest request body accepted (bytes). nginx allows 25 MiB on /api/; this also protects a directly reached API.
    max_request_bytes: int = 26 * 1024 * 1024
    # /metrics (Prometheus text) needs "Authorization: Bearer <token>" when set. It is never proxied by the console.
    metrics_token: SecretStr = SecretStr("")
    # POST /api/v1/internal/tick (Cloud Scheduler, every minute) needs header "X-Tick-Token: <token>"; empty = endpoint
    # off (404). Under request-based CPU the tick is what gives the in-process scheduler and workers CPU while nobody is
    # connected: it wakes the scheduler, then holds the request open until a full pass ran and the workers are idle.
    tick_token: SecretStr = SecretStr("")
    tick_max_s: float = 240.0

    # Load the Chapter 13 demo users and fixture master data at start-up (idempotent). Never in production.
    seed_demo_data: bool = False
    demo_password: str = Field("", description="Password for seeded demo users; required for demo seeding outside tests")
    # Passwordless sign-in to ONE existing account (POST /api/v1/auth/demo-login): its e-mail, e.g. a seeded demo user.
    # Empty = off. development/test/demo only: refused at start-up in pilot/production, and refused per request there too.
    # The account must exist, be active and not locked at the moment of sign-in; no password is read or returned.
    demo_login_email: str = Field("", description="E-mail of the existing account the console signs in without a password (non-live only)")

    @property
    def is_dev(self) -> bool:
        return self.app_env in {"development", "test", "demo"}

    @property
    def is_live(self) -> bool:
        """pilot or production: real users, real business data, the strict profile checks."""
        return self.app_env in LIVE_ENVS


APP_ENVS = ("development", "test", "demo", "pilot", "production")
LIVE_ENVS = frozenset({"pilot", "production"})
MAIL_MODES = ("simulator", "smtp", "outlook")
LLM_MODES = {"mock", "gateway"}
LLM_RUNTIMES = {"langchain", "sdk"}
# LangSmith / LangChain tracing would send prompts (customer and supplier business data) to a third party.
TRACING_ENV = ("LANGSMITH_API_KEY", "LANGCHAIN_API_KEY", "LANGSMITH_ENDPOINT", "LANGCHAIN_ENDPOINT")
TRACING_ON_ENV = ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING", "LANGSMITH_TRACING_V2")


def _check_llm(s: Settings) -> None:
    """Resolve and validate the LLM mode at start-up (not on the first enquiry). Mutates s.llm_mode."""
    legacy = s.llm_provider.strip().lower()
    if not s.llm_mode:
        if legacy in {"", "fixture"}:
            s.llm_mode = "mock"
        elif legacy in {"anthropic", "foundry"}:
            raise RuntimeError(f"LLM_PROVIDER={legacy} (direct provider access) was removed: model requests go through the "
                               "LiteLLM gateway. Set LLM_MODE=gateway, LITELLM_BASE_URL and the agent virtual keys "
                               "(docs/infrastructure/litellm-setup.md), and move the provider key to the gateway.")
        else:
            raise RuntimeError(f"LLM_PROVIDER is deprecated; set LLM_MODE to one of {sorted(LLM_MODES)}")
    if s.llm_mode not in LLM_MODES:
        raise RuntimeError(f"LLM_MODE must be one of {sorted(LLM_MODES)}, got {s.llm_mode!r}")
    s.llm_runtime = (s.llm_runtime or "").strip().lower()
    if s.llm_runtime not in LLM_RUNTIMES:
        raise RuntimeError(f"LLM_RUNTIME must be one of {sorted(LLM_RUNTIMES)}, got {s.llm_runtime!r}")
    on = [n for n in TRACING_ON_ENV if os.environ.get(n, "").strip().lower() in {"1", "true", "yes"}]
    if on:
        raise RuntimeError(f"{', '.join(on)} must not enable tracing: prompts are business data and may not leave for LangSmith")
    if s.app_env == "production":
        present = [n for n in TRACING_ENV if os.environ.get(n)]
        if present:
            raise RuntimeError(f"{', '.join(present)} must not be set in production (no LangSmith tracing or telemetry)")
    if legacy in {"anthropic", "foundry"}:
        raise RuntimeError(f"LLM_PROVIDER={legacy} conflicts with LLM_MODE={s.llm_mode}; remove LLM_PROVIDER")
    for name, v in (("LLM_REQUEST_TIMEOUT_SECONDS", s.llm_request_timeout_seconds), ("LLM_ADMISSION_WAIT_S", s.llm_admission_wait_s)):
        if v <= 0:
            raise RuntimeError(f"{name} must be positive")
    if not 0 <= s.llm_max_retries <= 5:
        raise RuntimeError("LLM_MAX_RETRIES must be between 0 and 5")
    if s.llm_max_concurrency_per_agent < 1:
        raise RuntimeError("LLM_MAX_CONCURRENCY_PER_AGENT must be at least 1")
    if s.llm_mode != "gateway":
        return
    if not s.litellm_base_url.startswith(("http://", "https://")):
        raise RuntimeError("LLM_MODE=gateway needs LITELLM_BASE_URL (e.g. http://127.0.0.1:4000)")
    if "api.anthropic.com" in s.litellm_base_url:
        raise RuntimeError("LITELLM_BASE_URL points at Anthropic directly; it must be the internal LiteLLM gateway")
    missing = [n for n, v in (("LITELLM_SALES_API_KEY", s.litellm_sales_api_key), ("LITELLM_PROCUREMENT_API_KEY", s.litellm_procurement_api_key))
               if not v.get_secret_value()]
    if missing:
        raise RuntimeError(f"LLM_MODE=gateway needs the agent virtual keys: {', '.join(missing)}")
    if s.app_env == "production":
        for name, v in (("ANTHROPIC_API_KEY", s.anthropic_api_key), ("ANTHROPIC_FOUNDRY_API_KEY", s.anthropic_foundry_api_key)):
            if v.get_secret_value():
                raise RuntimeError(f"{name} must not be set for the application: the provider key belongs to the gateway only")


def _url_part(url: str, part: str) -> str:
    from urllib.parse import urlparse

    u = urlparse(url)
    if part == "db":
        return u.path.rstrip("/").rsplit("/", 1)[-1]
    if part == "host":
        return u.hostname or ""
    return u.username or ""


def _weak_secret(v: str) -> str | None:
    if len(v) < 32:
        return "shorter than 32 characters"
    low = v.lower()
    if any(p in low for p in ("change", "example", "placeholder", "secret", "password")):
        return "looks like a placeholder"
    if len(set(v)) < 10:
        return "too few distinct characters"
    return None


def validate_profile(s: Settings) -> list[tuple[str, str, str]]:
    """Fail-safe check of the whole configuration for its APP_ENV profile (docs/operations/environment-profiles.md).

    Returns (level, setting, message) tuples; any "error" refuses start-up. Never includes a secret value."""
    out: list[tuple[str, str, str]] = []

    def err(k: str, m: str) -> None:
        out.append(("error", k, m))

    def warn(k: str, m: str) -> None:
        out.append(("warning", k, m))

    if s.app_env not in APP_ENVS:
        err("APP_ENV", f"must be one of {', '.join(APP_ENVS)}, got {s.app_env!r} (an unknown value would skip the live-profile checks)")
        return out
    if s.mail_mode not in MAIL_MODES:
        err("MAIL_MODE", f"must be one of {', '.join(MAIL_MODES)}, got {s.mail_mode!r}")
    if s.erp_mode != "fixture":
        err("ERP_MODE", "only 'fixture' exists: the live ERP adapter is not implemented (DP-01/DP-02)")
    origins = [o.strip() for o in s.cors_origins.split(",") if o.strip()]
    if "*" in origins:
        err("CORS_ORIGINS", "'*' is never allowed: the session cookie is sent with credentialed requests")
    if s.max_request_bytes < 1024 * 1024:
        err("MAX_REQUEST_BYTES", "must be at least 1 MiB (attachments and evidence files are uploaded through the API)")
    if s.session_ttl_hours < 1:
        err("SESSION_TTL_HOURS", "must be at least 1")
    if not s.is_live:
        return out

    # ---- pilot / production
    why = _weak_secret(s.secret_key)
    if why:
        err("SECRET_KEY", f"{why}; generate one with: python -c \"import secrets;print(secrets.token_hex(32))\"")
    if not s.cookie_secure:
        err("COOKIE_SECURE", "must be true: the session and CSRF cookies may travel only over HTTPS")
    if s.session_ttl_hours > 12:
        err("SESSION_TTL_HOURS", "must be 12 or less: users re-authenticate at least every 12 hours (OWASP ASVS 3.3.2)")
    if s.seed_demo_data:
        err("SEED_DEMO_DATA", "must be false: demo users and fixture records are not business data")
    if s.demo_password:
        err("DEMO_PASSWORD", "must be empty: it is the shared password of the seeded demo users (a fixture credential)")
    if s.demo_login_email.strip():
        err("DEMO_LOGIN_EMAIL", "must be empty: passwordless demo sign-in is for development/test/demo profiles only")
    if s.llm_mode != "gateway":
        err("LLM_MODE", "must be gateway: mock mode answers with fixture extractions, not with the model")
    for o in origins:
        if not o.startswith("https://"):
            err("CORS_ORIGINS", f"{o}: only https origins are allowed (normally none: the console is same-origin)")
    if _url_part(s.database_url, "db").endswith("_test"):
        err("DATABASE_URL", "points at a _test database, which the test suite empties")
    if s.test_database_url:
        warn("TEST_DATABASE_URL", "set in a live environment; nothing here uses it, remove it")
    if s.migration_database_url:
        warn("MIGRATION_DATABASE_URL", "the API process should hold only its own role's URL; migrations run as a separate job")
    if not s.allow_simulated_integrations:
        err("ALLOW_SIMULATED_INTEGRATIONS", "must be set to true to start: the ERP adapter is a fixture (SIM-ERP references) and "
            "peer agents AG-03/AG-05/AG-08 are simulated. Set it only with the owner's acceptance for this environment")
    else:
        warn("ALLOW_SIMULATED_INTEGRATIONS", "true: ERP and peer agents AG-03/AG-05/AG-08 are simulated (data_mode=simulated)")
    if s.allow_external_send:
        if not s.external_send_authorization.strip():
            err("EXTERNAL_SEND_AUTHORIZATION", "ALLOW_EXTERNAL_SEND=true needs the reference of the owner's written authorisation")
        if not s.mail_allowed_recipients.strip():
            if s.app_env == "pilot":
                err("MAIL_ALLOWED_RECIPIENTS", "a pilot sends only to named recipients: set the allowlist")
            else:
                warn("MAIL_ALLOWED_RECIPIENTS", "empty: production may send to any recipient once a send is approved")
        if s.mail_mode == "simulator":
            warn("ALLOW_EXTERNAL_SEND", "true, but MAIL_MODE=simulator: approved messages still stay in the simulator outbox")
        if s.mail_mode == "smtp" and not s.smtp_host:
            err("SMTP_HOST", "MAIL_MODE=smtp with ALLOW_EXTERNAL_SEND=true needs SMTP_HOST")
    else:
        warn("ALLOW_EXTERNAL_SEND", "false: approved messages are kept in the simulator outbox, nothing leaves the system")
    if s.outlook_enabled:
        missing = [n for n, v in (("OUTLOOK_CLIENT_ID", s.outlook_client_id), ("OUTLOOK_EMAIL", s.outlook_email),
                                  ("OUTLOOK_CLIENT_SECRET", s.outlook_client_secret.get_secret_value())) if not v]
        if missing:
            err("OUTLOOK_ENABLED", f"needs {', '.join(missing)}")
        if not s.outlook_redirect_uri.startswith("https://"):
            err("OUTLOOK_REDIRECT_URI", "must be an https URL in a live environment")
    if not s.run_workers:
        warn("RUN_WORKERS", "false: this process runs no tasks; another process must (python -m app.service worker)")
    if not s.run_scheduler:
        warn("RUN_SCHEDULER", "false: lease recovery, approval expiry and SLA jobs need another process (python -m app.service scheduler)")
    host = _url_part(s.database_url, "host")
    if host and host not in {"localhost", "127.0.0.1", "::1"} and "sslmode=" not in s.database_url:
        warn("DATABASE_URL", f"no sslmode for the network host {host}: use sslmode=verify-full, or a private network/socket")
    if not s.metrics_token.get_secret_value():
        warn("METRICS_TOKEN", "empty: /metrics answers anyone who reaches the API port (the console never proxies it)")
    if s.mail_poll_requires_presence and not s.run_scheduler:
        warn("MAIL_POLL_REQUIRES_PRESENCE", "true with RUN_SCHEDULER=false: a separate scheduler process never sees a "
             "connected console, so the Outlook poll never runs")
    if s.mail_poll_requires_presence and not s.tick_token.get_secret_value():
        warn("TICK_TOKEN", "empty with MAIL_POLL_REQUIRES_PRESENCE=true: under request-based CPU, scheduled jobs and "
             "workers pause while nobody is connected unless something calls /api/v1/internal/tick")
    return out


def summary(s: Settings) -> dict:
    """The effective profile without secret values (configuration check, start-up log)."""
    def present(v) -> str:
        v = v.get_secret_value() if isinstance(v, SecretStr) else v
        return "set" if v else "empty"

    sends = "simulator"
    if s.allow_external_send and s.mail_mode == "smtp" and s.smtp_host:
        sends = "smtp"
    elif s.allow_external_send and s.mail_mode == "outlook" and s.outlook_enabled:
        sends = "outlook"
    return {
        "app_env": s.app_env, "live_profile": s.is_live,
        "database": {"host": _url_part(s.database_url, "host"), "name": _url_part(s.database_url, "db"),
                     "user": _url_part(s.database_url, "user")},
        "secret_key": f"{'set' if s.secret_key else 'empty'} ({len(s.secret_key)} chars)",
        "cookie_secure": s.cookie_secure, "session_ttl_hours": s.session_ttl_hours, "cors_origins": s.cors_origins,
        "seed_demo_data": s.seed_demo_data, "demo_password": present(s.demo_password),
        "demo_login_email": s.demo_login_email.strip() or None,
        "llm_mode": s.llm_mode, "llm_runtime": s.llm_runtime, "litellm_base_url": s.litellm_base_url,
        "agent_keys": {"sales": present(s.litellm_sales_api_key), "procurement": present(s.litellm_procurement_api_key)},
        "mail_mode": s.mail_mode, "outbound_adapter": sends, "allow_external_send": s.allow_external_send,
        "external_send_authorization": s.external_send_authorization or None,
        "mail_allowed_recipients": len([r for r in s.mail_allowed_recipients.split(",") if r.strip()]),
        "outlook_enabled": s.outlook_enabled, "erp_mode": s.erp_mode, "allow_simulated_integrations": s.allow_simulated_integrations,
        "run_workers": s.run_workers, "worker_count": s.worker_count, "run_scheduler": s.run_scheduler,
        "metrics_token": present(s.metrics_token), "max_request_bytes": s.max_request_bytes,
        "mail_poll_requires_presence": s.mail_poll_requires_presence, "tick_token": present(s.tick_token),
    }


def _normalise(s: Settings) -> None:
    s.app_env = (s.app_env or "").strip().lower()
    s.mail_mode = (s.mail_mode or "").strip().lower()
    s.erp_mode = (s.erp_mode or "").strip().lower()


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    _normalise(s)
    if not s.secret_key:
        if s.app_env in {"development", "test"}:
            import secrets

            s.secret_key = secrets.token_hex(32)
        else:
            raise RuntimeError("SECRET_KEY must be set outside development/test")
    s.data_dir.mkdir(parents=True, exist_ok=True)
    if not s.database_url.startswith("postgresql"):
        raise RuntimeError("DATABASE_URL must be set to a PostgreSQL URL, e.g. "
                           "postgresql+psycopg://agents_app:<password>@127.0.0.1:5433/manufacturing_agents "
                           "(start the database with `docker compose up -d db`; see README)")
    if s.migration_database_url and not s.migration_database_url.startswith("postgresql"):
        raise RuntimeError("MIGRATION_DATABASE_URL must be a PostgreSQL URL")
    if s.app_env == "production" and s.seed_demo_data:
        raise RuntimeError("SEED_DEMO_DATA must be false in production (demo users and fixture data are not business data)")
    _check_llm(s)
    errors = [f"{k}: {m}" for level, k, m in validate_profile(s) if level == "error"]
    if errors:
        raise RuntimeError(f"configuration refused for APP_ENV={s.app_env!r} "
                           f"(python -m app.core.config check lists every problem):\n  - " + "\n  - ".join(errors))
    return s


def check(argv: list[str] | None = None) -> int:
    """`python -m app.core.config check [--json]`: validate the environment without starting anything.
    Exit 0 = start-up would be accepted, 1 = refused. Prints no secret values."""
    import json
    import sys

    argv = list(sys.argv[1:] if argv is None else argv)
    problems: list[tuple[str, str, str]] = []
    info: dict = {}
    try:
        s = Settings()
        _normalise(s)
        info = summary(s)
        try:
            _check_llm(s)
        except RuntimeError as e:
            problems.append(("error", "LLM", str(e)))
        if not s.secret_key and s.app_env not in {"development", "test"}:
            problems.append(("error", "SECRET_KEY", "must be set outside development/test"))
        if not s.database_url.startswith("postgresql"):
            problems.append(("error", "DATABASE_URL", "must be a PostgreSQL URL"))
        problems += [p for p in validate_profile(s) if p not in problems]
    except Exception as e:  # noqa: BLE001 - report, do not crash the check
        problems.append(("error", "settings", str(e)))
    ok = not any(level == "error" for level, _, _ in problems)
    if "--json" in argv:
        print(json.dumps({"accepted": ok, "profile": info, "problems": [dict(zip(("level", "setting", "message"), p)) for p in problems]},
                         indent=2))
    else:
        for k, v in info.items():
            print(f"{k:30} {v}")
        print()
        for level, k, m in problems:
            print(f"{level.upper():8} {k}: {m}")
        print(f"\nstart-up {'ACCEPTED' if ok else 'REFUSED'} for APP_ENV={info.get('app_env')!r}")
    return 0 if ok else 1


if __name__ == "__main__":
    import sys

    if sys.argv[1:2] != ["check"]:
        raise SystemExit("usage: python -m app.core.config check [--json]")
    raise SystemExit(check(sys.argv[2:]))
