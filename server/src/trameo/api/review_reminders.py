"""Reminders of reviews due (#113): once a page's review day has come, its reviewer is
told, once per review day (a review moves the day, which reminds again when it comes)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING

from trameo.core.notify import Event
from trameo.notifications import REVIEW_DUE

if TYPE_CHECKING:
    from trameo.api.bootstrap import Services

logger = logging.getLogger(__name__)

POLL = 15 * 60.0


def _utc_today() -> date:
    return datetime.now(UTC).date()


class ReviewReminders:
    def __init__(
        self, services: Services, poll: float = POLL, today: Callable[[], date] = _utc_today
    ) -> None:
        self.services = services
        self._poll = poll
        self._today = today
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _loop(self) -> None:
        while True:
            try:
                await self.remind()
            except Exception:
                logger.exception("reviews: the reminders failed")
            await asyncio.sleep(self._poll)

    async def remind(self) -> int:
        """Tells the reviewers of the pages due; returns how many were told this time."""
        due = await self.services.documents.reviews_due(self._today())
        events = [
            Event(
                REVIEW_DUE,
                [page.review_owner],
                page_id=page.id,
                payload={"due": page.review_at.isoformat()},
                dedup_key=f"{page.id}:{page.review_at.isoformat()}",
            )
            for page in due
            if page.review_owner is not None and page.review_at is not None
        ]
        return await self.services.notifications.notify(events) if events else 0
