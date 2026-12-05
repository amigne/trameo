"""AFFiNE snapshots ("Export › Snapshot") to Trameo blocks (ADR 0010).

A snapshot is a zip: one `<title>-<id>.snapshot.json` per document (BlockSuite format,
one block per "flavour") and the files in `assets/<digest>.<ext>`. Much more faithful
than AFFiNE's Markdown export, which loses attachments.

Recognized: paragraphs and headings, quotes, lists (bulleted, numbered, tasks), code,
dividers, formulas, callouts, images, attachments, tables, links to other documents,
bookmarks and embeds (as links). Databases become a table, whiteboards an imported
block (JSON) followed by their texts.
"""

import json
import posixpath
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from trameo.core.i18n import tr
from trameo.core.planned import (
    PlannedColumn,
    PlannedFilter,
    PlannedPerson,
    PlannedValue,
    PlannedView,
)
from trameo.transfer.affine_surface import SurfaceConverter
from trameo.transfer.markdown_in import (
    FileTarget,
    Node,
    Options,
    PageTarget,
    convert,
    imported,
    media_block,
    paragraph,
    text_node,
)
from trameo.transfer.model import PlannedItem

ORIGIN = "AFFiNE"
SNAPSHOT_SUFFIX = ".snapshot.json"

# AFFiNE colors (CSS variables) to Trameo names.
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
# Shiki languages (AFFiNE) to Trameo's, when they differ.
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
class DatabaseRow:
    """A row of an AFFiNE database, to become a page of a Trameo database (ADR 0016)."""

    title: str
    created_ms: float | None
    values: list[PlannedValue]
    content: list[Node]


@dataclass(slots=True)
class Database:
    title: str
    columns: list[PlannedColumn]
    views: list[PlannedView]
    rows: list[DatabaseRow]


@dataclass(slots=True)
class Context:
    """What the converter knows about the archive: documents and files."""

    page: Callable[[str], PageTarget | None]
    file: Callable[[str, str | None, str | None], FileTarget | None]
    # Plans a Trameo database under the page being converted and returns its id; None
    # keeps AFFiNE databases as tables.
    database: Callable[[Database], UUID] | None = None
    # Plans a Trameo whiteboard (ADR 0029) under the page being converted, with these
    # elements, and returns its id; None keeps AFFiNE whiteboards as JSON with their texts.
    whiteboard: Callable[[list[dict[str, Any]]], UUID] | None = None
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
    """An AFFiNE document converted into Trameo blocks."""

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
        self.c.warn(tr("Link to an AFFiNE document not imported ({id}): text kept", id=page_id))
        label = title if isinstance(title, str) and title else f"document AFFiNE {page_id}"
        return text_node(f"[{label}]", [])

    # Blocs -----------------------------------------------------------------------------

    def document(self, root: dict[str, Any]) -> list[Node]:
        children = root.get("children") or []
        if self.c.whiteboard is not None:
            board = self.whiteboard(children)
            if board is not None:
                return board
        out: list[Node] = []
        boards: list[Node] = []
        for child in children:
            flavour = child.get("flavour")
            if flavour == "affine:surface":
                # The whiteboard comes first in AFFiNE; here, after the page.
                boards.extend(self.surface(child))
            elif flavour == "affine:note":
                out.extend(self.blocks(child.get("children") or []))
            else:
                out.extend(self.blocks([child]))
        if boards:
            out.extend([{"type": "horizontalRule"}, *boards])
        return out or [paragraph()]

    def whiteboard(self, children: list[dict[str, Any]]) -> list[Node] | None:
        """A document with a whiteboard (ADR 0029): the notes shown in the page stay its
        content; the canvas (elements, blocks placed on it, notes shown there) becomes a
        Trameo whiteboard under the page, shown at the end of it. None when the canvas is
        empty."""
        plan_board = self.c.whiteboard
        if plan_board is None:
            return None
        surfaces = [c for c in children if c.get("flavour") == "affine:surface"]
        elements: dict[str, Any] = {}
        placed: list[dict[str, Any]] = []
        for surface in surfaces:
            found = (surface.get("props") or {}).get("elements") or {}
            if isinstance(found, dict) and found.get("type") == "$blocksuite:internal:native$":
                found = found.get("value") or {}
            if isinstance(found, dict):
                elements.update(found)
            placed.extend(surface.get("children") or [])
        if not elements and not placed:
            return None
        converter = SurfaceConverter(
            self.c.file, self.c.page, lambda message, once: self.c.warn(message, once=once)
        )
        converter.elements(elements)
        for block in placed:
            converter.placed(block, note_text)
        out: list[Node] = []
        for child in children:
            flavour = child.get("flavour")
            if flavour == "affine:surface":
                continue
            if flavour != "affine:note":
                out.extend(self.blocks([child]))
                continue
            mode = (child.get("props") or {}).get("displayMode")
            if mode != "doc":
                converter.note(child, note_text(child.get("children") or []))
            if mode != "edgeless":
                out.extend(self.blocks(child.get("children") or []))
        board_id = plan_board(converter.result())
        out.append({"type": "whiteboardView", "attrs": {"whiteboardId": str(board_id)}})
        return out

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
        if flavour == "affine:embed-ai-chat":
            return self.ai_chat(props)
        if flavour == "affine:surface-ref":
            ref = props.get("refFlavour") or tr("element")
            return [self.c.imported("json", _json(props), tr("Whiteboard view ({ref})", ref=ref))]
        self.c.warn(tr("Unknown AFFiNE block ({kind}): kept as JSON", kind=flavour), once=flavour)
        return [self.c.imported("json", _json(block), tr("AFFiNE block {kind}", kind=flavour))]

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
            self.c.warn(tr("Image missing from the export: ignored"))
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
            self.c.warn(tr("Attachment missing from the export: {name}", name=name or "?"))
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
        """An AFFiNE database: a Trameo database (ADR 0016) shown in the page when the
        planner can create one, else a table followed by its definition in JSON."""
        columns = [c for c in props.get("columns") or [] if isinstance(c, dict)]
        cells = props.get("cells") or {}
        title = _plain(props.get("title")).strip()
        if self.c.database is not None:
            database = self._planned_database(title, columns, cells, props, rows)
            database_id = self.c.database(database)
            return [{"type": "databaseView", "attrs": {"databaseId": str(database_id)}}]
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
        title = title or tr("Database")
        self.c.warn(tr("AFFiNE database imported as a table (views not kept)"), once="database")
        definition = {"columns": columns, "views": props.get("views") or []}
        return [
            {"type": "heading", "attrs": {"level": 3}, "content": [text_node(title, [])]},
            {"type": "table", "content": table_rows},
            self.c.imported(
                "json", _json(definition), tr("Definition of the database “{title}”", title=title)
            ),
        ]

    def _planned_database(
        self,
        title: str,
        columns: list[dict[str, Any]],
        cells: dict[str, Any],
        props: dict[str, Any],
        rows: list[dict[str, Any]],
    ) -> Database:
        planned: dict[str, PlannedColumn] = {}
        used: set[str] = set()
        for column in columns:
            kind = str(column.get("type", ""))
            name = str(column.get("name") or "").strip() or tr("Unnamed")
            if kind == "title":
                continue
            target = _COLUMN_TYPES.get(kind)
            if target is None:
                self.c.warn(
                    tr(
                        "AFFiNE column “{name}” ({kind}) not kept: no equivalent",
                        name=name,
                        kind=kind,
                    ),
                    once=f"column:{kind}:{name}",
                )
                continue
            unique, n = name, 2
            while unique.casefold() in used:
                unique, n = f"{name} ({n})", n + 1
            used.add(unique.casefold())
            planned[str(column.get("id"))] = PlannedColumn(
                unique,
                target,
                tuple(_options(column).values()) if target in ("select", "multiSelect") else (),
                number_format="percent" if kind == "progress" else "plain",
            )
        names = {cid: c.name for cid, c in planned.items()} | {"title": "title"}
        refs = {
            str(c.get("id")): _Ref(planned[str(c.get("id"))], c)
            for c in columns
            if str(c.get("id")) in planned
        }
        for column in columns:
            if column.get("type") == "title":
                refs[str(column.get("id"))] = _Ref(PlannedColumn("title", "text"), column)
        out_rows = []
        for row in rows:
            row_props = row.get("props") or {}
            values: list[PlannedValue] = []
            row_cells = cells.get(str(row.get("id"))) or {}
            for column in columns:
                found = planned.get(str(column.get("id")))
                if found is None:
                    continue
                cell = row_cells.get(column.get("id")) or {}
                value = self._column_value(column, found, cell.get("value"), row_props)
                if value is not None:
                    values.append(value)
            text = row_props.get("text")
            content = self.blocks(row.get("children") or [])
            if any(
                isinstance((op.get("attributes") or {}).get("reference"), dict)
                for op in _delta(text)
            ):
                # A row naming a document: its link opens the row page.
                content.insert(0, paragraph(self.inline(text)))
            created = row_props.get("meta:createdAt")
            out_rows.append(
                DatabaseRow(
                    title=self._row_title(text) or tr("Untitled"),
                    created_ms=float(created) if isinstance(created, int | float) else None,
                    values=values,
                    content=content or [paragraph()],
                )
            )
        views = [v for v in (self._view(v, names, refs) for v in props.get("views") or []) if v]
        return Database(title or tr("Database"), list(planned.values()), views, out_rows)

    def _row_title(self, text: Any) -> str:
        parts = []
        for op in _delta(text):
            reference = (op.get("attributes") or {}).get("reference")
            if isinstance(reference, dict) and reference.get("pageId"):
                target = self.c.page(str(reference["pageId"]))
                parts.append(target.title if target is not None else "")
            elif isinstance(op.get("insert"), str):
                parts.append(op["insert"])
        return " ".join("".join(parts).split())[:500]

    def _column_value(
        self, column: dict[str, Any], planned: PlannedColumn, value: Any, row: dict[str, Any]
    ) -> PlannedValue | None:
        kind = column.get("type")
        name, target = planned.name, planned.type
        if kind == "created-time":
            value = row.get("meta:createdAt")
        if value is None or value == "" or value == []:
            return None
        if target == "text":
            text = _plain(value) if isinstance(value, dict) else str(value)
            return PlannedValue(name, "text", text.strip()) if text.strip() else None
        if target == "number":
            if not isinstance(value, int | float) or isinstance(value, bool):
                return None
            return PlannedValue(name, "number", value / 100 if kind == "progress" else value)
        if target == "checkbox":
            return PlannedValue(name, "checkbox", value is True)
        if target == "date":
            day = affine_day(value)
            return PlannedValue(name, "date", {"start": day}) if day else None
        if target == "url":
            return PlannedValue(name, "url", value) if isinstance(value, str) else None
        if target == "files":
            return self._files_value(name, kind, value)
        if target == "person":
            ids = [v for v in value if isinstance(v, str)] if isinstance(value, list) else []
            people = [PlannedPerson(source_id=f"AFFiNE {v}") for v in ids]
            return PlannedValue(name, "person", people) if people else None
        options = _options(column)
        chosen = value if isinstance(value, list) else [value]
        picked = [options[v][0] for v in chosen if isinstance(v, str) and v in options]
        colors = {n: c for n, c in options.values() if c}
        if not picked:
            return None
        if target == "select":
            return PlannedValue(name, "select", picked[0], colors)
        return PlannedValue(name, "multiSelect", picked, colors)

    def _files_value(self, name: str, kind: Any, value: Any) -> PlannedValue | None:
        """An image cell holds a blob key; an attachment cell, a map of
        `{id, name, mime, order}` keyed by blob key. The blobs come with the import."""
        entries: list[tuple[str, str | None, str | None]] = []
        if kind == "image" and isinstance(value, str) and value:
            entries.append((value, None, None))
        elif isinstance(value, dict):
            found = [v for v in value.values() if isinstance(v, dict) and v.get("id")]
            found.sort(key=lambda v: str(v.get("order") or ""))
            for v in found:
                label, mime = v.get("name"), v.get("mime")
                entries.append(
                    (
                        str(v["id"]),
                        str(label) if isinstance(label, str) and label else None,
                        str(mime) if isinstance(mime, str) and mime else None,
                    )
                )
        items = []
        for key, label, mime in entries:
            target = self.c.file(key, label, mime)
            if target is None:
                self.c.warn(
                    tr("File not found in the column “{name}”", name=name), once=f"files:{name}"
                )
                continue
            items.append({"fileId": str(target.id), "name": target.name, "type": target.media_type})
        return PlannedValue(name, "files", items) if items else None

    def _view(self, view: Any, names: dict[str, str], refs: dict[str, _Ref]) -> PlannedView | None:
        if not isinstance(view, dict):
            return None
        mode = view.get("mode")
        kind = {"table": "table", "kanban": "board", "calendar": "calendar"}.get(str(mode))
        if kind is None:
            self.c.warn(tr("AFFiNE view “{mode}” kept as a table", mode=mode), once=f"view:{mode}")
            kind = "table"
        label = str(view.get("name") or "").strip() or "Vue"
        filters = _Filters(
            refs,
            lambda message: self.c.warn(
                tr("View “{name}”: {warning}", name=label, warning=message)
            ),
        )
        if isinstance(view.get("filter"), dict):
            filters.group(view["filter"])
        sort: dict[str, Any] = view["sort"] if isinstance(view.get("sort"), dict) else {}
        sorts: list[tuple[str, str]] = []
        for by in sort.get("sortBy") or []:
            ref = (by.get("ref") or {}) if isinstance(by, dict) else {}
            found = refs.get(str(ref.get("name")))
            if found is not None:
                sorts.append((found.column.name, "desc" if by.get("desc") is True else "asc"))
        if sort.get("manuallySort") and not sorts:
            self.c.warn(tr("View “{name}”: manual order of the rows not kept", name=label))
        hidden: list[str] = []
        widths: list[tuple[str, int]] = []
        for column in view.get("columns") or []:
            if not isinstance(column, dict) or column.get("id") not in names:
                continue
            name = names[column["id"]]
            if column.get("hide") is True:
                hidden.append(name)
            width = column.get("width")
            if isinstance(width, int | float) and not isinstance(width, bool) and width > 0:
                widths.append((name, int(width)))
        group = (view.get("groupBy") or {}) if isinstance(view.get("groupBy"), dict) else {}
        date = (view.get("date") or {}) if isinstance(view.get("date"), dict) else {}
        return PlannedView(
            name=label,
            type=kind,
            hidden=tuple(hidden),
            group=names.get(str(group.get("columnId"))) if kind == "board" else None,
            date=names.get(str(date.get("startColumnId"))) if kind == "calendar" else None,
            widths=tuple(widths),
            sorts=tuple(sorts),
            filters=tuple(filters.out),
        )

    def _database_value(self, column: dict[str, Any], value: Any) -> list[Node]:
        kind = column.get("type")
        if value is None:
            return []
        if kind == "date":
            day = affine_day(value)
            return [text_node(day, [])] if day else []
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

    def ai_chat(self, props: dict[str, Any]) -> list[Node]:
        """An AFFiNE AI chat: the conversation, each message under its author."""
        try:
            messages = json.loads(props.get("messages") or "[]")
        except TypeError, ValueError:
            messages = None
        if not isinstance(messages, list):
            return [self.c.imported("json", _json(props), tr("AFFiNE AI chat"))]
        content: list[Node] = []
        for message in messages:
            if not isinstance(message, dict) or not isinstance(message.get("content"), str):
                continue
            role = message.get("role")
            who = "Assistant" if role == "assistant" else str(message.get("userName") or "Vous")
            when = message.get("createdAt")
            label = f"{who} — {when[:16].replace('T', ' ')}" if isinstance(when, str) else who
            content.append(paragraph([text_node(label, [{"type": "bold"}])]))
            outcome = convert(message["content"], _NoLinks(), Options(origin=ORIGIN))
            content.extend(outcome.doc.get("content") or [])
            self.c.imported_blocks += outcome.imported_blocks
        if not content:
            return []
        title = paragraph([text_node("Discussion IA", [{"type": "bold"}])])
        return [
            {
                "type": "callout",
                "attrs": {"tone": "info", "icon": "🤖"},
                "content": [title, *content],
            }
        ]

    def surface(self, block: dict[str, Any]) -> list[Node]:
        """Whiteboard (Edgeless mode): kept as JSON, followed by its texts."""
        elements = (block.get("props") or {}).get("elements") or {}
        # Backups keep BlockSuite's wrapper: {"type": "$blocksuite:internal:native$", "value"}.
        if isinstance(elements, dict) and elements.get("type") == "$blocksuite:internal:native$":
            elements = elements.get("value") or {}
        if not isinstance(elements, dict):
            elements = {}
        # Blocks placed on the canvas: free text, frames, images, embeds.
        placed: list[Node] = []
        frames: list[str] = []
        for child in block.get("children") or []:
            flavour = child.get("flavour")
            if flavour == "affine:frame":
                title = _plain((child.get("props") or {}).get("title"))
                if title:
                    frames.append(title)
            elif flavour == "affine:edgeless-text":
                placed.extend(self.blocks(child.get("children") or []))
            else:
                placed.extend(self.blocks([child]))
        if not elements and not frames:
            return placed
        texts = frames + [
            _plain(e.get("text"))
            for e in elements.values()
            if isinstance(e, dict) and _plain(e.get("text"))
        ]
        nodes = list(placed)
        if elements:
            label = tr("Whiteboard ({count} elements)", count=len(elements))
            nodes.append(self.c.imported("json", _json(elements), label))
            self.c.warn(tr("AFFiNE whiteboard kept as JSON, with its texts"), once="surface")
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
        return nodes


# AFFiNE database column types → Trameo property types (ADR 0014); others are skipped.
_COLUMN_TYPES = {
    "rich-text": "text",
    "text": "text",
    "number": "number",
    "progress": "number",
    "checkbox": "checkbox",
    "date": "date",
    "created-time": "date",
    "link": "url",
    "select": "select",
    "multi-select": "multiSelect",
    # AFFiNE user ids: matched to members only if a source gives names one day (#23).
    "member": "person",
    # Blobs of the workspace (#24): one image, or attachments.
    "image": "files",
    "attachment": "files",
}
_OPTION_COLOR = re.compile(
    r"(white|grey|gray|red|orange|yellow|green|teal|blue|purple|magenta|pink)"
)
_OPTION_COLORS = {"white": "gray", "grey": "gray", "teal": "green", "magenta": "pink"}


def note_text(blocks: list[dict[str, Any]]) -> str:
    """Plain text of blocks (a note, a free text), one line per block, lists marked."""
    lines: list[str] = []

    def walk(items: list[dict[str, Any]], depth: int) -> None:
        for block in items:
            props = block.get("props") or {}
            text = _plain(props.get("text"))
            if block.get("flavour") == "affine:list":
                marker = (
                    "☑ " if props.get("checked") else "☐ " if props.get("type") == "todo" else "• "
                )
                text = "  " * depth + marker + text
            if text.strip() or block.get("flavour") == "affine:paragraph":
                lines.append(text)
            walk(block.get("children") or [], depth + 1)

    walk(blocks, 0)
    return "\n".join(lines).strip()


def _options(column: dict[str, Any]) -> dict[str, tuple[str, str | None]]:
    """Options of a select column: id → (name, Trameo color), in order."""
    out: dict[str, tuple[str, str | None]] = {}
    data = column.get("data") if isinstance(column.get("data"), dict) else {}
    for option in (data or {}).get("options") or []:
        if not isinstance(option, dict) or not isinstance(option.get("id"), str):
            continue
        name = str(option.get("value") or "").strip()
        if not name:
            continue
        out[option["id"]] = (name, affine_color(option.get("color")))
    return out


def affine_color(value: Any) -> str | None:
    """An AFFiNE tag or option color (`var(--affine-tag-blue)`,
    `var(--affine-v2-chip-label-teal)`, `var(--affine-palette-line-red)`…) → Trameo color."""
    match = _OPTION_COLOR.search(str(value or "").lower())
    return _OPTION_COLORS.get(match.group(1), match.group(1)) if match else None


@dataclass(frozen=True, slots=True)
class _Ref:
    """A database column a view can name: its planned column and its AFFiNE definition."""

    column: PlannedColumn
    source: dict[str, Any]


# AFFiNE filter functions (data-view `core/filter/filter-fn`) with a single Trameo
# operator. Select functions are handled apart: their argument is a list of options.
_FILTER_OPS = {
    "contains": "contains",
    "doesNoContains": "notContains",
    "is": "is",
    "isNot": "isNot",
    "equal": "is",
    "notEqual": "isNot",
    "greatThan": "gt",
    "lessThan": "lt",
    "greatThanOrEqual": "gte",
    "lessThanOrEqual": "lte",
    "before": "before",
    "after": "after",
    "isChecked": "checked",
    "isUnchecked": "unchecked",
    "isEmpty": "empty",
    "isNotEmpty": "notEmpty",
}
# Option list functions: (Trameo operator, True when each option gives its own filter,
# all of which must match; False when only a single option can be kept).
_OPTION_FILTERS = {
    "isOneOf": ("is", False),
    "isNotOneOf": ("isNot", True),
    "containsOneOf": ("contains", False),
    "doesNotContainOneOf": ("notContains", True),
    "containsAll": ("contains", True),
    "doesNotContainAll": ("notContains", False),
}


def _filter_label(function: str) -> str:
    labels = {
        "startsWith": tr("starts with"),
        "endsWith": tr("ends with"),
        "isOneOf": tr("is one of"),
        "containsOneOf": tr("contains one of"),
        "doesNotContainAll": tr("does not contain all of"),
    }
    return labels.get(function, function)


class _Filters:
    """The filter of an AFFiNE view as Trameo filters, which must all match. What cannot
    be said that way is left out with a warning, so the view shows more rows, never
    fewer: an unknown condition of an "and" group, or an "or" group of several
    conditions."""

    def __init__(self, refs: dict[str, _Ref], warn: Callable[[str], None]) -> None:
        self.refs = refs
        self.warn = warn
        self.out: list[PlannedFilter] = []

    def group(self, group: dict[str, Any]) -> None:
        conditions = [c for c in group.get("conditions") or [] if isinstance(c, dict)]
        if group.get("op") == "or" and len(conditions) > 1:
            self.warn(tr("“Or” filter not kept (Trameo combines filters with “and”)"))
            return
        for condition in conditions:
            if condition.get("type") == "group":
                self.group(condition)
            else:
                self.single(condition)

    def single(self, condition: dict[str, Any]) -> None:
        left: dict[str, Any] = condition["left"] if isinstance(condition.get("left"), dict) else {}
        ref = self.refs.get(str(left.get("name")))
        function = str(condition.get("function") or "")
        if ref is None:
            self.warn(tr("Filter on a column not kept, ignored"))
            return
        args = [
            a.get("value")
            for a in condition.get("args") or []
            if isinstance(a, dict) and a.get("type") == "literal"
        ]
        name = ref.column.name
        if function in _OPTION_FILTERS:
            op, each = _OPTION_FILTERS[function]
            options = _options(ref.source)
            chosen = args[0] if args and isinstance(args[0], list) else []
            names = [options[v][0] for v in chosen if isinstance(v, str) and v in options]
            if not names:
                return  # AFFiNE ignores a filter without options
            if len(names) > 1 and not each:
                label = _filter_label(function)
                self.warn(
                    tr("Filter “{name} {label}” not kept (several values)", name=name, label=label)
                )
                return
            self.out.extend(PlannedFilter(name, op, n) for n in names)
            return
        single = _FILTER_OPS.get(function)
        if single is None:
            label = _filter_label(function or "?")
            self.warn(tr("Filter “{name} {label}” not kept", name=name, label=label))
            return
        op = single
        if op in ("empty", "notEmpty", "checked", "unchecked"):
            self.out.append(PlannedFilter(name, op))
            return
        value = self.value(ref, args[0] if args else None)
        if value is not None:
            self.out.append(PlannedFilter(name, op, value))

    @staticmethod
    def value(ref: _Ref, raw: Any) -> str | float | None:
        kind = ref.column.type
        if kind == "date":
            return affine_day(raw)
        if kind == "number":
            if not isinstance(raw, int | float) or isinstance(raw, bool):
                return None
            return raw / 100 if ref.source.get("type") == "progress" else float(raw)
        if isinstance(raw, str) and raw.strip():
            return raw
        return None


def database_items(parent_id: UUID, database: Database) -> list[PlannedItem]:
    """The plan of a database shown in a page: the database item, under the page, then
    its rows as its pages (ADR 0016)."""
    item = PlannedItem(uuid.uuid4(), "database", database.title[:500], parent_id=parent_id)
    item.columns = database.columns
    item.views = database.views
    items = [item]
    for row in database.rows:
        page = PlannedItem(uuid.uuid4(), "page", row.title, parent_id=item.id)
        page.created_ms = row.created_ms
        page.properties = row.values
        page.content = {"type": "doc", "content": row.content}
        items.append(page)
    return items


def affine_day(value: Any) -> str | None:
    """A date of an AFFiNE database: local midnight in ms. Rounded to the nearest UTC
    midnight, it gives the day the author chose in any time zone (UTC-12 to UTC+14)."""
    if not isinstance(value, int | float) or isinstance(value, bool):
        return None
    try:
        moment = datetime.fromtimestamp(value / 1000, UTC) + timedelta(hours=12)
    except OverflowError, OSError, ValueError:
        return None
    return moment.date().isoformat()


class _NoLinks:
    """Resolver of an AI chat message: no page or file of the import is linked."""

    def page(self, target: str) -> PageTarget | None:
        del target
        return None

    def file(self, target: str) -> FileTarget | None:
        del target
        return None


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
