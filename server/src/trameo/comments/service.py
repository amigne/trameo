"""Public service of the comments module (ADR 0031): the projection of the comments
documents, and the notifications it gives."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Final
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncEngine

from trameo.comments.document import (
    MAX_TEXT_CHARS,
    Comment,
    Thread,
    mentioned,
    plain_text,
    read_threads,
)
from trameo.comments.models import CommentIndex, Notification

logger = logging.getLogger(__name__)

MENTION: Final = "mention"
REPLY: Final = "reply"
# A comment older than this when first projected notifies nobody: an index rebuilt from
# old documents (a restore, a new server) does not flood the accounts.
FRESH: Final = timedelta(days=7)


@dataclass(frozen=True, slots=True)
class NotificationInfo:
    id: int
    kind: str
    # None for a notification about no page (`ai_key_order`, ADR 0032).
    page_id: UUID | None
    thread_id: str | None
    comment_id: str | None
    actor_id: str | None
    text: str
    created_at: datetime
    read_at: datetime | None


def _time(ms: float) -> datetime:
    return datetime.fromtimestamp(ms / 1000, tz=UTC)


def _account(value: str) -> UUID | None:
    try:
        return UUID(value)
    except ValueError:
        return None


def _before(other: Comment, comment: Comment) -> bool:
    return (other.created_at_ms, other.id) < (comment.created_at_ms, comment.id)


def _participants(thread: Thread, comment: Comment) -> set[str]:
    """Who is in a thread when `comment` is written: its creator and earlier authors."""
    return {thread.created_by} | {c.author for c in thread.comments if _before(c, comment)}


class CommentService:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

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
        found: list[dict[str, Any]] = []
        async with self._engine.begin() as conn:
            rows = await conn.execute(
                select(CommentIndex.comment_id, CommentIndex.mentions, CommentIndex.text).where(
                    CommentIndex.page_id == page_id
                )
            )
            existing = {row.comment_id: row for row in rows}
            current: set[str] = set()
            for thread in threads:
                for comment in thread.comments:
                    current.add(comment.id)
                    mentions = sorted(mentioned(comment.body))
                    text = plain_text(comment.body)[:MAX_TEXT_CHARS]
                    old = existing.get(comment.id)
                    fresh = now - _time(comment.created_at_ms) <= FRESH
                    named: set[str] = set(mentions)
                    if old is None:
                        await conn.execute(
                            insert(CommentIndex)
                            .values(
                                comment_id=comment.id,
                                page_id=page_id,
                                thread_id=thread.id,
                                author_id=comment.author,
                                mentions=mentions,
                                text=text,
                                created_at=_time(comment.created_at_ms),
                            )
                            .on_conflict_do_nothing()
                        )
                        replied = _participants(thread, comment) - named
                    else:
                        if list(old.mentions) != mentions or old.text != text:
                            await conn.execute(
                                update(CommentIndex)
                                .where(CommentIndex.comment_id == comment.id)
                                .values(mentions=mentions, text=text)
                            )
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
                                {
                                    "user_id": user_id,
                                    "kind": kind,
                                    "page_id": page_id,
                                    "thread_id": thread.id,
                                    "comment_id": comment.id,
                                    "actor_id": comment.author,
                                }
                            )
            gone = [cid for cid in existing if cid not in current]
            if gone:
                await conn.execute(delete(CommentIndex).where(CommentIndex.comment_id.in_(gone)))
                await conn.execute(delete(Notification).where(Notification.comment_id.in_(gone)))
            made = 0
            if found:
                # The users table is checked: an account may have been deleted meanwhile.
                result = await conn.execute(
                    insert(Notification)
                    .values(found)
                    .on_conflict_do_nothing()
                    .returning(Notification.id)
                )
                made = len(result.all())
        return made

    async def forget_pages(self, page_ids: Collection[UUID]) -> None:
        """Pages erased for good: their comments and notifications go."""
        ids = list(page_ids)
        if not ids:
            return
        async with self._engine.begin() as conn:
            await conn.execute(delete(Notification).where(Notification.page_id.in_(ids)))
            await conn.execute(delete(CommentIndex).where(CommentIndex.page_id.in_(ids)))

    async def notifications(self, user_id: UUID, limit: int = 100) -> list[NotificationInfo]:
        """The latest notifications of an account, the most recent first."""
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(
                    Notification.id,
                    Notification.kind,
                    Notification.page_id,
                    Notification.thread_id,
                    Notification.comment_id,
                    Notification.actor_id,
                    func.coalesce(CommentIndex.text, "").label("text"),
                    Notification.created_at,
                    Notification.read_at,
                )
                .outerjoin(CommentIndex, CommentIndex.comment_id == Notification.comment_id)
                .where(Notification.user_id == user_id)
                .order_by(Notification.created_at.desc(), Notification.id.desc())
                .limit(limit)
            )
            return [NotificationInfo(**row._asdict()) for row in rows]

    async def notify(self, user_ids: Collection[UUID], kind: str, actor_id: UUID | None) -> None:
        """A notification about no page, to each of these accounts (ADR 0032)."""
        if not user_ids:
            return
        async with self._engine.begin() as conn:
            await conn.execute(
                insert(Notification),
                [
                    {
                        "user_id": user_id,
                        "kind": kind,
                        "actor_id": str(actor_id) if actor_id is not None else None,
                    }
                    for user_id in user_ids
                ],
            )

    async def mark_read(self, user_id: UUID, ids: Collection[int] | None = None) -> int:
        """Marks notifications read: those given, or all of them."""
        stmt = update(Notification).where(
            Notification.user_id == user_id, Notification.read_at.is_(None)
        )
        if ids is not None:
            stmt = stmt.where(Notification.id.in_(list(ids)))
        async with self._engine.begin() as conn:
            result = await conn.execute(stmt.values(read_at=func.now()))
            return int(result.rowcount)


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
    _pending: dict[UUID, Any] = field(default_factory=dict)
    _tasks: dict[UUID, asyncio.Task[None]] = field(default_factory=dict)

    def notify(self, page_id: UUID, doc: Any) -> None:
        self._pending[page_id] = doc
        if page_id not in self._tasks:
            self._tasks[page_id] = asyncio.create_task(self._run(page_id))

    async def _run(self, page_id: UUID) -> None:
        try:
            await asyncio.sleep(self.delay)
            doc = self._pending.pop(page_id, None)
            if doc is None:
                return
            threads = read_threads(doc)
            readers = await self.readers(page_id)
            if readers is None:
                return
            await self.service.project(page_id, threads, readers)
        except Exception:
            logger.exception("projecting the comments of page %s failed", page_id)
        finally:
            self._tasks.pop(page_id, None)
            if page_id in self._pending:
                self._tasks[page_id] = asyncio.create_task(self._run(page_id))

    async def flush(self) -> None:
        """Waits for the projections under way (tests, shutdown)."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks.values()), return_exceptions=True)
