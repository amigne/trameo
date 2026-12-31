"""Registry of block converters, and loading of the installed modules.

A third-party module is a Python package that declares an entry point in the
`trameo.blocks` group, pointing to a `BlockModule`:

    [project.entry-points."trameo.blocks"]
    progress = "trameo_block_progress:module"

Installing the package in the server's environment is enough for it to be loaded.
"""

import logging
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from typing import Any, Protocol

from trameo.blocks.content import Node
from trameo.blocks.html import HtmlConverter, HtmlSerializer
from trameo.blocks.markdown import MarkdownSerializer
from trameo.blocks.migrations import Step, migrate_tree, migration_problem
from trameo.core.modules import refusal

ENTRY_POINT_GROUP = "trameo.blocks"
log = logging.getLogger(__name__)

type Attrs = Mapping[str, Any]


class MarkdownContext(Protocol):
    """Conversion tools given to blocks (the same exist on the client)."""

    def blocks(self, nodes: list[Node] | None, separator: str = "\n\n") -> str: ...
    def inline(self, node: Node) -> str: ...
    def text(self, node: Node) -> str: ...
    def indent(self, text: str, prefix: str, first: str | None = None) -> str: ...
    def escape(self, text: str) -> str: ...
    def footnote(self, text: str) -> str: ...
    def page_title(self, page_id: str) -> str | None: ...
    def page_aliases(self, page_id: str) -> list[str] | None: ...
    def page_link_target(self, page_id: str, anchor: str | None) -> str | None: ...
    def of_document(self, write: Callable[[Node], str]) -> str: ...
    @property
    def root(self) -> Node | None: ...


type Converter = Callable[[Node, MarkdownContext], str]


@dataclass(frozen=True, slots=True)
class BlockConverter:
    type: str
    to_markdown: Converter | None = None
    """Without a conversion, the children's content is kept as is."""
    plain_text: Converter | None = None
    """Without a conversion, the text of the descendants."""
    version: int = 1
    """Version of the block's shape (#227); a block newer than this is converted as an
    unknown block."""
    migrations: Mapping[int, Step] = field(default_factory=dict)
    """`migrations[n]` gives the attributes of a version n block at version n+1
    (see `migrations.py`)."""
    to_html: HtmlConverter | None = None
    """HTML of the block in the exports (#101, module API 1.1). Without it, its content,
    else its plain text."""
    texts: tuple[str, ...] = ()
    """Attributes holding text to read, translated with the page (#1017, module API 1.1)."""


@dataclass(frozen=True, slots=True)
class MarkConverter:
    type: str
    open: Callable[[Attrs], str]
    close: Callable[[Attrs], str]
    raw: bool = False
    """The text inside is not escaped (code)."""


@dataclass(frozen=True, slots=True)
class BlockModule:
    id: str
    name: str
    blocks: tuple[BlockConverter, ...] = ()
    marks: tuple[MarkConverter, ...] = ()
    # Range of the module API it was written for (`^1.0`, ADR 0048); refused outside it:
    # its blocks then stay in documents as blocks this server does not know.
    api: str = ""


class DuplicateBlockError(ValueError):
    pass


def module_problem(module: BlockModule) -> str | None:
    """Why a module cannot be loaded (a block whose version and migrations disagree)."""
    for block in module.blocks:
        problem = migration_problem(block.version, block.migrations)
        if problem:
            return f"module “{module.id}”: the block “{block.type}” {problem}"
    return None


class BlockRegistry:
    def __init__(self, modules: Iterable[BlockModule]) -> None:
        self.modules = tuple(modules)
        blocks: dict[str, BlockConverter] = {}
        marks: dict[str, MarkConverter] = {}
        owners: dict[str, str] = {}
        ids: set[str] = set()
        for module in self.modules:
            if module.id in ids:
                raise DuplicateBlockError(f"module “{module.id}” loaded twice")
            ids.add(module.id)
            problem = module_problem(module)
            if problem:
                raise DuplicateBlockError(problem)
            for kind, items, target in (
                ("bloc", module.blocks, blocks),
                ("marque", module.marks, marks),
            ):
                for item in items:
                    owner = owners.get(item.type)
                    if owner is not None or item.type in {"doc", "text"}:
                        raise DuplicateBlockError(
                            f"the {kind} “{item.type}” of module “{module.id}” "
                            f"is already declared by “{owner or 'trameo'}”"
                        )
                    owners[item.type] = module.id
                    target[item.type] = item  # type: ignore[assignment]
        self.blocks: Mapping[str, BlockConverter] = blocks
        self.marks: Mapping[str, MarkConverter] = marks
        self._versions = {
            b.type: (b.version, b.migrations) for b in blocks.values() if b.migrations
        }
        self.texts: Mapping[str, tuple[str, ...]] = {
            b.type: b.texts for b in blocks.values() if b.texts
        }
        self._serializer = MarkdownSerializer(blocks, marks)

    def migrate(self, doc: Node) -> Node:
        """The document with its blocks brought to the installed modules' versions
        (#227); never written back."""
        return migrate_tree(doc, self._versions) if self._versions else doc

    def to_markdown(
        self,
        doc: Node,
        page_title: Callable[[str], str | None] | None = None,
        page_aliases: Callable[[str], list[str] | None] | None = None,
        page_target: Callable[[str, str | None], str | None] | None = None,
    ) -> str:
        """Whole page as Markdown (same result as `registry.toMarkdown` on the client).

        `page_title` gives the current title of a page, for links between pages.
        `page_target` gives where such a link goes in an export of files (#12), instead
        of the address of the page in the application (server only).
        """
        return self._serializer.document(self.migrate(doc), page_title, page_aliases, page_target)

    def to_html(
        self,
        doc: Node,
        page_title: Callable[[str], str | None] | None = None,
        page_aliases: Callable[[str], list[str] | None] | None = None,
        page_href: Callable[[str, str | None], str | None] | None = None,
    ) -> str:
        """The content of a page as HTML, for the exports (server only, ADR 0064)."""
        page = HtmlSerializer(
            self.blocks,
            self.marks,
            page_title=page_title,
            page_aliases=page_aliases,
            page_href=page_href,
        )
        return page.document(self.migrate(doc))

    def plain_text(self, doc: Node) -> str:
        return self._serializer.document_text(self.migrate(doc))


def installed_modules() -> list[BlockModule]:
    """The core blocks, then the installed modules, sorted by entry point name."""
    from trameo.blocks.core import core_module

    modules = [core_module]
    for entry in sorted(entry_points(group=ENTRY_POINT_GROUP), key=lambda e: e.name):
        try:
            module = entry.load()
        except Exception:
            log.exception("block module “%s” could not be loaded", entry.name)
            continue
        if not isinstance(module, BlockModule):
            log.error("entry point “%s” does not refer to a BlockModule", entry.name)
            continue
        refused = refusal(module.id, module.api) or module_problem(module)
        if refused:
            log.error("block module refused: %s", refused)
            continue
        modules.append(module)
        log.info("block module loaded: %s (%s)", module.id, module.name)
    return modules
