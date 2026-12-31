"""AFFiNE workspace backups (`.affine` files) to an import plan (ADR 0010, ADR 0018).

The desktop app's "Full Backup" (workspace settings › Storage) saves the workspace's
local store: a SQLite database (nbstore) holding

- `meta`: the workspace id;
- `snapshots` (and pending `updates`): one Yjs document per row. The document named
  after the workspace holds the list of documents, their titles, creation dates and
  tags; `db$folders` holds the sidebar folders; every other document is a page, whose
  blocks live flat in the `blocks` map (`sys:flavour`, `sys:children`, `prop:*`);
- `blobs`: every attached file, by content hash.

Each page is turned into the JSON shape of an AFFiNE snapshot, so the snapshot converter
(`affine.py`) does the block conversion for both formats.

The file is untrusted: it is opened read-only and immutable, with untrusted schemas off,
only known tables are read, and every Yjs document is decoded on its own so that a
broken one only costs a warning.
"""

import math
import mimetypes
import sqlite3
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote
from uuid import UUID

from pycrdt import Array, Doc, Map, Text

from trameo.core.i18n import tr
from trameo.core.pairs import settled
from trameo.core.planned import PlannedCollection, PlannedRule, PlannedValue, date_value
from trameo.core.trial import FREE_STEPS, affordable, steps_of
from trameo.core.update_shape import shape_of
from trameo.transfer import affine
from trameo.transfer.archive import ArchiveError
from trameo.transfer.common import FileRegistry, natural_key
from trameo.transfer.markdown_in import FileTarget, PageTarget, paragraph
from trameo.transfer.model import Plan, PlannedItem

SQLITE_MAGIC = b"SQLite format 3\x00"
REQUIRED_TABLES = {"meta", "snapshots", "blobs"}
MAX_DOCS = 50_000
# Shared types inside each other, over the parts of a document that go deep.
_DEEP_PART = 20
_MAX_DEEP = 5_000
# Deepest block nesting followed in a page; deeper blocks are dropped with a warning.
MAX_DEPTH = 200


def is_backup(path: Path) -> bool:
    """True when the uploaded file is a SQLite database (an `.affine` backup)."""
    with path.open("rb") as file:
        return file.read(len(SQLITE_MAGIC)) == SQLITE_MAGIC


# Yjs to plain JSON ------------------------------------------------------------------------


def to_json(value: Any) -> Any:
    """A Yjs value as the JSON an AFFiNE snapshot would hold."""
    if isinstance(value, Text):
        delta = []
        for insert, attributes in value.diff():
            op: dict[str, Any] = {"insert": insert}
            if attributes:
                op["attributes"] = dict(attributes)
            delta.append(op)
        return {"$blocksuite:internal:text$": True, "delta": delta}
    if isinstance(value, Map):
        return {str(k): to_json(v) for k, v in value.items()}
    if isinstance(value, Array):
        return [to_json(v) for v in value]
    if isinstance(value, float) and value.is_integer() and abs(value) < 2**53:
        # Yjs stores every number as a float; list numbers and sizes are integers.
        return int(value)
    return value


def block_props(block: Map[Any]) -> dict[str, Any]:
    """`prop:*` keys of a block. Flat keys (`prop:cells.r:c.text`, used by tables) are
    nested back the way BlockSuite does."""
    props: dict[str, Any] = {}
    for key, value in block.items():
        if not isinstance(key, str) or not key.startswith("prop:"):
            continue
        path = key[len("prop:") :].split(".")
        target = props
        for part in path[:-1]:
            nested = target.setdefault(part, {})
            if not isinstance(nested, dict):
                break
            target = nested
        else:
            target[path[-1]] = to_json(value)
    return props


def block_tree(blocks: Map[Any], warn: Any) -> dict[str, Any] | None:
    """The page's root block (`affine:page`) and its descendants, as snapshot JSON."""
    raw = {str(k): v for k, v in blocks.items() if isinstance(v, Map)}
    root_id = next((k for k, v in raw.items() if v.get("sys:flavour") == "affine:page"), None)
    if root_id is None:
        return None
    seen: set[str] = set()

    def build(block_id: str, depth: int) -> dict[str, Any] | None:
        block = raw.get(block_id)
        if block is None or block_id in seen:
            return None
        if depth > MAX_DEPTH:
            warn(tr("Blocks nested too deep: ignored"))
            return None
        seen.add(block_id)
        children_ids = block.get("sys:children")
        children = []
        if isinstance(children_ids, Array):
            for child_id in children_ids:
                child = build(str(child_id), depth + 1)
                if child is not None:
                    children.append(child)
        return {
            "type": "block",
            "id": block_id,
            "flavour": str(block.get("sys:flavour") or ""),
            "props": block_props(block),
            "children": children,
        }

    return build(root_id, 0)


def linked_docs(value: Any) -> Iterator[str]:
    """Ids of the documents a block tree links to (`reference.pageId` in text, `pageId`
    of linked and synced document blocks), in reading order."""
    if isinstance(value, dict):
        page_id = value.get("pageId")
        if isinstance(page_id, str) and page_id:
            yield page_id
        for key, child in value.items():
            if key != "pageId":
                yield from linked_docs(child)
    elif isinstance(value, list):
        for child in value:
            yield from linked_docs(child)


# The backup -------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Blob:
    key: str
    mime: str
    size: int


# A forged file can make SQLite read the same place without end, and give more than it holds.
_MAX_ROWS = 500_000
_MAX_SQL_SECONDS = 1800.0
_SQL_STEPS = 100_000
# Every document is read once; the same content could be given for each of them.
_MORE_DOCS = 16 * 1024**2


def _unreadable() -> ArchiveError:
    return ArchiveError("Unreadable AFFiNE backup", code="affine_unreadable")


class Backup:
    """An open `.affine` file. Files are read lazily, after planning, from whichever
    thread writes them: the connection is shared behind a lock."""

    def __init__(self, path: Path) -> None:
        uri = f"file:{quote(str(path.resolve()))}?mode=ro&immutable=1"
        try:
            self._db = sqlite3.connect(uri, uri=True, check_same_thread=False)
        except sqlite3.Error as exc:
            raise ArchiveError("Unreadable AFFiNE backup", code="affine_unreadable") from exc
        self._lock = threading.Lock()
        self._sql_seconds = 0.0
        self._docs_left = 4 * path.stat().st_size + _MORE_DOCS
        self._sql_started = time.monotonic()
        self._db.set_progress_handler(self._too_long, _SQL_STEPS)
        try:
            self._db.execute("PRAGMA trusted_schema = OFF")
            self._db.execute("PRAGMA query_only = ON")
            # What a value stored in the file cannot exceed.
            self._size = max(path.stat().st_size, 4096)
            self._db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, min(self._size, 2**31 - 1))
            tables = {
                row[0]
                for row in self._db.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table' "
                    "AND sql LIKE 'CREATE TABLE%'"
                )
            }
            if any(
                column[6]
                for table in (*REQUIRED_TABLES, "updates")
                for column in self._db.execute(f"PRAGMA table_xinfo({table})")
            ):
                # A computed column: AFFiNE has none, and its values are not in the file.
                raise ArchiveError("Unreadable AFFiNE backup", code="affine_unreadable")
            if not tables >= REQUIRED_TABLES:
                raise ArchiveError(
                    "This file is not an AFFiNE workspace backup "
                    "(Workspace settings › Storage › Full backup)",
                    code="not_affine_backup",
                )
            self._has_updates = "updates" in tables
            row = self._db.execute("SELECT space_id FROM meta LIMIT 1").fetchone()
            if row is None or not isinstance(row[0], str):
                raise ArchiveError("AFFiNE backup without a workspace id", code="affine_unreadable")
            self.space_id: str = row[0]
        except sqlite3.Error as exc:
            self._db.close()
            raise ArchiveError("Unreadable AFFiNE backup", code="affine_unreadable") from exc
        except BaseException:
            self._db.close()
            raise

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _too_long(self) -> bool:
        """Asked by SQLite while it works: whether to stop it."""
        return self._sql_seconds + time.monotonic() - self._sql_started > _MAX_SQL_SECONDS

    def _rows(self, sql: str, *args: Any) -> list[tuple[Any, ...]]:
        """The rows of one query: together, they cannot hold more than the file."""
        rows: list[tuple[Any, ...]] = []
        left = self._size
        with self._lock:
            self._sql_started = time.monotonic()
            try:
                for row in self._db.execute(sql, args):
                    left -= sum(len(v) for v in row if isinstance(v, str | bytes))
                    if left < 0 or len(rows) >= _MAX_ROWS:
                        raise _unreadable()
                    rows.append(row)
            except sqlite3.Error as exc:
                raise _unreadable() from exc
            finally:
                self._sql_seconds += time.monotonic() - self._sql_started
                self._sql_started = time.monotonic()
        return rows

    def doc_ids(self) -> set[str]:
        return {r[0] for r in self._rows("SELECT doc_id FROM snapshots") if isinstance(r[0], str)}

    def doc(self, doc_id: str) -> Doc[Any] | None:
        """The Yjs document, snapshot then pending updates; None if absent or broken."""
        snapshot = self._rows("SELECT data FROM snapshots WHERE doc_id = ?", doc_id)
        updates = (
            self._rows("SELECT data FROM updates WHERE doc_id = ? ORDER BY created_at", doc_id)
            if self._has_updates
            else []
        )
        parts = [r[0] for r in [*snapshot, *updates] if isinstance(r[0], bytes)]
        if not parts or sum(map(len, parts)) > self._size:
            return None
        self._docs_left -= sum(map(len, parts))
        if self._docs_left < 0:
            raise _unreadable()
        doc: Doc[Any] = Doc()
        try:
            deep = loose = items = cuts = values = 0
            for part in parts:
                # Nested without end over many parts, it could not be read (nor freed).
                shape = shape_of(part)
                depth = shape.depth
                loose += shape.loose
                items += shape.items
                cuts += shape.cuts
                values += shape.values
                deep += depth if depth > _DEEP_PART else 0
                if deep > _MAX_DEEP:
                    return None
            steps = steps_of(loose, items, cuts, sum(map(len, parts)), values)
            if steps > FREE_STEPS and not affordable(parts):
                return None
            for part in settled(parts)[0]:
                doc.apply_update(part)
        except Exception:
            return None
        return doc

    def blob(self, key: str) -> _Blob | None:
        rows = self._rows("SELECT mime, size FROM blobs WHERE key = ? AND deleted_at IS NULL", key)
        if not rows:
            return None
        mime, size = rows[0]
        return _Blob(key, mime if isinstance(mime, str) and mime else "", int(size or 0))

    def read_blob(self, key: str) -> bytes:
        rows = self._rows("SELECT data FROM blobs WHERE key = ?", key)
        if not rows or not isinstance(rows[0][0], bytes):
            raise ArchiveError(
                f"File missing from the AFFiNE backup: {key}", code="affine_file_missing", name=key
            )
        return rows[0][0]

    def plan(self, max_file: int | None) -> tuple[Plan, str | None]:
        return _Planner(self, max_file).build()


# Custom document properties: types whose values Trameo keeps (all stored as strings).
CUSTOM_TYPES = ("text", "number", "checkbox", "date")


def custom_value(name: str, kind: str, raw: Any) -> PlannedValue | None:
    """A custom AFFiNE document property → a page property (ADR 0014). AFFiNE keeps the
    value as a string: "true"/"false", a number, a `YYYY-MM-DD` day or text. An empty
    text property stays on the page, empty (ADR 0017)."""
    text = raw.strip() if isinstance(raw, str) else None
    if kind == "text":
        return PlannedValue(name, "text", text or None)
    if text is None or not text:
        return PlannedValue(name, kind, None) if kind in CUSTOM_TYPES else None
    if kind == "number":
        try:
            number = float(text)
        except ValueError:
            return None
        if not math.isfinite(number):
            return None
        return PlannedValue(name, "number", int(number) if number.is_integer() else number)
    if kind == "checkbox":
        return PlannedValue(name, "checkbox", text == "true")
    if kind == "date":
        return PlannedValue(name, "date", {"start": text}) if date_value(text) else None
    return None


# Collections ------------------------------------------------------------------------------

_DATE_OPS = {"after": "after", "before": "before", "is-empty": "empty", "is-not-empty": "notEmpty"}
_NUMBER_OPS = {"=": "is", "≠": "isNot", ">": "gt", "<": "lt", "≥": "gte", "≤": "lte"}
_TEXT_OPS = {"is": "is", "is-not": "isNot"}
_EMPTY_OPS = {"is-empty": "empty", "is-not-empty": "notEmpty"}


def collection_rules(
    filters: list[dict[str, Any]],
    tags: dict[str, str],
    customs: dict[str, tuple[str, str]],
    warn: Callable[[str], None],
) -> tuple[list[PlannedRule], str]:
    """AFFiNE collection filters (`{type, key, method, value}`, all must match) → Trameo
    rules and how they combine. What has no equivalent is left out with a warning: the
    collection then shows more pages, never fewer."""
    rules: list[PlannedRule] = []
    match = "all"
    for f in filters:
        key, method = str(f.get("key") or ""), str(f.get("method") or "")
        value = f.get("value") if isinstance(f.get("value"), str) else None
        if key == "tags":
            names = [tags[t] for t in (value or "").split(",") if t in tags]
            if method in _EMPTY_OPS:
                rules.append(PlannedRule("tags", _EMPTY_OPS[method]))
            elif not names:
                continue  # AFFiNE matches nothing without tags; leaving it out shows more
            elif method == "include-all" or (method == "include-any-of" and len(names) == 1):
                rules.extend(PlannedRule("tags", "contains", n) for n in names)
            elif method == "not-include-any-of" or (
                method == "not-include-all" and len(names) == 1
            ):
                rules.extend(PlannedRule("tags", "notContains", n) for n in names)
            elif method == "include-any-of" and len(filters) == 1:
                rules.extend(PlannedRule("tags", "contains", n) for n in names)
                match = "any"
            else:
                warn(tr("Rule on tags “{method}” not kept", method=method))
            continue
        if key == "createdAt":
            dates = [d for d in (value or "").split(",") if date_value(d)]
            if method in _DATE_OPS and (method in _EMPTY_OPS or dates):
                op = _DATE_OPS[method]
                rules.append(PlannedRule("createdAt", op, dates[0] if dates else None))
            elif method == "between" and len(dates) >= 2:
                rules.append(PlannedRule("createdAt", "after", dates[0]))
                rules.append(PlannedRule("createdAt", "before", dates[1]))
            else:
                warn(tr("Rule on the creation date “{method}” not kept", method=method))
            continue
        if key == "title" and method == "match":
            if value:
                rules.append(PlannedRule("title", "contains", value))
            continue
        definition = customs.get(key) if f.get("type") == "property" else None
        rule = _custom_rule(definition, method, value) if definition else None
        if rule is None:
            label = definition[0] if definition else key
            warn(tr("Rule “{label} {method}” not kept", label=label, method=method))
        else:
            rules.append(rule)
    return rules, match


def _custom_rule(definition: tuple[str, str], method: str, value: str | None) -> PlannedRule | None:
    name, kind = definition
    if kind not in CUSTOM_TYPES:
        return None
    if method in _EMPTY_OPS and kind != "checkbox":
        return PlannedRule(name, _EMPTY_OPS[method], None, kind)
    if kind == "text" and method in _TEXT_OPS and value is not None:
        return PlannedRule(name, _TEXT_OPS[method], value, kind)
    if kind == "number" and method in _NUMBER_OPS and value is not None:
        try:
            number = float(value)
        except ValueError:
            return None
        return (
            PlannedRule(name, _NUMBER_OPS[method], number, kind) if math.isfinite(number) else None
        )
    if kind == "checkbox" and method in ("is", "is-not") and value in ("true", "false"):
        checked = (value == "true") == (method == "is")
        return PlannedRule(name, "checked" if checked else "unchecked", None, kind)
    if kind == "date" and method in ("after", "before") and value and date_value(value):
        return PlannedRule(name, method, value, kind)
    return None


# Planning ---------------------------------------------------------------------------------


@dataclass(slots=True)
class _FolderNode:
    id: str
    kind: str
    data: str
    parent: str | None
    index: str


def _map(doc: Doc[Any], name: str) -> Map[Any] | None:
    try:
        found: Map[Any] = doc.get(name, type=Map)
        return found
    except Exception:
        return None


def _str(value: Any) -> str | None:
    return value if isinstance(value, str) else None


class _Planner:
    def __init__(self, backup: Backup, max_file: int | None) -> None:
        self.backup = backup
        self.max_file = max_file
        self.plan = Plan("affine")
        self.files = FileRegistry(self.plan, max_file)
        self.pages: dict[str, PlannedItem] = {}
        # Documents each page links to or embeds, in reading order.
        self.links: dict[str, list[str]] = {}
        # Databases shown in pages, with their rows (ADR 0016): after the tree.
        self.databases: list[PlannedItem] = []

    def build(self) -> tuple[Plan, str | None]:
        root = self.backup.doc(self.backup.space_id)
        meta = _map(root, "meta") if root is not None else None
        if meta is None:
            raise ArchiveError(
                "AFFiNE backup without a list of documents", code="affine_unreadable"
            )
        workspace = to_json(meta)
        name = _str(workspace.get("name"))
        tags = self._tag_names(workspace)
        stored = self.backup.doc_ids()
        entries = [p for p in workspace.get("pages") or [] if isinstance(p, dict)]
        if len(entries) > MAX_DOCS:
            raise ArchiveError(
                f"More than {MAX_DOCS} documents in the backup",
                code="affine_too_many_documents",
                max=MAX_DOCS,
            )
        trashed = 0
        for entry in entries:
            doc_id = _str(entry.get("id"))
            if not doc_id or doc_id in self.pages:
                continue
            if entry.get("trash") is True:
                trashed += 1
                continue
            if doc_id not in stored:
                self.plan.warn(
                    tr(
                        "Document missing from the backup: {name}",
                        name=entry.get("title") or doc_id,
                    )
                )
                continue
            item = PlannedItem(uuid.uuid4(), "page", (_str(entry.get("title")) or "").strip())
            item.created_ms = affine.instant(entry.get("createDate"))
            names = [tags[t] for t in entry.get("tags") or [] if isinstance(t, str) and t in tags]
            item.tags = list(dict.fromkeys(names))
            self.pages[doc_id] = item
        if trashed:
            self.plan.warn(
                tr("{count} document(s) of the AFFiNE trash not imported", count=trashed)
            )
        self._doc_properties()
        for doc_id, item in self.pages.items():
            self._content(doc_id, item)
        self._collections(root, tags)
        self._arrange()
        self.plan.items.extend(self.databases)
        return self.plan, name.strip() if name and name.strip() else None

    def _doc_properties(self) -> None:
        """Page width, template flag, journal date and custom properties, kept by AFFiNE
        in `db$docProperties` (one map per document; custom values under
        `custom:<property id>`, defined in `db$docCustomPropertyInfo`)."""
        definitions = self._custom_definitions()
        doc = self.backup.doc("db$docProperties")
        if doc is None:
            return
        skipped: set[str] = set()
        stored = set(doc.keys())
        for doc_id, item in self.pages.items():
            entry = _map(doc, doc_id) if doc_id in stored else None
            if entry is None:
                continue
            values = to_json(entry)
            width = values.get("pageWidth")
            if width == "fullWidth":
                item.width = "full"
            elif width == "standard":
                item.width = "narrow"
            if values.get("isTemplate") is True:
                item.template = True
            journal = _str(values.get("journal"))
            if journal and date_value(journal):
                item.properties.append(PlannedValue("Journal", "date", {"start": journal}))
            for key, raw in values.items():
                if not key.startswith("custom:"):
                    continue
                definition = definitions.get(key[len("custom:") :])
                if definition is None:
                    continue
                name, kind = definition
                value = custom_value(name, kind, raw)
                if value is not None:
                    item.properties.append(value)
                elif kind not in CUSTOM_TYPES and raw not in (None, ""):
                    skipped.add(f"{name} ({kind})")
        for label in sorted(skipped):
            self.plan.warn(tr("AFFiNE property {label} not kept: no equivalent", label=label))

    def _collections(self, root: Any, tags: dict[str, str]) -> None:
        """Collections of the sidebar (ADR 0020), in `setting.collections` of the root
        document: their rules, translated when Trameo can say them, and allow list."""
        setting = _map(root, "setting")
        raw = to_json(setting).get("collections") if setting is not None else None
        definitions = self._custom_definitions()
        for entry in raw if isinstance(raw, list) else []:
            if not isinstance(entry, dict):
                continue
            name = (_str(entry.get("name")) or "").strip() or "Collection"
            warnings: list[str] = []
            filters = (
                (entry.get("rules") or {}).get("filters")
                if isinstance(entry.get("rules"), dict)
                else []
            )
            rules, match = collection_rules(
                [f for f in filters or [] if isinstance(f, dict)],
                tags,
                definitions,
                warnings.append,
            )
            pages = [
                self.pages[d].id
                for d in entry.get("allowList") or []
                if isinstance(d, str) and d in self.pages
            ]
            self.plan.collections.append(PlannedCollection(name, rules, match, pages))
            for warning in dict.fromkeys(warnings):
                self.plan.warn(tr("Collection “{name}”: {warning}", name=name, warning=warning))

    def _custom_definitions(self) -> dict[str, tuple[str, str]]:
        doc = self.backup.doc("db$docCustomPropertyInfo")
        if doc is None:
            return {}
        out: dict[str, tuple[str, str]] = {}
        for key in list(doc.keys()):
            entry = _map(doc, key)
            if entry is None:
                continue
            raw = to_json(entry)
            if raw.get("$$DELETED") or raw.get("isDeleted") is True:
                continue
            name = (_str(raw.get("name")) or "").strip()
            kind = _str(raw.get("type")) or ""
            if name:
                out[str(raw.get("id") or key)] = (name, kind)
        return out

    def _tag_names(self, workspace: dict[str, Any]) -> dict[str, str]:
        options = ((workspace.get("properties") or {}).get("tags") or {}).get("options") or []
        names: dict[str, str] = {}
        for option in options:
            if isinstance(option, dict) and isinstance(option.get("id"), str):
                value = _str(option.get("value"))
                if value and value.strip():
                    names[option["id"]] = value.strip()
                    color = affine.affine_color(option.get("color"))
                    if color is not None:
                        self.plan.tag_colors.setdefault(value.strip(), color)
        return names

    # Content --------------------------------------------------------------------------

    def _page_target(self, doc_id: str) -> PageTarget | None:
        item = self.pages.get(doc_id)
        return PageTarget(item.id, item.title or tr("Untitled")) if item is not None else None

    def _file(self, key: str, name: str | None, mime: str | None) -> FileTarget | None:
        if self.files.known(key):
            return self.files.get(key)
        blob = self.backup.blob(key) if key else None
        if blob is None:
            self.files.refuse(key)
            return None
        media_type = mime or blob.mime or "application/octet-stream"
        label = name or key
        if not name:
            extension = mimetypes.guess_extension(media_type) or ""
            name = f"{key.rstrip('=')[:24] or 'file'}{extension}"
        backup = self.backup
        return self.files.add(
            key, name, media_type, blob.size, lambda: backup.read_blob(key), label=label
        )

    def _content(self, doc_id: str, item: PlannedItem) -> None:
        label = item.title or tr("Untitled")
        doc = self.backup.doc(doc_id)
        blocks = _map(doc, "blocks") if doc is not None else None
        warnings: list[str] = []
        tree = block_tree(blocks, warnings.append) if blocks is not None else None
        if tree is None:
            self.plan.warn(tr("{path}: unreadable document, empty page", path=label))
            item.title = item.title or tr("Untitled")
            item.content = {"type": "doc", "content": [paragraph()]}
            return
        if not item.title:
            item.title = affine._plain(tree["props"].get("title")).strip() or tr("Untitled")
        item.title = item.title[:500]
        self.links[doc_id] = list(dict.fromkeys(linked_docs(tree)))

        def database(found: affine.Database) -> UUID:
            planned = affine.database_items(item.id, found)
            self.databases.extend(planned)
            return planned[0].id

        context = affine.Context(page=self._page_target, file=self._file, database=database)
        item.content = {"type": "doc", "content": affine.Snapshot(context).document(tree)}
        for warning in dict.fromkeys([*warnings, *context.warnings]):
            self.plan.warn(tr("{path}: {warning}", path=item.title, warning=warning))
        self.plan.imported_blocks += context.imported_blocks

    # Folders --------------------------------------------------------------------------

    def _folder_nodes(self) -> list[_FolderNode]:
        doc = self.backup.doc("db$folders")
        if doc is None:
            return []
        nodes = []
        for key in list(doc.keys()):
            entry = _map(doc, key)
            if entry is None:
                continue
            raw = to_json(entry)
            if raw.get("$$DELETED") or not isinstance(raw.get("type"), str):
                continue
            nodes.append(
                _FolderNode(
                    id=str(raw.get("id") or key),
                    kind=raw["type"],
                    data=_str(raw.get("data")) or "",
                    parent=_str(raw.get("parentId")),
                    index=_str(raw.get("index")) or "",
                )
            )
        return nodes

    def _arrange(self) -> None:
        """Sidebar folders become folders, their documents go inside, in AFFiNE's order;
        documents in no folder follow, by title."""
        every = self._folder_nodes()
        nodes = [n for n in every if n.kind in ("folder", "doc")]
        if len(nodes) < len(every):
            self.plan.warn(tr("Shortcuts to collections or tags placed in AFFiNE folders not kept"))
        folders = {n.id: n for n in nodes if n.kind == "folder"}
        children: dict[str | None, list[_FolderNode]] = {}
        for node in nodes:
            parent = node.parent if node.parent in folders else None
            children.setdefault(parent, []).append(node)
        for group in children.values():
            group.sort(key=lambda n: n.index)

        placed: set[str] = set()
        ordered: list[PlannedItem] = []

        def walk(parent: str | None, parent_item: UUID | None, depth: int) -> None:
            for node in children.get(parent, []):
                if node.kind == "folder":
                    # A folder is visited once; a parent cycle leaves it unreachable.
                    if node.id in visited or depth > MAX_DEPTH:
                        continue
                    visited.add(node.id)
                    folder = PlannedItem(
                        uuid.uuid4(), "folder", (node.data.strip() or tr("Untitled"))[:500]
                    )
                    folder.parent_id = parent_item
                    ordered.append(folder)
                    walk(node.id, folder.id, depth + 1)
                    continue
                item = self.pages.get(node.data)
                if item is None:
                    continue
                if node.data in placed:
                    self.plan.warn(
                        tr(
                            "{path}: placed in several AFFiNE folders, kept in the first",
                            path=item.title,
                        )
                    )
                    continue
                placed.add(node.data)
                item.parent_id = parent_item
                ordered.append(item)
                adopt(node.data, 0)

        def adopt(doc_id: str, depth: int) -> None:
            """AFFiNE shows the documents a page links to under it in the sidebar. A
            document in no folder becomes a sub-page of the first one shown that way."""
            if depth > MAX_DEPTH:
                return
            parent = self.pages[doc_id]
            for target in self.links.get(doc_id, []):
                child = self.pages.get(target)
                if child is None or target in placed or target in in_folders:
                    continue
                placed.add(target)
                child.parent_id = parent.id
                ordered.append(child)
                adopt(target, depth + 1)

        visited: set[str] = set()
        in_folders = {n.data for n in nodes if n.kind == "doc"}
        walk(None, None, 0)
        loose = [i for d, i in self.pages.items() if d not in placed]
        loose.sort(key=lambda i: natural_key(i.title))
        self.plan.items.extend([*ordered, *loose])
