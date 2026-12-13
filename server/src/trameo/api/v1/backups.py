"""Backups: status and start, for administrators (ADR 0012).

The API reads the backups folder (mounted read-only); the worker makes them.
"""

from typing import Any, Literal

from fastapi import APIRouter, status
from pydantic import BaseModel

from trameo.api.errors import ApiError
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
    """Configured alert channels: "webhook", "email"."""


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
    settings = settings_from_env(keys=False)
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
    responses={409: {"description": "a backup is already running or requested"}},
)
async def start_backup(admin: CurrentAdmin) -> None:
    """Asks the worker for a backup; follow its status with `GET /admin/backups`."""
    del admin
    from procrastinate.exceptions import AlreadyEnqueued

    from trameo.jobs.app import app, backup_now

    if BackupService(settings_from_env(keys=False)).layout.running() is not None:
        raise ApiError(status.HTTP_409_CONFLICT, "backup_running", "A backup is already running")
    try:
        async with app.open_async():
            await backup_now.defer_async()
    except AlreadyEnqueued:
        raise ApiError(
            status.HTTP_409_CONFLICT, "backup_requested", "A backup is already requested"
        ) from None
