"""Reading and writing the content of a page (Yjs XML fragment) as ProseMirror JSON.

The fragment follows the y-prosemirror format: one `XmlElement` per node, named after its
type, with its attributes; text in `XmlText` nodes where each mark is a formatting
attribute `{mark name: attributes}`.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from pycrdt import XmlElement, XmlFragment, XmlText

from trameo.core.numbers import storable

type Node = Mapping[str, Any]
"""Node in ProseMirror's JSON format: type, attrs, content, text, marks."""


def normalize(value: Any) -> Any:
    """A value read from Yjs, made comparable to its JavaScript equivalent.

    yrs reads numbers back as floats: 1 becomes 1.0. Those without a fractional part get
    their integer form back, like JSON.stringify.
    """
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, Mapping):
        return {str(k): normalize(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [normalize(v) for v in value]
    return value


def _mark_name(attribute: str) -> str:
    # y-prosemirror suffixes the name of marks that may overlap (`comment--a1b2`).
    return attribute.split("--", 1)[0]


def _text_nodes(text: XmlText) -> list[dict[str, Any]]:
    nodes: list[dict[str, Any]] = []
    for chunk, attributes in text.diff():
        if not isinstance(chunk, str) or chunk == "":
            continue
        node: dict[str, Any] = {"type": "text", "text": chunk}
        marks = []
        for name, attrs in (attributes or {}).items():
            mark: dict[str, Any] = {"type": _mark_name(name)}
            if isinstance(attrs, Mapping) and attrs:
                mark["attrs"] = normalize(attrs)
            marks.append(mark)
        if marks:
            node["marks"] = marks
        nodes.append(node)
    return nodes


# Blocks nested deeper than this are left out of what is read (#556): the editor never
# nests that deep, and every walker of the JSON (index, links, exports) recurses.
MAX_DEPTH = 100


def _element(element: XmlElement, depth: int) -> dict[str, Any]:
    node: dict[str, Any] = {"type": element.tag or ""}
    # pycrdt's `__iter__` is typed `Iterable` instead of `Iterator`: call it directly.
    pairs: Iterable[tuple[str, Any]] = element.attributes.__iter__()
    attrs = {str(k): normalize(v) for k, v in pairs}
    if attrs:
        node["attrs"] = attrs
    content = _children(element.children, depth + 1)
    if content:
        node["content"] = content
    return node


def _children(children: Any, depth: int = 0) -> list[dict[str, Any]]:
    content: list[dict[str, Any]] = []
    if depth >= MAX_DEPTH:
        return content
    for child in children:
        if isinstance(child, XmlElement):
            content.append(_element(child, depth))
        elif isinstance(child, XmlText):
            content.extend(_text_nodes(child))
    return content


def fragment_to_json(fragment: XmlFragment) -> dict[str, Any]:
    """The page's document, `{"type": "doc", "content": [...]}`."""
    return {"type": "doc", "content": _children(fragment.children)}


def write_fragment(fragment: XmlFragment, doc: Node) -> None:
    """Appends the blocks of a JSON document to the fragment (initial content, tests)."""
    insert_nodes(fragment, len(fragment.children), doc.get("content", []))


def insert_nodes(fragment: XmlFragment, index: int, blocks: Sequence[Node]) -> None:
    """Inserts blocks at `index`, their content included."""
    with fragment.doc.transaction():
        _insert(fragment.children, index, blocks)


def _insert(children: Any, index: int, nodes: Sequence[Node]) -> None:
    """Inserts nodes one before the other, from the last one: Yjs walks the list up to the
    place of each, and appending many of them would walk it again every time."""
    runs: list[Node] = []

    def flush() -> None:
        if runs:
            # Formatted text can only be written once the element is attached.
            _write_runs(children.insert(index, XmlText()), runs[::-1])
            runs.clear()

    for node in reversed(nodes):
        if node.get("type") == "text":
            runs.append(node)
            continue
        flush()
        attrs = storable({k: v for k, v in (node.get("attrs") or {}).items() if v is not None})
        attrs = {k: v for k, v in attrs.items() if v is not None}
        element = children.insert(index, XmlElement(node["type"], attrs))
        if content := node.get("content"):
            _insert(element.children, 0, content)
    flush()


def _write_runs(text: XmlText, runs: Sequence[Node]) -> None:
    joined: list[tuple[list[str], dict[str, dict[str, Any]]]] = []
    for run in runs:
        marks = _compatible(
            _safe_links(
                {m["type"]: storable(dict(m.get("attrs") or {})) for m in run.get("marks", [])}
            )
        )
        if joined and joined[-1][1] == marks:
            joined[-1][0].append(run.get("text", ""))
        else:
            joined.append(([run.get("text", "")], marks))
    for parts, marks in reversed(joined):
        if value := "".join(parts):
            text.insert(0, value, marks or None)


# Schemes a link may carry, as the editor opens them (`safeLinkHref`): an import or an
# answer of the assistant never stores `javascript:` and the like (#473).
SAFE_LINK_SCHEMES = frozenset({"http", "https", "mailto", "tel"})
_SCHEME = re.compile(r"([a-z][a-z0-9+.-]*):", re.IGNORECASE)
# Browsers drop these from a URL before reading its scheme (`java\tscript:`).
_IGNORED_IN_URLS = re.compile(r"[\x00-\x20\x7f]")


def safe_href(href: object) -> str | None:
    """`href` if a link may keep it: a relative address (a page of Trameo, an anchor) or
    one of `SAFE_LINK_SCHEMES`; None otherwise."""
    if not isinstance(href, str) or not href.strip():
        return None
    scheme = _SCHEME.match(_IGNORED_IN_URLS.sub("", href))
    if scheme is not None and scheme.group(1).lower() not in SAFE_LINK_SCHEMES:
        return None
    return href


def _safe_links(marks: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    link = marks.get("link")
    if link is None or safe_href(link.get("href")) is not None:
        return marks
    return {name: attrs for name, attrs in marks.items() if name != "link"}


def _compatible(marks: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Marks that the same text may carry together in the editor.

    The `code` mark excludes all others (TipTap's `excludes: "_"`): a document that
    combines them is refused by ProseMirror, and the page turns read-only. An import
    (Notion's colored code, Markdown's `**`bold`**`…) may combine them anyway: the code
    stays alone, unless it carries a link, which is then kept in place.
    """
    if "code" not in marks or len(marks) == 1:
        return marks
    if "link" in marks:
        return {name: attrs for name, attrs in marks.items() if name != "code"}
    return {"code": marks["code"]}
