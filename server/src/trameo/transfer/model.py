"""What a source produces: an import plan, without writing anything (ADR 0010).

The API layer then writes it into the workspace: attached files, page content, then a
single update of the tree.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal
from uuid import UUID

from trameo.core.i18n import tr
from trameo.core.planned import (
    Cover,
    PlannedCollection,
    PlannedColumn,
    PlannedRule,  # noqa: F401  (re-exported)
    PlannedValue,
    PlannedView,
)

Kind = Literal["page", "folder", "database", "whiteboard"]


@dataclass(slots=True)
class PlannedItem:
    """A page or a folder to create. `parent_id` None: directly in the import folder.
    Items are placed in the order of the list."""

    id: UUID
    kind: Kind
    title: str
    parent_id: UUID | None = None
    icon: str | None = None
    # Cover image (#15): a planned file or an external https image.
    cover: Cover | None = None
    # Short text under the title (Notion database description).
    description: str = ""
    # Display width of a page: "wide" or "full"; None keeps the default (narrow).
    width: str | None = None
    # A page template (ADR 0017).
    template: bool = False
    created_ms: float | None = None
    # Last change in the source (ADR 0022), kept as the item's "edited" time.
    edited_ms: float | None = None
    tags: list[str] = field(default_factory=list)
    # Other names of the page (#4), from `aliases` in the front matter.
    aliases: list[str] = field(default_factory=list)
    # The day this page is the journal of (#4), from `journal` in the front matter.
    journal: str | None = None
    # Page properties (ADR 0014), matched by name and type against the workspace.
    properties: list[PlannedValue] = field(default_factory=list)
    # Content in ProseMirror JSON format (pages only).
    content: dict[str, Any] | None = None
    # Columns of a database (#17), in order. Its rows are the items whose parent it is;
    # their `properties` go into the database document instead of their root entry.
    columns: list[PlannedColumn] = field(default_factory=list)
    # Views of a database (ADR 0016), in order; none gives the default table.
    views: list[PlannedView] = field(default_factory=list)
    # Elements of a whiteboard (ADR 0029): Excalidraw JSON, written into its document.
    elements: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class PlannedFile:
    """Attachment cited by a page, to upload before writing the pages."""

    id: UUID
    name: str
    media_type: str
    size: int
    read: Callable[[], bytes]


@dataclass(frozen=True, slots=True)
class PlannedSynced:
    """Content of a synced block (ADR 0028), shown by `syncedBlock` nodes of the pages
    with this `syncId`."""

    id: UUID
    # ProseMirror JSON document.
    content: dict[str, Any]


@dataclass(slots=True)
class Plan:
    source: str
    items: list[PlannedItem] = field(default_factory=list)
    files: list[PlannedFile] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    imported_blocks: int = 0
    # Tag name → Trameo color, for tags the import creates (existing tags keep theirs).
    tag_colors: dict[str, str] = field(default_factory=dict)
    # Collections (ADR 0020), written in the root document after the pages.
    collections: list[PlannedCollection] = field(default_factory=list)
    # Contents of synced blocks (ADR 0028).
    synced: list[PlannedSynced] = field(default_factory=list)

    def warn(self, message: str) -> None:
        # A readable report: beyond this, summarize.
        if len(self.warnings) < 500:
            self.warnings.append(message)
        elif len(self.warnings) == 500:
            self.warnings.append(tr("… other warnings not listed."))


@dataclass(frozen=True, slots=True)
class Source:
    id: str
    label: str
    # Accepted archive extensions, for the interface.
    accept: tuple[str, ...]
