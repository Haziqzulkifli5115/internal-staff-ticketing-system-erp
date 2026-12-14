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

    erp_url: str = "http://localhost:8090"
    erp_api_key: str = ""
    erp_api_secret: SecretStr = SecretStr("")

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
