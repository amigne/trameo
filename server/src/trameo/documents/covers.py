"""Page cover (#15), mirror of `packages/workspace/src/covers.ts`.

    pages[id]["cover"] = {"fileId", "name", "position"} | {"url", "position"}
                       | {"gallery", "position"}   (a cover shipped with Trameo, #29)

The file of a cover is a reference like a file in a page (ADR 0008): the root document
of a workspace is read for them, under a key of its own (`cover_ref_key`).
"""

import math
import re
import uuid
from typing import Any
from uuid import UUID

from pycrdt import Doc, Map

from trameo.core.planned import DEFAULT_COVER_POSITION, MAX_COVER_URL, Cover, is_cover_url  # noqa: F401  (re-exported)

COVER = "cover"
# Value of an image icon: `file:<uuid>` (#22, ADR 0015).
ICON_FILE = "file:"
# Name of an image icon in an export: the web client stores icons as square PNGs.
ICON_EXPORT_NAME = "icon.png"
MAX_COVER_NAME = 255
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
# Name of a gallery cover (#29); one this version does not ship is kept, and not shown.
GALLERY_NAME = re.compile(r"^[a-z0-9-]{1,64}$")
# Namespace of the reference keys of covers (one per workspace).
_COVER_REFS = UUID("6d1f5a3c-2b7e-4e0a-9c4d-8f3b2a1e0c5d")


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
    gallery = raw.get("gallery")
    if isinstance(gallery, str) and GALLERY_NAME.match(gallery):
        return Cover(None, None, None, position, gallery)
    return None


def page_cover(doc: Doc[Any], page_id: UUID) -> Cover | None:
    entry = doc.get("pages", type=Map).get(str(page_id))
    return read_cover(entry.get(COVER)) if isinstance(entry, Map) else None


def icon_file_id(icon: object) -> UUID | None:
    """The file of an image icon (`file:<uuid>`, #22), or None."""
    if isinstance(icon, str) and icon.startswith(ICON_FILE) and _UUID.match(icon[5:]):
        return UUID(icon[5:])
    return None


def cover_file_ids(doc: Doc[Any]) -> set[UUID]:
    """Files a root document names: covers, image icons (#22) and values of files
    properties (#24), trash included. Referenced together under the key of the workspace
    (`cover_ref_key`)."""
    from trameo.documents.properties import property_file_ids

    found: set[UUID] = property_file_ids(doc)
    for entry in doc.get("pages", type=Map).values():
        if isinstance(entry, Map):
            cover = read_cover(entry.get(COVER))
            if cover is not None and cover.file_id is not None:
                found.add(cover.file_id)
            icon = icon_file_id(entry.get("icon"))
            if icon is not None:
                found.add(icon)
    return found


def cover_ref_key(workspace_id: UUID) -> UUID:
    """Key under which the cover files of a workspace are referenced (`attachment_refs`)."""
    return uuid.uuid5(_COVER_REFS, str(workspace_id))
