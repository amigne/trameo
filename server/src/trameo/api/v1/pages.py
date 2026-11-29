"""Pages : export du contenu.

Le contenu d'une page se lit et se modifie par la synchro (document Yjs de la page). Cet
export le convertit avec les modules de blocs installés sur le serveur, de la même façon
que le client (`fixtures/blocks`).
"""

from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pycrdt import XmlFragment

from trameo.api.bootstrap import Services
from trameo.blocks import escape_markdown, fragment_to_json
from trameo.documents import CONTENT

router = APIRouter(prefix="/pages", tags=["pages"])


@router.get(
    "/{page_id}/markdown",
    operation_id="exportPageMarkdown",
    response_class=PlainTextResponse,
    responses={200: {"content": {"text/markdown": {}}}, 404: {"description": "page inconnue"}},
)
async def export_markdown(page_id: UUID, request: Request) -> PlainTextResponse:
    services: Services = request.app.state.services
    page = await services.documents.get_page(page_id)
    if page is None:
        raise HTTPException(status_code=404, detail="page introuvable")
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
