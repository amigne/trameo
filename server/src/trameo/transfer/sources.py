"""Import sources (ADR 0010): from the archive to the plan.

- `markdown`, `affine`: a zip of Markdown files, folders become folders;
- `obsidian`: a vault, with `[[links]]`, embeds, tags and callouts;
- `notion`: the "Markdown & CSV" export, ids removed from the names, subpages,
  databases (CSV) as tables;
- `joplin`: the JEX export (notebooks, tags, resources), or the "Markdown + Front Matter" export.

Everything here is synchronous and touches neither the database nor the documents.
"""

import csv
import io
import json
import math
import mimetypes
import posixpath
import re
import unicodedata
import uuid
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import unquote
from uuid import UUID

import yaml

from trameo.core.attributes import clean_aliases, is_day
from trameo.core.i18n import tr
from trameo.core.native_icons import NATIVE_ICON_NAMES
from trameo.core.planned import (
    DEFAULT_COVER_POSITION,
    Cover,
    PlannedValue,
    date_value,
    is_cover_url,
)
from trameo.transfer import affine
from trameo.transfer.archive import MAX_ENTRIES, MAX_NOTE, Archive, Entry, too_many
from trameo.transfer.common import FileRegistry, folders_then_pages, natural_key, table_cell
from trameo.transfer.markdown_in import (
    FileTarget,
    Node,
    Options,
    PageTarget,
    convert,
    imported,
    split_front_matter,
)
from trameo.transfer.model import MAX_INSTANT, Plan, PlannedItem, Source

SOURCES: dict[str, Source] = {
    "markdown": Source("markdown", "Markdown", (".zip",)),
    "obsidian": Source("obsidian", "Obsidian", (".zip",)),
    "notion": Source("notion", "Notion", (".zip",)),
    "joplin": Source("joplin", "Joplin", (".jex", ".zip", ".tar")),
    "affine": Source("affine", "AFFiNE", (".affine", ".zip")),
}

NOTE_SUFFIXES = (".md", ".markdown", ".mdown", ".txt")
# Longest icon of the tree (`MAX_ICON` of the documents).
MAX_ICON = 64
# Folders one in another, at most.
MAX_LEVELS = 100
IGNORED_DIRS = {".obsidian", ".trash", ".git", ".github", "node_modules", ".space", ".makemd"}
# Front matter keys used elsewhere (title, tags, date) or of no interest outside the tool.
FRONT_USED = {
    "title",
    "tags",
    "tag",
    "aliases",
    "alias",
    "description",
    "journal",
    "created",
    "date",
    "created_at",
    "creation date",
    "icon",
}
FRONT_NOISE = {"updated", "modified", "latitude", "longitude", "altitude", "id", "parent_id"}
MAX_TABLE_ROWS = 2000
MAX_TABLE_CELLS = 50_000
_NOTION_ID = re.compile(r"(?<!\s)\s+([0-9a-f]{32})(?=$|\.|_all\.csv$)")


def _decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _note_text(entry: Entry, plan: Plan) -> str | None:
    """The text of a note, or None (with a warning) when it is beyond `MAX_NOTE`: then it
    is not read at all."""
    if entry.too_large_for_a_note:
        plan.warn(
            tr(
                "{path}: skipped, larger than {size} MB",
                path=entry.path,
                size=MAX_NOTE // 1024**2,
            )
        )
        return None
    return _decode(entry.read())


def _fold(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold().strip()


def _timestamp(value: Any) -> float | None:
    """Date of the front matter (YAML or ISO) in milliseconds."""
    if isinstance(value, datetime):
        moment = value if value.tzinfo else value.replace(tzinfo=UTC)
        return moment.timestamp() * 1000
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=UTC).timestamp() * 1000
    if isinstance(value, int | float) and 0 < value <= MAX_INSTANT:
        # Joplin : millisecondes ; ailleurs, secondes.
        return float(value if value > 10**11 else value * 1000)
    if isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
        return _timestamp(parsed)
    return None


def _cover_target(value: str) -> str:
    """`![[image.png]]`, `[[image.png|alias]]`, `![](image.png)` or a plain path/URL."""
    text = value.strip()
    wiki = re.fullmatch(r"!?\[\[([^\]|#]+)(?:[|#][^\]]*)?\]\]", text)
    if wiki:
        return wiki.group(1).strip()
    markdown = re.fullmatch(r"!?\[[^\]]*\]\(\s*<?([^)>\s]+)>?(?:\s+\"[^\"]*\")?\s*\)", text)
    if markdown:
        return markdown.group(1).strip()
    return text


def _cover_position(front: dict[Any, Any], keys: dict[str, Any]) -> tuple[float, set[str]]:
    """Vertical position: `banner_y` (Banners, 0 to 1) or `banner-y` (Pixel Banner, %)."""
    for name, scale in (("cover_position", 1), ("banner_y", 100), ("banner-y", 1)):
        value = front.get(keys[name]) if name in keys else None
        if isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value):
            return min(100.0, max(0.0, float(value) * scale)), {name}
    return DEFAULT_COVER_POSITION, set()


def _front_icon(value: Any) -> str | None:
    """`icon:` of a Trameo export: an emoji, or `icon:<name>[:<color>]` (ADR 0011). The
    names of other tools' icon plugins (Iconize's `LiSun`…) are not ours: ignored."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or len(text) > MAX_ICON:
        return None
    native = re.fullmatch(r"icon:([a-z0-9-]+)(?::[a-z]+)?", text)
    if native:
        # Only the names Trameo draws (#464).
        return text if native.group(1) in NATIVE_ICON_NAMES else None
    if any(c.isascii() for c in text):
        return None
    return text


# Tags read from the front matter of a note, at most (#536).
MAX_NOTE_TAGS = 100


def _tags(value: Any) -> list[str]:
    """The tags of a front matter: a text or a list of texts and numbers; anything else
    (a mapping, a nested list) is not a tag."""
    if isinstance(value, str):
        value = re.split(r"[,\s]+", value)
    if not isinstance(value, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for tag in value:
        if isinstance(tag, bool) or not isinstance(tag, str | int | float):
            continue
        name = str(tag).strip().lstrip("#").strip()
        if name and name not in seen:
            seen.add(name)
            out.append(name)
            if len(out) >= MAX_NOTE_TAGS:
                break
    return out


def _first_heading(doc: Node) -> str | None:
    """Text of the first block if it is a level 1 heading."""
    content = doc.get("content") or []
    if not content or content[0].get("type") != "heading":
        return None
    if (content[0].get("attrs") or {}).get("level") != 1:
        return None
    text = "".join(n.get("text", "") for n in content[0].get("content") or []).strip()
    return text or None


def _drop_title_heading(doc: Node, title: str) -> None:
    """A first heading identical to the page's title (Notion, AFFiNE) is a duplicate."""
    content = doc.get("content") or []
    if not content or content[0].get("type") != "heading":
        return
    text = "".join(n.get("text", "") for n in content[0].get("content") or [])
    if _fold(text) == _fold(title):
        doc["content"] = content[1:] or [{"type": "paragraph"}]


@dataclass(slots=True)
class _Note:
    path: str
    title: str
    item: PlannedItem
    entry: Entry
    kind: str = "md"


def _front_fields(front: dict[Any, Any], item: PlannedItem) -> None:
    """Tags, aliases, description, journal day and dates of a front matter."""
    item.tags.extend(t for t in _tags(front.get("tags", front.get("tag"))) if t not in item.tags)
    item.aliases = clean_aliases(front.get("aliases", front.get("alias")))
    description = front.get("description")
    if isinstance(description, str) and description.strip():
        item.description = description.strip()
    # YAML reads an unquoted day as a date.
    journal = front.get("journal")
    journal = journal.isoformat() if isinstance(journal, date) else journal
    if is_day(journal):
        item.journal = journal
    for key in ("created", "date", "created_at", "creation date"):
        created = _timestamp(front.get(key))
        if created is not None:
            item.created_ms = created
            break
    for key in ("updated", "modified"):
        edited = _timestamp(front.get(key))
        if edited is not None:
            item.edited_ms = edited
            break


def _add_entry(
    files: FileRegistry, entry: Entry, name: str | None = None, media_type: str | None = None
) -> FileTarget | None:
    """A cited attachment of the archive, uploaded once even if several pages cite it."""
    name = name or entry.name
    guessed = media_type or mimetypes.guess_type(name)[0] or "application/octet-stream"
    return files.add(entry.path, name, guessed, entry.size, entry.read, label=entry.path)


class _Resolver:
    """Links and files seen from a page of a file tree."""

    def __init__(self, tree: _FileTree, note: _Note) -> None:
        self.tree = tree
        self.note = note
        self.dir = posixpath.dirname(note.path)

    def _candidates(self, target: str) -> list[str]:
        target = unquote(target.strip().strip("<>")).replace("\\", "/")
        if not target:
            return []
        joined = (
            posixpath.normpath(posixpath.join(self.dir, target))
            if self.dir
            else posixpath.normpath(target)
        )
        paths = [joined, posixpath.normpath(target.lstrip("/"))]
        if self.tree.prefix:
            paths.append(posixpath.normpath(posixpath.join(self.tree.prefix, target.lstrip("/"))))
        return [p for p in paths if not p.startswith("..")]

    def page(self, target: str) -> PageTarget | None:
        for path in self._candidates(target):
            # Notion links "Base.csv", whose full version "Base_all.csv" is imported.
            alternatives = (path, f"{path}.md", path.removesuffix(".csv") + "_all.csv")
            for candidate in alternatives:
                note = self.tree.notes.get(candidate)
                if note is not None:
                    return PageTarget(note.item.id, note.title)
        name = _fold(posixpath.basename(unquote(target)).removesuffix(".md"))
        best = self.tree.best_note(name, self.dir)
        return PageTarget(best.item.id, best.title) if best is not None else None

    def page_by_id(self, page_id: str) -> PageTarget | None:
        # An import knows no link to a page of this instance (#782).
        return None

    def file(self, target: str) -> FileTarget | None:
        for path in self._candidates(target):
            entry = self.tree.archive.get(path)
            if entry is not None and entry.path not in self.tree.notes:
                return _add_entry(self.tree.files, entry)
        name = _fold(posixpath.basename(unquote(target)))
        best = self.tree.best_attachment(name)
        return _add_entry(self.tree.files, best) if best is not None else None


class _FileTree:
    """An archive of Markdown files: folders, pages, attachments."""

    def __init__(self, archive: Archive, source: str, plan: Plan, max_file: int | None) -> None:
        self.archive = archive
        self.source = source
        self.plan = plan
        self.files = FileRegistry(plan, max_file)
        self.notes: dict[str, _Note] = {}
        self.by_name: dict[str, list[_Note]] = defaultdict(list)
        self.attachments: dict[str, list[Entry]] = defaultdict(list)
        self.prefix = ""
        self.root_title: str | None = None
        self._by_folder: dict[str, dict[str, _Note]] = {}
        self._shortest: dict[str, _Note | None] = {}
        self._best_attachments: dict[str, Entry | None] = {}
        notion = source == "notion"
        self.options = Options(
            origin=SOURCES[source].label,
            soft_break="break" if source in ("obsidian", "joplin") else "space",
            obsidian=source == "obsidian",
        )
        self.clean_name: Callable[[str], str] = (
            (lambda name: _NOTION_ID.sub("", name).strip()) if notion else (lambda name: name)
        )

    def best_note(self, name: str, directory: str) -> _Note | None:
        """The note a link by name leads to: the first of the folder of the link, else the
        one with the shortest path. The notes of a name are indexed once (#537)."""
        if name not in self._by_folder:
            found = self.by_name.get(name, [])
            by_folder: dict[str, _Note] = {}
            for note in found:
                by_folder.setdefault(posixpath.dirname(note.path), note)
            self._by_folder[name] = by_folder
            self._shortest[name] = min(found, key=lambda n: (len(n.path), n.path), default=None)
        return self._by_folder[name].get(directory) or self._shortest[name]

    def best_attachment(self, name: str) -> Entry | None:
        if name not in self._best_attachments:
            self._best_attachments[name] = min(
                self.attachments.get(name, []), key=lambda e: (len(e.path), e.path), default=None
            )
        return self._best_attachments[name]

    def build(self) -> None:
        entries = [e for e in self.archive if not (set(e.path.split("/")[:-1]) & IGNORED_DIRS)]
        self._find_root(entries)
        csv_paths = {e.path for e in entries if e.suffix == ".csv"}
        for entry in entries:
            self._sort_entry(entry, csv_paths)
        self._structure()
        for note in self.notes.values():
            self._content(note)

    def _find_root(self, entries: list[Entry]) -> None:
        """An archive whose entries are all in one folder: that folder is its root."""
        tops = {e.path.split("/", 1)[0] for e in entries}
        if len(tops) == 1 and all("/" in e.path for e in entries):
            self.prefix = next(iter(tops))
            self.root_title = self.clean_name(self.prefix)

    def _sort_entry(self, entry: Entry, csv_paths: set[str]) -> None:
        """A page (a note, a canvas, a Notion table) or an attachment."""
        is_note = entry.suffix in NOTE_SUFFIXES or entry.suffix == ".canvas"
        notion_table = entry.suffix == ".csv" and self.source == "notion"
        if (is_note or notion_table) and entry.too_large_for_a_note:
            _note_text(entry, self.plan)  # warns
            return
        if is_note:
            self._note(entry, "canvas" if entry.suffix == ".canvas" else "md")
        elif notion_table:
            # "Base_all.csv" holds all the rows: it is preferred to "Base.csv".
            if not entry.path.endswith("_all.csv") and entry.path[:-4] + "_all.csv" in csv_paths:
                return
            self._note(entry, "csv")
        else:
            self.attachments[_fold(entry.name)].append(entry)

    def _note(self, entry: Entry, kind: str) -> None:
        stem = posixpath.splitext(entry.name)[0].removesuffix("_all")
        title = self.clean_name(stem) or tr("Untitled")
        item = PlannedItem(uuid.uuid4(), "page", title)
        note = _Note(entry.path, title, item, entry, kind)
        self.notes[entry.path] = note
        self.by_name[_fold(stem)].append(note)
        if stem != title:
            self.by_name[_fold(title)].append(note)

    def _structure(self) -> None:
        """Folders and parents. A "Page" folder beside `Page.md` holds the subpages of that
        page: the layout of Notion and of Trameo's own export (#12), and an Obsidian
        "folder note" kept outside its folder."""
        folders: dict[str, PlannedItem] = {}
        most = MAX_ENTRIES - len(self.notes)
        owner_of_dir: dict[str, _Note] = {}
        if self.source in ("notion", "markdown", "obsidian"):
            for note in self.notes.values():
                base = posixpath.splitext(note.path)[0]
                if self.source == "notion":
                    base = base.removesuffix("_all")
                owner_of_dir[base] = note

        def parent_for(directory: str) -> UUID | None:
            if directory in ("", self.prefix):
                return None
            owner = owner_of_dir.get(directory)
            if owner is not None:
                return owner.item.id
            folder = folders.get(directory)
            if folder is None:
                name = self.clean_name(posixpath.basename(directory)) or tr("Folder")
                folder = PlannedItem(uuid.uuid4(), "folder", name)
                folders[directory] = folder
                if len(folders) > most:
                    raise too_many()
                folder.parent_id = parent_for(posixpath.dirname(directory))
            return folder.id

        for note in self.notes.values():
            levels = posixpath.dirname(note.path).split("/", MAX_LEVELS)
            # Folders deeper than anyone makes them: their notes go in the last one kept.
            note.item.parent_id = parent_for("/".join(levels[:MAX_LEVELS]))
        # Order: folders then pages, by name, at each level.
        items = [*folders.values(), *(n.item for n in self.notes.values())]
        items.sort(key=folders_then_pages)
        self.plan.items.extend(items)

    def _content(self, note: _Note) -> None:
        text = _note_text(note.entry, self.plan)
        if text is None:
            return
        if note.kind == "canvas":
            note.item.content = {
                "type": "doc",
                "content": [imported("json", text, self.options.origin, tr("Canvas"))],
            }
            self.plan.imported_blocks += 1
            self.plan.warn(tr("Canvas kept as JSON: {path}", path=note.path))
            return
        if note.kind == "csv":
            note.item.content = self._table(text, note)
            return
        front, raw_front, body = split_front_matter(text)
        prelude: list[Node] = []
        if front is not None:
            prelude = self._front_matter(front, note)
        elif raw_front is not None:
            prelude.append(
                imported("yaml", raw_front, self.options.origin, tr("Unreadable front matter"))
            )
            self.plan.imported_blocks += 1
        outcome = convert(body, _Resolver(self, note), self.options)
        for warning in outcome.warnings:
            self.plan.warn(tr("{path}: {warning}", path=note.path, warning=warning))
        self.plan.imported_blocks += outcome.imported_blocks
        known = set(note.item.tags)
        note.item.tags.extend(t for t in outcome.tags if t not in known)
        if self._title_from_heading(note):
            heading = _first_heading(outcome.doc)
            if heading:
                note.item.title = note.title = heading
        _drop_title_heading(outcome.doc, note.title)
        if prelude:
            outcome.doc["content"] = [*prelude, *outcome.doc["content"]]
        note.item.content = outcome.doc

    def _front_matter(self, front: dict[Any, Any], note: _Note) -> list[Node]:
        """Reads the front matter into the page; the blocks it adds before the content (the
        properties Trameo has no place for, kept as YAML)."""
        title = front.get("title")
        if isinstance(title, str) and title.strip():
            note.item.title = note.title = title.strip()
        _front_fields(front, note.item)
        note.item.icon = (
            _front_icon(front.get("icon"))
            or self._front_icon_file(front.get("icon"), note)
            or note.item.icon
        )
        used = self._front_cover(front, note)
        rest = {
            k: v
            for k, v in front.items()
            if str(k).lower() not in FRONT_USED | FRONT_NOISE | used and v != {}
        }
        for key in list(rest):
            planned = front_matter_property(str(key), rest[key])
            if planned is not None:
                note.item.properties.append(planned)
                del rest[key]
        if not rest:
            return []
        source = yaml.safe_dump(rest, allow_unicode=True, sort_keys=False).rstrip()
        self.plan.imported_blocks += 1
        return [imported("yaml", source, self.options.origin, tr("Properties"))]

    def _front_icon_file(self, value: Any, note: _Note) -> str | None:
        """Image icon of a Trameo export (#22): an image of the archive, as `file:<uuid>`."""
        if not isinstance(value, str) or not value.strip():
            return None
        target = _cover_target(value)
        if re.match(r"^[a-z][a-z0-9+.-]*:", target, re.IGNORECASE):
            return None
        found = _Resolver(self, note).file(target)
        if found is None or not found.media_type.startswith("image/"):
            return None
        return f"file:{found.id}"

    def _front_cover(self, front: dict[Any, Any], note: _Note) -> set[str]:
        """Cover (#15) from `cover` (Trameo export) or `banner` (Obsidian Banners and Pixel
        Banner plugins): a file of the archive or an https image. Returns the keys used."""
        keys = {str(k).lower(): k for k in front}
        for name in ("cover", "banner"):
            if name not in keys:
                continue
            value = front[keys[name]]
            if not isinstance(value, str) or not value.strip():
                continue
            target = _cover_target(value)
            if is_cover_url(target):
                cover = Cover(None, None, target)
            elif re.match(r"^[a-z][a-z0-9+.-]*:", target, re.IGNORECASE):
                continue
            else:
                found = _Resolver(self, note).file(target)
                if found is None or not found.media_type.startswith("image/"):
                    self.plan.warn(
                        tr(
                            "{path}: cover image not found ({target})",
                            path=note.path,
                            target=target,
                        )
                    )
                    continue
                cover = Cover(found.id, found.name, None)
            position, position_keys = _cover_position(front, keys)
            note.item.cover = replace(cover, position=position)
            return {name, *position_keys}
        return set()

    def _title_from_heading(self, note: _Note) -> bool:
        """AFFiNE names each export `index.md`; a `README.md` also carries its real title
        in its first heading. A title from the YAML front matter keeps priority."""
        stem = posixpath.splitext(posixpath.basename(note.path))[0].lower()
        explicit = note.item.title != (self.clean_name(stem) or tr("Untitled"))
        return not explicit and (stem in ("index", "readme") or self.source == "affine")

    def _table(self, text: str, note: _Note) -> Node:
        """Notion database (CSV): a table, until the databases (phase 2)."""
        rows = list(csv.reader(io.StringIO(text)))
        if not rows:
            return {"type": "doc", "content": [{"type": "paragraph"}]}
        if len(rows) > MAX_TABLE_ROWS:
            self.plan.warn(
                tr(
                    "{path}: database of more than {max} rows kept as CSV",
                    path=note.path,
                    max=MAX_TABLE_ROWS,
                )
            )
            self.plan.imported_blocks += 1
            return {
                "type": "doc",
                "content": [imported("csv", text, self.options.origin, tr("Database"))],
            }
        width = max(len(r) for r in rows)
        if width * len(rows) > MAX_TABLE_CELLS:
            self.plan.warn(tr("{path}: database too large, kept as CSV", path=note.path))
            self.plan.imported_blocks += 1
            return {
                "type": "doc",
                "content": [imported("csv", text, self.options.origin, tr("Database"))],
            }

        def cell(value: str, header: bool) -> Node:
            return table_cell([{"type": "text", "text": value}] if value else [], header)

        table_rows = [
            {
                "type": "tableRow",
                "content": [cell(r[i] if i < len(r) else "", n == 0) for i in range(width)],
            }
            for n, r in enumerate(rows)
        ]
        intro = {
            "type": "callout",
            "attrs": {"tone": "info"},
            "content": [
                {
                    "type": "paragraph",
                    "content": [
                        {
                            "type": "text",
                            "text": tr(
                                "Database imported as a table. "
                                "Its rows are the subpages of this page."
                            ),
                        }
                    ],
                }
            ],
        }
        return {"type": "doc", "content": [intro, {"type": "table", "content": table_rows}]}


# --- Joplin (JEX) -------------------------------------------------------------------------

_META_LINE = re.compile(r"^([a-z_]+): ?(.*)$")
_JOPLIN_ID = re.compile(r"^:/([0-9a-f]{32})")


def _joplin_item(text: str) -> tuple[str, dict[str, str]]:
    """Body and metadata of a Joplin item (metadata at the end of the file)."""
    lines = text.rstrip("\n").split("\n")
    meta: dict[str, str] = {}
    i = len(lines) - 1
    while i >= 0 and (match := _META_LINE.match(lines[i])):
        meta[match.group(1)] = match.group(2)
        i -= 1
    body = "\n".join(lines[: i + 1]).rstrip("\n")
    return body, meta


class _JoplinResolver:
    def __init__(
        self,
        notes: dict[str, PlannedItem],
        resources: dict[str, tuple[Entry, dict[str, str]]],
        files: FileRegistry,
    ) -> None:
        self.notes = notes
        self.resources = resources
        self.files = files

    def page(self, target: str) -> PageTarget | None:
        match = _JOPLIN_ID.match(target.strip())
        item = self.notes.get(match.group(1)) if match else None
        return PageTarget(item.id, item.title) if item else None

    def page_by_id(self, page_id: str) -> PageTarget | None:
        return None

    def file(self, target: str) -> FileTarget | None:
        match = _JOPLIN_ID.match(target.strip())
        found = self.resources.get(match.group(1)) if match else None
        if found is None:
            return None
        entry, meta = found
        name = meta.get("title") or meta.get("filename") or entry.name
        return _add_entry(self.files, entry, name=name, media_type=meta.get("mime") or None)


def _joplin_jex(archive: Archive, plan: Plan, max_file: int | None) -> None:
    folders: dict[str, PlannedItem] = {}
    notes: dict[str, PlannedItem] = {}
    bodies: dict[str, str] = {}
    parents: dict[str, str] = {}
    tags: dict[str, str] = {}
    note_tags: list[tuple[str, str]] = []
    resources: dict[str, tuple[Entry, dict[str, str]]] = {}
    files_by_id = {
        posixpath.splitext(e.name)[0]: e for e in archive if e.path.startswith("resources/")
    }
    for entry in archive:
        if entry.path.startswith("resources/") or entry.suffix != ".md":
            continue
        text = _note_text(entry, plan)
        if text is None:
            continue
        body, meta = _joplin_item(text)
        item_id, kind = meta.get("id", ""), meta.get("type_", "")
        title, _, rest = body.partition("\n")
        if kind == "1":
            item = PlannedItem(uuid.uuid4(), "page", title.strip() or tr("Untitled"))
            item.created_ms = _timestamp(meta.get("user_created_time") or meta.get("created_time"))
            notes[item_id] = item
            bodies[item_id] = rest.lstrip("\n")
            parents[item_id] = meta.get("parent_id", "")
        elif kind == "2":
            folders[item_id] = PlannedItem(uuid.uuid4(), "folder", title.strip() or tr("Notebook"))
            parents[item_id] = meta.get("parent_id", "")
        elif kind == "4":
            resource = files_by_id.get(item_id)
            if resource is not None:
                resources[item_id] = (resource, {**meta, "title": title.strip()})
        elif kind == "5":
            tags[item_id] = title.strip()
        elif kind == "6":
            note_tags.append((meta.get("note_id", ""), meta.get("tag_id", "")))
    containers = {**folders, **notes}
    for item_id, item in containers.items():
        parent = containers.get(parents.get(item_id, ""))
        item.parent_id = parent.id if parent is not None else None
    for note_id, tag_id in note_tags:
        note, tag = notes.get(note_id), tags.get(tag_id)
        if note is not None and tag and tag not in note.tags:
            note.tags.append(tag)
    files = FileRegistry(plan, max_file)
    resolver = _JoplinResolver(notes, resources, files)
    options = Options(origin="Joplin", soft_break="break")
    for item_id, item in notes.items():
        outcome = convert(bodies[item_id], resolver, options)
        for warning in outcome.warnings:
            plan.warn(tr("{path}: {warning}", path=item.title, warning=warning))
        plan.imported_blocks += outcome.imported_blocks
        item.content = outcome.doc
    items = [*folders.values(), *notes.values()]
    items.sort(key=folders_then_pages)
    plan.items.extend(items)


def _is_jex(archive: Archive) -> bool:
    names = [e for e in archive if e.suffix == ".md" and "/" not in e.path]
    return bool(names) and all(re.fullmatch(r"[0-9a-f]{32}\.md", e.name) for e in names)


def _affine_snapshots(archive: Archive, plan: Plan, max_file: int | None) -> None:
    """AFFiNE snapshots: one document per `.snapshot.json`, files in `assets/`."""
    files = FileRegistry(plan, max_file)
    assets = {
        affine.asset_stem(e.path): e
        for e in archive
        if not affine.is_snapshot(e.path) and "assets" in e.path.split("/")[:-1]
    }
    docs: list[tuple[str | None, PlannedItem, dict[str, Any]]] = []
    for entry in archive:
        if not affine.is_snapshot(entry.path):
            continue
        text = _note_text(entry, plan)
        if text is None:
            continue
        try:
            data = json.loads(text)
        except ValueError:
            plan.warn(tr("{path}: unreadable snapshot", path=entry.path))
            continue
        if not isinstance(data, dict) or not isinstance(data.get("blocks"), dict):
            plan.warn(tr("{path}: not a snapshot of an AFFiNE document", path=entry.path))
            continue
        raw_meta = data.get("meta")
        meta: dict[str, Any] = raw_meta if isinstance(raw_meta, dict) else {}
        raw_title = meta.get("title")
        title = raw_title if isinstance(raw_title, str) else ""
        if not title.strip():
            title = affine._plain(affine._props(data["blocks"]).get("title"))
        item = PlannedItem(uuid.uuid4(), "page", (title.strip() or tr("Untitled"))[:500])
        item.created_ms = _timestamp(meta.get("createDate"))
        if meta.get("tags"):
            plan.warn(
                tr(
                    "{path}: AFFiNE tags not kept (the snapshot does not give their names)",
                    path=item.title,
                )
            )
        doc_id = meta.get("id") if isinstance(meta.get("id"), str) else None
        docs.append((doc_id, item, data))
    by_id = {doc_id: item for doc_id, item, _ in docs if doc_id}

    def page(page_id: str) -> PageTarget | None:
        found = by_id.get(page_id)
        return PageTarget(found.id, found.title) if found is not None else None

    def file(source_id: str, name: str | None, mime: str | None) -> FileTarget | None:
        entry = assets.get(source_id)
        return _add_entry(files, entry, name=name, media_type=mime) if entry is not None else None

    databases: list[PlannedItem] = []
    for _, item, data in docs:

        def database(found: affine.Database, parent: PlannedItem = item) -> UUID:
            planned = affine.database_items(parent.id, found)
            databases.extend(planned)
            return planned[0].id

        context = affine.Context(page=page, file=file, database=database)
        item.content = {"type": "doc", "content": affine.Snapshot(context).document(data["blocks"])}
        for warning in context.warnings:
            plan.warn(tr("{path}: {warning}", path=item.title, warning=warning))
        plan.imported_blocks += context.imported_blocks
    items = [item for _, item, _ in docs]
    items.sort(key=lambda i: natural_key(i.title))
    plan.items.extend([*items, *databases])


def build_plan(source: str, archive: Archive, max_file: int | None) -> tuple[Plan, str | None]:
    """Import plan of an archive. Also returns the name of the archive to reuse in the
    title of the import folder (the single root folder of a vault, for example)."""
    if source not in SOURCES:
        raise ValueError(f"unknown source: {source}")
    plan = Plan(source)
    if source == "joplin" and _is_jex(archive):
        _joplin_jex(archive, plan, max_file)
        return plan, None
    if source == "affine" and any(affine.is_snapshot(e.path) for e in archive):
        _affine_snapshots(archive, plan, max_file)
        return plan, None
    tree = _FileTree(archive, source, plan, max_file)
    tree.build()
    if not tree.notes:
        plan.warn(tr("No page found in the archive (.md files expected)"))
    return plan, tree.root_title


MAX_EMAIL = 320
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


def front_matter_property(key: str, value: Any) -> PlannedValue | None:
    """A YAML front matter entry → a page property (ADR 0014), or None when it has no
    equivalent (nested values stay in an imported YAML block). An empty value keeps the
    property on the page, empty (ADR 0017), like Obsidian."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return PlannedValue(key, "text", None)
    if isinstance(value, list) and not value:
        return PlannedValue(key, "multiSelect", None)
    if isinstance(value, bool):
        return PlannedValue(key, "checkbox", value)
    if isinstance(value, int | float):
        try:
            return PlannedValue(key, "number", value) if math.isfinite(value) else None
        except OverflowError:
            return None
    if isinstance(value, date):
        stored = date_value(value)
        return PlannedValue(key, "date", {"start": stored}) if stored else None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if re.fullmatch(r"https?://\S+", text):
            return PlannedValue(key, "url", text)
        if len(text) <= MAX_EMAIL and _EMAIL.fullmatch(text):
            return PlannedValue(key, "email", text)
        stored = date_value(text)
        if stored is not None:
            return PlannedValue(key, "date", {"start": stored})
        return PlannedValue(key, "text", text)
    if (
        isinstance(value, list)
        and value
        and all(isinstance(v, str | int | float) and not isinstance(v, bool) for v in value)
    ):
        names = [str(v).strip() for v in value if str(v).strip()]
        return PlannedValue(key, "multiSelect", names) if names else None
    return None
