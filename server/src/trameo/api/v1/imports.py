"""Imports (ADR 0010): upload of an archive from another system, or connection to its
API, then progress of the import.

    curl -X POST "https://notes.example.org/api/v1/workspaces/<ws>/imports?source=obsidian" \\
         -H "Cookie: trameo_session=…" -H "Content-Type: application/zip" \\
         --data-binary @vault.zip

    curl -X POST "https://notes.example.org/api/v1/workspaces/<ws>/imports/notion" \\
         -H "Cookie: trameo_session=…" -H "Content-Type: application/json" \\
         -d '{"token": "ntn_…"}'

    curl -X POST "https://notes.example.org/api/v1/workspace-imports" \\
         -H "Cookie: trameo_session=…" -H "Content-Type: application/zip" \\
         --data-binary @workspace.trameo
"""

import asyncio
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Query, Request, status
from pydantic import BaseModel, Field, SecretStr

from trameo.api.bootstrap import Services, create_workspace
from trameo.api.errors import ApiError
from trameo.api.importer import NotWaiting
from trameo.api.security import CurrentUser, ServicesDep
from trameo.api.storage import ensure_free_space, ensure_quota, import_slots
from trameo.api.trameo_import import check_archive
from trameo.api.v1.workspaces import require
from trameo.identity import SessionUser
from trameo.transfer import SOURCES, ArchiveError, ImportInfo
from trameo.transfer.notion import NotionDenied, NotionError
from trameo.workspaces import InvalidWorkspaceName

router = APIRouter(tags=["imports"])

SourceId = Literal["markdown", "obsidian", "notion", "joplin", "affine"]


class ImportOut(BaseModel):
    id: UUID
    workspace_id: UUID
    user_id: UUID | None
    """The account that started it."""
    source: str
    archive_name: str
    status: Literal["pending", "running", "waiting", "done", "failed", "interrupted", "cancelled"]
    """`waiting`: the people of the source are to be mapped (`report.people`, #26)."""
    phase: str
    done: int
    total: int
    folder_id: UUID | None
    report: dict[str, Any]
    error: str | None
    # Stable code of the error and its values, for the client to translate (ADR 0027).
    error_code: str | None
    error_params: dict[str, Any]
    created_at: datetime
    finished_at: datetime | None

    @classmethod
    def of(cls, job: ImportInfo) -> ImportOut:
        return cls(
            id=job.id,
            workspace_id=job.workspace_id,
            user_id=job.user_id,
            source=job.source,
            archive_name=job.archive_name,
            status=job.status,  # type: ignore[arg-type]
            phase=job.phase,
            done=job.done,
            total=job.total,
            folder_id=job.folder_id,
            report=job.report,
            error=job.error,
            error_code=job.error_code,
            error_params=job.error_params,
            created_at=job.created_at,
            finished_at=job.finished_at,
        )


@router.post(
    "/workspaces/{workspace_id}/imports",
    operation_id="startImport",
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        403: {"description": "role without the write right"},
        404: {"description": "unknown workspace"},
        413: {"description": "archive too large, or the account's storage quota used up"},
        429: {"description": "the account already has imports in progress"},
        507: {"description": "the server is running out of disk space"},
    },
)
async def start_import(
    workspace_id: UUID,
    request: Request,
    services: ServicesDep,
    user: CurrentUser,
    source: SourceId,
    name: Annotated[str, Query(max_length=500)] = "archive",
    parent_id: UUID | None = None,
) -> ImportOut:
    """Receives the archive (raw body) and starts the import in the background. Everything
    lands in a new folder, at the root of the workspace or under `parent_id`."""
    await require(services, user, workspace_id, "write")
    async with import_slots.hold(services, user.user.id):
        path = await _receive(request, services, user.user.id)
        try:
            job = await services.imports.create(
                workspace_id, user.user.id, source, _name(name), parent_id
            )
        except BaseException:
            await asyncio.to_thread(path.unlink, missing_ok=True)
            raise
    services.importer.submit(job.id, path)
    return ImportOut.of(job)


def _name(name: str) -> str:
    """The name of an archive, without what PostgreSQL does not store."""
    return name.replace("\x00", "")


# Size of the file as the client sent it (see apps/web/src/app/upload.ts).
UPLOAD_SIZE_HEADER = "x-trameo-upload-size"


async def _receive(request: Request, services: Services, user_id: UUID) -> Path:
    """Saves the uploaded archive (raw body) next to the other imports, within the limit,
    the disk space kept free and the account's quota (#290)."""
    limit = services.settings.max_import_bytes
    length = request.headers.get("content-length")
    declared = int(length) if length is not None and length.isdigit() else None
    if declared is not None and declared > limit:
        raise ApiError(status.HTTP_413_CONTENT_TOO_LARGE, "archive_too_large", "Archive too large")
    folder = services.settings.imports_dir
    ensure_free_space(services, folder, declared if declared is not None else limit)
    await ensure_quota(services, user_id, declared or 0)
    await asyncio.to_thread(folder.mkdir, parents=True, exist_ok=True)
    path = folder / f"{uuid4()}.part"
    size = 0
    try:
        with path.open("wb") as out:
            async for chunk in request.stream():
                size += len(chunk)
                if size > limit:
                    raise ApiError(
                        status.HTTP_413_CONTENT_TOO_LARGE, "archive_too_large", "Archive too large"
                    )
                out.write(chunk)
        if size == 0:
            sent = request.headers.get(UPLOAD_SIZE_HEADER, "")
            if sent.isdigit() and int(sent) > 0:
                # The client sent bytes that never arrived: a client that drops request
                # bodies (#321), not an empty file.
                raise ApiError(
                    status.HTTP_400_BAD_REQUEST,
                    "upload_lost",
                    "The file did not reach the server",
                )
            raise ApiError(status.HTTP_400_BAD_REQUEST, "archive_empty", "Empty archive")
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path


@router.post(
    "/workspace-imports",
    operation_id="importWorkspace",
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        400: {"description": "not a Trameo archive, damaged, or from a newer version"},
        413: {"description": "archive too large"},
    },
)
async def import_workspace(
    request: Request,
    services: ServicesDep,
    user: CurrentUser,
    name: Annotated[str, Query(max_length=500)] = "archive.trameo",
) -> ImportOut:
    """Receives a Trameo archive (raw body, #11) and imports it, in the background, into a
    new shared workspace owned by the current person. The import's `workspace_id` is the
    new workspace."""
    async with import_slots.hold(services, user.user.id):
        path = await _receive(request, services, user.user.id)
        job = await _workspace_import(services, user, path, name)
    services.importer.submit_trameo(job.id, path)
    return ImportOut.of(job)


async def _workspace_import(
    services: Services, user: SessionUser, path: Path, name: str
) -> ImportInfo:
    """Checks a received Trameo archive, then creates its workspace and its import."""
    try:
        manifest = await asyncio.to_thread(check_archive, path)
    except ArchiveError as exc:
        await asyncio.to_thread(path.unlink, missing_ok=True)
        raise ApiError.of(status.HTTP_400_BAD_REQUEST, exc) from exc
    except BaseException:
        await asyncio.to_thread(path.unlink, missing_ok=True)
        raise
    try:
        try:
            workspace = await create_workspace(services, manifest.name, user.user, personal=False)
        except InvalidWorkspaceName:
            workspace = await create_workspace(services, "Trameo", user.user, personal=False)
        await services.workspaces.set_page_width(workspace.id, manifest.default_page_width)
        return await services.imports.create(
            workspace.id, user.user.id, "trameo", _name(name), None
        )
    except BaseException:
        await asyncio.to_thread(path.unlink, missing_ok=True)
        raise


class NotionImportIn(BaseModel):
    # Token of a Notion internal connection. It only serves this import and is never
    # stored; `SecretStr` keeps it out of tracebacks and logs.
    token: SecretStr = Field(min_length=1, max_length=500)
    parent_id: UUID | None = None


@router.post(
    "/workspaces/{workspace_id}/imports/notion",
    operation_id="startNotionImport",
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        400: {"description": "token refused by Notion"},
        403: {"description": "role without the write right"},
        404: {"description": "unknown workspace"},
        502: {"description": "Notion unreachable"},
    },
)
async def start_notion_import(
    workspace_id: UUID, body: NotionImportIn, services: ServicesDep, user: CurrentUser
) -> ImportOut:
    """Imports everything the Notion connection can read, into a new folder. The token is
    checked at once; the import goes on in the background."""
    await require(services, user, workspace_id, "write")
    async with import_slots.hold(services, user.user.id):
        ensure_free_space(services, services.settings.files_dir, 0)
        await ensure_quota(services, user.user.id, 0)
        job = await _notion_import(services, user, workspace_id, body)
    return ImportOut.of(job)


async def _notion_import(
    services: Services, user: SessionUser, workspace_id: UUID, body: NotionImportIn
) -> ImportInfo:
    """Checks the Notion token, then creates the import and starts it."""
    client = services.importer.notion_client(body.token.get_secret_value().strip())
    try:
        name = await client.workspace_name()
    except NotionDenied as exc:
        await client.close()
        raise ApiError.of(status.HTTP_400_BAD_REQUEST, exc) from None
    except NotionError as exc:
        await client.close()
        raise ApiError.of(status.HTTP_502_BAD_GATEWAY, exc) from None
    except BaseException:
        await client.close()
        raise
    job = await services.imports.create(
        workspace_id, user.user.id, "notion-api", name or "Notion", body.parent_id
    )
    services.importer.submit_notion(job.id, client)
    return job


@router.get(
    "/imports/{import_id}",
    operation_id="getImport",
    responses={404: {"description": "unknown import"}},
)
async def get_import(import_id: UUID, services: ServicesDep, user: CurrentUser) -> ImportOut:
    """Status of an import: progress, then report (pages, files, warnings)."""
    missing = ApiError(status.HTTP_404_NOT_FOUND, "import_not_found", "Unknown import")
    job = await services.imports.get(import_id)
    if job is None:
        raise missing
    await require(services, user, job.workspace_id, "read", missing=missing)
    out = ImportOut.of(job)
    # The people to map hold names taken from the source; only the account that started the
    # import sees those questions (#679).
    if job.user_id != user.user.id and "people" in out.report:
        out.report = {key: value for key, value in out.report.items() if key != "people"}
    return out


class PersonAnswer(BaseModel):
    key: str = Field(max_length=500)
    member_id: UUID | None = Field(description="The member chosen; null: not kept.")


class PeopleIn(BaseModel):
    people: list[PersonAnswer] = Field(max_length=1000)


async def _waiting_import(services: Services, user: SessionUser, import_id: UUID) -> ImportInfo:
    """An import waiting for answers, to the account that started it (write right kept)."""
    missing = ApiError(status.HTTP_404_NOT_FOUND, "import_not_found", "Unknown import")
    job = await services.imports.get(import_id)
    if job is None:
        raise missing
    await require(services, user, job.workspace_id, "write", missing=missing)
    if job.user_id != user.user.id:
        raise missing
    if job.status != "waiting" or services.importer.questions(job.id) is None:
        raise ApiError(
            status.HTTP_409_CONFLICT, "import_not_waiting", "This import does not wait for answers"
        )
    return job


@router.post(
    "/imports/{import_id}/people",
    operation_id="answerImportPeople",
    responses={
        404: {"description": "unknown import, or started by another account"},
        409: {"description": "the import does not wait for answers"},
        422: {"description": "a person or a member that is not part of the import"},
    },
)
async def answer_import_people(
    import_id: UUID, body: PeopleIn, services: ServicesDep, user: CurrentUser
) -> ImportOut:
    """Members chosen for the people of the source of a waiting import (#26), then the
    import goes on. A person not answered, or answered null, is not kept."""
    job = await _waiting_import(services, user, import_id)
    keys = {q.key for q in services.importer.questions(job.id) or []}
    members = {m.user_id for m in await services.access.members(job.workspace_id)}
    answers: dict[str, UUID | None] = {}
    for answer in body.people:
        if answer.key not in keys:
            raise ApiError(422, "import_person_unknown", "This person is not part of the import")
        if answer.member_id is not None and answer.member_id not in members:
            raise ApiError(422, "member_unknown", "This account is not a member of the workspace")
        answers[answer.key] = answer.member_id
    try:
        await services.importer.answer(job.id, answers)
    except NotWaiting:
        raise ApiError(
            status.HTTP_409_CONFLICT, "import_not_waiting", "This import does not wait for answers"
        ) from None
    found = await services.imports.get(job.id)
    return ImportOut.of(found or job)


@router.post(
    "/imports/{import_id}/cancel",
    operation_id="cancelImport",
    responses={
        404: {"description": "unknown import, or started by another account"},
        409: {"description": "the import does not wait for answers"},
    },
)
async def cancel_import(import_id: UUID, services: ServicesDep, user: CurrentUser) -> ImportOut:
    """Drops an import waiting for answers (#26): nothing is written."""
    job = await _waiting_import(services, user, import_id)
    try:
        await services.importer.cancel(job.id)
    except NotWaiting:
        raise ApiError(
            status.HTTP_409_CONFLICT, "import_not_waiting", "This import does not wait for answers"
        ) from None
    found = await services.imports.get(job.id)
    return ImportOut.of(found or job)


@router.get("/workspaces/{workspace_id}/imports", operation_id="listImports")
async def list_imports(
    workspace_id: UUID, services: ServicesDep, user: CurrentUser
) -> list[ImportOut]:
    """The latest imports of the workspace, newest first."""
    await require(services, user, workspace_id, "read")
    return [ImportOut.of(job) for job in await services.imports.recent(workspace_id)]


class SourceOut(BaseModel):
    id: str
    label: str
    accept: list[str]


@router.get("/import-sources", operation_id="listImportSources")
async def list_sources(user: CurrentUser) -> list[SourceOut]:
    """Known source systems and accepted archive extensions."""
    del user
    return [SourceOut(id=s.id, label=s.label, accept=list(s.accept)) for s in SOURCES.values()]
