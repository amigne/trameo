"""Markdown export of pages and of a whole workspace (#12, ADR 0029).

Pure functions over the root document of a workspace: the file layout of an export, the
YAML front matter of a page, the relative links between the exported files. Reading the
documents and writing the archive is done by the export job (`trameo.jobs.exports`); the
open-files mirror will reuse the same layout.
"""

import posixpath
import re
import unicodedata
from collections import defaultdict
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import yaml
from pycrdt import Doc

from trameo.blocks import EXPORT_DIR, Node, export_path
from trameo.core.attributes import clean_aliases, is_day
from trameo.core.i18n import tr
from trameo.core.planned import DEFAULT_COVER_POSITION
from trameo.documents.cover_gallery import gallery_export_path
from trameo.documents.covers import ICON_EXPORT_NAME, icon_file_id, page_cover
from trameo.documents.properties import (
    MAX_TIME_MS,
    LinkedColumns,
    ValueReader,
    database_columns,
    page_properties,
    page_titles,
    page_values,
    readable_value,
    root_entry,
)
from trameo.documents.rows import database_rows
from trameo.documents.tree import (
    PageNode,
    TagIndex,
    effective_parents,
    in_trash,
    read_tags,
    read_tree,
)

# Kinds written as a Markdown file; a folder is a directory only.
FILE_KINDS = frozenset({"page", "database"})
# Longest file or directory name, in characters (file systems allow 255 bytes).
MAX_NAME = 120
# Longest path of a directory of the archive, in characters.
MAX_DIRECTORY = 3000
# Characters refused by Windows, macOS or Linux file systems, and control characters.
_UNSAFE_NAME = re.compile(r'[\x00-\x1f\x7f/\\:*?"<>|]')
# Names Windows refuses whatever the extension.
_RESERVED = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{i}" for i in range(1, 10)}
    | {f"lpt{i}" for i in range(1, 10)}
)
# Characters escaped in a relative link, like `page_href` does for the application links.
_HREF_UNSAFE = re.compile(r"[\s()<>%#\[\]]")


def file_name(title: str) -> str:
    """A title as a file or directory name valid everywhere (without the extension)."""
    name = unicodedata.normalize("NFC", title)
    name = _UNSAFE_NAME.sub("-", name)
    name = re.sub(r"\s+", " ", name).strip().rstrip(".").strip()
    if len(name) > MAX_NAME:
        name = name[:MAX_NAME].rstrip(". ")
    if not name or name.startswith("."):
        name = (tr("Untitled") + name).strip()
    if name.lower() in _RESERVED:
        name += "-"
    return name


@dataclass(slots=True)
class ExportedItem:
    """An item of the tree in the export. `path` is its Markdown file (pages and
    databases) and `directory` the directory of its children ("" if it has none)."""

    node: PageNode
    path: str | None
    directory: str
    parent_id: UUID | None


@dataclass(slots=True)
class ExportLayout:
    """Where each item of a workspace goes, in the order of the tree (parents first)."""

    items: list[ExportedItem] = field(default_factory=list)
    by_id: dict[UUID, ExportedItem] = field(default_factory=dict)

    def href(self, from_path: str, page_id: str, anchor: str | None = None) -> str | None:
        """Relative link from the file `from_path` to an exported page, or None when the
        page is not in the export (trash, another workspace)."""
        try:
            item = self.by_id.get(UUID(page_id))
        except ValueError:
            return None
        if item is None:
            return None
        if item.path is None:
            # A folder: the link goes to its directory.
            if not item.directory:
                return None
            target = item.directory + "/"
        else:
            target = item.path
        return relative_href(from_path, target, anchor)


def relative_href(from_path: str, to_path: str, anchor: str | None = None) -> str:
    """Link written in `from_path` to `to_path` (both relative to the archive root)."""
    start = posixpath.dirname(from_path) or "."
    trailing = "/" if to_path.endswith("/") else ""
    relative = posixpath.relpath(to_path.rstrip("/"), start) + trailing
    return _escape_href(relative) + (f"#{_escape_href(anchor)}" if anchor else "")


def _escape_href(text: str) -> str:
    return _HREF_UNSAFE.sub(lambda m: f"%{ord(m.group(0)):02X}", text)


def export_layout(root: Doc[Any]) -> ExportLayout:
    """File layout of a workspace (#12):

    - a folder is a directory;
    - a page or a database is `Title.md`; with children, they go in `Title/` beside it
      (the layout Notion uses, read back by the Trameo import);
    - siblings with the same name get ` (2)`, ` (3)`…; `fichiers` stays free for the
      attached files of each directory;
    - the trash (and what is under a trashed item) is left out, as are kinds this
      version does not know, unless they have children (then they are a directory).
    """
    nodes = read_tree(root)
    parents = effective_parents(nodes)
    trashed = in_trash(nodes, parents)
    children: dict[UUID | None, list[PageNode]] = defaultdict(list)
    for node in nodes:
        if node.id not in trashed:
            children[parents.get(node.id)].append(node)
    for siblings in children.values():
        siblings.sort(key=lambda n: (n.order, str(n.id)))

    layout = ExportLayout()

    # By directory: lowercase names taken, by files and directories alike, and the last
    # number given to each name.
    names: dict[str, tuple[set[str], dict[str, int]]] = {}
    waiting = [(node, "") for node in reversed(children.get(None, []))]
    while waiting:
        node, directory = waiting.pop()
        below = children.get(node.id, [])
        if node.kind not in FILE_KINDS and node.kind != "folder" and not below:
            continue
        taken, last = names.setdefault(directory, ({EXPORT_DIR}, {}))
        base = file_name(node.title.strip() or tr("Untitled"))
        n = last.get(base.lower(), 1)
        name = base if n == 1 else f"{base} ({n})"
        while name.lower() in taken or f"{name}.md".lower() in taken:
            n += 1
            name = f"{base} ({n})"
        last[base.lower()] = n
        taken.add(name.lower())
        prefix = f"{directory}/" if directory else ""
        path = f"{prefix}{name}.md" if node.kind in FILE_KINDS else None
        if path is not None:
            taken.add(f"{name}.md".lower())
        sub = f"{prefix}{name}" if below or path is None else ""
        if len(sub) > MAX_DIRECTORY:
            # Nested too deep for a file system: what is below stays beside it.
            sub = directory
        item = ExportedItem(node, path, sub, parents.get(node.id))
        layout.items.append(item)
        layout.by_id[node.id] = item
        waiting += [(child, sub) for child in reversed(below)]
    return layout


def _iso(ms: object) -> str | None:
    if not isinstance(ms, int | float) or isinstance(ms, bool) or not 0 < ms <= MAX_TIME_MS:
        return None
    moment = datetime.fromtimestamp(float(ms) / 1000, tz=UTC).replace(microsecond=0)
    return moment.isoformat().replace("+00:00", "Z")


@dataclass(frozen=True, slots=True)
class RootFacts:
    """What the front matter of every page reads in the root document, read once."""

    nodes: Mapping[UUID, PageNode]
    tags: TagIndex
    titles: Mapping[str, str]

    @staticmethod
    def of(root: Doc[Any]) -> RootFacts:
        return RootFacts({n.id: n for n in read_tree(root)}, read_tags(root), page_titles(root))


def front_matter(
    doc: Doc[Any],
    page_id: UUID,
    people: dict[str, str] | None = None,
    *,
    identity: bool = False,
    values: Doc[Any] | None = None,
    linked: LinkedColumns | None = None,
    facts: RootFacts | None = None,
    reader: ValueReader | None = None,
) -> str:
    """YAML front matter with the page tags and properties (ADR 0014), or "" if none.
    Read back by the Markdown import.

    `identity` adds the title, the icon and the dates (workspace export, #12), which a
    single-page export gives in its file name and first heading. `values` is the
    document of the database a row belongs to, which holds the values of its columns;
    `linked`, the reverse relations (#416) and rollups (#417) of that database. `facts`:
    those of `doc`, and `reader`, that of `values` (or of `doc`), to give when several pages
    are written.
    """
    if facts is None:
        facts = RootFacts.of(doc)
    data: dict[str, Any] = {}
    node = facts.nodes.get(page_id)
    entry = root_entry(doc, page_id)
    if identity and node is not None:
        data["title"] = node.title.strip() or tr("Untitled")
        icon_file = icon_file_id(node.icon)
        if icon_file is not None:
            # The image of the archive (#22).
            data["icon"] = export_path(icon_file, ICON_EXPORT_NAME)
        elif node.icon:
            data["icon"] = node.icon
        if entry is not None:
            created = _iso(entry.get("createdAt"))
            edited = _iso(entry.get("editedAt"))
            if created is not None:
                data["created"] = created
            if edited is not None:
                data["updated"] = edited
    tags = facts.tags
    names = {t.id: t.name for t in tags.tags}
    titles = facts.titles
    if node is not None:
        found = [names[t] for t in tags.resolve(node.tag_ids) if t in names]
        if found:
            data["tags"] = found
    if entry is not None:
        # Read back by the import, and by Obsidian (#4).
        aliases = clean_aliases(entry.get("aliases"))
        if aliases:
            data["aliases"] = aliases
        description = entry.get("description")
        if isinstance(description, str) and description.strip():
            data["description"] = description
        journal = entry.get("journal")
        if is_day(journal):
            data["journal"] = journal
    cover = page_cover(doc, page_id)
    if cover is not None:
        # The file path of the archive (gallery covers go in too, #29), or the external
        # address.
        data["cover"] = (
            export_path(cover.file_id, cover.name or "couverture")
            if cover.file_id is not None
            else gallery_export_path(cover.gallery)
            if cover.gallery is not None
            else cover.url
        )
        if cover.position != DEFAULT_COVER_POSITION:
            data["cover_position"] = cover.position
    carried = (
        page_properties(values, page_id, entry, linked=linked, reader=reader)
        if values is not None
        else page_properties(doc, page_id, reader=reader)
    )
    for prop, value in carried:
        if prop.name in data:
            continue
        if prop.type == "files" and value is not None:
            # Paths in the archive (written beside the page), or the external address.
            data[prop.name] = [
                export_path(i["fileId"], i["name"]) if "fileId" in i else i["url"] for i in value
            ]
            continue
        readable = None if value is None else readable_value(prop, value, people, titles)
        # A property carried empty is written `name:` (ADR 0017): Obsidian reads it back.
        data[prop.name] = None if readable in (None, "", []) else readable
    if not data:
        return ""
    return (
        "---\n"
        + yaml.dump(data, Dumper=_FrontDumper, allow_unicode=True, sort_keys=False)
        + "---\n\n"
    )


class _FrontDumper(yaml.SafeDumper):
    """Writes None as an empty value (`name:`), the Obsidian form of an empty property."""


_FrontDumper.add_representer(
    type(None), lambda dumper, _: dumper.represent_scalar("tag:yaml.org,2002:null", "")
)


def _cell(value: Any) -> str:
    if isinstance(value, list):
        value = ", ".join(str(v) for v in value)
    elif isinstance(value, bool):
        value = tr("Yes") if value else tr("No")
    elif isinstance(value, float) and value.is_integer():
        value = int(value)
    text = "" if value is None else str(value)
    return re.sub(r"\s+", " ", text).replace("\\", "\\\\").replace("|", "\\|").strip()


def database_table(
    root: Doc[Any],
    db: Doc[Any],
    database_id: UUID,
    link: Callable[[str], str | None],
    people: Mapping[str, str] | None = None,
    linked: LinkedColumns | None = None,
) -> str:
    """The rows of a database as a Markdown table: the name (a link to the row's file)
    then the columns, in the order of the database. "" when it has no columns nor rows.
    `linked`: its reverse relations (#416) and rollups (#417), left out when not given."""
    rows = database_rows(root, database_id)
    columns = database_columns(db, linked)
    if not rows and not columns:
        return ""
    lines = [
        "| " + " | ".join(_cell(c) for c in [tr("Name"), *(c.name for c in columns)]) + " |",
        "|" + " --- |" * (len(columns) + 1),
    ]
    titles = page_titles(root)
    reader = ValueReader(columns)
    for row in rows:
        values = {
            prop.id: readable_value(prop, value, people, titles)
            for prop, value in page_values(
                db, row.id, root_entry(root, row.id), titles=titles, linked=linked, reader=reader
            )
        }
        name = _cell(row.title.strip() or tr("Untitled"))
        href = link(str(row.id))
        cells = [f"[{name}]({href})" if href else name]
        cells += [_cell(values.get(column.id)) for column in columns]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


_APP_LINK = re.compile(r"^/p/([0-9a-fA-F-]{36})(?:#(.*))?$")


def rewrite_links(node: Node, href: Callable[[str, str | None], str | None]) -> Node:
    """A copy of `node` whose link marks to a page of the application (`/p/<id>`) go to
    `href(page_id, anchor)` instead, when it gives one."""

    def mark(current: Node) -> Node:
        if current.get("type") != "link":
            return current
        attrs = current.get("attrs") or {}
        target = attrs.get("href")
        match = _APP_LINK.match(target) if isinstance(target, str) else None
        if match is None:
            return current
        found = href(match.group(1), match.group(2) or None)
        if found is None:
            return current
        return {**current, "attrs": {**attrs, "href": found}}

    def walk(current: Node) -> Node:
        out = dict(current)
        marks = current.get("marks")
        if marks:
            out["marks"] = [mark(m) for m in marks]
        content = current.get("content")
        if content:
            out["content"] = [walk(child) for child in content]
        return out

    return walk(node)


def is_row(item: ExportedItem, layout: ExportLayout) -> bool:
    """A page directly under a database is one of its rows."""
    parent = layout.by_id.get(item.parent_id) if item.parent_id is not None else None
    return parent is not None and parent.node.kind == "database" and item.node.kind == "page"


__all__ = [
    "ExportLayout",
    "ExportedItem",
    "database_table",
    "export_layout",
    "file_name",
    "front_matter",
    "is_row",
    "relative_href",
    "rewrite_links",
]
