"""Application settings. All secrets come from the environment; nothing is hardcoded."""
from __future__ import annotations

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
    mail_mode: str = "simulator"  # simulator | smtp
    allow_external_send: bool = False
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from_sales: str = "sales@company.example"
    smtp_from_purchase: str = "purchase@company.example"
    erp_mode: str = "fixture"  # fixture | live (live adapter not implemented: DP-01/DP-02)

    # LLM gateway. provider "fixture" = deterministic development extractor (no network);
    # "anthropic" = Claude API (ANTHROPIC_API_KEY);
    # "foundry"   = Claude on Microsoft Foundry (ANTHROPIC_FOUNDRY_API_KEY + ANTHROPIC_FOUNDRY_RESOURCE or _BASE_URL).
    # On Foundry, LLM_MODEL_STRONG / LLM_MODEL_FAST are the deployment names.
    llm_provider: str = "fixture"
    anthropic_api_key: SecretStr = SecretStr("")
    anthropic_foundry_api_key: SecretStr = SecretStr("")
    anthropic_foundry_resource: str = ""  # e.g. "my-resource" -> https://my-resource.services.ai.azure.com/anthropic/
    anthropic_foundry_base_url: str = ""  # alternative to the resource name (mutually exclusive)
    llm_model_strong: str = "claude-opus-5-5"
    llm_model_fast: str = "claude-haiku-5-5"
    llm_daily_budget_inr: float = 2000.0
    llm_timeout_s: float = 60.0

    # Runtime business skills (SKL-*): provider-independent SKILL.md folders loaded by app/platform/skills.py.
    skills_dir: Path = BACKEND_DIR / "skills"

    # Workers
    run_workers: bool = True
    worker_count: int = 2
    worker_poll_s: float = 0.5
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


LLM_PROVIDERS = {"fixture", "anthropic", "foundry"}


def _check_llm(s: Settings) -> None:
    """Fail at start-up, not on the first enquiry, when a real provider is selected without its settings."""
    if s.llm_provider not in LLM_PROVIDERS:
        raise RuntimeError(f"LLM_PROVIDER must be one of {sorted(LLM_PROVIDERS)}, got {s.llm_provider!r}")
    if s.llm_provider == "anthropic" and not s.anthropic_api_key.get_secret_value():
        raise RuntimeError("LLM_PROVIDER=anthropic needs ANTHROPIC_API_KEY")
    if s.llm_provider == "foundry":
        if not s.anthropic_foundry_api_key.get_secret_value():
            raise RuntimeError("LLM_PROVIDER=foundry needs ANTHROPIC_FOUNDRY_API_KEY")
        if bool(s.anthropic_foundry_resource) == bool(s.anthropic_foundry_base_url):
            raise RuntimeError("LLM_PROVIDER=foundry needs exactly one of ANTHROPIC_FOUNDRY_RESOURCE or ANTHROPIC_FOUNDRY_BASE_URL")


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
