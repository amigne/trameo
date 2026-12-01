"""Configuration lue dans les variables d'environnement `TRAMEO_*`."""

from functools import lru_cache
from pathlib import Path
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

    # Fichiers joints (ADR 0008) : dossier de stockage, taille maximale d'un envoi, et délai
    # avant de supprimer un fichier qu'aucune page ne contient plus.
    files_dir: Path = Path("/data/files")
    max_upload_mb: int = Field(default=100, ge=1)
    files_grace_days: int = Field(default=30, ge=0)
    # Taille maximale d'une archive d'import (ADR 0010).
    max_import_mb: int = Field(default=500, ge=1)

    host: str = "0.0.0.0"  # noqa: S104 - écoute dans le conteneur, seul Caddy est exposé
    port: int = 8000

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def max_import_bytes(self) -> int:
        return self.max_import_mb * 1024 * 1024

    @property
    def imports_dir(self) -> Path:
        """Archives en cours d'import, supprimées une fois l'import terminé."""
        return self.files_dir / "imports"

    @property
    def database_url_sync(self) -> str:
        """URL pour les clients psycopg (procrastinate) : sans le suffixe `+asyncpg`."""
        return str(self.database_url).replace("postgresql+asyncpg://", "postgresql://", 1)


@lru_cache
def get_settings() -> Settings:
    return Settings()
