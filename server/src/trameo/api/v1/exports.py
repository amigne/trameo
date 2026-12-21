"""Workspace exports, prepared by the worker: a zip of Markdown files (#12, ADR 0029), or a
Trameo archive to move the workspace to another instance (#11, ADR 0034).

    curl -X POST "https://notes.example.org/api/v1/workspaces/<ws>/exports?format=trameo" \\
         -H "Cookie: trameo_session=…"
    curl "https://notes.example.org/api/v1/exports/<export>/archive" -OJ \\
         -H "Cookie: trameo_session=…"

Only the owners of a workspace may export it: the archive holds all of it at once. An
export belongs to the owner who asked for it: only they see it and download it, while
they are still an owner.
"""

from datetime import datetime
from typing import Any, Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, status
from fastapi.responses import FileResponse
from pydantic import BaseModel

from trameo.api.bootstrap import Services
from trameo.api.errors import ApiError
from trameo.api.security import CurrentUser, ServicesDep
from trameo.api.v1.workspaces import require
from trameo.identity import SessionUser
from trameo.transfer import ExportInfo, ExportJobs
from trameo.transfer.exports import KEEP, ExportFormat
from trameo.transfer.workspace_archive import SUFFIX

router = APIRouter(tags=["exports"])


class ExportOut(BaseModel):
    id: UUID
    workspace_id: UUID
    status: Literal["pending", "running", "done", "failed", "expired"]
    format: ExportFormat
    done: int
    total: int
    size: int
    # Pages, folders and files written, files missing (not yet uploaded).
    report: dict[str, Any]
    error: str | None
    error_code: str | None
    created_at: datetime
    finished_at: datetime | None
    # Until when the archive can be downloaded.
    expires_at: datetime | None

    @classmethod
    def of(cls, job: ExportInfo) -> ExportOut:
        return cls(
            id=job.id,
            workspace_id=job.workspace_id,
            status=job.status,  # type: ignore[arg-type]
            format=job.format,  # type: ignore[arg-type]
            done=job.done,
            total=job.total,
            size=job.size,
            report=job.report,
            error=job.error,
            error_code=job.error_code,
            created_at=job.created_at,
            finished_at=job.finished_at,
            expires_at=job.finished_at + KEEP if job.status == "done" and job.finished_at else None,
        )


def _jobs(services: Services) -> ExportJobs:
    return ExportJobs(services.engine)


@router.post(
    "/workspaces/{workspace_id}/exports",
    operation_id="startExport",
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        403: {"description": "not an owner of the workspace"},
        404: {"description": "unknown workspace"},
    },
)
async def start_export(
    workspace_id: UUID,
    services: ServicesDep,
    user: CurrentUser,
    format: ExportFormat = "markdown",
) -> ExportOut:
    """Asks the worker for an export of the whole workspace: Markdown files, or a Trameo
    archive. An export of the same workspace in the same format still waiting or running
    is given back instead of starting another."""
    await require(services, user, workspace_id, "manage")
    jobs = _jobs(services)
    waiting = await jobs.unfinished(workspace_id, user.user.id, format)
    if waiting is not None:
        return ExportOut.of(waiting)
    job = await jobs.create(workspace_id, user.user.id, format)
    from trameo.jobs.app import app, export_workspace

    try:
        async with app.open_async():
            await export_workspace.defer_async(export_id=str(job.id))
    except Exception:
        await jobs.update(
            job.id, status="failed", error="Could not reach the job queue", error_code="queue"
        )
        raise
    return ExportOut.of(job)


async def _own_export(services: Services, user: SessionUser, export_id: UUID) -> ExportInfo:
    """The user's own export, while they manage its workspace; 404 otherwise."""
    missing = ApiError(status.HTTP_404_NOT_FOUND, "export_not_found", "Unknown export")
    job = await _jobs(services).get(export_id)
    if job is None or job.user_id != user.user.id:
        raise missing
    await require(services, user, job.workspace_id, "manage", missing=missing, denied=missing)
    return job


@router.get(
    "/exports/{export_id}",
    operation_id="getExport",
    responses={404: {"description": "unknown export"}},
)
async def get_export(export_id: UUID, services: ServicesDep, user: CurrentUser) -> ExportOut:
    """Status of an export: waiting, progress, then ready to download."""
    return ExportOut.of(await _own_export(services, user, export_id))


@router.get(
    "/workspaces/{workspace_id}/exports",
    operation_id="listExports",
    responses={403: {"description": "not an owner of the workspace"}},
)
async def list_exports(
    workspace_id: UUID,
    services: ServicesDep,
    user: CurrentUser,
    format: ExportFormat | None = None,
) -> list[ExportOut]:
    """The latest exports of the workspace asked by the current person (in this format, if
    given), newest first."""
    await require(services, user, workspace_id, "manage")
    recent = await _jobs(services).recent(workspace_id, user.user.id, format=format)
    return [ExportOut.of(job) for job in recent]


@router.get(
    "/exports/{export_id}/archive",
    operation_id="downloadExport",
    response_class=FileResponse,
    responses={
        200: {"content": {"application/zip": {}}},
        404: {"description": "unknown export"},
        409: {"description": "export not ready, failed or expired"},
    },
)
async def download_export(
    export_id: UUID, services: ServicesDep, user: CurrentUser
) -> FileResponse:
    """The archive of the export, once ready (kept a day): a `.zip`, or a `.trameo`."""
    job = await _own_export(services, user, export_id)
    path = services.settings.exports_dir / f"{job.id}.zip"
    if job.status != "done" or not path.is_file():
        raise ApiError(status.HTTP_409_CONFLICT, "export_not_ready", "Export not available")
    workspace = await services.workspaces.get(job.workspace_id)
    name = (workspace.name if workspace else "Trameo").strip().replace("/", "-") or "Trameo"
    day = job.created_at.date().isoformat()
    suffix = SUFFIX if job.format == "trameo" else ".zip"
    filename = quote(f"{name} {day}{suffix}")
    return FileResponse(
        path,
        media_type="application/zip",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )
