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
    db_user: str = "partsdesk"
    db_password: SecretStr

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

    @property
    def db_conninfo(self) -> str:
        return make_conninfo(
            host=self.db_host,
            port=self.db_port,
            dbname=self.db_name,
            user=self.db_user,
            password=self.db_password.get_secret_value(),
            connect_timeout=5,
            application_name="partsdesk-backend",
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
