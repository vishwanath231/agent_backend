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

    app_env: str = Field("development", description="development | test | demo | production")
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
    frontend_url: str = "http://localhost:5173"  # where the OAuth callback returns the browser

    erp_mode: str = "fixture"  # fixture | live (live adapter not implemented: DP-01/DP-02)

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

    # Security
    session_ttl_hours: int = 12
    login_rate_per_min: int = 5
    api_rate_per_min: int = 600
    lockout_failures: int = 5
    cookie_secure: bool = False
    cors_origins: str = "http://localhost:5173"

    # Load the Chapter 13 demo users and fixture master data at start-up (idempotent). Never in production.
    seed_demo_data: bool = False
    demo_password: str = Field("", description="Password for seeded demo users; required for demo seeding outside tests")

    @property
    def is_dev(self) -> bool:
        return self.app_env in {"development", "test", "demo"}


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


@lru_cache
def get_settings() -> Settings:
    s = Settings()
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
    return s
