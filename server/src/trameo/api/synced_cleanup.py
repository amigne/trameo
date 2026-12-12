"""Removal of the synced contents no page shows any more (#35, ADR 0028).

The search indexer keeps `synced_orphans` up to date. Once a content has been an orphan
for longer than the grace period (undo, version history and restores of ADR 0012 and 0035
may still bring a place back until then), it is removed: its entry in the root document is
marked `removedAt` (a place restored later says the content was removed), and its document
is erased from the store.

It runs in the API process, which holds the documents being edited (the sync hub): a
worker would write beside them.
"""

import asyncio
import contextlib
import logging
import time
from dataclasses import dataclass, field
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from pycrdt import Doc

from trameo.documents.tree import mark_synced_removed
from trameo.workspaces import root_doc_id

if TYPE_CHECKING:
    from trameo.api.bootstrap import Services

logger = logging.getLogger(__name__)

# One pass an hour, the first a few minutes after the start.
PERIOD = 3600.0
FIRST_DELAY = 300.0


async def remove_orphans(services: Services, grace: timedelta) -> int:
    """Removes the synced contents orphaned for longer than `grace`; returns how many."""
    search = services.search
    for workspace_id in await search.synced_workspaces():
        await search.refresh_orphans(workspace_id)
    removed = 0
    for workspace_id, content_ids in (await search.expired_orphans(grace)).items():
        doc_id = root_doc_id(workspace_id)
        live: Doc[Any] = await services.load_doc(doc_id)
        copy: Doc[Any] = Doc()
        copy.apply_update(live.get_update())
        update = mark_synced_removed(copy, content_ids, time.time() * 1000)
        if update:
            await services.hub.apply_server_update(doc_id, update)
        await services.store.erase([str(content_id) for content_id in content_ids])
        # Once the tree projection has dropped them, they can never be orphans again.
        await services.projector.flush()
        await search.forget_orphans(content_ids)
        removed += len(content_ids)
        logger.info("synced contents removed in %s: %d", workspace_id, len(content_ids))
    return removed


@dataclass(eq=False)
class SyncedCleaner:
    services: Services
    grace: timedelta
    _task: asyncio.Task[None] | None = field(default=None, init=False)

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _loop(self) -> None:
        await asyncio.sleep(FIRST_DELAY)
        while True:
            try:
                await remove_orphans(self.services, self.grace)
            except Exception:
                logger.exception("synced contents clean-up failed")
            await asyncio.sleep(PERIOD)
