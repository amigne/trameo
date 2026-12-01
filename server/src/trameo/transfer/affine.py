"""Instantanés AFFiNE (« Exporter › Instantané ») vers blocs de Trameo (ADR 0010).

Un instantané est un zip : un `<titre>-<id>.snapshot.json` par document (format de
BlockSuite, un bloc par « flavour ») et les fichiers dans `assets/<empreinte>.<ext>`.
Bien plus fidèle que l'export Markdown d'AFFiNE, qui perd les pièces jointes.

Reconnus : paragraphes et titres, citations, listes (puces, numérotées, tâches), code,
séparateur, formules, encadrés, images, pièces jointes, tableaux, liens vers d'autres
documents, marque-pages et intégrations (en lien). Les bases de données deviennent un
tableau, les tableaux blancs un bloc importé (JSON) suivi de leurs textes.
"""

import json
import posixpath
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from trameo.transfer.markdown_in import (
    FileTarget,
    Node,
    PageTarget,
    imported,
    media_block,
    paragraph,
    text_node,
)

ORIGIN = "AFFiNE"
SNAPSHOT_SUFFIX = ".snapshot.json"

# Couleurs d'AFFiNE (variables CSS) vers les noms de Trameo.
_COLORS = {
    "red": "red",
    "orange": "orange",
    "yellow": "yellow",
    "green": "green",
    "teal": "green",
    "blue": "blue",
    "purple": "purple",
    "magenta": "pink",
    "pink": "pink",
    "grey": "gray",
    "gray": "gray",
}
_COLOR_VAR = re.compile(r"--affine-(?:text-)?highlight-(?:foreground-)?([a-z]+)")
_CALLOUT_TONES = {
    "red": "danger",
    "orange": "warning",
    "yellow": "warning",
    "green": "success",
    "teal": "success",
    "blue": "info",
    "purple": "important",
    "magenta": "important",
    "grey": "quote",
}
# Langages de Shiki (AFFiNE) vers ceux de Trameo, quand ils diffèrent.
_LANGUAGES = {"shellscript": "bash", "shell": "bash", "plain text": None, "text": None}
_EMBED_URL = re.compile(r"^affine:embed-([a-z-]+)$")


def _color(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    match = _COLOR_VAR.search(value)
    return _COLORS.get(match.group(1)) if match else None


def _delta(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, dict) and isinstance(value.get("delta"), list):
        return [op for op in value["delta"] if isinstance(op, dict)]
    return []


def _plain(value: Any) -> str:
    return "".join(str(op.get("insert", "")) for op in _delta(value))


@dataclass(slots=True)
class Context:
    """Ce que le convertisseur sait de l'archive : documents et fichiers."""

    page: Callable[[str], PageTarget | None]
    file: Callable[[str, str | None, str | None], FileTarget | None]
    warnings: list[str] = field(default_factory=list)
    imported_blocks: int = 0
    _warned: set[str] = field(default_factory=set)

    def warn(self, message: str, *, once: str | None = None) -> None:
        if once is not None:
            if once in self._warned:
                return
            self._warned.add(once)
        self.warnings.append(message)

    def imported(self, fmt: str, source: str, label: str) -> Node:
        self.imported_blocks += 1
        return imported(fmt, source, ORIGIN, label)


class Snapshot:
    """Un document AFFiNE converti en blocs de Trameo."""

    def __init__(self, context: Context) -> None:
        self.c = context

    # Texte -----------------------------------------------------------------------------

    def inline(self, value: Any) -> list[Node]:
        out: list[Node] = []
        for op in _delta(value):
            text = op.get("insert")
            if not isinstance(text, str):
                continue
            attrs = op.get("attributes") or {}
            if not isinstance(attrs, dict):
                attrs = {}
            if isinstance(attrs.get("latex"), str):
                out.append({"type": "mathInline", "attrs": {"latex": attrs["latex"]}})
                continue
            reference = attrs.get("reference")
            if isinstance(reference, dict) and reference.get("pageId"):
                out.append(self.page_ref(str(reference["pageId"]), reference.get("title")))
                continue
            footnote = attrs.get("footnote")
            if isinstance(footnote, dict):
                out.append({"type": "footnote", "attrs": {"note": _footnote(footnote)}})
                continue
            marks: list[Node] = []
            for key, mark in (
                ("bold", "bold"),
                ("italic", "italic"),
                ("underline", "underline"),
                ("strike", "strike"),
                ("code", "code"),
            ):
                if attrs.get(key):
                    marks.append({"type": mark})
            link = attrs.get("link")
            if isinstance(link, str) and link:
                marks.insert(0, {"type": "link", "attrs": {"href": link}})
            color = _color(attrs.get("color"))
            if color:
                marks.append({"type": "textColor", "attrs": {"color": color}})
            background = _color(attrs.get("background"))
            if background:
                marks.append({"type": "highlight", "attrs": {"color": background}})
            for i, part in enumerate(text.split("\n")):
                if i > 0:
                    out.append({"type": "hardBreak"})
                if part:
                    out.append(text_node(part, marks))
        return out

    def page_ref(self, page_id: str, title: Any = None) -> Node:
        target = self.c.page(page_id)
        if target is not None:
            return {
                "type": "pageLink",
                "attrs": {"pageId": str(target.page_id), "title": target.title},
            }
        self.c.warn(f"lien vers un document AFFiNE absent de l'export ({page_id}) : texte conservé")
        label = title if isinstance(title, str) and title else f"document AFFiNE {page_id}"
        return text_node(f"[{label}]", [])

    # Blocs -----------------------------------------------------------------------------

    def document(self, root: dict[str, Any]) -> list[Node]:
        out: list[Node] = []
        boards: list[Node] = []
        for child in root.get("children") or []:
            flavour = child.get("flavour")
            if flavour == "affine:surface":
                # Le tableau blanc vient en premier chez AFFiNE ; ici, après la page.
                boards.extend(self.surface(child))
            elif flavour == "affine:note":
                out.extend(self.blocks(child.get("children") or []))
            else:
                out.extend(self.blocks([child]))
        if boards:
            out.extend([{"type": "horizontalRule"}, *boards])
        return out or [paragraph()]

    def blocks(self, blocks: list[dict[str, Any]]) -> list[Node]:
        out: list[Node] = []
        i = 0
        while i < len(blocks):
            block = blocks[i]
            if block.get("flavour") == "affine:list":
                kind = (block.get("props") or {}).get("type")
                run = [block]
                while (
                    i + len(run) < len(blocks)
                    and blocks[i + len(run)].get("flavour") == "affine:list"
                    and (blocks[i + len(run)].get("props") or {}).get("type") == kind
                ):
                    run.append(blocks[i + len(run)])
                out.append(self.list_block(run))
                i += len(run)
                continue
            out.extend(self.block(block))
            i += 1
        return out

    def block(self, block: dict[str, Any]) -> list[Node]:
        flavour = str(block.get("flavour", ""))
        props = block.get("props") or {}
        children = block.get("children") or []
        if flavour == "affine:paragraph":
            return [*self.paragraph(props), *self.blocks(children)]
        if flavour == "affine:code":
            text = _plain(props.get("text"))
            language = props.get("language")
            language = _LANGUAGES.get(language, language) if isinstance(language, str) else None
            node: Node = {"type": "codeBlock", "attrs": {"language": language}}
            if text:
                node["content"] = [{"type": "text", "text": text}]
            return [node]
        if flavour == "affine:divider":
            return [{"type": "horizontalRule"}]
        if flavour == "affine:latex":
            return [{"type": "mathBlock", "attrs": {"latex": str(props.get("latex") or "")}}]
        if flavour == "affine:image":
            return self.image(props)
        if flavour == "affine:attachment":
            return self.attachment(props)
        if flavour == "affine:table":
            return [self.table(props)]
        if flavour == "affine:callout":
            return [self.callout(props, children)]
        if flavour == "affine:database":
            return self.database(props, children)
        if flavour in ("affine:embed-linked-doc", "affine:embed-synced-doc"):
            return [paragraph([self.page_ref(str(props.get("pageId", "")))])]
        if flavour == "affine:bookmark" or _EMBED_URL.match(flavour):
            url = props.get("url")
            if isinstance(url, str) and url:
                title = props.get("title") if isinstance(props.get("title"), str) else None
                return [
                    paragraph([text_node(title or url, [{"type": "link", "attrs": {"href": url}}])])
                ]
        if flavour == "affine:surface-ref":
            ref = props.get("refFlavour") or "élément"
            return [self.c.imported("json", _json(props), f"Vue du tableau blanc ({ref})")]
        self.c.warn(f"bloc AFFiNE non reconnu ({flavour}) : gardé en JSON", once=flavour)
        return [self.c.imported("json", _json(block), f"Bloc AFFiNE {flavour}")]

    def paragraph(self, props: dict[str, Any]) -> list[Node]:
        kind = props.get("type", "text")
        content = self.inline(props.get("text"))
        align = props.get("textAlign")
        aligned = {"textAlign": align} if align in ("center", "right", "justify") else {}
        if isinstance(kind, str) and re.fullmatch(r"h[1-6]", kind):
            node: Node = {"type": "heading", "attrs": {"level": int(kind[1]), **aligned}}
            if content:
                node["content"] = content
            return [node]
        block = paragraph(content)
        if aligned:
            block["attrs"] = aligned
        if kind == "quote":
            return [{"type": "blockquote", "content": [block]}]
        return [block]

    def list_block(self, items: list[dict[str, Any]]) -> Node:
        props = items[0].get("props") or {}
        kind = props.get("type")

        def body(item: dict[str, Any]) -> list[Node]:
            item_props = item.get("props") or {}
            return [
                paragraph(self.inline(item_props.get("text"))),
                *self.blocks(item.get("children") or []),
            ]

        if kind == "todo":
            return {
                "type": "taskList",
                "content": [
                    {
                        "type": "taskItem",
                        "attrs": {"checked": (i.get("props") or {}).get("checked") is True},
                        "content": body(i),
                    }
                    for i in items
                ],
            }
        list_items = [{"type": "listItem", "content": body(i)} for i in items]
        if kind == "numbered":
            start = props.get("order")
            first = start if isinstance(start, int) and start > 0 else 1
            return {"type": "orderedList", "attrs": {"start": first}, "content": list_items}
        return {"type": "bulletList", "content": list_items}

    def image(self, props: dict[str, Any]) -> list[Node]:
        file = self.c.file(str(props.get("sourceId", "")), None, None)
        if file is None:
            self.c.warn("image absente de l'export : ignorée")
            return []
        node = media_block(file)
        if node["type"] == "image":
            width, height = props.get("width"), props.get("height")
            if isinstance(width, int | float) and isinstance(height, int | float) and width > 0:
                node["attrs"]["naturalWidth"] = int(width)
                node["attrs"]["naturalHeight"] = int(height)
            caption = props.get("caption")
            if isinstance(caption, str) and caption:
                node["content"] = [{"type": "text", "text": caption}]
        return [node]

    def attachment(self, props: dict[str, Any]) -> list[Node]:
        name = props.get("name") if isinstance(props.get("name"), str) else None
        mime = props.get("type") if isinstance(props.get("type"), str) else None
        file = self.c.file(str(props.get("sourceId", "")), name, mime)
        if file is None:
            self.c.warn(f"pièce jointe absente de l'export : {name or '?'}")
            return []
        return [media_block(file)]

    def table(self, props: dict[str, Any]) -> Node:
        rows = sorted((props.get("rows") or {}).values(), key=lambda r: str(r.get("order", "")))
        columns = sorted(
            (props.get("columns") or {}).values(), key=lambda c: str(c.get("order", ""))
        )
        cells = props.get("cells") or {}
        table_rows = []
        for row in rows:
            row_cells = []
            for column in columns:
                cell = cells.get(f"{row.get('rowId')}:{column.get('columnId')}") or {}
                row_cells.append(_cell(self.inline(cell.get("text"))))
            table_rows.append({"type": "tableRow", "content": row_cells or [_cell([])]})
        return {
            "type": "table",
            "content": table_rows or [{"type": "tableRow", "content": [_cell([])]}],
        }

    def callout(self, props: dict[str, Any], children: list[dict[str, Any]]) -> Node:
        color = props.get("backgroundColorName")
        attrs: dict[str, Any] = {
            "tone": _CALLOUT_TONES.get(color, "info") if isinstance(color, str) else "info"
        }
        icon = props.get("icon")
        if isinstance(icon, dict) and isinstance(icon.get("unicode"), str):
            attrs["icon"] = icon["unicode"]
        content = []
        own = self.inline(props.get("text"))
        if own:
            content.append(paragraph(own))
        content.extend(self.blocks(children))
        return {"type": "callout", "attrs": attrs, "content": content or [paragraph()]}

    def database(self, props: dict[str, Any], rows: list[dict[str, Any]]) -> list[Node]:
        """Base de données : un tableau (titre de la ligne, puis une colonne par propriété),
        et sa définition (vues, colonnes) gardée en JSON."""
        columns = [c for c in props.get("columns") or [] if isinstance(c, dict)]
        cells = props.get("cells") or {}
        header = [_cell([text_node("Titre", [])], header=True)]
        header += [_cell([text_node(str(c.get("name", "")), [])], header=True) for c in columns]
        table_rows = [{"type": "tableRow", "content": header}]
        for row in rows:
            row_props = row.get("props") or {}
            values = cells.get(row.get("id")) or {}
            content = [_cell(self.inline(row_props.get("text")))]
            for column in columns:
                value = (values.get(column.get("id")) or {}).get("value")
                content.append(_cell(self._database_value(column, value)))
            table_rows.append({"type": "tableRow", "content": content})
        title = _plain(props.get("title")) or "Base de données"
        self.c.warn(
            "base de données AFFiNE importée en tableau (vues non reprises)", once="database"
        )
        definition = {"columns": columns, "views": props.get("views") or []}
        return [
            {"type": "heading", "attrs": {"level": 3}, "content": [text_node(title, [])]},
            {"type": "table", "content": table_rows},
            self.c.imported("json", _json(definition), f"Définition de la base « {title} »"),
        ]

    def _database_value(self, column: dict[str, Any], value: Any) -> list[Node]:
        kind = column.get("type")
        if value is None:
            return []
        if kind == "date" and isinstance(value, int | float):
            from datetime import UTC, datetime

            return [text_node(datetime.fromtimestamp(value / 1000, UTC).date().isoformat(), [])]
        if kind in ("select", "multi-select"):
            options = {
                o.get("id"): o.get("value") for o in (column.get("data") or {}).get("options", [])
            }
            chosen = value if isinstance(value, list) else [value]
            return [text_node(", ".join(str(options.get(v, v)) for v in chosen), [])]
        if kind == "checkbox":
            return [text_node("☑" if value else "☐", [])]
        if isinstance(value, dict) and "delta" in value:
            return self.inline(value)
        return [text_node(str(value), [])]

    def surface(self, block: dict[str, Any]) -> list[Node]:
        """Tableau blanc (mode Edgeless) : gardé en JSON, suivi de ses textes."""
        elements = (block.get("props") or {}).get("elements") or {}
        if not elements:
            return []
        texts = [
            _plain(e.get("text"))
            for e in elements.values()
            if isinstance(e, dict) and _plain(e.get("text"))
        ]
        nodes = [
            self.c.imported("json", _json(elements), f"Tableau blanc ({len(elements)} éléments)")
        ]
        if texts:
            nodes.append(
                {
                    "type": "bulletList",
                    "content": [
                        {"type": "listItem", "content": [paragraph([text_node(t, [])])]}
                        for t in texts
                    ],
                }
            )
        self.c.warn("tableau blanc AFFiNE gardé en JSON, avec ses textes", once="surface")
        return nodes


def _cell(content: list[Node], header: bool = False) -> Node:
    return {
        "type": "tableHeader" if header else "tableCell",
        "attrs": {"colspan": 1, "rowspan": 1},
        "content": [paragraph(content)],
    }


def _footnote(footnote: dict[str, Any]) -> str:
    reference = footnote.get("reference") or {}
    parts = [str(reference.get(k)) for k in ("title", "url") if reference.get(k)]
    return " — ".join(parts) or str(footnote.get("label", ""))


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2)


def is_snapshot(path: str) -> bool:
    return path.endswith(SNAPSHOT_SUFFIX)


def asset_stem(path: str) -> str:
    return posixpath.splitext(posixpath.basename(path))[0]
