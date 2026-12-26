"""A piece of work repeated in the background of the API process (#565): automation runs,
page and time triggers, watched pages, review reminders, clean-up of synced contents."""

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable

from trameo.core.errors import unexpected


class PeriodicTask:
    """Calls `tick` every `period` seconds once started, the first time after `first_delay`
    (or after a first period, with `wait_first`). `wake` calls it without waiting for the
    period to end. A failure is logged with `failure` and the loop goes on."""

    def __init__(
        self,
        tick: Callable[[], Awaitable[object]],
        period: float,
        *,
        logger: logging.Logger,
        failure: str,
        first_delay: float = 0.0,
        wait_first: bool = False,
    ) -> None:
        self._tick = tick
        self._period = period
        self._logger = logger
        self._failure = failure
        self._first_delay = first_delay
        self._wait_first = wait_first
        self._event = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    def wake(self) -> None:
        self._event.set()

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _wait(self) -> None:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._event.wait(), timeout=self._period)
        self._event.clear()

    async def _loop(self) -> None:
        if self._first_delay:
            await asyncio.sleep(self._first_delay)
        if self._wait_first:
            await self._wait()
        while True:
            try:
                await self._tick()
            except BaseException as exc:
                if not unexpected(exc):
                    raise
                self._logger.exception(self._failure)
            await self._wait()
