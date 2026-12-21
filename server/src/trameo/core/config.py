"""Configuration read from the `TRAMEO_*` environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import Literal, Self
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from croniter import croniter  # type: ignore[import-untyped]
from pydantic import Field, PostgresDsn, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from trameo.core.network import AddressPolicy


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="TRAMEO_",
        # .env at the root of the repository (cd server && uv run …), then a local .env if any
        env_file=("../.env", ".env"),
        extra="ignore",
    )

    env: Literal["dev", "test", "prod"] = "dev"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    # URL in SQLAlchemy/asyncpg format: postgresql+asyncpg://user:pass@host:5432/database
    database_url: PostgresDsn = Field(
        default=PostgresDsn("postgresql+asyncpg://trameo:trameo@localhost:5432/trameo"),
    )

    # Attached files (ADR 0008): storage folder, maximum size of an upload, and delay
    # before deleting a file that no page holds any more.
    files_dir: Path = Path("/data/files")
    max_upload_mb: int = Field(default=100, ge=1)
    files_grace_days: int = Field(default=30, ge=0)
    # Delay during which an administrator may restore a deleted workspace (#42).
    workspaces_grace_days: int = Field(default=30, ge=0)
    # Delay before a synced content no page shows any more is removed (#35), in days.
    synced_grace_days: int = Field(default=30, ge=0)
    # Maximum size of an import archive (ADR 0010).
    max_import_mb: int = Field(default=500, ge=1)
    # Disk space kept free (#290): uploads and imports are refused below it, in MB.
    min_free_disk_mb: int = Field(default=1024, ge=0)
    # Attached files one account may have added, in MB (#290); 0: no limit.
    storage_quota_mb: int = Field(default=0, ge=0)

    # Backup (ADR 0012): folder, time (cron, UTC), number of proven backups kept, age
    # beyond which an alert goes out, and PostgreSQL client commands (adjustable for
    # tests).
    backups_dir: Path = Path("/data/backups")
    backup_cron: str = "30 3 * * *"
    backup_keep: int = Field(default=14, ge=1)
    backup_max_age_hours: int = Field(default=36, ge=1)
    pg_dump: str = "pg_dump"
    pg_restore: str = "pg_restore"
    # Encryption of the backups at rest with age (#590, ADR 0058): post-quantum recipients
    # (separated by commas), and the identity that reads the backups back, when given. See
    # `backup/age.py`; `age` and `age-keygen` are the commands.
    backup_recipients: str | None = None
    backup_identity: SecretStr | None = None
    age: str = "age"
    age_keygen: str = "age-keygen"
    # The former format (#295, ADR 0047), deprecated: a secret key, or a public key (the
    # private key is given only to read the backups back). With age recipients set, they
    # only read back the backups they sealed. See `backup/crypto.py`.
    backup_key: SecretStr | None = None
    backup_public_key: str | None = None
    backup_private_key: SecretStr | None = None

    # Extension modules installed from the interface (#108, ADR 0050): their packages, on a
    # persistent volume; safe mode starts without any of them; Ed25519 public keys whose
    # signatures are trusted (base64, separated by commas or spaces); largest package.
    modules_dir: Path = Path("/data/modules")
    modules_safe_mode: bool = False
    modules_trusted_keys: str = ""
    modules_max_mb: int = Field(default=50, ge=1)

    # Alerts: webhook (JSON POST) and/or email.
    alert_webhook_url: str | None = None
    alert_email: str | None = None
    smtp_host: str | None = None
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_user: str | None = None
    # Never shown in logs or errors (#547).
    smtp_password: SecretStr | None = None
    smtp_from: str | None = None
    # "starttls" (port 587), "tls" (port 465) or "none" (local relay).
    smtp_security: Literal["starttls", "tls", "none"] = "starttls"
    # Hosts or networks (CIDR, comma-separated) that notification channels may reach besides
    # public addresses: a self-hosted ntfy on the local network (#221).
    notify_allowed_networks: str = ""
    # Address at which people open Trameo (https://notes.example.org), for the links of
    # e-mail notifications (ADR 0043). Without it, mails carry no links.
    public_url: str | None = None

    # Automations (ADR 0044): guards of each automation.
    automation_max_depth: int = Field(default=5, ge=0, le=50)
    automation_per_minute: int = Field(default=60, ge=1)
    automation_per_day: int = Field(default=1000, ge=1)
    # Below the 10-minute lease of a run (`automations.service.LEASE`, #578): a run still
    # going when its lease ends would be taken by another runner as well.
    automation_max_seconds: int = Field(default=300, ge=1, le=540)
    # Hosts or networks (CIDR, comma-separated) the "Call a webhook" action may reach besides
    # public addresses (#214).
    automation_allowed_networks: str = ""

    # Interface defaults (ADR 0027): the locale when the browser asks for none offered, and
    # the zone of times for whoever has not chosen one.
    default_locale: Literal["en-US", "en-GB", "fr-FR", "fr-CH"] = "en-US"
    time_zone: str = "UTC"

    # Master key that encrypts the secrets stored by the server (ADR 0032): AI provider keys,
    # notification channels… 32 random bytes in base64 (`trameo generate-secrets-key`), and
    # the previous one while secrets are re-encrypted (`trameo rotate-secrets-key`). Without
    # it, AI and the channels that need a secret are unavailable.
    secrets_key: SecretStr | None = None
    secrets_key_previous: SecretStr | None = None
    # Former names (until 0.1.1), no longer read since 0.3.5: set, they stop the start
    # rather than leave the secrets unreadable (#558).
    ai_key: SecretStr | None = None
    ai_key_previous: SecretStr | None = None

    # PDF made by the server (#2, ADR 0038): the rendering service (Gotenberg, compose
    # profile `pdf`), and the address at which its Chromium reaches this instance (Caddy's
    # internal listener). The service is offered only while it answers.
    pdf_renderer_url: str | None = "http://gotenberg:3000"
    pdf_page_url: str = "http://caddy:8081"

    host: str = "0.0.0.0"  # noqa: S104 - listens inside the container, only Caddy is exposed
    port: int = 8000
    # Peers whose X-Forwarded-For / X-Forwarded-Proto Uvicorn believes: comma-separated
    # addresses or CIDR ranges, or "*". Empty: loopback and the networks the API reaches
    # without a gateway, that is its compose network where Caddy runs (#294). Caddy decides
    # which proxies in front of it are trusted.
    forwarded_allow_ips: str = ""
    # Session cookie always marked `Secure`, whatever scheme the API sees (#146). Unset:
    # yes in `prod`, so that a misconfigured proxy cannot send it over plain HTTP; elsewhere
    # only for requests that arrive over HTTPS. `false` for a `prod` instance served over
    # plain HTTP on purpose (browsers drop a `Secure` cookie on such a site).
    secure_cookies: bool | None = None

    @field_validator("pdf_renderer_url", mode="before")
    @classmethod
    def _no_renderer_when_empty(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("secure_cookies", mode="before")
    @classmethod
    def _unset_when_empty(cls, value: object) -> object:
        # docker compose passes an empty variable when .env leaves it blank.
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("public_url", mode="before")
    @classmethod
    def _public_url(cls, value: object) -> object:
        # Refused at startup rather than written into every mail (#578).
        if isinstance(value, str):
            if not value.strip():
                return None
            parts = urlsplit(value.strip())
            if parts.scheme not in ("http", "https") or not parts.hostname:
                raise ValueError(f"not an http(s) address: {value}")
            if parts.query or parts.fragment:
                raise ValueError(f"an address without query nor fragment: {value}")
            return value.strip()
        return value

    @field_validator("backup_cron")
    @classmethod
    def _cron(cls, value: str) -> str:
        # Refused at startup rather than by the worker's scheduler later (#556).
        if not croniter.is_valid(value):
            raise ValueError(f"invalid cron expression: {value}")
        return value

    @field_validator("time_zone")
    @classmethod
    def _zone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"unknown time zone: {value}") from exc
        return value

    @property
    def trusted_forwarders(self) -> str:
        explicit = self.forwarded_allow_ips.strip()
        if explicit:
            return explicit
        from trameo.core.network import LOOPBACK, connected_networks, in_container

        # Outside a container (`trameo serve` on a host), the host's own networks hold other
        # machines: only the loopback is believed (#473).
        networks = connected_networks() if in_container() else []
        return ",".join([*LOOPBACK, *(str(network) for network in networks)])

    @property
    def always_secure_cookies(self) -> bool:
        return self.secure_cookies if self.secure_cookies is not None else self.env == "prod"

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def min_free_disk_bytes(self) -> int:
        return self.min_free_disk_mb * 1024 * 1024

    @property
    def storage_quota_bytes(self) -> int | None:
        return self.storage_quota_mb * 1024 * 1024 if self.storage_quota_mb else None

    @property
    def notify_policy(self) -> AddressPolicy:
        """Where notification channels may connect besides the internet (#570)."""
        return AddressPolicy.restricted(self.notify_allowed_networks.split(","))

    @property
    def automation_policy(self) -> AddressPolicy:
        """Where automations (webhooks, modules) may connect besides the internet."""
        return AddressPolicy.restricted(self.automation_allowed_networks.split(","))

    @property
    def max_import_bytes(self) -> int:
        return self.max_import_mb * 1024 * 1024

    @property
    def imports_dir(self) -> Path:
        """Archives being imported, deleted once the import is over."""
        return self.files_dir / "imports"

    @property
    def exports_dir(self) -> Path:
        """Workspace export archives (#12), deleted a day after they are ready."""
        return self.files_dir / "exports"

    @property
    def database_url_sync(self) -> str:
        """URL for psycopg clients (procrastinate): without the `+asyncpg` suffix."""
        return str(self.database_url).replace("postgresql+asyncpg://", "postgresql://", 1)

    @property
    def master_key(self) -> str | None:
        """`TRAMEO_SECRETS_KEY`."""
        return _secret(self.secrets_key)

    @property
    def smtp_secret(self) -> str | None:
        """`TRAMEO_SMTP_PASSWORD`, as given."""
        value = self.smtp_password.get_secret_value() if self.smtp_password else ""
        return value or None

    @property
    def master_key_previous(self) -> str | None:
        return _secret(self.secrets_key_previous)

    @model_validator(mode="after")
    def _no_former_names(self) -> Self:
        former = [
            name
            for name, value in (
                ("TRAMEO_AI_KEY", self.ai_key),
                ("TRAMEO_AI_KEY_PREVIOUS", self.ai_key_previous),
            )
            if _secret(value)
        ]
        if former:
            renamed = ", ".join(f"{n} to {n.replace('_AI_', '_SECRETS_')}" for n in former)
            raise ValueError(f"no longer read since Trameo 0.3.5: rename {renamed}")
        return self


def _secret(value: SecretStr | None) -> str | None:
    text = value.get_secret_value().strip() if value else ""
    return text or None


@lru_cache
def get_settings() -> Settings:
    return Settings()
