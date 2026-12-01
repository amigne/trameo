"""Orchestration de la sauvegarde : faire, prouver, garder, alerter (ADR 0012)."""

import logging
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from trameo.backup.alerts import AlertConfig, Notifier
from trameo.backup.layout import BackupInfo, Layout, read_json, write_json
from trameo.backup.run import (
    BackupConfig,
    collect_blobs,
    create_backup,
    remove_backup,
    restore_backup,
    verify_backup,
)

logger = logging.getLogger(__name__)

HealthStatus = Literal["ok", "failed", "stale", "never"]
# Un même problème n'est signalé qu'une fois par jour.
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

    # --- Lecture ------------------------------------------------------------------------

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
                f"La sauvegarde {last.name} a échoué : {last.error}",
                last_ok,
                last,
                running,
            )
        if last_ok is None:
            return Health("never", "Aucune sauvegarde prouvée pour l'instant.", None, last, running)
        age = now - datetime.fromisoformat(last_ok.created_at)
        if age > self.settings.max_age:
            hours = int(age.total_seconds() // 3600)
            return Health(
                "stale",
                f"La dernière sauvegarde prouvée date de {hours} h ({last_ok.name}).",
                last_ok,
                last,
                running,
            )
        return Health(
            "ok", f"Dernière sauvegarde prouvée : {last_ok.name}.", last_ok, last, running
        )

    # --- Actions ------------------------------------------------------------------------

    async def run(self, kind: str = "scheduled") -> BackupInfo:
        """Sauvegarde, preuve, rétention, puis alerte si besoin. Une seule à la fois."""
        token = f"{kind}-{time.time()}"
        if not self.layout.acquire(token):
            raise BackupBusy("une sauvegarde est déjà en cours")
        name: str | None = None
        try:
            try:
                name = await create_backup(self.settings.backup, kind)
                self.layout.relabel(name)
                await verify_backup(self.settings.backup, name)
            except Exception:
                logger.exception("sauvegarde")
            self.prune()
        finally:
            self.layout.release()
        await self.check()
        info = self.layout.info(name) if name else self.backups()[0]
        return info

    async def verify(self, name: str) -> BackupInfo:
        await verify_backup(self.settings.backup, name)
        await self.check()
        return self.layout.info(name)

    async def restore(self, name: str) -> dict[str, int]:
        return await restore_backup(self.settings.backup, name)

    def prune(self) -> list[str]:
        """Garde les `keep` dernières sauvegardes prouvées ; retire les échecs plus anciens
        que la dernière réussite. La dernière sauvegarde prouvée n'est jamais retirée."""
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
            logger.info(
                "sauvegardes retirées : %s ; %d fichiers joints libérés", removed, collected
            )
        return removed

    async def check(self, now: datetime | None = None) -> str | None:
        """Envoie une alerte si l'état n'est pas bon (une fois par jour et par problème), ou
        quand il le redevient. Renvoie le titre de l'alerte envoyée."""
        now = now or datetime.now(UTC)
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
            title = "Sauvegarde en échec" if health.status == "failed" else "Sauvegarde en retard"
            await self.notifier.send(title, health.message, "problem")
            self._save_state(state_path, {"problem": key, "alerted_at": now.isoformat()})
            return title
        if health.status == "ok" and problem:
            title = "Sauvegarde rétablie"
            await self.notifier.send(title, health.message, "resolved")
            self._save_state(state_path, {"problem": None, "alerted_at": now.isoformat()})
            return title
        return None

    @staticmethod
    def _save_state(path: Path, value: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        write_json(path, value)


def settings_from_env() -> BackupSettings:
    from trameo.core.config import get_settings

    s = get_settings()
    return BackupSettings(
        backup=BackupConfig(
            dsn=s.database_url_sync,
            root=s.backups_dir,
            files_dir=s.files_dir,
            pg_dump=s.pg_dump,
            pg_restore=s.pg_restore,
        ),
        alerts=AlertConfig(
            webhook_url=s.alert_webhook_url,
            email=s.alert_email,
            smtp_host=s.smtp_host,
            smtp_port=s.smtp_port,
            smtp_user=s.smtp_user,
            smtp_password=s.smtp_password,
            smtp_from=s.smtp_from,
            smtp_security=s.smtp_security,
        ),
        keep=s.backup_keep,
        max_age=timedelta(hours=s.backup_max_age_hours),
        cron=s.backup_cron,
    )
