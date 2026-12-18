from functools import lru_cache
from pathlib import Path

from psycopg.conninfo import make_conninfo
from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = ROOT / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8", extra="ignore")

    app_env: str = "development"
    company_name: str = "Tekmotif Auto Components Sdn Bhd (test)"
    company_timezone: str = "Asia/Kuala_Lumpur"

    db_host: str = "127.0.0.1"
    db_port: int = 5440
    db_name: str = "partsdesk"
    db_user: str = "partsdesk"
    db_password: SecretStr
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

    jwt_secret: SecretStr
    access_token_minutes: int = 15
    refresh_token_days: int = 14
    allowed_email_domains: str = "tekmotif.test"
    email_check_mx: bool = False
    password_breach_check: bool = False
    login_max_failures: int = 5
    lockout_minutes: int = 15
    frontend_url: str = "http://localhost:8000"
    cookie_secure: bool = False

    llm_provider: str = "openai"
    llm_model: str = "gpt-6-luna"
    llm_reasoning_effort: str = "low"
    openai_api_key: SecretStr = SecretStr("")
    embed_provider: str = "openai"
    embed_model: str = "text-embedding-3-small"
    embed_dimensions: int = 1536
    search_max_distance: float | None = Field(default=None, gt=0, le=2)

    upload_dir: str = "uploads"
    max_upload_mb: int = 20

    auto_answer_max_priority: str = "low"
    ai_min_confidence: float = 0.7
    erp_provider: str = "none"
    erp_secret_key: SecretStr = SecretStr("")
    localhost_alias: str = ""

    jobs_mode: str = "worker"
    worker_threads: int = 2
    db_pool_size: int = 10
    ai_user_daily_limit: int = 30
    ai_daily_limit: int = 1000

    erp_url: str = "http://localhost:8090"
    erp_api_key: str = ""
    erp_api_secret: SecretStr = SecretStr("")

    @model_validator(mode="after")
    def safe_for_production(self) -> "Settings":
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
        return self._conninfo(self.app_db_user, self.app_db_password, "partsdesk-backend")

    @property
    def db_owner_conninfo(self) -> str:
        return self._conninfo(self.db_user, self.db_password, "partsdesk-owner")

@lru_cache
def get_settings() -> Settings:
    return Settings()

