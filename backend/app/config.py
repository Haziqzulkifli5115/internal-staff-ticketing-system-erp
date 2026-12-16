"""Settings, read from the .env file in the project folder (one level above backend/)."""

from functools import lru_cache
from pathlib import Path

from psycopg.conninfo import make_conninfo
from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = ROOT / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8", extra="ignore")

    app_env: str = "development"
    company_name: str = "Tekmotif Auto Components Sdn Bhd (test)"
    company_timezone: str = "Asia/Kuala_Lumpur"   # times in messages and e-mails

    db_host: str = "127.0.0.1"
    db_port: int = 5440
    db_name: str = "partsdesk"
    # Owner login: creates the tables (migrations only). It is a superuser, so row-level security does not apply.
    db_user: str = "partsdesk"
    db_password: SecretStr
    # App login: what the backend uses for everything else. Row-level security applies to it.
    app_db_user: str = "partsdesk_app"
    app_db_password: SecretStr

    redis_host: str = "127.0.0.1"
    redis_port: int = 6380
    redis_password: SecretStr

    smtp_host: str = "127.0.0.1"
    smtp_port: int = 1025
    smtp_use_tls: bool = False
    smtp_user: str = ""
    smtp_password: SecretStr = SecretStr("")
    smtp_from: str = "partsdesk@tekmotif.test"

    # Login and accounts (Step 4)
    jwt_secret: SecretStr
    access_token_minutes: int = 15
    refresh_token_days: int = 14
    allowed_email_domains: str = "tekmotif.test"   # comma-separated; empty = any domain
    email_check_mx: bool = False                   # check the domain can receive mail (needs internet)
    password_breach_check: bool = False            # check passwords against known leaks (needs internet)
    login_max_failures: int = 5
    lockout_minutes: int = 15
    frontend_url: str = "http://localhost:8000"    # where e-mail links point; the Next.js site from Step 7
    cookie_secure: bool = False                    # true when served over HTTPS

    # AI models (Step 5-6). EMBED_PROVIDER=fake gives offline test vectors (no OpenAI calls).
    llm_provider: str = "openai"
    llm_model: str = "gpt-6-luna"
    llm_reasoning_effort: str = "low"
    openai_api_key: SecretStr = SecretStr("")
    embed_provider: str = "openai"
    embed_model: str = "text-embedding-3-small"
    embed_dimensions: int = 1536          # must match vector(1536) in db/migrations/002_documents.sql

    # Documents (Step 5)
    upload_dir: str = "uploads"           # relative to the project folder; never served directly
    max_upload_mb: int = 20

    # The AI agent (Step 6)
    auto_answer_max_priority: str = "low"   # the AI answers by itself only up to this priority
    ai_min_confidence: float = 0.7          # below this, a person answers instead
    # Which ERP, until the admin chooses one in the web app (Admin > ERP connection), which then wins:
    # none (PartsDesk without an ERP), erpnext, or fake (offline mock data for tests; always wins)
    erp_provider: str = "none"
    erp_secret_key: SecretStr = SecretStr("")   # encrypts the ERP password saved from the web app
    erp_import_dir: str = ""                    # file import: folder with the ERP's CSV exports (default data/erp_import)
    # In Docker, "localhost" is the container itself: ERP addresses on localhost/127.0.0.1 are sent to this
    # host instead (docker-compose.app.yml sets host.docker.internal). Empty: addresses are used as saved.
    localhost_alias: str = ""

    # Load and background work (Step 8)
    jobs_mode: str = "worker"               # worker: scripts/worker.py does slow work; inline: the API does it
    worker_threads: int = 2                 # tickets/documents one worker process handles at the same time
    db_pool_size: int = 10                  # database connections per process (API or worker)
    ai_user_daily_limit: int = 30           # tickets per person per day the AI works on; more go to people
    ai_daily_limit: int = 1000              # tickets per day the AI works on, whole company

    erp_url: str = "http://localhost:8090"
    erp_api_key: str = ""
    erp_api_secret: SecretStr = SecretStr("")

    @model_validator(mode="after")
    def safe_for_production(self) -> "Settings":
        """With APP_ENV=production the API refuses to start on settings that are only fine on a laptop."""
        if not self.is_production:
            return self
        problems = []
        if len(self.jwt_secret.get_secret_value()) < 32:
            problems.append("JWT_SECRET must be at least 32 random characters")
        for name, value in (("DB_PASSWORD", self.db_password), ("APP_DB_PASSWORD", self.app_db_password),
                            ("REDIS_PASSWORD", self.redis_password)):
            secret = value.get_secret_value()
            if len(secret) < 16 or "change" in secret.lower() or "password" in secret.lower():
                problems.append(f"{name} must be a long random value, not a placeholder")
        if not self.erp_secret_key.get_secret_value():
            problems.append("ERP_SECRET_KEY must be set (it encrypts the saved ERP login)")
        if not self.frontend_url.startswith("https://"):
            problems.append("FRONTEND_URL must start with https://")
        if not self.cookie_secure:
            problems.append("COOKIE_SECURE must be true (the login cookie only over HTTPS)")
        for name in ("llm_provider", "embed_provider", "erp_provider"):
            if getattr(self, name) == "fake":
                problems.append(f"{name.upper()} must not be 'fake' (test-only stand-in)")
        if problems:
            raise ValueError("Unsafe settings for APP_ENV=production:\n  - " + "\n  - ".join(problems))
        return self

    @property
    def allowed_domains(self) -> set[str]:
        return {d.strip().lower() for d in self.allowed_email_domains.split(",") if d.strip()}

    @property
    def upload_path(self) -> Path:
        path = Path(self.upload_dir)
        return path if path.is_absolute() else ROOT / path

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"

    def _conninfo(self, user: str, password: SecretStr, name: str) -> str:
        return make_conninfo(
            host=self.db_host,
            port=self.db_port,
            dbname=self.db_name,
            user=user,
            password=password.get_secret_value(),
            connect_timeout=5,
            application_name=name,
        )

    @property
    def db_conninfo(self) -> str:
        """The backend's login (partsdesk_app)."""
        return self._conninfo(self.app_db_user, self.app_db_password, "partsdesk-backend")

    @property
    def db_owner_conninfo(self) -> str:
        """The owner login, for migrations and setup checks only."""
        return self._conninfo(self.db_user, self.db_password, "partsdesk-owner")

@lru_cache
def get_settings() -> Settings:
    return Settings()
