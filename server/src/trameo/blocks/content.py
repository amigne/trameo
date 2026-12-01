"""Lecture et écriture du contenu d'une page (fragment XML Yjs) au format JSON ProseMirror.

Le fragment suit le format de y-prosemirror : un `XmlElement` par nœud, nommé d'après son
type, avec ses attributs ; le texte dans des `XmlText` dont chaque marque est un attribut
de mise en forme `{nom de la marque: attributs}`.
"""

from collections.abc import Iterable, Mapping
from typing import Any

from pycrdt import XmlElement, XmlFragment, XmlText

type Node = Mapping[str, Any]
"""Nœud au format JSON de ProseMirror : type, attrs, content, text, marks."""


def normalize(value: Any) -> Any:
    """Valeur lue dans Yjs, rendue comparable à son équivalent JavaScript.

    yrs relit les nombres en flottants : 1 devient 1.0. On rend leur forme entière à ceux
    qui n'ont pas de partie décimale, comme JSON.stringify.
    """
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, Mapping):
        return {str(k): normalize(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [normalize(v) for v in value]
    return value


def _mark_name(attribute: str) -> str:
    # y-prosemirror suffixe le nom des marques qui peuvent se chevaucher (`comment--a1b2`).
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
    # `__iter__` de pycrdt est annoté `Iterable` au lieu d'`Iterator` : on l'appelle directement.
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
    """Le document de la page, `{"type": "doc", "content": [...]}`."""
    return {"type": "doc", "content": _children(fragment.children)}


def write_fragment(fragment: XmlFragment, doc: Node) -> None:
    """Ajoute au fragment les blocs d'un document JSON (contenu initial, tests)."""
    pending: list[tuple[XmlText, list[Node]]] = []
    for block in doc.get("content", []):
        fragment.children.append(_build(block, pending))
    # Le texte mis en forme ne peut s'écrire qu'une fois l'élément rattaché au document.
    for text, runs in pending:
        for run in runs:
            marks = _compatible(
                {m["type"]: dict(m.get("attrs") or {}) for m in run.get("marks", [])}
            )
            text.insert(len(text), run.get("text", ""), marks or None)


def _compatible(marks: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Marques qu'un même texte peut porter ensemble dans l'éditeur.

    La marque `code` exclut toutes les autres (`excludes: "_"` de TipTap) : un document
    qui les combine est refusé par ProseMirror, et la page passe en lecture seule. Un import
    (code coloré de Notion, `**`gras`**` de Markdown…) peut pourtant les combiner : le code
    reste seul, sauf s'il porte un lien, qui est alors gardé à sa place.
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
