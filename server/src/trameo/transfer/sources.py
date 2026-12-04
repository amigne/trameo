"""Sources d'import (ADR 0010) : de l'archive au plan.

- `markdown`, `affine` : un zip de fichiers Markdown, les dossiers deviennent des dossiers ;
- `obsidian` : un coffre, avec `[[liens]]`, intégrations, tags et encadrés ;
- `notion` : l'export « Markdown & CSV », identifiants retirés des noms, sous-pages,
  bases de données (CSV) en tableau ;
- `joplin` : l'export JEX (carnets, tags, ressources), ou l'export « Markdown + Front Matter ».

Tout ce qui se passe ici est synchrone et ne touche ni à la base ni aux documents.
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
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import unquote
from uuid import UUID

import yaml

from trameo.core.attributes import clean_aliases, is_day
from trameo.core.planned import (
    DEFAULT_COVER_POSITION,
    Cover,
    PlannedValue,
    date_value,
    is_cover_url,
)
from trameo.transfer import affine
from trameo.transfer.archive import Archive, Entry
from trameo.transfer.markdown_in import (
    FileTarget,
    Node,
    Options,
    PageTarget,
    convert,
    imported,
    split_front_matter,
)
from trameo.transfer.model import Plan, PlannedFile, PlannedItem, Source

SOURCES: dict[str, Source] = {
    "markdown": Source("markdown", "Markdown", (".zip",)),
    "obsidian": Source("obsidian", "Obsidian", (".zip",)),
    "notion": Source("notion", "Notion", (".zip",)),
    "joplin": Source("joplin", "Joplin", (".jex", ".zip", ".tar")),
    "affine": Source("affine", "AFFiNE", (".affine", ".zip")),
}

NOTE_SUFFIXES = (".md", ".markdown", ".mdown", ".txt")
IGNORED_DIRS = {".obsidian", ".trash", ".git", ".github", "node_modules", ".space", ".makemd"}
# Clés d'en-tête reprises ailleurs (titre, tags, date) ou sans intérêt hors de l'outil.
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
}
FRONT_NOISE = {"updated", "modified", "latitude", "longitude", "altitude", "id", "parent_id"}
MAX_TABLE_ROWS = 2000
_NOTION_ID = re.compile(r"\s+([0-9a-f]{32})(?=$|\.|_all\.csv$)")


def _decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _natural(text: str) -> list[Any]:
    return [int(p) if p.isdigit() else p.casefold() for p in re.split(r"(\d+)", text)]


def _fold(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold().strip()


def _timestamp(value: Any) -> float | None:
    """Date de l'en-tête (YAML ou ISO) en millisecondes."""
    if isinstance(value, datetime):
        moment = value if value.tzinfo else value.replace(tzinfo=UTC)
        return moment.timestamp() * 1000
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=UTC).timestamp() * 1000
    if isinstance(value, int | float) and value > 0:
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


def _tags(value: Any) -> list[str]:
    if isinstance(value, str):
        value = re.split(r"[,\s]+", value)
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for tag in value:
        name = str(tag).strip().lstrip("#").strip()
        if name and name not in out:
            out.append(name)
    return out


def _first_heading(doc: Node) -> str | None:
    """Texte du premier bloc s'il est un titre de niveau 1."""
    content = doc.get("content") or []
    if not content or content[0].get("type") != "heading":
        return None
    if (content[0].get("attrs") or {}).get("level") != 1:
        return None
    text = "".join(n.get("text", "") for n in content[0].get("content") or []).strip()
    return text or None


def _drop_title_heading(doc: Node, title: str) -> None:
    """Un premier titre identique au titre de la page (Notion, AFFiNE) fait doublon."""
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
    entry: Entry | None = None
    kind: str = "md"


@dataclass(slots=True)
class _Files:
    """Pièces jointes citées, envoyées une fois même si plusieurs pages les citent."""

    archive: Archive
    plan: Plan
    max_size: int | None
    by_path: dict[str, FileTarget] = field(default_factory=dict)
    refused: set[str] = field(default_factory=set)

    def add(
        self, entry: Entry, name: str | None = None, media_type: str | None = None
    ) -> FileTarget | None:
        found = self.by_path.get(entry.path)
        if found is not None:
            return found
        if entry.path in self.refused:
            return None
        if self.max_size is not None and entry.size > self.max_size:
            self.refused.add(entry.path)
            self.plan.warn(f"fichier trop volumineux, ignoré : {entry.path}")
            return None
        name = name or entry.name
        guessed = media_type or mimetypes.guess_type(name)[0] or "application/octet-stream"
        target = FileTarget(uuid.uuid4(), name, guessed, entry.size)
        self.by_path[entry.path] = target
        self.plan.files.append(PlannedFile(target.id, name, guessed, entry.size, entry.read))
        return target


class _Resolver:
    """Liens et fichiers vus depuis une page d'une arborescence de fichiers."""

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
            # Notion lie « Base.csv », dont on importe la version complète « Base_all.csv ».
            alternatives = (path, f"{path}.md", path.removesuffix(".csv") + "_all.csv")
            for candidate in alternatives:
                note = self.tree.notes.get(candidate)
                if note is not None:
                    return PageTarget(note.item.id, note.title)
        name = _fold(posixpath.basename(unquote(target)).removesuffix(".md"))
        found = self.tree.by_name.get(name, [])
        if not found:
            return None
        same_dir = [n for n in found if posixpath.dirname(n.path) == self.dir]
        best = (same_dir or sorted(found, key=lambda n: (len(n.path), n.path)))[0]
        return PageTarget(best.item.id, best.title)

    def file(self, target: str) -> FileTarget | None:
        for path in self._candidates(target):
            entry = self.tree.archive.get(path)
            if entry is not None and entry.path not in self.tree.notes:
                return self.tree.files.add(entry)
        name = _fold(posixpath.basename(unquote(target)))
        found = self.tree.attachments.get(name, [])
        if not found:
            return None
        return self.tree.files.add(sorted(found, key=lambda e: (len(e.path), e.path))[0])


class _FileTree:
    """Une archive de fichiers Markdown : dossiers, pages, pièces jointes."""

    def __init__(self, archive: Archive, source: str, plan: Plan, max_file: int | None) -> None:
        self.archive = archive
        self.source = source
        self.plan = plan
        self.files = _Files(archive, plan, max_file)
        self.notes: dict[str, _Note] = {}
        self.by_name: dict[str, list[_Note]] = defaultdict(list)
        self.attachments: dict[str, list[Entry]] = defaultdict(list)
        self.prefix = ""
        self.root_title: str | None = None
        notion = source == "notion"
        self.options = Options(
            origin=SOURCES[source].label,
            soft_break="break" if source in ("obsidian", "joplin") else "space",
            obsidian=source == "obsidian",
        )
        self.clean_name: Callable[[str], str] = (
            (lambda name: _NOTION_ID.sub("", name).strip()) if notion else (lambda name: name)
        )

    def build(self) -> None:
        entries = [e for e in self.archive if not (set(e.path.split("/")[:-1]) & IGNORED_DIRS)]
        tops = {e.path.split("/", 1)[0] for e in entries}
        if len(tops) == 1 and all("/" in e.path for e in entries):
            self.prefix = next(iter(tops))
            self.root_title = self.clean_name(self.prefix)
        csv_paths = {e.path for e in entries if e.suffix == ".csv"}
        for entry in entries:
            if entry.suffix in NOTE_SUFFIXES or entry.suffix == ".canvas":
                self._note(entry, "canvas" if entry.suffix == ".canvas" else "md")
            elif entry.suffix == ".csv" and self.source == "notion":
                # « Base_all.csv » contient toutes les lignes : on la préfère à « Base.csv ».
                if (
                    not entry.path.endswith("_all.csv")
                    and entry.path[:-4] + "_all.csv" in csv_paths
                ):
                    continue
                self._note(entry, "csv")
            else:
                self.attachments[_fold(entry.name)].append(entry)
        self._structure()
        for note in self.notes.values():
            self._content(note)

    def _note(self, entry: Entry, kind: str) -> None:
        stem = posixpath.splitext(entry.name)[0].removesuffix("_all")
        title = self.clean_name(stem) or "Sans titre"
        item = PlannedItem(uuid.uuid4(), "page", title)
        note = _Note(entry.path, title, item, entry, kind)
        self.notes[entry.path] = note
        self.by_name[_fold(stem)].append(note)
        if stem != title:
            self.by_name[_fold(title)].append(note)

    def _structure(self) -> None:
        """Dossiers et parents ; chez Notion, un dossier « Page » sous-pages de `Page.md`."""
        folders: dict[str, PlannedItem] = {}
        owner_of_dir: dict[str, _Note] = {}
        if self.source == "notion":
            for note in self.notes.values():
                base = posixpath.splitext(note.path)[0].removesuffix("_all")
                owner_of_dir[base] = note

        def parent_for(directory: str) -> UUID | None:
            if directory in ("", self.prefix):
                return None
            owner = owner_of_dir.get(directory)
            if owner is not None:
                return owner.item.id
            folder = folders.get(directory)
            if folder is None:
                name = self.clean_name(posixpath.basename(directory)) or "Dossier"
                folder = PlannedItem(uuid.uuid4(), "folder", name)
                folders[directory] = folder
                folder.parent_id = parent_for(posixpath.dirname(directory))
            return folder.id

        for note in self.notes.values():
            note.item.parent_id = parent_for(posixpath.dirname(note.path))
        # Ordre : dossiers puis pages, par nom, à chaque niveau.
        items = [*folders.values(), *(n.item for n in self.notes.values())]
        items.sort(key=lambda i: (i.kind != "folder", _natural(i.title)))
        self.plan.items.extend(items)

    def _content(self, note: _Note) -> None:
        if note.entry is None:
            return
        text = _decode(note.entry.read())
        if note.kind == "canvas":
            note.item.content = {
                "type": "doc",
                "content": [imported("json", text, self.options.origin, "Canevas")],
            }
            self.plan.imported_blocks += 1
            self.plan.warn(f"canevas gardé en JSON : {note.path}")
            return
        if note.kind == "csv":
            note.item.content = self._table(text, note)
            return
        front, raw_front, body = split_front_matter(text)
        prelude: list[Node] = []
        if front is not None:
            title = front.get("title")
            if isinstance(title, str) and title.strip():
                note.item.title = note.title = title.strip()
            note.item.tags.extend(
                t for t in _tags(front.get("tags", front.get("tag"))) if t not in note.item.tags
            )
            note.item.aliases = clean_aliases(front.get("aliases", front.get("alias")))
            description = front.get("description")
            if isinstance(description, str) and description.strip():
                note.item.description = description.strip()
            # YAML reads an unquoted day as a date.
            journal = front.get("journal")
            journal = journal.isoformat() if isinstance(journal, date) else journal
            if is_day(journal):
                note.item.journal = journal
            for key in ("created", "date", "created_at", "creation date"):
                created = _timestamp(front.get(key))
                if created is not None:
                    note.item.created_ms = created
                    break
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
            if rest:
                source = yaml.safe_dump(rest, allow_unicode=True, sort_keys=False).rstrip()
                prelude.append(imported("yaml", source, self.options.origin, "Propriétés"))
                self.plan.imported_blocks += 1
        elif raw_front is not None:
            prelude.append(imported("yaml", raw_front, self.options.origin, "En-tête illisible"))
            self.plan.imported_blocks += 1
        outcome = convert(body, _Resolver(self, note), self.options)
        for warning in outcome.warnings:
            self.plan.warn(f"{note.path} : {warning}")
        self.plan.imported_blocks += outcome.imported_blocks
        note.item.tags.extend(t for t in outcome.tags if t not in note.item.tags)
        if self._title_from_heading(note):
            heading = _first_heading(outcome.doc)
            if heading:
                note.item.title = note.title = heading
        _drop_title_heading(outcome.doc, note.title)
        if prelude:
            outcome.doc["content"] = [*prelude, *outcome.doc["content"]]
        note.item.content = outcome.doc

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
                    self.plan.warn(f"{note.path} : image de couverture introuvable ({target})")
                    continue
                cover = Cover(found.id, found.name, None)
            position, position_keys = _cover_position(front, keys)
            note.item.cover = replace(cover, position=position)
            return {name, *position_keys}
        return set()

    def _title_from_heading(self, note: _Note) -> bool:
        """AFFiNE nomme chaque export `index.md` ; un `README.md` porte aussi son vrai titre
        dans son premier titre. Un titre d'en-tête YAML garde la priorité."""
        stem = posixpath.splitext(posixpath.basename(note.path))[0].lower()
        explicit = note.item.title != (self.clean_name(stem) or "Sans titre")
        return not explicit and (stem in ("index", "readme") or self.source == "affine")

    def _table(self, text: str, note: _Note) -> Node:
        """Base de données Notion (CSV) : un tableau, en attendant les bases (phase 2)."""
        rows = list(csv.reader(io.StringIO(text)))
        if not rows:
            return {"type": "doc", "content": [{"type": "paragraph"}]}
        if len(rows) > MAX_TABLE_ROWS:
            self.plan.warn(f"{note.path} : base de plus de {MAX_TABLE_ROWS} lignes gardée en CSV")
            self.plan.imported_blocks += 1
            return {
                "type": "doc",
                "content": [imported("csv", text, self.options.origin, "Base de données")],
            }
        width = max(len(r) for r in rows)

        def cell(value: str, header: bool) -> Node:
            paragraph: Node = {"type": "paragraph"}
            if value:
                paragraph["content"] = [{"type": "text", "text": value}]
            return {
                "type": "tableHeader" if header else "tableCell",
                "attrs": {"colspan": 1, "rowspan": 1},
                "content": [paragraph],
            }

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
                            "text": "Base de données importée en tableau. "
                            "Ses lignes sont les sous-pages de cette page.",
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
    """Corps et métadonnées d'un élément Joplin (métadonnées en fin de fichier)."""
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
        files: _Files,
    ) -> None:
        self.notes = notes
        self.resources = resources
        self.files = files

    def page(self, target: str) -> PageTarget | None:
        match = _JOPLIN_ID.match(target.strip())
        item = self.notes.get(match.group(1)) if match else None
        return PageTarget(item.id, item.title) if item else None

    def file(self, target: str) -> FileTarget | None:
        match = _JOPLIN_ID.match(target.strip())
        found = self.resources.get(match.group(1)) if match else None
        if found is None:
            return None
        entry, meta = found
        name = meta.get("title") or meta.get("filename") or entry.name
        return self.files.add(entry, name=name, media_type=meta.get("mime") or None)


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
        body, meta = _joplin_item(_decode(entry.read()))
        item_id, kind = meta.get("id", ""), meta.get("type_", "")
        title, _, rest = body.partition("\n")
        if kind == "1":
            item = PlannedItem(uuid.uuid4(), "page", title.strip() or "Sans titre")
            item.created_ms = _timestamp(meta.get("user_created_time") or meta.get("created_time"))
            notes[item_id] = item
            bodies[item_id] = rest.lstrip("\n")
            parents[item_id] = meta.get("parent_id", "")
        elif kind == "2":
            folders[item_id] = PlannedItem(uuid.uuid4(), "folder", title.strip() or "Carnet")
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
    files = _Files(archive, plan, max_file)
    resolver = _JoplinResolver(notes, resources, files)
    options = Options(origin="Joplin", soft_break="break")
    for item_id, item in notes.items():
        outcome = convert(bodies[item_id], resolver, options)
        for warning in outcome.warnings:
            plan.warn(f"{item.title} : {warning}")
        plan.imported_blocks += outcome.imported_blocks
        item.content = outcome.doc
    items = [*folders.values(), *notes.values()]
    items.sort(key=lambda i: (i.kind != "folder", _natural(i.title)))
    plan.items.extend(items)


def _is_jex(archive: Archive) -> bool:
    names = [e for e in archive if e.suffix == ".md" and "/" not in e.path]
    return bool(names) and all(re.fullmatch(r"[0-9a-f]{32}\.md", e.name) for e in names)


def _affine_snapshots(archive: Archive, plan: Plan, max_file: int | None) -> None:
    """Instantanés AFFiNE : un document par `.snapshot.json`, fichiers dans `assets/`."""
    files = _Files(archive, plan, max_file)
    assets = {
        affine.asset_stem(e.path): e
        for e in archive
        if not affine.is_snapshot(e.path) and "assets" in e.path.split("/")[:-1]
    }
    docs: list[tuple[str | None, PlannedItem, dict[str, Any]]] = []
    for entry in archive:
        if not affine.is_snapshot(entry.path):
            continue
        try:
            data = json.loads(_decode(entry.read()))
        except ValueError:
            plan.warn(f"{entry.path} : instantané illisible")
            continue
        if not isinstance(data, dict) or not isinstance(data.get("blocks"), dict):
            plan.warn(f"{entry.path} : ce n'est pas un instantané de document AFFiNE")
            continue
        raw_meta = data.get("meta")
        meta: dict[str, Any] = raw_meta if isinstance(raw_meta, dict) else {}
        raw_title = meta.get("title")
        title = raw_title if isinstance(raw_title, str) else ""
        if not title.strip():
            title = affine._plain((data["blocks"].get("props") or {}).get("title"))
        item = PlannedItem(uuid.uuid4(), "page", (title.strip() or "Sans titre")[:500])
        item.created_ms = _timestamp(meta.get("createDate"))
        if meta.get("tags"):
            plan.warn(f"{item.title} : tags AFFiNE non repris (l'instantané ne donne pas leur nom)")
        doc_id = meta.get("id") if isinstance(meta.get("id"), str) else None
        docs.append((doc_id, item, data))
    by_id = {doc_id: item for doc_id, item, _ in docs if doc_id}

    def page(page_id: str) -> PageTarget | None:
        found = by_id.get(page_id)
        return PageTarget(found.id, found.title) if found is not None else None

    def file(source_id: str, name: str | None, mime: str | None) -> FileTarget | None:
        entry = assets.get(source_id)
        return files.add(entry, name=name, media_type=mime) if entry is not None else None

    databases: list[PlannedItem] = []
    for _, item, data in docs:

        def database(found: affine.Database, parent: PlannedItem = item) -> UUID:
            planned = affine.database_items(parent.id, found)
            databases.extend(planned)
            return planned[0].id

        context = affine.Context(page=page, file=file, database=database)
        item.content = {"type": "doc", "content": affine.Snapshot(context).document(data["blocks"])}
        for warning in context.warnings:
            plan.warn(f"{item.title} : {warning}")
        plan.imported_blocks += context.imported_blocks
    items = [item for _, item, _ in docs]
    items.sort(key=lambda i: _natural(i.title))
    plan.items.extend([*items, *databases])


def build_plan(source: str, archive: Archive, max_file: int | None) -> tuple[Plan, str | None]:
    """Plan d'import d'une archive. Renvoie aussi le nom de l'archive à reprendre dans le
    titre du dossier d'import (dossier racine unique d'un coffre, par exemple)."""
    if source not in SOURCES:
        raise ValueError(f"source inconnue : {source}")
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
        plan.warn("aucune page trouvée dans l'archive (fichiers .md attendus)")
    return plan, tree.root_title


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
        return PlannedValue(key, "number", value) if math.isfinite(value) else None
    if isinstance(value, date):
        stored = date_value(value)
        return PlannedValue(key, "date", {"start": stored}) if stored else None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if re.fullmatch(r"https?://\S+", text):
            return PlannedValue(key, "url", text)
        if _EMAIL.fullmatch(text):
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
