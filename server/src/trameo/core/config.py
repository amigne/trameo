"""Configuration lue dans les variables d'environnement `TRAMEO_*`."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, PostgresDsn
from pydantic_settings import BaseSettings, SettingsConfigDict

PRIVATE_NETWORKS = "127.0.0.0/8,::1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,fc00::/7"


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

    # Sauvegarde (ADR 0012) : dossier, heure (cron, UTC), nombre de sauvegardes prouvées
    # gardées, âge au-delà duquel on alerte, et commandes du client PostgreSQL (réglables
    # pour les tests).
    backups_dir: Path = Path("/data/backups")
    backup_cron: str = "30 3 * * *"
    backup_keep: int = Field(default=14, ge=1)
    backup_max_age_hours: int = Field(default=36, ge=1)
    pg_dump: str = "pg_dump"
    pg_restore: str = "pg_restore"

    # Alertes : webhook (POST JSON) et/ou courriel.
    alert_webhook_url: str | None = None
    alert_email: str | None = None
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: str | None = None
    smtp_from: str | None = None
    # « starttls » (port 587), « tls » (port 465) ou « none » (relais local).
    smtp_security: Literal["starttls", "tls", "none"] = "starttls"

    host: str = "0.0.0.0"  # noqa: S104 - écoute dans le conteneur, seul Caddy est exposé
    port: int = 8000
    # Peers whose X-Forwarded-For / X-Forwarded-Proto Uvicorn believes: comma-separated
    # addresses or CIDR ranges, or "*". Empty: loopback and private networks, where Caddy
    # runs next to the API. Caddy decides which proxies in front of it are trusted.
    forwarded_allow_ips: str = ""

    @property
    def trusted_forwarders(self) -> str:
        return self.forwarded_allow_ips.strip() or PRIVATE_NETWORKS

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
