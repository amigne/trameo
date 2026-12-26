"""Groups bursts of changes into one piece of work per key (#565).

The projections of the documents (tree, comments, links, search, attached files) read a
document again shortly after it changed. While someone types, a document changes many times
a second: each key gets one task, which waits `delay` seconds and then works on the latest
value. A change during the work schedules it again, or that change would wait for the next
one (#282).
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from trameo.core.errors import unexpected

logger = logging.getLogger(__name__)


class Debouncer[K, V]:
    """One `work(key, value)` per key and per window of `delay` seconds, with the latest
    value given; `delay` may be a function, read at each wait. `work` returning True calls
    `then(key)` once the task no longer counts as pending: `then` may wait for `flush`
    without waiting for itself."""

    def __init__(
        self,
        work: Callable[[K, V], Awaitable[bool | None]],
        delay: float | Callable[[], float],
        then: Callable[[K], Awaitable[None]] | None = None,
    ) -> None:
        self._work = work
        self.delay = delay
        self.then = then
        self._values: dict[K, V] = {}
        self._tasks: dict[K, asyncio.Task[None]] = {}

    def put(self, key: K, value: V) -> None:
        """A change: `value` replaces the one waiting for this key."""
        self._values[key] = value
        self._schedule(key)

    def put_if_absent(self, key: K, value: V) -> None:
        """A change, unless a value already waits for this key (it is kept)."""
        self._values.setdefault(key, value)
        self._schedule(key)

    def scheduled(self, key: K) -> bool:
        """Whether work for this key is waiting or under way."""
        return key in self._tasks

    def _schedule(self, key: K) -> None:
        if key not in self._tasks:
            self._tasks[key] = asyncio.create_task(self._run(key))

    async def _run(self, key: K) -> None:
        done = False
        try:
            await asyncio.sleep(self.delay() if callable(self.delay) else self.delay)
            if key in self._values:
                done = bool(await self._work(key, self._values.pop(key)))
        except BaseException as exc:
            if not unexpected(exc):
                raise
            logger.exception("debounced work for %r failed", key)
        finally:
            self._tasks.pop(key, None)
            if key in self._values:
                self._schedule(key)
        if done and self.then is not None:
            try:
                await self.then(key)
            except Exception:
                logger.exception("callback after the work for %r failed", key)

    async def flush(self, others: set[asyncio.Task[Any]] | None = None) -> None:
        """Waits for the work waiting or under way, and for the tasks of `others`, a set
        they leave when done (shutdown, tests)."""
        extra = others if others is not None else set()
        while self._tasks or extra:
            await asyncio.gather(*self._tasks.values(), *extra, return_exceptions=True)
            # A turn for the loop: a done task leaves its set through a callback, and
            # `gather` over done tasks does not yield (#486).
            await asyncio.sleep(0)
