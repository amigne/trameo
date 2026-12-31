"""The `rewrite-page-links` command (#806): the web links of existing pages to other pages
of the instance become page links. See `trameo.transfer.link_rewrite`."""

import asyncio
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from trameo.comments.document import comments_doc_id, read_threads
from trameo.documents.tree import CONTENT, SYNCED_KIND
from trameo.transfer.link_rewrite import Rewritten, rewrite_links

if TYPE_CHECKING:
    from trameo.api.bootstrap import Services


@dataclass(frozen=True, slots=True)
class PageReport:
    workspace: str
    page_id: UUID
    # "Synced block" for the content of one (#970), which has no title of its own.
    title: str
    found: Rewritten


def instance_origin(url: str | None) -> str | None:
    """The origin of an address of the instance, as links are compared to it."""
    parts = urlsplit(url or "")
    return f"{parts.scheme}://{parts.netloc}".lower() if parts.scheme and parts.netloc else None


async def other_sessions(engine: AsyncEngine) -> int:
    """Connections to the database other than this one: the API or the worker running."""
    async with engine.connect() as conn:
        count = await conn.scalar(
            text(
                "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()"
                " AND pid <> pg_backend_pid()"
                " AND coalesce(backend_type, 'client backend') = 'client backend'"
            )
        )
        return int(count or 0)


async def rewrite_page_links(
    services: Services, bases: Sequence[str], *, apply: bool
) -> AsyncIterator[PageReport]:
    """The pages that hold something to report, one after the other; their links are
    rewritten with `apply`, through the sync hub, so that search and linked pages follow."""
    for workspace in await services.workspaces.list_all():
        pages = await services.documents.list_pages(workspace.id, synced=True)
        titles = {str(page.id): page.title for page in pages if page.kind != SYNCED_KIND}
        for page in pages:
            doc = (await services.store.load(str(page.id))).doc
            comments = (await services.store.load(comments_doc_id(page.id))).doc
            anchors = [
                position
                for thread in read_threads(comments)
                if thread.anchor is not None
                for position in (thread.anchor.start, thread.anchor.end)
            ]
            found = await asyncio.to_thread(rewrite_links, doc, CONTENT, titles, bases, anchors)
            if apply and found.update is not None:
                await services.hub.apply_server_update(str(page.id), found.update)
            if found.links or found.formatted or found.commented or found.unknown or found.bare:
                title = "Synced block" if page.kind == SYNCED_KIND else page.title
                yield PageReport(workspace.name, page.id, title, found)
        if apply:
            await services.references.flush()
            await services.indexer.flush()
            await services.link_projector.flush()


__all__ = ["PageReport", "instance_origin", "other_sessions", "rewrite_page_links"]
