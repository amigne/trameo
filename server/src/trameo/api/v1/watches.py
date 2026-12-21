"""Watched pages (#89): watch a page (with or without its subpages) or a whole
workspace, and be told when someone else changes it."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, status
from pydantic import BaseModel

from trameo.api.bootstrap import Services
from trameo.api.security import CurrentUser, ServicesDep
from trameo.api.v1.pages import page_access
from trameo.api.v1.workspaces import require
from trameo.documents.tree import read_tree
from trameo.identity import SessionUser
from trameo.workspaces.service import root_doc_id

router = APIRouter(tags=["watches"])


class WatchIn(BaseModel):
    subpages: bool = False


class PageWatchOut(BaseModel):
    """Whether the page is watched, and how: itself (with or without its subpages),
    through a page above it watched with its subpages, or through its workspace."""

    watching: bool
    subpages: bool
    via_page_id: UUID | None = None
    via_page_title: str | None = None
    via_workspace: bool = False


class WorkspaceWatchOut(BaseModel):
    watching: bool


class WatchOut(BaseModel):
    workspace_id: UUID
    workspace_name: str
    # None: the whole workspace.
    page_id: UUID | None
    title: str | None
    subpages: bool
    created_at: datetime


async def _state(services: Services, user: SessionUser, page_id: UUID) -> PageWatchOut:
    page, _ = await page_access(services, user, page_id)
    watches = await services.notifications.watches(user.user.id, page.workspace_id)
    for watch in watches:
        if watch.page_id == page_id:
            return PageWatchOut(watching=True, subpages=watch.subpages)
    above = {w.page_id: w for w in watches if w.page_id is not None and w.subpages}
    if above:
        nodes = {
            n.id: n for n in read_tree(await services.load_doc(root_doc_id(page.workspace_id)))
        }
        current = nodes[page_id].parent_id if page_id in nodes else None
        seen: set[UUID] = set()
        while current is not None and current not in seen:
            seen.add(current)
            if current in above:
                node = nodes.get(current)
                return PageWatchOut(
                    watching=False,
                    subpages=False,
                    via_page_id=current,
                    via_page_title=node.title if node is not None else None,
                )
            current = nodes[current].parent_id if current in nodes else None
    if any(w.page_id is None for w in watches):
        return PageWatchOut(watching=False, subpages=False, via_workspace=True)
    return PageWatchOut(watching=False, subpages=False)


@router.get("/pages/{page_id}/watch", operation_id="getPageWatch")
async def get_page_watch(page_id: UUID, services: ServicesDep, user: CurrentUser) -> PageWatchOut:
    return await _state(services, user, page_id)


@router.put("/pages/{page_id}/watch", operation_id="watchPage")
async def watch_page(
    page_id: UUID, body: WatchIn, services: ServicesDep, user: CurrentUser
) -> PageWatchOut:
    page, _ = await page_access(services, user, page_id)
    await services.notifications.watch(user.user.id, page.workspace_id, page_id, body.subpages)
    return await _state(services, user, page_id)


@router.delete("/pages/{page_id}/watch", operation_id="unwatchPage")
async def unwatch_page(page_id: UUID, services: ServicesDep, user: CurrentUser) -> PageWatchOut:
    page, _ = await page_access(services, user, page_id)
    await services.notifications.unwatch(user.user.id, page.workspace_id, page_id)
    return await _state(services, user, page_id)


@router.get("/workspaces/{workspace_id}/watch", operation_id="getWorkspaceWatch")
async def get_workspace_watch(
    workspace_id: UUID, services: ServicesDep, user: CurrentUser
) -> WorkspaceWatchOut:
    await require(services, user, workspace_id, "read")
    watches = await services.notifications.watches(user.user.id, workspace_id)
    return WorkspaceWatchOut(watching=any(w.page_id is None for w in watches))


@router.put("/workspaces/{workspace_id}/watch", operation_id="watchWorkspace")
async def watch_workspace(
    workspace_id: UUID, services: ServicesDep, user: CurrentUser
) -> WorkspaceWatchOut:
    await require(services, user, workspace_id, "read")
    await services.notifications.watch(user.user.id, workspace_id, None)
    return WorkspaceWatchOut(watching=True)


@router.delete(
    "/workspaces/{workspace_id}/watch",
    operation_id="unwatchWorkspace",
    status_code=status.HTTP_200_OK,
)
async def unwatch_workspace(
    workspace_id: UUID, services: ServicesDep, user: CurrentUser
) -> WorkspaceWatchOut:
    await require(services, user, workspace_id, "read")
    await services.notifications.unwatch(user.user.id, workspace_id, None)
    return WorkspaceWatchOut(watching=False)


@router.get("/watches", operation_id="listWatches")
async def list_watches(services: ServicesDep, user: CurrentUser) -> list[WatchOut]:
    """What the account watches, in the workspaces it is still a member of; pages it can
    no longer find (erased) are left out."""
    out: list[WatchOut] = []
    watches = await services.notifications.watches(user.user.id)
    pages = await services.documents.get_pages([w.page_id for w in watches if w.page_id])
    names: dict[UUID, str | None] = {}
    for watch in watches:
        if watch.workspace_id not in names:
            role = await services.access.workspace_role(user.user.id, watch.workspace_id)
            workspace = await services.workspaces.get(watch.workspace_id) if role else None
            names[watch.workspace_id] = workspace.name if workspace else None
        name = names[watch.workspace_id]
        if name is None:
            continue
        page = pages.get(watch.page_id) if watch.page_id is not None else None
        if watch.page_id is not None and (page is None or page.in_trash):
            continue
        out.append(
            WatchOut(
                workspace_id=watch.workspace_id,
                workspace_name=name,
                page_id=watch.page_id,
                title=page.title if page is not None else None,
                subpages=watch.subpages,
                created_at=watch.created_at,
            )
        )
    return out
