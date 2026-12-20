"""Bounds on the disk space members can fill (#290).

- **Free space**: an upload or an import is refused while the disk would keep less than
  `TRAMEO_MIN_FREE_DISK_MB` free, so that the database and the backups never run out.
- **Quota**: with `TRAMEO_STORAGE_QUOTA_MB`, the attached files an account added (in every
  workspace, imports included) may not go past it.
- **Imports**: an account has at most `MAX_IMPORTS` imports receiving, waiting or running.
"""

import shutil
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Final
from uuid import UUID

from fastapi import status

from trameo.api.bootstrap import Services
from trameo.api.errors import ApiError

MAX_IMPORTS: Final = 2


def _free_bytes(folder: Path) -> int:
    """Free space of the disk that holds `folder` (or its nearest existing parent)."""
    for candidate in (folder, *folder.parents):
        if candidate.exists():
            return shutil.disk_usage(candidate).free
    return shutil.disk_usage("/").free


def ensure_free_space(services: Services, folder: Path, incoming: int) -> None:
    """Refuses (507) what would leave less than the free space kept."""
    keep = services.settings.min_free_disk_bytes
    if keep and _free_bytes(folder) - incoming < keep:
        raise ApiError(
            status.HTTP_507_INSUFFICIENT_STORAGE,
            "storage_full",
            "The server is running out of disk space: ask the administrator",
        )


def quota_exceeded(services: Services) -> ApiError:
    """The refusal (413) of what would take an account past its quota of attached files."""
    return ApiError(
        status.HTTP_413_CONTENT_TOO_LARGE,
        "storage_quota_exceeded",
        "Your storage quota is used up: remove files or ask the administrator",
        {"quota_mb": services.settings.storage_quota_mb},
    )


async def ensure_quota(services: Services, user_id: UUID, incoming: int) -> None:
    """Refuses (413) what would take the account past its quota of attached files."""
    quota = services.settings.storage_quota_bytes
    if quota is None:
        return
    used = (await services.files.used_by([user_id]))[user_id]
    if used + incoming > quota or (incoming == 0 and used >= quota):
        raise quota_exceeded(services)


class ImportSlots:
    """Imports an account is sending right now, before their job exists."""

    def __init__(self) -> None:
        self._receiving: dict[UUID, int] = {}

    @asynccontextmanager
    async def hold(self, services: Services, user_id: UUID) -> AsyncIterator[None]:
        """A place for one more import of the account, kept until its job is created (it
        then counts as waiting or running), or refused (429) beyond `MAX_IMPORTS`."""
        receiving = self._receiving.get(user_id, 0)
        # Counted before the query: parallel requests cannot all pass the test.
        self._receiving[user_id] = receiving + 1
        try:
            if receiving + await services.imports.active(user_id) >= MAX_IMPORTS:
                raise ApiError(
                    status.HTTP_429_TOO_MANY_REQUESTS,
                    "too_many_imports",
                    "Wait for your imports in progress to finish",
                    {"max": MAX_IMPORTS},
                    headers={"Retry-After": "30"},
                )
            yield
        finally:
            left = self._receiving.get(user_id, 1) - 1
            if left > 0:
                self._receiving[user_id] = left
            else:
                self._receiving.pop(user_id, None)


import_slots = ImportSlots()
