"""Reading rules shared by the API and the worker (which may not import the API)."""

from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

from pycrdt import Doc

from trameo.access import AccessService, allows
from trameo.blocks import LoadSynced, Node
from trameo.documents import SYNCED_KIND, DocumentService
from trameo.documents.search_text import page_content
from trameo.files import AttachmentInfo, FileService


def synced_loader(
    documents: DocumentService,
    load_doc: Callable[[str], Awaitable[Doc[Any]]],
    workspace_id: UUID | None,
) -> LoadSynced:
    """Reads the content of the synced blocks shown in a page of `workspace_id` (ADR 0028).
    A synced content of another workspace is never read: a page cannot show (nor export,
    nor make searchable) what its readers may not read."""

    async def load(sync_id: UUID) -> Node | None:
        if workspace_id is None:
            return None
        found = await documents.get_page(sync_id)
        if found is None or found.workspace_id != workspace_id or found.kind != SYNCED_KIND:
            return None
        return page_content(await load_doc(str(sync_id)))

    return load


async def readable_file(
    access: AccessService, files: FileService, user_id: UUID, attachment: AttachmentInfo
) -> bool:
    """Readable if one can read its workspace, or a workspace where a page cites it with a
    granted citation (ADR 0008)."""
    readable = {
        m.workspace_id for m in await access.memberships_of(user_id) if allows(m.role, "read")
    }
    if attachment.workspace_id in readable:
        return True
    return not readable.isdisjoint(await files.referencing_workspaces(attachment.id))
