"""Page history (#87, ADR 0035): the versions of a page, one of them as it was, and the
changes one person made to it on a given day.

A version is an editing session (`trameo.sync.history`): its id is that of its last
update. Its state is the page's document and the entries of the page in the other
documents that hold them (the root document of the workspace: title, icon, properties,
tags; a database: the values of a row), all taken up to that update.

Restoring a version is done by the client, as an ordinary change: it writes the content
and the entry of the version into the current documents.
"""

import asyncio
import base64
import time
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Query
from pycrdt import Doc
from pydantic import BaseModel

from trameo.api.bootstrap import Services
from trameo.api.errors import ApiError
from trameo.api.security import CurrentUser, ServicesDep
from trameo.api.v1.pages import page_access
from trameo.api.values import Moment, RowId
from trameo.core.pairs import Cuts
from trameo.documents.history import ContentChanges, blocks_of, entry_values, marks
from trameo.identity import SessionUser
from trameo.sync.history import Session, sessions_of
from trameo.workspaces import root_doc_id

router = APIRouter(prefix="/pages", tags=["history"])

# Versions listed at most, the most recent ones.
MAX_VERSIONS = 1000
# Blocks compared to count what each version changed, all of them together.
MAX_COMPARED = 200_000
# Seconds spent comparing them, for one request.
MAX_COMPARING = 5.0
# Size from which an update is read in a thread, and shorter ones read without a pause.
_LONG_UPDATE = 64 * 1024
_READ_AT_ONCE = 100
# Stamps of an entry (ADR 0022), written by the device along with the change itself: not a
# change of their own.
STAMPS = frozenset({"createdBy", "editedAt", "editedBy"})


class AuthorOut(BaseModel):
    id: UUID
    name: str | None


class BlockCountsOut(BaseModel):
    added: int
    edited: int
    removed: int


class AutomationRefOut(BaseModel):
    id: UUID
    # None: the automation was deleted since.
    name: str | None


class VersionOut(BaseModel):
    id: int
    author: AuthorOut | None
    # The automation that made these changes for the author (ADR 0044), if any.
    automation: AutomationRefOut | None = None
    started_at: datetime
    ended_at: datetime
    # Fields of the page's entry the version changed: `title`, `icon`, `prop:<id>`,
    # `tag:<id>`…; `*` when the entry itself was created or removed.
    fields: list[str]
    content: bool
    blocks: BlockCountsOut


class HistoryOut(BaseModel):
    versions: list[VersionOut]
    truncated: bool


class EntryOut(BaseModel):
    doc_id: str
    kind: Literal["root", "database"]
    values: dict[str, Any] | None


class MarkOut(BaseModel):
    index: int
    mark: Literal["added", "edited"]


class VersionStateOut(BaseModel):
    """The page as it was after some versions: its content (a Yjs update, base64), its
    entries, and the blocks those versions left as they are."""

    versions: list[VersionOut]
    upto: int
    content: str
    entries: list[EntryOut]
    marks: list[MarkOut]


async def _away[T](size: int, work: Callable[[bytes], T], data: bytes) -> T:
    return work(data) if size < _LONG_UPDATE else await asyncio.to_thread(work, data)


async def _content_changes(
    services: Services, page_id: str, sessions: Sequence[Session], upto: int
) -> dict[int, ContentChanges]:
    """Replays the page's document once, and gathers what each session did to its blocks,
    run by run of consecutive updates of the same session."""
    owner = {
        change.id: session
        for session in sessions
        for change in session.changes
        if change.doc_id == page_id
    }
    found: dict[int, ContentChanges] = {}
    doc: Doc[Any] = Doc()
    # What later changes cut of the text is needed from the start: read once before.
    cuts = Cuts()
    count = 0
    async for _, data in services.store.replay(page_id, upto):
        await _away(len(data), cuts.read, data)
        count += 1
        if count % _READ_AT_ONCE == 0:
            await asyncio.sleep(0)
    current: Session | None = None
    before: list[Any] = []
    compared = 0
    spent = 0.0

    async def close() -> None:
        """Compares the blocks with those before the run; past `MAX_COMPARED` blocks, the
        runs left are not counted."""
        nonlocal before, compared, spent
        if compared > MAX_COMPARED or spent > MAX_COMPARING:
            return
        started = time.monotonic()
        after = blocks_of(doc)
        if current is not None:
            # Away from the loop: the other requests go on while two versions are compared.
            changes = found.setdefault(current.id, ContentChanges())
            await asyncio.to_thread(changes.record, before, after)
        compared += len(before) + len(after)
        spent += time.monotonic() - started
        before = after
        await asyncio.sleep(0)

    async for update_id, data in services.store.replay(page_id, upto):
        session = owner.get(update_id)
        if session is not current:
            await close()
            current = session
        try:
            doc.apply_update(await _away(len(data), cuts.halved, data))
        except ValueError:
            continue
    await close()
    return found


async def _names(services: Services, sessions: Sequence[Session]) -> dict[UUID, str | None]:
    ids = list({s.author_id for s in sessions if s.author_id is not None})
    users = await services.identity.users_by_ids(ids)
    names: dict[UUID, str | None] = {
        uid: (users[uid].name if uid in users else None) for uid in ids
    }
    automations = list({s.automation_id for s in sessions if s.automation_id is not None})
    found = await services.automations.names(automations)
    names.update({aid: found.get(aid) for aid in automations})
    return names


def _version(
    session: Session,
    page_id: str,
    names: dict[UUID, str | None],
    content: ContentChanges | None,
) -> VersionOut:
    return VersionOut(
        id=session.id,
        author=(
            AuthorOut(id=session.author_id, name=names.get(session.author_id))
            if session.author_id is not None
            else None
        ),
        automation=(
            AutomationRefOut(id=session.automation_id, name=names.get(session.automation_id))
            if session.automation_id is not None
            else None
        ),
        started_at=session.started_at,
        ended_at=session.ended_at,
        fields=sorted(session.fields()),
        content=page_id in session.doc_ids(),
        blocks=BlockCountsOut(
            added=content.added_count if content else 0,
            edited=content.edited_count if content else 0,
            removed=content.removed_count if content else 0,
        ),
    )


async def _history(
    services: Services, user: SessionUser, page_id: UUID
) -> tuple[str, str, list[Session]]:
    page, _ = await page_access(services, user, page_id)
    item = str(page_id)
    stored = await services.store.changes_of(item)
    own = await _own_documents(services, item, page.workspace_id, {c.doc_id for c in stored})
    changes = [
        replace(change, fields=tuple(f for f in change.fields if f not in STAMPS))
        for change in stored
        if change.doc_id in own and (change.doc_id == item or not STAMPS.issuperset(change.fields))
    ]
    sessions = sessions_of(changes)
    return item, root_doc_id(page.workspace_id), sessions


async def _own_documents(
    services: Services, item: str, workspace_id: UUID, doc_ids: set[str]
) -> set[str]:
    """The documents a page's history is read from (#544): its own, the main document of
    its workspace and the databases of that workspace. Another workspace may write an
    entry with the same id in its own documents: it is not this page's history."""
    root = root_doc_id(workspace_id)
    own = {item, root}
    for doc_id in doc_ids - own:
        try:
            page_id = UUID(doc_id)
        except ValueError:
            continue
        claim = await services.documents.page_owner(page_id)
        if str(page_id) == doc_id and claim is not None and claim.workspace_id == workspace_id:
            own.add(doc_id)
    return own


@router.get(
    "/{page_id}/history",
    operation_id="getPageHistory",
    responses={404: {"description": "unknown page"}},
)
async def page_history(page_id: UUID, services: ServicesDep, user: CurrentUser) -> HistoryOut:
    """The versions of a page, the most recent first."""
    item, _, sessions = await _history(services, user, page_id)
    shown = sessions[-MAX_VERSIONS:]
    content = await _content_changes(services, item, shown, shown[-1].id) if shown else {}
    names = await _names(services, shown)
    return HistoryOut(
        versions=[_version(s, item, names, content.get(s.id)) for s in reversed(shown)],
        truncated=len(sessions) > len(shown),
    )


async def _state(
    services: Services,
    item: str,
    root_id: str,
    sessions: Sequence[Session],
    chosen: Sequence[Session],
) -> VersionStateOut:
    upto = max(s.id for s in chosen)
    content = await _content_changes(services, item, sessions, upto)
    names = await _names(services, chosen)
    page = await services.store.state_at(item, upto)
    containers = {root_id} | {
        change.doc_id
        for session in sessions
        for change in session.changes
        if change.doc_id != item and change.id <= upto
    }
    entries = []
    for doc_id in sorted(containers, key=lambda d: (d != root_id, d)):
        doc = await services.store.state_at(doc_id, upto)
        entries.append(
            EntryOut(
                doc_id=doc_id,
                kind="root" if doc_id == root_id else "database",
                values=entry_values(doc, item),
            )
        )
    found = marks(blocks_of(page), [content[s.id] for s in chosen if s.id in content])
    return VersionStateOut(
        versions=[_version(s, item, names, content.get(s.id)) for s in chosen],
        upto=upto,
        content=base64.b64encode(page.get_update()).decode("ascii"),
        entries=entries,
        marks=[MarkOut(index=i, mark=m) for i, m in found],
    )


@router.get(
    "/{page_id}/history/versions/{version_id}",
    operation_id="getPageVersion",
    responses={404: {"description": "unknown page or version"}},
)
async def page_version(
    page_id: UUID, version_id: RowId, services: ServicesDep, user: CurrentUser
) -> VersionStateOut:
    """A version of the page as it was right after it, with the blocks it changed."""
    item, root_id, sessions = await _history(services, user, page_id)
    chosen = [s for s in sessions if s.id == version_id]
    if not chosen:
        raise ApiError(404, "version_not_found", "Version not found")
    return await _state(services, item, root_id, sessions, chosen)


@router.get(
    "/{page_id}/history/changes",
    operation_id="getPageChangesBy",
    responses={404: {"description": "unknown page, or no change by this person then"}},
)
async def page_changes_by(
    page_id: UUID,
    services: ServicesDep,
    user: CurrentUser,
    author: UUID,
    # With a time zone (#554): a naive date is refused (422), it cannot be compared.
    start: Annotated[Moment, Query(description="Start of the period")],
    end: Annotated[Moment, Query(description="End of the period, excluded")],
) -> VersionStateOut:
    """The page after the last change one person made to it during a period (a day of
    the journal, #174), with the blocks they changed then."""
    item, root_id, sessions = await _history(services, user, page_id)
    chosen = [
        s for s in sessions if s.author_id == author and s.started_at < end and s.ended_at >= start
    ]
    if not chosen:
        raise ApiError(404, "version_not_found", "No change by this person then")
    return await _state(services, item, root_id, sessions, chosen)
