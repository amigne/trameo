"""Whiteboard documents (ADR 0029). Mirror of `packages/workspace/src/whiteboard.ts`.

A whiteboard is an item of the tree (`kind: "whiteboard"`) whose document holds

    elements: Map<elementId, Map<field, JSON value>>

one entry per element (the JSON of an Excalidraw element, one field per key). The server
draws nothing: it reads the texts for search and the files the images show (ADR 0008),
and the import writes elements.
"""

from collections.abc import Iterable, Mapping
from typing import Any, Final
from uuid import UUID

from pycrdt import Doc, Map

WHITEBOARD_KIND: Final = "whiteboard"
ELEMENTS: Final = "elements"
MAX_TEXT: Final = 200_000


def _elements(doc: Doc[Any]) -> list[tuple[str, Map[Any]]]:
    found = [(str(k), v) for k, v in doc.get(ELEMENTS, type=Map).items() if isinstance(v, Map)]

    def order(item: tuple[str, Map[Any]]) -> tuple[str, str]:
        index = item[1].get("index")
        return (index if isinstance(index, str) else "", item[0])

    return sorted(found, key=order)


def whiteboard_texts(doc: Doc[Any]) -> list[str]:
    """Texts of a whiteboard, bottom first: frame names, texts of shapes, notes, labels."""
    texts: list[str] = []
    for _, element in _elements(doc):
        kind = element.get("type")
        if kind == "text":
            text = element.get("originalText") or element.get("text")
        elif kind == "frame":
            text = element.get("name")
        else:
            continue
        if isinstance(text, str) and text.strip():
            texts.append(text.strip())
    return texts


def whiteboard_text(doc: Doc[Any]) -> str:
    """The texts of a whiteboard as one plain text, for search."""
    return "\n".join(whiteboard_texts(doc))[:MAX_TEXT]


def whiteboard_file_ids(doc: Doc[Any]) -> set[UUID]:
    """Attached files shown by the images of a whiteboard."""
    found: set[UUID] = set()
    for _, element in _elements(doc):
        value = element.get("fileId")
        if element.get("type") != "image" or not isinstance(value, str):
            continue
        try:
            parsed = UUID(value)
        except ValueError:
            continue
        if str(parsed) == value:
            found.add(parsed)
    return found


def _plain(value: Any) -> Any:
    """JSON for Yjs: integers as floats (pycrdt would write a BigInt, which the drawing
    library cannot use)."""
    if isinstance(value, bool) or value is None or isinstance(value, str | float):
        return value
    if isinstance(value, int):
        return float(value)
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items() if v is not None}
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    return str(value)


def write_whiteboard(doc: Doc[Any], elements: Iterable[Mapping[str, Any]]) -> None:
    """Writes elements (plain JSON with an `id`) into a whiteboard document."""
    target = doc.get(ELEMENTS, type=Map)
    with doc.transaction():
        for element in elements:
            element_id = element.get("id")
            if not isinstance(element_id, str) or not element_id:
                continue
            fields: Map[Any] = Map(
                {
                    key: _plain(value)
                    for key, value in element.items()
                    if key not in ("id", "isDeleted") and value is not None
                }
            )
            target[element_id] = fields
