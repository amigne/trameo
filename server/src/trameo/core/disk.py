"""The free disk space kept for the database and the backups (#290), checked while content
is written: what an archive holds, or a body sent without its size, is only known then."""

import shutil
from pathlib import Path
from typing import Final

from trameo.core.errors import UserError

# Written between two looks at the disk.
_STEP: Final = 8 * 1024 * 1024
_reserve = 0


class DiskFull(UserError):
    """Writing more would leave less than the free space kept."""

    code = "storage_full"


def keep_free(size: int) -> None:
    """Sets the free space kept by this process (`TRAMEO_MIN_FREE_DISK_MB`)."""
    global _reserve
    _reserve = size


def free_bytes(folder: Path) -> int:
    """Free space of the disk that holds `folder` (or its nearest existing parent)."""
    for candidate in (folder, *folder.parents):
        if candidate.exists():
            return shutil.disk_usage(candidate).free
    return shutil.disk_usage("/").free


class Room:
    """The room left for what is being written in a folder."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder
        self._written = _STEP

    def take(self, size: int) -> None:
        """To be called before writing `size` bytes. Raises `DiskFull`."""
        self._written += size
        if _reserve and self._written >= _STEP:
            self._written = 0
            if free_bytes(self._folder) - size < _reserve:
                raise DiskFull("The server is running out of disk space: ask the administrator")


__all__ = ["DiskFull", "Room", "free_bytes", "keep_free"]
