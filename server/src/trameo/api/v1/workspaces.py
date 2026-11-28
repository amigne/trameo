"""Espaces de travail et projection de leur arborescence.

L'arborescence elle-même se lit et se modifie par la synchro, dans le document Yjs
racine de l'espace (`root_doc_id`). Les pages renvoyées ici en sont une copie en lecture.
"""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from trameo.api.bootstrap import Services

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


class WorkspaceOut(BaseModel):
    id: UUID
    name: str
    root_doc_id: str


class PageOut(BaseModel):
    id: UUID
    parent_id: UUID | None
    position: str
    title: str
    icon: str | None
    trashed_at: datetime | None


def _services(request: Request) -> Services:
    services: Services = request.app.state.services
    return services


@router.get("", operation_id="listWorkspaces")
async def list_workspaces(request: Request) -> list[WorkspaceOut]:
    workspaces = await _services(request).workspaces.list()
    return [WorkspaceOut(id=w.id, name=w.name, root_doc_id=w.root_doc_id) for w in workspaces]


@router.get("/{workspace_id}/pages", operation_id="listPages")
async def list_pages(workspace_id: UUID, request: Request) -> list[PageOut]:
    services = _services(request)
    if workspace_id not in {w.id for w in await services.workspaces.list()}:
        raise HTTPException(status_code=404, detail="espace introuvable")
    pages = await services.documents.list_pages(workspace_id)
    return [
        PageOut(
            id=p.id,
            parent_id=p.parent_id,
            position=p.position,
            title=p.title,
            icon=p.icon,
            trashed_at=p.trashed_at,
        )
        for p in pages
    ]
