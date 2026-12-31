"""Orchestration of the backup: make, prove, keep, alert (ADR 0012)."""

import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from trameo.backup.age import age_sealer_from
from trameo.backup.alerts import AlertConfig, Notifier
from trameo.backup.crypto import Sealing, sealer_from
from trameo.backup.layout import BackupInfo, Layout, read_json, valid_name, write_json
from trameo.backup.run import (
    BackupConfig,
    BackupError,
    collect_blobs,
    create_backup,
    forget_interrupted,
    never_sealed,
    remove_backup,
    remove_clear_leftovers,
    restore_backup,
    verify_backup,
)
from trameo.backup.signature import signer_from
from trameo.core.config import get_settings
from trameo.core.i18n import language_of, speaking, tr

logger = logging.getLogger(__name__)

HealthStatus = Literal["ok", "failed", "stale", "never"]
# The same problem is reported only once a day.
REALERT = timedelta(hours=24)


class BackupBusy(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class Health:
    status: HealthStatus
    message: str
    last_ok: BackupInfo | None
    last: BackupInfo | None
    running: str | None


@dataclass(frozen=True, slots=True)
class BackupSettings:
    backup: BackupConfig
    alerts: AlertConfig = field(default_factory=AlertConfig)
    keep: int = 14
    max_age: timedelta = timedelta(hours=36)
    cron: str = "30 3 * * *"


class BackupService:
    def __init__(self, settings: BackupSettings, notifier: Notifier | None = None) -> None:
        self.settings = settings
        self.layout = Layout(settings.backup.root)
        self.notifier = notifier or Notifier(settings.alerts)

    # --- Reading ------------------------------------------------------------------------

    def backups(self) -> list[BackupInfo]:
        return self.layout.all()

    def health(self, now: datetime | None = None) -> Health:
        now = now or datetime.now(UTC)
        backups = self.backups()
        lock = self.layout.running()
        running = str(lock["name"]) if lock else None
        finished = [b for b in backups if b.status in ("ok", "failed")]
        last = finished[0] if finished else None
        last_ok = next((b for b in backups if b.status == "ok"), None)
        if last is not None and last.status == "failed":
            return Health(
                "failed",
                tr("Backup {name} failed: {error}", name=last.name, error=last.error),
                last_ok,
                last,
                running,
            )
        if last_ok is None:
            return Health("never", tr("No proven backup yet."), None, last, running)
        age = now - datetime.fromisoformat(last_ok.created_at)
        if age > self.settings.max_age:
            hours = int(age.total_seconds() // 3600)
            return Health(
                "stale",
                tr(
                    "The last proven backup is {hours} h old ({name}).",
                    hours=hours,
                    name=last_ok.name,
                ),
                last_ok,
                last,
                running,
            )
        return Health(
            "ok", tr("Last proven backup: {name}.", name=last_ok.name), last_ok, last, running
        )

    # --- Actions ------------------------------------------------------------------------

    async def run(self, kind: str = "scheduled") -> BackupInfo:
        """Backup, proof, retention, then an alert if needed. One at a time."""
        token = f"{kind}-{time.time()}"
        if not self.layout.acquire(token):
            raise BackupBusy("a backup is already running")
        name: str | None = None
        try:
            try:
                await asyncio.to_thread(remove_clear_leftovers, self.settings.backup, alone=True)
                interrupted = await asyncio.to_thread(never_sealed, self.settings.backup)
                # While backups fail, only the latest stays in clear.
                await asyncio.to_thread(forget_interrupted, self.settings.backup, interrupted[1:])
                name = await create_backup(self.settings.backup, kind)
                self.layout.relabel(name)
                # Its dump is in clear until it is proved.
                proof = await verify_backup(self.settings.backup, name, allow_clear=True)
                if proof["ok"]:
                    await asyncio.to_thread(forget_interrupted, self.settings.backup, interrupted)
            except Exception:
                logger.exception("backup")
            self.prune()
        finally:
            self.layout.release()
        await self.check()
        info = self.layout.info(name) if name else self.backups()[0]
        return info

    def require(self, name: str) -> None:
        """Raises `BackupError` when no backup has this name."""
        if not valid_name(name) or not self.layout.dir(name).is_dir():
            raise BackupError(f"no backup named {name!r}; see `trameo backup list`")

    async def verify(
        self, name: str, *, allow_clear: bool = False, allow_unsigned: bool = False
    ) -> BackupInfo:
        await asyncio.to_thread(remove_clear_leftovers, self.settings.backup)
        await verify_backup(
            self.settings.backup,
            name,
            allow_clear=allow_clear,
            allow_unsigned=allow_unsigned,
            every_file=True,
        )
        await self.check()
        return self.layout.info(name)

    async def restore(
        self,
        name: str,
        *,
        allow_clear: bool = False,
        allow_unsigned: bool = False,
        skip_faulty_files: bool = False,
    ) -> dict[str, int]:
        await asyncio.to_thread(remove_clear_leftovers, self.settings.backup)
        return await restore_backup(
            self.settings.backup,
            name,
            allow_clear=allow_clear,
            allow_unsigned=allow_unsigned,
            skip_faulty_files=skip_faulty_files,
        )

    def prune(self) -> list[str]:
        """Keeps the last `keep` proven backups; removes failures older than the latest
        success. The latest proven backup is never removed."""
        backups = self.backups()
        oks = [b for b in backups if b.status == "ok"]
        removed: list[str] = []
        newest_ok = oks[0].name if oks else None
        for backup in oks[self.settings.keep :]:
            remove_backup(self.layout, backup.name)
            removed.append(backup.name)
        if newest_ok is not None:
            for backup in backups:
                if backup.status in ("failed", "unverified") and backup.name < newest_ok:
                    remove_backup(self.layout, backup.name)
                    removed.append(backup.name)
        if removed:
            collected = collect_blobs(self.layout)
            logger.info("backups removed: %s; %d attached files freed", removed, collected)
        return removed

    async def check(self, now: datetime | None = None) -> str | None:
        """Sends an alert if the status is not good (once a day and per problem), or when it
        becomes good again. Returns the title of the alert sent."""
        # Alerts go to the administrator, in the instance's language (ADR 0027).
        with speaking(language_of(get_settings().default_locale)):
            return await self._check(now or datetime.now(UTC))

    async def _check(self, now: datetime) -> str | None:
        health = self.health(now)
        state_path = self.settings.backup.root / "state.json"
        state: dict[str, Any] = read_json(state_path) or {}
        problem = state.get("problem")
        if health.status in ("failed", "stale"):
            key = f"{health.status}:{health.last.name if health.last else ''}"
            alerted = state.get("alerted_at")
            recent = alerted is not None and now - datetime.fromisoformat(alerted) < REALERT
            if key == problem and recent:
                return None
            title = tr("Backup failed") if health.status == "failed" else tr("Backup overdue")
            await self.notifier.send(title, health.message, "problem")
            self._save_state(state_path, {"problem": key, "alerted_at": now.isoformat()})
            return title
        if health.status == "ok" and problem:
            title = tr("Backup restored")
            await self.notifier.send(title, health.message, "resolved")
            self._save_state(state_path, {"problem": None, "alerted_at": now.isoformat()})
            return title
        return None

    @staticmethod
    def _save_state(path: Path, value: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        write_json(path, value)


def sealings_from(s: Any, *, check: bool = False) -> tuple[Sealing | None, tuple[Sealing, ...]]:
    """The key that seals new backups, and the former keys kept only to read older ones
    (#590). `check` runs age to check it and the identity. Raises `CryptoError`."""
    age = age_sealer_from(
        s.backup_recipients,
        s.backup_identity.get_secret_value() if s.backup_identity else None,
        s.age,
    )
    former = sealer_from(
        s.backup_key.get_secret_value() if s.backup_key else None,
        s.backup_public_key,
        s.backup_private_key.get_secret_value() if s.backup_private_key else None,
    )
    if age is None:
        if former is not None and check:
            logger.warning(
                "TRAMEO_BACKUP_KEY and TRAMEO_BACKUP_PUBLIC_KEY are deprecated: backups are"
                " sealed in the former format until TRAMEO_BACKUP_RECIPIENTS is set (age,"
                " post-quantum; see the backup guide). They will be refused from 0.7.0."
            )
        return former, ()
    if check:
        age.check(s.age_keygen)
    return age, (former,) if former is not None else ()


def settings_from_env(*, keys: bool = True, check: bool = False) -> BackupSettings:
    """The settings of the instance; `keys=False` leaves out the keys (the API
    only reads the status); `check` runs age to check them (worker start). Raises
    `CryptoError` for keys that do not fit."""
    from trameo.core.config import get_settings

    s = get_settings()
    sealer, readers = sealings_from(s, check=check) if keys else (None, ())
    signing = s.backup_signing_key.get_secret_value() if s.backup_signing_key else None
    return BackupSettings(
        backup=BackupConfig(
            dsn=s.database_url_sync,
            root=s.backups_dir,
            files_dir=s.files_dir,
            pg_dump=s.pg_dump,
            pg_restore=s.pg_restore,
            sealer=sealer,
            readers=readers,
            signer=signer_from(signing) if keys else None,
        ),
        alerts=AlertConfig(
            webhook_url=s.alert_webhook_url,
            email=s.alert_email,
            smtp_host=s.smtp_host,
            smtp_port=s.smtp_port,
            smtp_user=s.smtp_user,
            smtp_password=s.smtp_secret,
            smtp_from=s.smtp_from,
            smtp_security=s.smtp_security,
        ),
        keep=s.backup_keep,
        max_age=timedelta(hours=s.backup_max_age_hours),
        cron=s.backup_cron,
    )
