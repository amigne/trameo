"""Registre des convertisseurs de blocs, et chargement des modules installés.

Un module tiers est un paquet Python qui déclare un point d'entrée dans le groupe
`trameo.blocks`, pointant vers un `BlockModule` :

    [project.entry-points."trameo.blocks"]
    progress = "trameo_block_progress:module"

Il suffit d'installer le paquet dans l'environnement du serveur pour qu'il soit chargé.
"""

import logging
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from importlib.metadata import entry_points
from typing import Any, Protocol

from trameo.blocks.content import Node
from trameo.blocks.markdown import MarkdownSerializer

ENTRY_POINT_GROUP = "trameo.blocks"
log = logging.getLogger(__name__)

type Attrs = Mapping[str, Any]


class MarkdownContext(Protocol):
    """Outils de conversion fournis aux blocs (les mêmes existent côté client)."""

    def blocks(self, nodes: list[Node] | None, separator: str = "\n\n") -> str: ...
    def inline(self, node: Node) -> str: ...
    def text(self, node: Node) -> str: ...
    def indent(self, text: str, prefix: str, first: str | None = None) -> str: ...
    def escape(self, text: str) -> str: ...
    def footnote(self, text: str) -> str: ...
    def page_title(self, page_id: str) -> str | None: ...
    def page_aliases(self, page_id: str) -> list[str] | None: ...
    @property
    def root(self) -> Node | None: ...


type Converter = Callable[[Node, MarkdownContext], str]


@dataclass(frozen=True, slots=True)
class BlockConverter:
    type: str
    to_markdown: Converter | None = None
    """Sans conversion, le contenu des enfants est repris tel quel."""
    plain_text: Converter | None = None
    """Sans conversion, le texte des descendants."""


@dataclass(frozen=True, slots=True)
class MarkConverter:
    type: str
    open: Callable[[Attrs], str]
    close: Callable[[Attrs], str]
    raw: bool = False
    """Le texte à l'intérieur n'est pas échappé (code)."""


@dataclass(frozen=True, slots=True)
class BlockModule:
    id: str
    name: str
    blocks: tuple[BlockConverter, ...] = ()
    marks: tuple[MarkConverter, ...] = ()


class DuplicateBlockError(ValueError):
    pass


class BlockRegistry:
    def __init__(self, modules: Iterable[BlockModule]) -> None:
        self.modules = tuple(modules)
        blocks: dict[str, BlockConverter] = {}
        marks: dict[str, MarkConverter] = {}
        owners: dict[str, str] = {}
        ids: set[str] = set()
        for module in self.modules:
            if module.id in ids:
                raise DuplicateBlockError(f"module « {module.id} » chargé deux fois")
            ids.add(module.id)
            for kind, items, target in (
                ("bloc", module.blocks, blocks),
                ("marque", module.marks, marks),
            ):
                for item in items:
                    owner = owners.get(item.type)
                    if owner is not None or item.type in {"doc", "text"}:
                        raise DuplicateBlockError(
                            f"le {kind} « {item.type} » du module « {module.id} » "
                            f"est déjà déclaré par « {owner or 'trameo'} »"
                        )
                    owners[item.type] = module.id
                    target[item.type] = item  # type: ignore[assignment]
        self.blocks: Mapping[str, BlockConverter] = blocks
        self.marks: Mapping[str, MarkConverter] = marks
        self._serializer = MarkdownSerializer(blocks, marks)

    def to_markdown(
        self,
        doc: Node,
        page_title: Callable[[str], str | None] | None = None,
        page_aliases: Callable[[str], list[str] | None] | None = None,
    ) -> str:
        """Page entière en Markdown (même résultat que `registry.toMarkdown` côté client).

        `page_title` donne le titre actuel d'une page, pour les liens entre pages.
        """
        return self._serializer.document(doc, page_title, page_aliases)

    def plain_text(self, doc: Node) -> str:
        return self._serializer.document_text(doc)


def installed_modules() -> list[BlockModule]:
    """Les blocs de base, puis les modules installés, triés par nom de point d'entrée."""
    from trameo.blocks.core import core_module

    modules = [core_module]
    for entry in sorted(entry_points(group=ENTRY_POINT_GROUP), key=lambda e: e.name):
        try:
            module = entry.load()
        except Exception:
            log.exception("module de blocs « %s » impossible à charger", entry.name)
            continue
        if not isinstance(module, BlockModule):
            log.error("le point d'entrée « %s » ne désigne pas un BlockModule", entry.name)
            continue
        modules.append(module)
        log.info("module de blocs chargé : %s (%s)", module.id, module.name)
    return modules
