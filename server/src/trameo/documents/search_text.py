"""Text of the pages to index (ADR 0021), read from their Yjs documents. It lives with
the documents, which own their format; the search module gets these readers injected.

- the **body** of a page: the plain text of its content;
- its **properties**: the values it carries in the root document (ADR 0017) and its tags;
- the **row values** of a database row: the values in the document of its database.

Pure functions, no database: the indexer feeds them documents.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from pycrdt import Doc, Map, XmlFragment

from trameo.blocks import BlockRegistry, Node, fragment_to_json
from trameo.core.attributes import clean_aliases
from trameo.documents.properties import (
    COMPUTED_TYPES,
    ValueReader,
    database_columns,
    page_values,
    readable_value,
)
from trameo.documents.tree import (
    CONTENT,
    PAGES,
    ai_levels,
    effective_parents,
    projected_nodes,
    read_tags,
    read_tree,
)

# tsvector values are limited to 1 MB: a very long page is indexed from its start.
MAX_BODY = 200_000
MAX_PROPS = 20_000


@dataclass(frozen=True, slots=True)
class PageProps:
    props: str
    template: bool


def page_content(doc: Doc[Any]) -> Node:
    """Content of a page (or of a synced block) as ProseMirror JSON."""
    return fragment_to_json(doc.get(CONTENT, type=XmlFragment))


def body_text(doc: Doc[Any] | Node, registry: BlockRegistry) -> str:
    """Plain text of the content of a page (a document, or its content once its synced
    blocks are expanded, ADR 0028)."""
    content = page_content(doc) if isinstance(doc, Doc) else doc
    return registry.plain_text(content)[:MAX_BODY].replace("\0", "")


def _value_text(value: Any) -> str:
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, list | tuple):
        return " ".join(_value_text(v) for v in value)
    if isinstance(value, Mapping):
        return " ".join(_value_text(v) for v in value.values())
    return str(value)


def words_reader(doc: Doc[Any]) -> ValueReader:
    """Reads the properties of the pages of a document whose values give words: not the
    checkboxes, nor what is computed."""
    return ValueReader(
        [
            prop
            for prop in database_columns(doc)
            if prop.type != "checkbox" and prop.type not in COMPUTED_TYPES
        ]
    )


def values_text(
    doc: Doc[Any], page_id: UUID, people: Mapping[str, str], reader: ValueReader
) -> str:
    """Filled property values a document holds for a page, as words (option and people
    names instead of ids). `reader`: the `words_reader` of the document."""
    words = [
        _value_text(readable_value(prop, value, people))
        for prop, value in page_values(doc, page_id, reader=reader)
    ]
    return " ".join(w for w in words if w)[:MAX_PROPS].replace("\0", "")


def page_levels(doc: Doc[Any]) -> dict[UUID, str]:
    """Effective AI level of every item of a workspace root document (#699). An indexed body
    leaves out what the page shows from pages more restricted than itself (#670), so a page
    that shows others must be read again when their level changes."""
    nodes = projected_nodes(doc)
    return ai_levels(nodes, effective_parents(nodes))


def root_props(doc: Doc[Any], people: Mapping[str, str]) -> dict[UUID, PageProps]:
    """Properties and tags of every item of a workspace root document."""
    tags = read_tags(doc)
    names = {tag.id: tag.name for tag in tags.tags}
    entries = doc.get(PAGES, type=Map)
    found: dict[UUID, PageProps] = {}
    reader = words_reader(doc)
    for node in read_tree(doc):
        tag_names = [names[t] for t in tags.resolve(node.tag_ids) if t in names]
        entry = entries.get(str(node.id))
        # Other names and the description of the page (#4) are found like its properties.
        aliases = clean_aliases(entry.get("aliases")) if isinstance(entry, Map) else []
        description = entry.get("description") if isinstance(entry, Map) else None
        words = [
            *aliases,
            description if isinstance(description, str) else "",
            values_text(doc, node.id, people, reader),
            *tag_names,
        ]
        text = " ".join(w for w in words if w).replace("\0", "")
        template = isinstance(entry, Map) and entry.get("template") is True
        found[node.id] = PageProps(text[:MAX_PROPS], template)
    return found


def row_props(doc: Doc[Any], people: Mapping[str, str]) -> dict[UUID, str]:
    """Values of the rows of a database document; empty for an ordinary page."""
    found: dict[UUID, str] = {}
    reader = words_reader(doc)
    for key in doc.get(PAGES, type=Map):
        try:
            row_id = UUID(key)
        except ValueError:
            continue
        found[row_id] = values_text(doc, row_id, people, reader)
    return found
