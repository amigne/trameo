"""Exports prepared by the worker: a workspace as a zip of Markdown files (#12, ADR 0029) or
of HTML files (#101, ADR 0064), or as a Trameo archive to move it to another instance (#11,
ADR 0034); a page or a folder as HTML.

    curl -X POST "https://notes.example.org/api/v1/workspaces/<ws>/exports?format=trameo" \\
         -H "Cookie: trameo_session=…"
    curl "https://notes.example.org/api/v1/exports/<export>/archive" -OJ \\
         -H "Cookie: trameo_session=…"

Only the owners of a workspace may export it: the archive holds all of it at once. Whoever
may read a page or a folder may export it. An export belongs to the person who asked for
it: only they see it and download it, while they still have that access.
"""

from datetime import datetime
from typing import Any, Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, status
from fastapi.responses import FileResponse
from pydantic import BaseModel

from trameo.access import Action
from trameo.api.bootstrap import Services
from trameo.api.errors import ApiError
from trameo.api.security import CurrentUser, ServicesDep
from trameo.api.v1.pages import page_access
from trameo.api.v1.workspaces import require
from trameo.core.i18n import tr
from trameo.documents.models import Page
from trameo.identity import SessionUser
from trameo.transfer import ExportInfo, ExportJobs
from trameo.transfer.exports import KEEP, ExportFormat
from trameo.transfer.workspace_archive import SUFFIX

router = APIRouter(tags=["exports"])

# Exports of pages one person may have waiting or running.
MAX_RUNNING = 3


class ExportOut(BaseModel):
    id: UUID
    workspace_id: UUID
    status: Literal["pending", "running", "done", "failed", "expired"]
    format: ExportFormat
    # The page or folder exported; None: the whole workspace.
    page_id: UUID | None
    subpages: bool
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
            page_id=job.page_id,
            subpages=job.subpages,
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
    """Asks the worker for an export of the whole workspace: Markdown files, HTML files, or
    a Trameo archive. An export of the same workspace in the same format still waiting or running
    is given back instead of starting another."""
    await require(services, user, workspace_id, "manage")
    jobs = _jobs(services)
    waiting = await jobs.unfinished(workspace_id, user.user.id, format)
    if waiting is not None:
        return ExportOut.of(waiting)
    return await _start(jobs, await jobs.create(workspace_id, user.user.id, format))


async def _start(jobs: ExportJobs, job: ExportInfo) -> ExportOut:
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


@router.post(
    "/pages/{page_id}/exports",
    operation_id="startPageExport",
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        404: {"description": "unknown page"},
        429: {"description": "too many exports already waiting"},
    },
)
async def start_page_export(
    page_id: UUID, services: ServicesDep, user: CurrentUser, subpages: bool = True
) -> ExportOut:
    """Asks the worker for an HTML export of a page, a folder or a database, with what is
    under it (`subpages`) or alone. It takes the place of the person's earlier exports of
    pages; the same one still waiting or running is given back instead."""
    page = await _exported_page(services, user, page_id)
    jobs = _jobs(services)
    who = user.user.id
    waiting = await jobs.unfinished(page.workspace_id, who, "html", page_id, subpages)
    if waiting is not None:
        return ExportOut.of(waiting)
    if await jobs.running_pages(who) >= MAX_RUNNING:
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "export_busy",
            "Other exports are still being prepared",
        )
    for old in await jobs.replace_pages(who):
        (services.settings.exports_dir / f"{old}.zip").unlink(missing_ok=True)
    return await _start(jobs, await jobs.create(page.workspace_id, who, "html", page_id, subpages))


@router.get(
    "/pages/{page_id}/exports",
    operation_id="listPageExports",
    responses={404: {"description": "unknown page"}},
)
async def list_page_exports(
    page_id: UUID, services: ServicesDep, user: CurrentUser
) -> list[ExportOut]:
    """The latest exports of a page asked by the current person, newest first."""
    page = await _exported_page(services, user, page_id)
    recent = await _jobs(services).recent(page.workspace_id, user.user.id, page_id=page_id)
    return [ExportOut.of(job) for job in recent]


async def _exported_page(services: Services, user: SessionUser, page_id: UUID) -> Page:
    page, _ = await page_access(services, user, page_id)
    if page.in_trash:
        raise ApiError(status.HTTP_404_NOT_FOUND, "page_not_found", "Page not found")
    return page


async def _own_export(services: Services, user: SessionUser, export_id: UUID) -> ExportInfo:
    """The user's own export, while they manage its workspace (or may read the page
    exported); 404 otherwise."""
    missing = ApiError(status.HTTP_404_NOT_FOUND, "export_not_found", "Unknown export")
    job = await _jobs(services).get(export_id)
    if job is None or job.user_id != user.user.id:
        raise missing
    action: Action = "manage" if job.page_id is None else "read"
    await require(services, user, job.workspace_id, action, missing=missing, denied=missing)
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
    if job.page_id is not None:
        page = await services.documents.get_page(job.page_id)
        name = (page.title.strip() if page else "") or tr("Untitled")
    else:
        workspace = await services.workspaces.get(job.workspace_id)
        name = (workspace.name if workspace else "").strip() or "Trameo"
    name = name.replace("/", "-")
    day = job.created_at.date().isoformat()
    suffix = SUFFIX if job.format == "trameo" else ".zip"
    filename = quote(f"{name} {day}{suffix}")
    return FileResponse(
        path,
        media_type="application/zip",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )
