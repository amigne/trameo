"""The pages of an HTML export (#101, ADR 0064): what goes around their content.

Pure functions, like `markdown_export`, whose file layout they share. Every file stands
alone: its style sheet is in it, it runs no script and it loads nothing from Trameo.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

from pycrdt import Doc

from trameo.blocks import export_path
from trameo.blocks.core_html import file_href
from trameo.blocks.html import attributes, escape, safe_href
from trameo.core.i18n import current_language, tr
from trameo.documents.cover_gallery import gallery_export_path
from trameo.documents.covers import ICON_EXPORT_NAME, icon_file_id, page_cover
from trameo.documents.markdown_export import (
    ExportedItem,
    ExportLayout,
    RootFacts,
    iso_time,
    relative_href,
    table_rows,
)
from trameo.documents.properties import (
    LinkedColumns,
    ValueReader,
    page_properties,
    readable_value,
    root_entry,
)

_STYLE = (Path(__file__).parent / "export.css").read_text(encoding="utf-8")
# No script, frame or form, even if one got past the conversion of a block.
_POLICY = "; ".join(
    f"{what} 'none'"
    for what in ("script-src", "object-src", "frame-src", "form-action", "base-uri")
)


@dataclass(frozen=True, slots=True)
class HtmlScope:
    """What an HTML export holds: the whole workspace, or a page or folder with (or
    without) what is under it."""

    page_id: UUID | None = None
    subpages: bool = True
    # Address of the application, for the links to pages left out; None: no such links.
    public_url: str | None = None


def document(title: str, body: str, crumbs: str = "") -> str:
    """A whole HTML file."""
    above = f'<nav class="crumbs">{crumbs}</nav>\n' if crumbs else ""
    return (
        f"<!doctype html>\n<html{attributes(lang=current_language())}>\n<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f'<meta http-equiv="Content-Security-Policy" content="{_POLICY}">\n'
        '<meta name="generator" content="Trameo">\n'
        f"<title>{escape(title)}</title>\n<style>\n{_STYLE}</style>\n</head>\n<body>\n"
        f"{above}<main>\n{body}\n</main>\n</body>\n</html>\n"
    )


def title_of(item: ExportedItem) -> str:
    return item.node.title.strip() or tr("Untitled")


def _link(href: str | None, label: str) -> str:
    return f"<a{attributes(href=href)}>{escape(label)}</a>" if href else escape(label)


def _emoji(icon: str | None) -> str:
    """An emoji before a title; the icons drawn by the application are left out."""
    return "" if not icon or icon.startswith(("icon:", "file:")) else f"{escape(icon)} "


def crumbs(layout: ExportLayout, item: ExportedItem, workspace: str | None) -> str:
    """The way to a page: the contents of the export (`workspace`), then its parents."""
    path = item.path or ""
    parents = []
    seen = {item.node.id}
    above = layout.by_id.get(item.parent_id) if item.parent_id else None
    while above is not None and above.node.id not in seen:
        seen.add(above.node.id)
        parents.append(_link(layout.href(path, str(above.node.id)), title_of(above)))
        above = layout.by_id.get(above.parent_id) if above.parent_id else None
    if workspace is not None:
        parents.append(_link(relative_href(path, "index.html"), workspace))
    return " › ".join(reversed(parents))


def index_page(layout: ExportLayout, workspace: str) -> str:
    """The contents of the export: the tree of its pages. The rows of a database are in
    its own page."""
    out: list[str] = []
    depth = 0
    levels: dict[UUID, int] = {}
    for item in layout.items:
        level = levels.get(item.parent_id, 0) + 1 if item.parent_id else 1
        parent = layout.by_id.get(item.parent_id) if item.parent_id else None
        if parent is not None and parent.node.kind == "database":
            # What is under a row is then listed under its database (#1166).
            levels[item.node.id] = level - 1
            continue
        levels[item.node.id] = level
        while depth < level:
            out.append("<ul>")
            depth += 1
        while depth > level:
            out.append("</ul>")
            depth -= 1
        link = _link(layout.href("index.html", str(item.node.id)), title_of(item))
        out.append(f"<li>{_emoji(item.node.icon)}{link}</li>")
    out += ["</ul>"] * depth
    return document(workspace, "\n".join([f"<h1>{escape(workspace)}</h1>", *out]))


def children_list(layout: ExportLayout, item: ExportedItem, below: Sequence[ExportedItem]) -> str:
    if not below or item.path is None:
        return ""
    lines = "\n".join(
        f"<li>{_emoji(c.node.icon)}"
        f"{_link(layout.href(item.path, str(c.node.id)), title_of(c))}</li>"
        for c in below
    )
    head = "" if item.node.kind == "folder" else f"<h2>{escape(tr('Subpages'))}</h2>\n"
    return f"<nav>\n{head}<ul>\n{lines}\n</ul>\n</nav>"


def _value(value: Any) -> str:
    """A property, or a cell of a database."""
    if isinstance(value, list):
        return ", ".join(_value(v) for v in value)
    if isinstance(value, bool):
        return escape(tr("Yes") if value else tr("No"))
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = "" if value is None else str(value)
    # A text that only starts with an address is not one (#1165).
    if text.startswith(("https://", "http://")) and len(text.split()) == 1 and safe_href(text):
        return _link(safe_href(text), text)
    return escape(text)


def _files(value: Sequence[Mapping[str, Any]]) -> str:
    links = []
    for entry in value:
        if "fileId" in entry:
            href: str | None = file_href(export_path(entry["fileId"], entry["name"]))
            links.append(_link(href, entry["name"]))
        else:
            links.append(_link(safe_href(entry["url"]), str(entry.get("name") or entry["url"])))
    return ", ".join(links)


def page_head(
    root: Doc[Any],
    item: ExportedItem,
    facts: RootFacts,
    people: dict[str, str],
    values: Doc[Any] | None,
    linked: LinkedColumns | None,
    reader: ValueReader | None,
) -> str:
    """The cover, icon, title, description, tags and properties of a page. `values`: the
    document of the database it is a row of (see `front_matter`)."""
    out: list[str] = []
    page_id = item.node.id
    cover = page_cover(root, page_id)
    if cover is not None:
        source = (
            file_href(export_path(cover.file_id, cover.name or "couverture"))
            if cover.file_id is not None
            else file_href(gallery_export_path(cover.gallery))
            if cover.gallery is not None
            else safe_href(cover.url)
        )
        style = f"object-position:50% {float(cover.position):g}%"
        if source:
            out.append(f'<img class="cover" alt=""{attributes(src=source, style=style)}>')
    icon = icon_file_id(item.node.icon)
    if icon is not None:
        shown = file_href(export_path(icon, ICON_EXPORT_NAME))
        out.append(f'<div class="icon"><img alt=""{attributes(src=shown)}></div>')
    elif emoji := _emoji(item.node.icon).strip():
        out.append(f'<div class="icon">{emoji}</div>')
    out.append(f"<h1>{escape(title_of(item))}</h1>")
    entry = root_entry(root, page_id)
    description = entry.get("description") if entry is not None else None
    if isinstance(description, str) and description.strip():
        out.append(f'<p class="description">{escape(description)}</p>')
    rows: list[tuple[str, str]] = []
    names = {t.id: t.name for t in facts.tags.tags}
    tags = [names[t] for t in facts.tags.resolve(item.node.tag_ids) if t in names]
    if tags:
        rows.append((tr("Tags"), escape(", ".join(tags))))
    source_doc = root if values is None else values
    carried = (
        page_properties(source_doc, page_id, entry, linked=linked, reader=reader)
        if values is not None
        else page_properties(source_doc, page_id, reader=reader)
    )
    for prop, value in carried:
        if value is None:
            continue
        shown_value = (
            _files(value)
            if prop.type == "files"
            else _value(readable_value(prop, value, people, facts.titles))
        )
        if shown_value:
            rows.append((prop.name, shown_value))
    if rows:
        lines = "\n".join(f"<dt>{escape(name)}</dt><dd>{value}</dd>" for name, value in rows)
        out.append(f'<dl class="properties">\n{lines}\n</dl>')
    return "\n".join(out)


def page_foot(root: Doc[Any], item: ExportedItem) -> str:
    entry = root_entry(root, item.node.id)
    edited = iso_time(entry.get("editedAt")) if entry is not None else None
    if edited is None:
        return ""
    day = f'<time datetime="{edited}">{edited[:10]}</time>'
    return f"<footer>{escape(tr('Last edited:'))} {day}</footer>"


def database_html(
    root: Doc[Any],
    db: Doc[Any],
    database_id: UUID,
    href: Callable[[str], str | None],
    people: Mapping[str, str],
    linked: LinkedColumns | None,
) -> str:
    """The rows of a database as a table, each name linking to its row."""
    columns, rows = table_rows(root, db, database_id, people, linked)
    if not rows and not columns:
        return ""
    head = "".join(f"<th>{escape(name)}</th>" for name in [tr("Name"), *(c.name for c in columns)])
    lines = []
    for row, values in rows:
        name = _link(href(str(row.id)), row.title.strip() or tr("Untitled"))
        cells = "".join(f"<td>{_value(values.get(column.id))}</td>" for column in columns)
        lines.append(f"<tr><td>{name}</td>{cells}</tr>")
    body = "\n".join(lines)
    return f'<div class="table"><table>\n<tr>{head}</tr>\n{body}\n</table></div>'


__all__ = [
    "HtmlScope",
    "children_list",
    "crumbs",
    "database_html",
    "document",
    "index_page",
    "page_foot",
    "page_head",
    "title_of",
]
