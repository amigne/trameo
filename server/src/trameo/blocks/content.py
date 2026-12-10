"""Reading and writing the content of a page (Yjs XML fragment) as ProseMirror JSON.

The fragment follows the y-prosemirror format: one `XmlElement` per node, named after its
type, with its attributes; text in `XmlText` nodes where each mark is a formatting
attribute `{mark name: attributes}`.
"""

from collections.abc import Iterable, Mapping
from typing import Any

from pycrdt import XmlElement, XmlFragment, XmlText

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


def _element(element: XmlElement) -> dict[str, Any]:
    node: dict[str, Any] = {"type": element.tag or ""}
    # pycrdt's `__iter__` is typed `Iterable` instead of `Iterator`: call it directly.
    pairs: Iterable[tuple[str, Any]] = element.attributes.__iter__()
    attrs = {str(k): normalize(v) for k, v in pairs}
    if attrs:
        node["attrs"] = attrs
    content = _children(element.children)
    if content:
        node["content"] = content
    return node


def _children(children: Any) -> list[dict[str, Any]]:
    content: list[dict[str, Any]] = []
    for child in children:
        if isinstance(child, XmlElement):
            content.append(_element(child))
        elif isinstance(child, XmlText):
            content.extend(_text_nodes(child))
    return content


def fragment_to_json(fragment: XmlFragment) -> dict[str, Any]:
    """The page's document, `{"type": "doc", "content": [...]}`."""
    return {"type": "doc", "content": _children(fragment.children)}


def write_fragment(fragment: XmlFragment, doc: Node) -> None:
    """Appends the blocks of a JSON document to the fragment (initial content, tests)."""
    pending: list[tuple[XmlText, list[Node]]] = []
    for block in doc.get("content", []):
        fragment.children.append(_build(block, pending))
    write_runs(pending)


def build_element(node: Node, pending: list[tuple[XmlText, list[Node]]]) -> XmlElement:
    """An element for a block, to attach to a document; its text goes in `pending`, written
    by `write_runs` once attached."""
    return _build(node, pending)


def write_runs(pending: list[tuple[XmlText, list[Node]]]) -> None:
    # Formatted text can only be written once the element is attached to the document.
    for text, runs in pending:
        for run in runs:
            marks = _compatible(
                {m["type"]: dict(m.get("attrs") or {}) for m in run.get("marks", [])}
            )
            text.insert(len(text), run.get("text", ""), marks or None)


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


def _build(node: Node, pending: list[tuple[XmlText, list[Node]]]) -> XmlElement:
    attrs = {k: v for k, v in (node.get("attrs") or {}).items() if v is not None}
    children: list[XmlElement | XmlText] = []
    runs: list[Node] = []

    def flush() -> None:
        if runs:
            text = XmlText()
            pending.append((text, list(runs)))
            children.append(text)
            runs.clear()

    for child in node.get("content", []):
        if child.get("type") == "text":
            runs.append(child)
        else:
            flush()
            children.append(_build(child, pending))
    flush()
    return XmlElement(node["type"], attrs, children)
