"""Settings, read from the .env file in the project folder (one level above backend/)."""

from functools import lru_cache
from pathlib import Path

from psycopg.conninfo import make_conninfo
from pydantic import SecretStr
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
    erp_provider: str = "erpnext"           # erpnext, or fake (offline mock data, for tests)

    erp_url: str = "http://localhost:8090"
    erp_api_key: str = ""
    erp_api_secret: SecretStr = SecretStr("")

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
