"""Public service of the comments module (ADR 0031): the projection of the comments
documents, and the notifications it gives (sent through the notifications module,
ADR 0043)."""

import logging
from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Final
from uuid import UUID

from sqlalchemy import bindparam, delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncEngine

from trameo.comments.document import (
    MAX_TEXT_CHARS,
    Thread,
    mentioned,
    plain_text,
    read_threads,
)
from trameo.comments.models import CommentIndex
from trameo.core.debounce import Debouncer
from trameo.core.notify import Event, Notifier
from trameo.core.pause import Pause

logger = logging.getLogger(__name__)

MENTION: Final = "comments.mention"
REPLY: Final = "comments.reply"
EXCERPT: Final = 500
# A comment older than this when first projected notifies nobody: an index rebuilt from
# old documents (a restore, a new server) does not flood the accounts.
FRESH: Final = timedelta(days=7)
# Comments removed in one statement.
_BATCH: Final = 5000


def _time(ms: float) -> datetime:
    return datetime.fromtimestamp(ms / 1000, tz=UTC)


def _account(value: str) -> UUID | None:
    try:
        return UUID(value)
    except ValueError:
        return None


class CommentService:
    def __init__(self, engine: AsyncEngine, notifier: Notifier | None = None) -> None:
        self._engine = engine
        self._notifier = notifier

    async def project(
        self,
        page_id: UUID,
        threads: list[Thread],
        readers: Collection[str],
        now: datetime | None = None,
    ) -> int:
        """Records the comments of a page and notifies what is new: mentions and replies,
        to the accounts among `readers` (those who may read the page). Returns the number
        of notifications made."""
        now = now or datetime.now(UTC)
        found: list[Event] = []
        async with self._engine.begin() as conn:
            rows = await conn.execute(
                select(CommentIndex.comment_id, CommentIndex.mentions, CommentIndex.text).where(
                    CommentIndex.page_id == page_id
                )
            )
            existing = {row.comment_id: row for row in rows}
            current: set[str] = set()
            # Written at once after the loop, whatever the number of comments (#570).
            added: list[dict[str, Any]] = []
            changed: list[dict[str, Any]] = []
            pause = Pause()
            for thread in threads:
                # Who is in the thread so far: its creator, then the authors, oldest first.
                present = {thread.created_by}
                for comment in thread.comments:
                    await pause()
                    before = present - {comment.author}
                    present.add(comment.author)
                    current.add(comment.id)
                    mentions = sorted(mentioned(comment.body))
                    text = plain_text(comment.body)[:MAX_TEXT_CHARS]
                    old = existing.get(comment.id)
                    fresh = now - _time(comment.created_at_ms) <= FRESH
                    named: set[str] = set(mentions)
                    if old is None:
                        added.append(
                            {
                                "comment_id": comment.id,
                                "page_id": page_id,
                                "thread_id": thread.id,
                                "author_id": comment.author,
                                "mentions": mentions,
                                "text": text,
                                "created_at": _time(comment.created_at_ms),
                            }
                        )
                        replied = before - named
                    else:
                        if list(old.mentions) != mentions or old.text != text:
                            changed.append({"id": comment.id, "m": mentions, "t": text})
                        named -= set(old.mentions)
                        replied = set()
                    if not fresh:
                        continue
                    for kind, accounts in ((MENTION, named), (REPLY, replied)):
                        for account in sorted(accounts):
                            user_id = _account(account)
                            if user_id is None or account == comment.author:
                                continue
                            if account not in readers:
                                continue
                            found.append(
                                Event(
                                    kind,
                                    [user_id],
                                    actor_id=comment.author,
                                    page_id=page_id,
                                    payload={
                                        "thread_id": thread.id,
                                        "comment_id": comment.id,
                                        "excerpt": text[:EXCERPT],
                                    },
                                    dedup_key=comment.id,
                                )
                            )
            if added:
                await conn.execute(insert(CommentIndex).on_conflict_do_nothing(), added)
            if changed:
                await conn.execute(
                    update(CommentIndex)
                    .where(CommentIndex.comment_id == bindparam("id"))
                    .values(mentions=bindparam("m"), text=bindparam("t")),
                    changed,
                )
            gone = [cid for cid in existing if cid not in current]
            if gone:
                for start in range(0, len(gone), _BATCH):
                    batch = gone[start : start + _BATCH]
                    await conn.execute(
                        delete(CommentIndex).where(CommentIndex.comment_id.in_(batch))
                    )
                if self._notifier is not None:
                    await self._notifier.withdraw(conn, (MENTION, REPLY), gone)
            made = 0
            if found and self._notifier is not None:
                made = await self._notifier.emit(conn, found)
        if made and self._notifier is not None:
            self._notifier.kick()
        return made

    async def forget_pages(self, page_ids: Collection[UUID]) -> None:
        """Pages erased for good: their comments and notifications go."""
        ids = list(page_ids)
        if not ids:
            return
        async with self._engine.begin() as conn:
            if self._notifier is not None:
                await self._notifier.forget_pages(conn, ids)
            await conn.execute(delete(CommentIndex).where(CommentIndex.page_id.in_(ids)))


@dataclass
class CommentProjector:
    """Projects a page's comments shortly after each change of its comments document.

    Bursts are grouped: one read of the document per page and per window of `delay`
    seconds. `readers` gives the accounts that may read a page, or None while the page's
    workspace is not known (the projection waits for the next change).
    """

    service: CommentService
    readers: Callable[[UUID], Awaitable[Collection[str] | None]]
    delay: float = 2.0
    _debouncer: Debouncer[UUID, Any] = field(init=False)

    def __post_init__(self) -> None:
        self._debouncer = Debouncer(self._project, lambda: self.delay)

    def notify(self, page_id: UUID, doc: Any) -> None:
        self._debouncer.put(page_id, doc)

    async def _project(self, page_id: UUID, doc: Any) -> None:
        try:
            threads = read_threads(doc)
            readers = await self.readers(page_id)
            if readers is None:
                return
            await self.service.project(page_id, threads, readers)
        except Exception:
            logger.exception("projecting the comments of page %s failed", page_id)

    async def flush(self) -> None:
        """Waits for the projections under way (tests, shutdown)."""
        await self._debouncer.flush()
