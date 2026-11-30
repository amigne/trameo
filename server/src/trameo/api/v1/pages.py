"""Pages : export du contenu, en Markdown seul ou en zip avec les fichiers joints.

Le contenu d'une page se lit et se modifie par la synchro (document Yjs de la page). Cet
export le convertit avec les modules de blocs installés sur le serveur, de la même façon
que le client (`fixtures/blocks`).
"""

import asyncio
import os
import tempfile
import zipfile
from pathlib import Path
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from pycrdt import XmlFragment
from pydantic import BaseModel
from starlette.background import BackgroundTask

from trameo.access import Role
from trameo.api.bootstrap import Services
from trameo.api.security import CurrentUser, ServicesDep
from trameo.api.v1.workspaces import require
from trameo.blocks import Node, escape_markdown, export_path, file_names, fragment_to_json
from trameo.documents import CONTENT
from trameo.documents.models import Page

router = APIRouter(prefix="/pages", tags=["pages"])


class PageInfoOut(BaseModel):
    id: UUID
    workspace_id: UUID
    kind: str
    title: str
    role: Role


async def readable_page(services: Services, user: CurrentUser, page_id: UUID) -> tuple[Page, Role]:
    page = await services.documents.get_page(page_id)
    if page is None:
        raise HTTPException(status_code=404, detail="page introuvable")
    try:
        _, role = await require(services, user, page.workspace_id, "read")
    except HTTPException as exc:
        raise HTTPException(status_code=404, detail="page introuvable") from exc
    return page, role


@router.get("/{page_id}", operation_id="getPage", responses={404: {"description": "page inconnue"}})
async def get_page(page_id: UUID, services: ServicesDep, user: CurrentUser) -> PageInfoOut:
    """L'espace d'une page : permet d'ouvrir un lien vers une page d'un autre espace."""
    page, role = await readable_page(services, user, page_id)
    return PageInfoOut(
        id=page.id, workspace_id=page.workspace_id, kind=page.kind, title=page.title, role=role
    )


async def _page_markdown(
    services: Services, user: CurrentUser, page_id: UUID
) -> tuple[Page, Node, str]:
    page, _ = await readable_page(services, user, page_id)
    if page.kind != "page":
        # Un dossier n'a pas de contenu ; l'export d'une arborescence viendra avec l'import.
        raise HTTPException(status_code=404, detail="cet élément n'est pas une page")
    loaded = await services.store.load(str(page_id))
    content = fragment_to_json(loaded.doc.get(CONTENT, type=XmlFragment))
    # Titres actuels des pages du même espace, pour les liens entre pages. Ceux d'un autre
    # espace ne sont pas révélés : le lien garde le titre enregistré à son insertion.
    pages = await services.documents.list_pages(page.workspace_id)
    titles = {str(other.id): _title(other) for other in pages}
    body = services.blocks.to_markdown(content, titles.get)
    heading = f"# {escape_markdown(_title(page))}\n"
    if body:
        heading += "\n"
    return page, content, heading + body


def _title(page: Page) -> str:
    return page.title.strip() or "Sans titre"


def _filename(page: Page, extension: str) -> str:
    return quote(f"{_title(page)}.{extension}".replace("/", "-"))


@router.get(
    "/{page_id}/markdown",
    operation_id="exportPageMarkdown",
    response_class=PlainTextResponse,
    responses={
        200: {"content": {"text/markdown": {}}},
        404: {"description": "page inconnue, ou élément sans contenu (dossier)"},
    },
)
async def export_markdown(
    page_id: UUID, services: ServicesDep, user: CurrentUser
) -> PlainTextResponse:
    page, _, markdown = await _page_markdown(services, user, page_id)
    return PlainTextResponse(
        markdown,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f"inline; filename*=UTF-8''{_filename(page, 'md')}"},
    )


@router.get(
    "/{page_id}/archive",
    operation_id="exportPageArchive",
    response_class=FileResponse,
    responses={
        200: {"content": {"application/zip": {}}},
        404: {"description": "page inconnue, ou élément sans contenu (dossier)"},
    },
)
async def export_archive(page_id: UUID, services: ServicesDep, user: CurrentUser) -> FileResponse:
    """La page en Markdown et ses fichiers joints (`fichiers/`), dans un zip. Les fichiers
    pas encore envoyés par leur appareil d'origine sont absents."""
    page, content, markdown = await _page_markdown(services, user, page_id)
    names = file_names(content)
    found = await services.files.get_many(names.keys())
    entries: dict[str, Path] = {}
    for file_id, aliases in names.items():
        info = found.get(file_id)
        if info is None:
            continue
        source = services.files.storage.path(info.sha256)
        for alias in aliases:
            entries[export_path(file_id, alias)] = source
    title = _title(page).replace("/", "-")
    path = await asyncio.to_thread(_write_zip, f"{title}.md", markdown, entries)
    return FileResponse(
        path,
        media_type="application/zip",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{_filename(page, 'zip')}"},
        background=BackgroundTask(os.unlink, path),
    )


def _write_zip(markdown_name: str, markdown: str, entries: dict[str, Path]) -> str:
    fd, name = tempfile.mkstemp(prefix="trameo-export-", suffix=".zip")
    with os.fdopen(fd, "wb") as out, zipfile.ZipFile(out, "w") as archive:
        archive.writestr(markdown_name, markdown, compress_type=zipfile.ZIP_DEFLATED)
        for arcname, source in sorted(entries.items()):
            if source.is_file():
                # Images et vidéos sont déjà compressées.
                archive.write(source, arcname, compress_type=zipfile.ZIP_STORED)
    return name
