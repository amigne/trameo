"""Attached files in the content of pages (ADR 0008).

A convention shared by all modules: a node (or mark) attribute named `fileId` refers to
an attached file. Mirror of `packages/editor/src/files.ts`.
"""

import re
from collections.abc import Mapping
from typing import Any, Final
from uuid import UUID

from trameo.blocks.content import Node

FILE_ATTR: Final = "fileId"
# The folder and default file names of exports stay French: existing archives use them (ADR 0027).
EXPORT_DIR: Final = "fichiers"
# Characters replaced with "-" in the name of an exported file: control characters,
# spaces, and whatever would get in the way of a path or a Markdown link.
_UNSAFE = re.compile(r'[\x00-\x20\x7f\\/:*?"<>|()\[\]#%]')


def file_id(attrs: Mapping[str, Any] | None) -> UUID | None:
    value = (attrs or {}).get(FILE_ATTR)
    if not isinstance(value, str):
        return None
    try:
        parsed = UUID(value)
    except ValueError:
        return None
    return parsed if str(parsed) == value else None


def collect_file_ids(node: Node) -> set[UUID]:
    """Ids of the attached files cited by a node and its descendants."""
    found: set[UUID] = set()
    stack = [node]
    while stack:
        current = stack.pop()
        found_id = file_id(current.get("attrs"))
        if found_id is not None:
            found.add(found_id)
        for mark in current.get("marks") or []:
            mark_id = file_id(mark.get("attrs"))
            if mark_id is not None:
                found.add(mark_id)
        stack.extend(current.get("content") or [])
    return found


def file_names(node: Node) -> dict[UUID, set[str]]:
    """Names under which blocks cite each attached file (`name` attribute)."""
    found: dict[UUID, set[str]] = {}
    stack = [node]
    while stack:
        current = stack.pop()
        attrs = current.get("attrs") or {}
        found_id = file_id(attrs)
        if found_id is not None:
            name = attrs.get("name")
            found.setdefault(found_id, set()).add(name if isinstance(name, str) else "")
        stack.extend(current.get("content") or [])
    return found


def export_path(file: UUID | str, name: str) -> str:
    """Path of an attached file in an export: `fichiers/<8 characters of the id>-<name>`."""
    safe = _UNSAFE.sub("-", name) or "fichier"
    return f"{EXPORT_DIR}/{str(file)[:8]}-{safe}"
