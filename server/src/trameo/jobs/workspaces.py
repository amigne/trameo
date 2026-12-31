"""Erasing deleted workspaces for good once their delay is over (#42).

Shared by the worker (periodic cleanup) and the tests. The workspace row goes last: an
erasure cut short is taken up again on the next run.
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncEngine

from trameo.access import AccessService
from trameo.comments import CommentService, comments_doc_id
from trameo.documents import DocumentService
from trameo.files import FileService
from trameo.notifications import forget_pages
from trameo.sync import DocStore
from trameo.workspaces import WorkspaceService, root_doc_id


async def erase_workspace(
    engine: AsyncEngine, files: FileService, workspace_id: UUID, before: datetime
) -> bool:
    """Erases a workspace deleted before `before`: its documents (comments included), its
    file citations and notifications, its members, then the workspace itself with its pages,
    tags and files. The page ids stay reserved to it, so no other workspace can claim them.
    Unused file contents go with the next files cleanup. False, and nothing is erased, if it
    was restored meanwhile: from here on, it no longer can be (#897)."""
    if not await WorkspaceService(engine).start_erasing(workspace_id, before):
        return False
    page_ids = await DocumentService(engine).reserve_page_ids(workspace_id)
    await DocStore(engine).erase(
        [
            root_doc_id(workspace_id),
            *(str(i) for i in page_ids),
            *(comments_doc_id(i) for i in page_ids),
        ]
    )
    await CommentService(engine).forget_pages(page_ids)
    async with engine.begin() as conn:
        await forget_pages(conn, page_ids)
    await files.drop_page_refs(page_ids)
    await AccessService(engine).drop_workspace(workspace_id)
    await WorkspaceService(engine).remove(workspace_id)
    return True


async def erase_deleted_workspaces(
    engine: AsyncEngine, files: FileService, *, grace: timedelta, now: datetime | None = None
) -> int:
    """Erases the workspaces deleted more than `grace` ago. Returns how many."""
    before = (now or datetime.now(UTC)) - grace
    expired = await WorkspaceService(engine).deleted(before=before)
    erased = 0
    for workspace in expired:
        erased += await erase_workspace(engine, files, workspace.id, before)
    return erased
