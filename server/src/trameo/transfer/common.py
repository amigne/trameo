"""Helpers shared by the importers (#568): names in natural order, table cells, JSON kept
as an imported block, warnings given once, the registry of attached files."""

import json
import re
import uuid
from collections.abc import Callable
from typing import Any
from uuid import UUID

from trameo.core.i18n import tr
from trameo.transfer.markdown_in import FileTarget, Node, paragraph
from trameo.transfer.model import Plan, PlannedFile, PlannedItem


def natural_key(text: str) -> list[Any]:
    """Sort key of a name: numbers in numeric order ("2" before "10"), case ignored."""
    parts = re.split(r"(\d+)", text)
    # The numbers are every other part; a longer one than any real number is cut.
    return [int(p[:300]) if i % 2 else p.casefold() for i, p in enumerate(parts)]


def folders_then_pages(item: PlannedItem) -> tuple[bool, list[Any]]:
    """Sort key of a level of the tree: folders first, then pages, by name."""
    return item.kind != "folder", natural_key(item.title)


def table_cell(content: list[Node], header: bool = False) -> Node:
    """A table cell holding one paragraph."""
    return {
        "type": "tableHeader" if header else "tableCell",
        "attrs": {"colspan": 1, "rowspan": 1},
        "content": [paragraph(content)],
    }


def pretty_json(value: Any) -> str:
    """JSON as kept in an imported block: indented, characters as they are. Values nested
    so deep that the indentation would outweigh them stay on one line."""
    compact = json.dumps(value, ensure_ascii=False)
    limit = 10 * len(compact) + 1000
    parts: list[str] = []
    for part in json.JSONEncoder(ensure_ascii=False, indent=2).iterencode(value):
        limit -= len(part)
        if limit < 0:
            return compact
        parts.append(part)
    return "".join(parts)


class OnceWarnings:
    """Gives warnings to `emit`, those with a `once` key a single time."""

    def __init__(self, emit: Callable[[str], None]) -> None:
        self._emit = emit
        self._given: set[str] = set()

    def warn(self, message: str, *, once: str | None = None) -> None:
        if once is not None:
            if once in self._given:
                return
            self._given.add(once)
        self._emit(message)


class FileRegistry:
    """The attached files of an import's plan: each added once, by key (a path in the
    archive, a blob of a backup), and those over the size limit left out with a warning."""

    def __init__(self, plan: Plan, max_size: int | None) -> None:
        self.plan = plan
        self.max_size = max_size
        self._known: dict[str, FileTarget | None] = {}

    def known(self, key: str) -> bool:
        return key in self._known

    def get(self, key: str) -> FileTarget | None:
        return self._known.get(key)

    def refuse(self, key: str) -> None:
        """A file that cannot be read: cited again, it is not looked for again."""
        self._known[key] = None

    def add(
        self,
        key: str | None,
        name: str,
        media_type: str,
        size: int,
        read: Callable[[], bytes],
        *,
        label: str | None = None,
        file_id: UUID | None = None,
    ) -> FileTarget | None:
        """The file's target in the plan, or None when it is too large (`label` names it in
        the warning). A key already added gives the same target."""
        if key is not None and key in self._known:
            return self._known[key]
        target: FileTarget | None = None
        if self.max_size is not None and size > self.max_size:
            self.plan.warn(tr("File too large, ignored: {name}", name=label or name))
        else:
            target = FileTarget(file_id or uuid.uuid4(), name, media_type, size)
            self.plan.files.append(PlannedFile(target.id, name, media_type, size, read))
        if key is not None:
            self._known[key] = target
        return target
