"""Runs automations in the API process (ADR 0038), where the sync hub lives.

Woken when a run is queued, and every 15 seconds for the runs whose wait has ended or
whose lease expired (a restart).
"""

import asyncio
import contextlib
import logging

from trameo.automations import AutomationService

logger = logging.getLogger(__name__)

POLL = 15.0


class AutomationRunner:
    def __init__(self, service: AutomationService, poll: float = POLL) -> None:
        self._service = service
        self._poll = poll
        self._event = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    def wake(self) -> None:
        self._event.set()

    def start(self) -> None:
        if self._task is None:
            self._service.wake = self.wake
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        self._service.wake = None
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _loop(self) -> None:
        while True:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._event.wait(), timeout=self._poll)
            self._event.clear()
            try:
                await self._service.run_due()
            except Exception:
                logger.exception("automations: the runner failed")
