"""Activity of a journal day (#174): what one person did in Trameo during a day, across
all their workspaces.

Read from the updates they sent (ADR 0035): an update of a page's own document edits it;
in the root document of a workspace, an entry created, removed, moved to the trash or
otherwise changed. Only pages of workspaces the person is still a member of are listed.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel

from trameo.api.errors import ApiError
from trameo.api.security import CurrentUser, ServicesDep
from trameo.documents import SYNCED_KIND
from trameo.sync.touched import WHOLE

router = APIRouter(prefix="/me", tags=["history"])

# Fields of an entry that are no change of the item itself: its stamps (ADR 0022) and its
# place in the tree.
NOT_AN_EDIT = frozenset({"createdBy", "editedAt", "editedBy", "order", "parent"})
TRASHED = "trashedAt"
# Longest period asked at once: a day, with room for a change of time.
MAX_PERIOD_HOURS = 26


class ActivityItemOut(BaseModel):
    page_id: UUID
    workspace_id: UUID
    workspace_name: str
    # Null for a page deleted for good.
    title: str | None
    icon: str | None
    kind: str | None
    created: bool
    edited: bool
    deleted: bool
    # In the trash now.
    trashed: bool
    # Still in a tree (the trash included): it can be opened.
    available: bool
    last_at: datetime


class ActivityOut(BaseModel):
    items: list[ActivityItemOut]


@dataclass
class _Found:
    workspace_id: UUID | None = None
    created: bool = False
    edited: bool = False
    trashed: bool = False
    removed: bool = False
    last_at: datetime | None = None
    fields: set[str] = field(default_factory=set)

    def seen(self, at: datetime) -> None:
        if self.last_at is None or at > self.last_at:
            self.last_at = at


def _uuid(value: str) -> UUID | None:
    try:
        return UUID(value)
    except ValueError:
        return None


def _entry_changes(found: _Found, fields: Iterable[str]) -> None:
    changed = set(fields) - NOT_AN_EDIT
    if WHOLE in changed:
        # Created, or removed for good: told apart once the tree is read.
        found.removed = True
    elif TRASHED in changed:
        found.trashed = True
    elif changed:
        found.edited = True


@router.get("/activity", operation_id="getMyActivity")
async def my_activity(
    services: ServicesDep,
    user: CurrentUser,
    start: Annotated[datetime, Query(description="Start of the period")],
    end: Annotated[datetime, Query(description="End of the period, excluded")],
) -> ActivityOut:
    """The pages the current account created, edited or deleted during a period (a day of
    their journal), in all their workspaces, the most recent first."""
    if end <= start or (end - start).total_seconds() > MAX_PERIOD_HOURS * 3600:
        raise ApiError(400, "invalid_period", "The period must last a day at most")
    memberships = await services.access.memberships_of(user.user.id)
    workspaces = await services.workspaces.get_many([m.workspace_id for m in memberships])
    by_root = {w.root_doc_id: w for w in workspaces.values()}

    found: dict[UUID, _Found] = {}
    for change in await services.store.authored(user.user.id, start, end):
        root = by_root.get(change.doc_id)
        if root is not None:
            for entry, fields in (change.touched or {}).items():
                item = _uuid(entry)
                if item is None:
                    continue
                current = found.setdefault(item, _Found())
                current.workspace_id = root.id
                _entry_changes(current, fields)
                current.seen(change.at)
            continue
        # The document of a page (its content) or of a database (its rows).
        own = _uuid(change.doc_id)
        if own is not None:
            current = found.setdefault(own, _Found())
            current.edited = True
            current.seen(change.at)
        for entry in change.touched or {}:
            row = _uuid(entry)
            if row is not None:
                current = found.setdefault(row, _Found())
                current.edited = True
                current.seen(change.at)

    pages = await services.documents.get_pages(list(found))
    items: list[ActivityItemOut] = []
    for page_id, what in found.items():
        page = pages.get(page_id)
        workspace_id = page.workspace_id if page is not None else what.workspace_id
        workspace = workspaces.get(workspace_id) if workspace_id is not None else None
        if workspace is None or what.last_at is None:
            continue
        if page is None:
            # Gone from the tree: deleted for good, if this person removed it.
            if not what.removed:
                continue
            items.append(
                ActivityItemOut(
                    page_id=page_id,
                    workspace_id=workspace.id,
                    workspace_name=workspace.name,
                    title=None,
                    icon=None,
                    kind=None,
                    created=False,
                    edited=False,
                    deleted=True,
                    trashed=False,
                    available=False,
                    last_at=what.last_at,
                )
            )
            continue
        if page.kind == SYNCED_KIND:
            # The content of a synced block (ADR 0028): not an item of the tree.
            continue
        trashed = page.trashed_at is not None
        deleted = trashed and what.trashed
        created = what.removed
        edited = what.edited and not created
        if not (created or edited or deleted):
            continue
        items.append(
            ActivityItemOut(
                page_id=page_id,
                workspace_id=workspace.id,
                workspace_name=workspace.name,
                title=page.title,
                icon=page.icon,
                kind=page.kind,
                created=created,
                edited=edited,
                deleted=deleted,
                trashed=trashed,
                available=True,
                last_at=what.last_at,
            )
        )
    items.sort(key=lambda item: item.last_at, reverse=True)
    return ActivityOut(items=items)
