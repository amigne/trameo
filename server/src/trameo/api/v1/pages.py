"""Pages : export du contenu.

Le contenu d'une page se lit et se modifie par la synchro (document Yjs de la page). Cet
export le convertit avec les modules de blocs installés sur le serveur, de la même façon
que le client (`fixtures/blocks`).
"""

from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse
from pycrdt import XmlFragment
from pydantic import BaseModel

from trameo.access import Role
from trameo.api.bootstrap import Services
from trameo.api.security import CurrentUser, ServicesDep
from trameo.api.v1.workspaces import require
from trameo.blocks import escape_markdown, fragment_to_json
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
    page, _ = await readable_page(services, user, page_id)
    if page.kind != "page":
        # Un dossier n'a pas de contenu ; l'export d'une arborescence viendra avec l'import.
        raise HTTPException(status_code=404, detail="cet élément n'est pas une page")
    loaded = await services.store.load(str(page_id))
    content = fragment_to_json(loaded.doc.get(CONTENT, type=XmlFragment))
    body = services.blocks.to_markdown(content)
    title = page.title.strip() or "Sans titre"
    heading = f"# {escape_markdown(title)}\n"
    if body:
        heading += "\n"
    filename = quote(f"{title}.md".replace("/", "-"))
    return PlainTextResponse(
        heading + body,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f"inline; filename*=UTF-8''{filename}"},
    )
