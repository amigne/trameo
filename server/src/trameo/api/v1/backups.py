"""Sauvegardes : état et lancement, pour les administrateurs (ADR 0012).

L'API lit le dossier des sauvegardes (monté en lecture seule) ; le worker les fait.
"""

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from trameo.api.security import CurrentAdmin
from trameo.backup import BackupInfo, BackupService, settings_from_env

router = APIRouter(prefix="/admin/backups", tags=["admin"])


class BackupCheckOut(BaseModel):
    name: str
    ok: bool
    detail: str


class BackupOut(BaseModel):
    name: str
    kind: str
    created_at: str
    status: Literal["ok", "failed", "running", "unverified"]
    size: int
    pages: int | None
    files: int
    verified_at: str | None
    error: str | None
    checks: list[BackupCheckOut]


class BackupConfigOut(BaseModel):
    cron: str
    keep: int
    max_age_hours: int
    alerts: list[str]
    """Canaux d'alerte configurés : « webhook », « courriel »."""


class BackupStateOut(BaseModel):
    status: Literal["ok", "failed", "stale", "never"]
    message: str
    running: bool
    config: BackupConfigOut
    backups: list[BackupOut]


def _out(info: BackupInfo) -> BackupOut:
    checks: list[dict[str, Any]] = info.checks
    return BackupOut(
        name=info.name,
        kind=info.kind,
        created_at=info.created_at,
        status=info.status,
        size=info.size,
        pages=info.counts.get("pages"),
        files=info.files,
        verified_at=info.verified_at,
        error=info.error,
        checks=[
            BackupCheckOut(
                name=str(c.get("name")), ok=bool(c.get("ok")), detail=str(c.get("detail"))
            )
            for c in checks
        ],
    )


@router.get("", operation_id="getBackups")
async def get_backups(admin: CurrentAdmin) -> BackupStateOut:
    del admin
    settings = settings_from_env()
    service = BackupService(settings)
    health = service.health()
    return BackupStateOut(
        status=health.status,
        message=health.message,
        running=health.running is not None,
        config=BackupConfigOut(
            cron=settings.cron,
            keep=settings.keep,
            max_age_hours=int(settings.max_age.total_seconds() // 3600),
            alerts=settings.alerts.channels,
        ),
        backups=[_out(b) for b in service.backups()],
    )


@router.post(
    "",
    operation_id="startBackup",
    status_code=status.HTTP_202_ACCEPTED,
    responses={409: {"description": "une sauvegarde est déjà en cours ou demandée"}},
)
async def start_backup(admin: CurrentAdmin) -> None:
    """Demande une sauvegarde au worker ; l'état se suit avec `GET /admin/backups`."""
    del admin
    from procrastinate.exceptions import AlreadyEnqueued

    from trameo.jobs.app import app, backup_now

    if BackupService(settings_from_env()).layout.running() is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "une sauvegarde est déjà en cours")
    try:
        async with app.open_async():
            await backup_now.defer_async()
    except AlreadyEnqueued:
        raise HTTPException(status.HTTP_409_CONFLICT, "une sauvegarde est déjà demandée") from None
