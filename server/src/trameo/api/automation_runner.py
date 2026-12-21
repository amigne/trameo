"""Runs automations in the API process (ADR 0044), where the sync hub lives.

Woken when a run is queued, and every 15 seconds for the runs whose wait has ended or
whose lease expired (a restart).
"""

import logging

from trameo.automations import AutomationService
from trameo.core.periodic import PeriodicTask

logger = logging.getLogger(__name__)

POLL = 15.0


class AutomationRunner:
    def __init__(self, service: AutomationService, poll: float = POLL) -> None:
        self._service = service
        self._periodic = PeriodicTask(
            service.run_due,
            poll,
            logger=logger,
            failure="automations: the runner failed",
            wait_first=True,
        )

    def wake(self) -> None:
        self._periodic.wake()

    def start(self) -> None:
        self._service.wake = self.wake
        self._periodic.start()

    async def stop(self) -> None:
        self._service.wake = None
        await self._periodic.stop()
