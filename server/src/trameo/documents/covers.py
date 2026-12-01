"""Page cover (#15), mirror of `packages/workspace/src/covers.ts`.

    pages[id]["cover"] = {"fileId", "name", "position"} | {"url", "position"}

The file of a cover is a reference like a file in a page (ADR 0008): the root document
of a workspace is read for them, under a key of its own (`cover_ref_key`).
"""

import math
import re
import uuid
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from pycrdt import Doc, Map

COVER = "cover"
MAX_COVER_URL = 2000
MAX_COVER_NAME = 255
DEFAULT_COVER_POSITION = 50.0
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
# Namespace of the reference keys of covers (one per workspace).
_COVER_REFS = UUID("6d1f5a3c-2b7e-4e0a-9c4d-8f3b2a1e0c5d")


@dataclass(frozen=True, slots=True)
class Cover:
    file_id: UUID | None
    name: str | None
    url: str | None
    position: float = DEFAULT_COVER_POSITION

    def as_json(self) -> dict[str, Any]:
        if self.file_id is not None:
            return {"fileId": str(self.file_id), "name": self.name or "", "position": self.position}
        return {"url": self.url, "position": self.position}


def is_cover_url(value: object) -> bool:
    if not isinstance(value, str) or len(value) > MAX_COVER_URL:
        return False
    parts = urlsplit(value)
    return parts.scheme == "https" and bool(parts.netloc)


def _position(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        return DEFAULT_COVER_POSITION
    return round(min(100.0, max(0.0, float(value))), 1)


def read_cover(raw: object) -> Cover | None:
    """The cover of a page entry, or None (absent or invalid)."""
    if not isinstance(raw, dict):
        return None
    position = _position(raw.get("position"))
    file_id = raw.get("fileId")
    if isinstance(file_id, str) and _UUID.match(file_id):
        name = raw.get("name")
        return Cover(
            UUID(file_id), name[:MAX_COVER_NAME] if isinstance(name, str) else None, None, position
        )
    url = raw.get("url")
    if is_cover_url(url):
        return Cover(None, None, str(url), position)
    return None


def page_cover(doc: Doc[Any], page_id: UUID) -> Cover | None:
    entry = doc.get("pages", type=Map).get(str(page_id))
    return read_cover(entry.get(COVER)) if isinstance(entry, Map) else None


def cover_file_ids(doc: Doc[Any]) -> set[UUID]:
    """Files used as covers by the pages of a root document (trash included)."""
    found: set[UUID] = set()
    for entry in doc.get("pages", type=Map).values():
        if isinstance(entry, Map):
            cover = read_cover(entry.get(COVER))
            if cover is not None and cover.file_id is not None:
                found.add(cover.file_id)
    return found


def cover_ref_key(workspace_id: UUID) -> UUID:
    """Key under which the cover files of a workspace are referenced (`attachment_refs`)."""
    return uuid.uuid5(_COVER_REFS, str(workspace_id))
