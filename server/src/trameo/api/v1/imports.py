"""Imports (ADR 0010) : envoi d'une archive d'un autre système, ou connexion à son API,
puis suivi de l'import.

    curl -X POST "https://notes.example.org/api/v1/workspaces/<espace>/imports?source=obsidian" \\
         -H "Cookie: trameo_session=…" -H "Content-Type: application/zip" \\
         --data-binary @coffre.zip

    curl -X POST "https://notes.example.org/api/v1/workspaces/<espace>/imports/notion" \\
         -H "Cookie: trameo_session=…" -H "Content-Type: application/json" \\
         -d '{"token": "ntn_…"}'
"""

import asyncio
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import BaseModel, Field, SecretStr

from trameo.api.security import CurrentUser, ServicesDep
from trameo.api.v1.workspaces import require
from trameo.transfer import SOURCES, ImportInfo
from trameo.transfer.notion import NotionDenied, NotionError

router = APIRouter(tags=["imports"])

SourceId = Literal["markdown", "obsidian", "notion", "joplin", "affine"]


class ImportOut(BaseModel):
    id: UUID
    workspace_id: UUID
    source: str
    archive_name: str
    status: Literal["pending", "running", "done", "failed", "interrupted"]
    phase: str
    done: int
    total: int
    folder_id: UUID | None
    report: dict[str, Any]
    error: str | None
    created_at: datetime
    finished_at: datetime | None

    @classmethod
    def of(cls, job: ImportInfo) -> ImportOut:
        return cls(
            id=job.id,
            workspace_id=job.workspace_id,
            source=job.source,
            archive_name=job.archive_name,
            status=job.status,  # type: ignore[arg-type]
            phase=job.phase,
            done=job.done,
            total=job.total,
            folder_id=job.folder_id,
            report=job.report,
            error=job.error,
            created_at=job.created_at,
            finished_at=job.finished_at,
        )


@router.post(
    "/workspaces/{workspace_id}/imports",
    operation_id="startImport",
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        403: {"description": "rôle sans droit d'écriture"},
        404: {"description": "espace inconnu"},
        413: {"description": "archive trop volumineuse"},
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
    """Reçoit l'archive (corps brut) et lance l'import en arrière-plan. Tout arrive dans un
    nouveau dossier, à la racine de l'espace ou sous `parent_id`."""
    await require(services, user, workspace_id, "write")
    limit = services.settings.max_import_bytes
    length = request.headers.get("content-length")
    if length is not None and length.isdigit() and int(length) > limit:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, detail="archive trop volumineuse")
    folder = services.settings.imports_dir
    await asyncio.to_thread(folder.mkdir, parents=True, exist_ok=True)
    path = folder / f"{uuid4()}.part"
    size = 0
    try:
        with path.open("wb") as out:
            async for chunk in request.stream():
                size += len(chunk)
                if size > limit:
                    raise HTTPException(
                        status.HTTP_413_CONTENT_TOO_LARGE, detail="archive trop volumineuse"
                    )
                out.write(chunk)
        if size == 0:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="archive vide")
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    job = await services.imports.create(workspace_id, user.user.id, source, name, parent_id)
    services.importer.submit(job.id, path)
    return ImportOut.of(job)


class NotionImportIn(BaseModel):
    # Jeton d'une connexion interne Notion. Il ne sert qu'à cet import et n'est jamais
    # enregistré ; `SecretStr` évite qu'il apparaisse dans une trace ou un journal.
    token: SecretStr = Field(min_length=1, max_length=500)
    parent_id: UUID | None = None


@router.post(
    "/workspaces/{workspace_id}/imports/notion",
    operation_id="startNotionImport",
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        400: {"description": "jeton refusé par Notion"},
        403: {"description": "rôle sans droit d'écriture"},
        404: {"description": "espace inconnu"},
        502: {"description": "Notion injoignable"},
    },
)
async def start_notion_import(
    workspace_id: UUID, body: NotionImportIn, services: ServicesDep, user: CurrentUser
) -> ImportOut:
    """Importe tout ce que la connexion Notion peut lire, dans un nouveau dossier. Le jeton
    est vérifié tout de suite ; l'import se poursuit en arrière-plan."""
    await require(services, user, workspace_id, "write")
    client = services.importer.notion_client(body.token.get_secret_value().strip())
    try:
        name = await client.workspace_name()
    except NotionDenied as exc:
        await client.close()
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None
    except NotionError as exc:
        await client.close()
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from None
    except BaseException:
        await client.close()
        raise
    job = await services.imports.create(
        workspace_id, user.user.id, "notion-api", name or "Notion", body.parent_id
    )
    services.importer.submit_notion(job.id, client)
    return ImportOut.of(job)


@router.get(
    "/imports/{import_id}",
    operation_id="getImport",
    responses={404: {"description": "import inconnu"}},
)
async def get_import(import_id: UUID, services: ServicesDep, user: CurrentUser) -> ImportOut:
    """État d'un import : avancement, puis rapport (pages, fichiers, avertissements)."""
    job = await services.imports.get(import_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="import inconnu")
    try:
        await require(services, user, job.workspace_id, "read")
    except HTTPException as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="import inconnu") from exc
    return ImportOut.of(job)


@router.get("/workspaces/{workspace_id}/imports", operation_id="listImports")
async def list_imports(
    workspace_id: UUID, services: ServicesDep, user: CurrentUser
) -> list[ImportOut]:
    """Les derniers imports de l'espace, du plus récent au plus ancien."""
    await require(services, user, workspace_id, "read")
    return [ImportOut.of(job) for job in await services.imports.recent(workspace_id)]


class SourceOut(BaseModel):
    id: str
    label: str
    accept: list[str]


@router.get("/import-sources", operation_id="listImportSources")
async def list_sources(user: CurrentUser) -> list[SourceOut]:
    """Systèmes d'origine reconnus et extensions d'archive acceptées."""
    del user
    return [SourceOut(id=s.id, label=s.label, accept=list(s.accept)) for s in SOURCES.values()]
