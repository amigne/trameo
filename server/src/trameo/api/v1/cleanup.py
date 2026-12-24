"""Cleanup of a workspace (#114): pages that look like duplicates, links to pages that
are gone or in the trash, pages at the root nothing links to; dismissing an item, and
merging two duplicates."""

from uuid import UUID

from fastapi import APIRouter, Response, status
from pydantic import BaseModel, Field

from trameo.api.errors import ApiError
from trameo.api.page_merge import MergeError, merge_pages
from trameo.api.security import CurrentUser, ServicesDep
from trameo.api.v1.workspaces import require
from trameo.links import CleanupPage, dead_link_key, duplicate_key, orphan_key

router = APIRouter(tags=["pages"])


class CleanupPageOut(BaseModel):
    page_id: UUID
    title: str
    icon: str | None
    parent_id: UUID | None

    @classmethod
    def of(cls, page: CleanupPage) -> CleanupPageOut:
        return cls(page_id=page.page_id, title=page.title, icon=page.icon, parent_id=page.parent_id)


class DuplicatesOut(BaseModel):
    key: str
    pages: list[CleanupPageOut]


class DeadLinkOut(BaseModel):
    key: str
    source: CleanupPageOut
    target_id: UUID
    target_title: str | None = Field(
        description="Title of the page in the trash; null for a page that no longer exists."
    )
    excerpt: str | None


class OrphanOut(BaseModel):
    key: str
    page: CleanupPageOut


class CleanupOut(BaseModel):
    duplicates: list[DuplicatesOut]
    dead_links: list[DeadLinkOut]
    orphans: list[OrphanOut]


class DismissIn(BaseModel):
    key: str = Field(max_length=2000)


class MergeIn(BaseModel):
    page_id: UUID = Field(description="The page merged into the kept one, then trashed.")


@router.get("/workspaces/{workspace_id}/cleanup", operation_id="getCleanup")
async def get_cleanup(workspace_id: UUID, services: ServicesDep, user: CurrentUser) -> CleanupOut:
    """What may clutter the workspace (members who can write): suspected duplicates (same
    title), dead links, orphan pages; items dismissed are left out."""
    await require(services, user, workspace_id, "write")
    await services.projector.flush()
    found = await services.links.cleanup(workspace_id)
    return CleanupOut(
        duplicates=[
            DuplicatesOut(
                key=duplicate_key([p.page_id for p in group]),
                pages=[CleanupPageOut.of(p) for p in group],
            )
            for group in found.duplicates
        ],
        dead_links=[
            DeadLinkOut(
                key=dead_link_key(d.source_id, d.target_id),
                source=CleanupPageOut(
                    page_id=d.source_id, title=d.source_title, icon=d.source_icon, parent_id=None
                ),
                target_id=d.target_id,
                target_title=d.target_title,
                excerpt=d.excerpt,
            )
            for d in found.dead_links
        ],
        orphans=[
            OrphanOut(key=orphan_key(p.page_id), page=CleanupPageOut.of(p)) for p in found.orphans
        ],
    )


@router.post(
    "/workspaces/{workspace_id}/cleanup/dismiss",
    operation_id="dismissCleanupItem",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def dismiss(
    workspace_id: UUID, body: DismissIn, services: ServicesDep, user: CurrentUser
) -> Response:
    """An item is not clutter: it is no longer listed, for every member."""
    await require(services, user, workspace_id, "write")
    await services.projector.flush()
    found = await services.links.cleanup(workspace_id)
    # Only an item the workspace's clean-up actually lists may be dismissed, so a key for
    # another workspace or for nothing cannot be stored (#742).
    listed = (
        {duplicate_key([p.page_id for p in group]) for group in found.duplicates}
        | {dead_link_key(d.source_id, d.target_id) for d in found.dead_links}
        | {orphan_key(p.page_id) for p in found.orphans}
    )
    if body.key not in listed:
        raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "cleanup_invalid_key", "Unknown item")
    await services.links.dismiss(workspace_id, body.key, user.user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/workspaces/{workspace_id}/cleanup/dismiss",
    operation_id="restoreCleanupItems",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def restore_dismissed(
    workspace_id: UUID, services: ServicesDep, user: CurrentUser
) -> Response:
    """Lists again every dismissed item."""
    await require(services, user, workspace_id, "write")
    await services.links.restore_dismissed(workspace_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/pages/{page_id}/merge",
    operation_id="mergePages",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        404: {"description": "unknown page"},
        409: {"description": "a locked page"},
        422: {"description": "not two pages of the workspace outside the trash"},
    },
)
async def merge(page_id: UUID, body: MergeIn, services: ServicesDep, user: CurrentUser) -> Response:
    """Merges `page_id` of the body into this page: its content is added at the end of this
    one, the links to it lead here, its subpages come here, and it goes to the trash."""
    page = await services.documents.get_page(page_id)
    if page is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "page_not_found", "Page not found")
    await require(
        services,
        user,
        page.workspace_id,
        "write",
        missing=ApiError(status.HTTP_404_NOT_FOUND, "page_not_found", "Page not found"),
    )
    try:
        await merge_pages(services, user, page.workspace_id, page_id, body.page_id)
    except MergeError as exc:
        code = status.HTTP_409_CONFLICT if exc.code == "merge_locked" else 422
        raise ApiError(code, exc.code, str(exc)) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)
