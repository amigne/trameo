"""Configuration lue dans les variables d'environnement `TRAMEO_*`."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, PostgresDsn
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="TRAMEO_",
        # .env de la racine du dépôt (cd server && uv run …), puis un éventuel .env local
        env_file=("../.env", ".env"),
        extra="ignore",
    )

    env: Literal["dev", "test", "prod"] = "dev"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    # URL au format SQLAlchemy/asyncpg : postgresql+asyncpg://user:pass@host:5432/base
    database_url: PostgresDsn = Field(
        default=PostgresDsn("postgresql+asyncpg://trameo:trameo@localhost:5432/trameo"),
    )

    host: str = "0.0.0.0"  # noqa: S104 - écoute dans le conteneur, seul Caddy est exposé
    port: int = 8000

    @property
    def database_url_sync(self) -> str:
        """URL pour les clients psycopg (procrastinate) : sans le suffixe `+asyncpg`."""
        return str(self.database_url).replace("postgresql+asyncpg://", "postgresql://", 1)


@lru_cache
def get_settings() -> Settings:
    return Settings()
