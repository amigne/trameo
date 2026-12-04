"""Ce qu'une source produit : un plan d'import, sans rien écrire (ADR 0010).

La couche API l'écrit ensuite dans l'espace : fichiers joints, contenu des pages, puis
une seule mise à jour de l'arbre.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal
from uuid import UUID

from trameo.core.planned import (
    Cover,
    PlannedCollection,
    PlannedColumn,
    PlannedRule,  # noqa: F401  (re-exported)
    PlannedValue,
    PlannedView,
)

Kind = Literal["page", "folder", "database"]


@dataclass(slots=True)
class PlannedItem:
    """Une page ou un dossier à créer. `parent_id` None : directement dans le dossier
    d'import. Les éléments sont rangés dans l'ordre de la liste."""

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
    # Contenu au format JSON ProseMirror (pages seulement).
    content: dict[str, Any] | None = None
    # Columns of a database (#17), in order. Its rows are the items whose parent it is;
    # their `properties` go into the database document instead of their root entry.
    columns: list[PlannedColumn] = field(default_factory=list)
    # Views of a database (ADR 0016), in order; none gives the default table.
    views: list[PlannedView] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class PlannedFile:
    """Pièce jointe citée par une page, à envoyer avant d'écrire les pages."""

    id: UUID
    name: str
    media_type: str
    size: int
    read: Callable[[], bytes]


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

    def warn(self, message: str) -> None:
        # Un rapport lisible : au-delà, on résume.
        if len(self.warnings) < 500:
            self.warnings.append(message)
        elif len(self.warnings) == 500:
            self.warnings.append("… autres avertissements non listés.")


@dataclass(frozen=True, slots=True)
class Source:
    id: str
    label: str
    # Extensions d'archive acceptées, pour l'interface.
    accept: tuple[str, ...]
