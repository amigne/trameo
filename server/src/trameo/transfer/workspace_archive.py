"""Trameo workspace archive (#11, ADR 0034): a whole workspace, without loss, to move it
to another Trameo instance (or to copy it on the same one).

The archive is a zip:

    manifest.json          format and version, Trameo version, workspace name, the list
                           of documents, files and people
    documents/root.json    the root document of the workspace (tree, tags, properties…)
    documents/<id>.json    every other document: pages, databases, synced contents
    comments/<id>.json     the comments of a page
    states/<id>            a page with comments on passages, as Yjs stores it
    files/<id>             the attached files the documents cite

Each document is written as the shared types it holds, with their type (`encode_doc`):
nothing the Yjs schema stores is left out, blocks and fields unknown to this version
included. On import, the documents and files get new ids, and every mention of the old
ones is rewritten (`remap`); people are matched to accounts by e-mail.

A comment on a passage gives its place by the items of the Yjs document of the page, which a
document written again does not have: the page comes in both forms, and the import takes the
second one when it holds exactly the same thing (`decode_state`, #1237).

Pure functions, no database: the export job and the import runner feed them documents.
"""

import json
import logging
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any, Final
from uuid import UUID

from pycrdt import Array, Doc, Map, Text, XmlElement, XmlFragment, XmlText

from trameo.core.errors import unexpected
from trameo.core.page_width import DEFAULT_PAGE_WIDTH, PAGE_WIDTHS, PageWidth
from trameo.core.trial import FREE_STEPS, affordable, steps_of
from trameo.core.update_shape import shape_of
from trameo.transfer.archive import Archive, ArchiveError

FORMAT = "trameo-workspace"
VERSION = 1
SUFFIX = ".trameo"
MANIFEST = "manifest.json"
ROOT = "root"
# A manifest is small; this bounds what is read before anything else is checked.
MAX_MANIFEST = 50 * 1024**2
# A document is read whole to be rebuilt.
MAX_DOCUMENT = 64 * 1024**2
# Items of one array of a document: those Trameo writes are short.
MAX_ARRAY = 10_000
# Lists and objects of one document: a page takes about three for each of its blocks.
MAX_CONTAINERS = 4_000_000

# The shared types at the top of Trameo's documents, by name (the schema of
# `packages/workspace/src`): the root document (pages, tags, properties, collections,
# synced, meta), a page (content, threads, comments, and blockViews: the own views of its
# database blocks, #451) and a database (pages, properties, views, meta). A Yjs document
# does not say the type of what it holds: a name missing here could not be read back, and
# is reported by `unknown_roots`.
ROOT_TYPES: dict[str, type[Map[Any] | XmlFragment]] = {
    "pages": Map,
    "tags": Map,
    "properties": Map,
    "collections": Map,
    "synced": Map,
    "meta": Map,
    "views": Map,
    "threads": Map,
    "comments": Map,
    "blockViews": Map,
    "content": XmlFragment,
}

logger = logging.getLogger(__name__)

_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


def document_path(doc_id: str) -> str:
    return f"documents/{doc_id}.json"


def comments_path(page_id: str) -> str:
    return f"comments/{page_id}.json"


def state_path(page_id: str) -> str:
    return f"states/{page_id}"


def file_path(file_id: str) -> str:
    return f"files/{file_id}"


# ---------------------------------------------------------------------------- encoding


def _diff(text: Text | XmlText) -> list[list[Any]]:
    return [[chunk, attrs or None] for chunk, attrs in text.diff()]


# Trameo's own documents hold no array. Reading one item walks through those before it: a
# longer array is read at once, the shared types it may hold as plain values.
_LONG_ARRAY: Final = 2000
# Runs of a text to change times all of its runs, past which it is written again whole: the
# positions kept into it (comment anchors) are then lost.
_MAX_CHANGING: Final = 1_000_000


def _encode(value: Any) -> dict[str, Any]:
    if isinstance(value, Map):
        return {"map": {str(k): _encode(v) for k, v in value.items()}}
    if isinstance(value, Array):
        if len(value) > _LONG_ARRAY:
            # `to_py` reads one item at a time too.
            with value.doc.transaction() as txn:
                items = json.loads(value.integrated.to_json(txn._txn))
            return {"array": [{"value": v} for v in items]}
        return {"array": [_encode(v) for v in value]}
    if isinstance(value, Text):
        return {"text": _diff(value)}
    if isinstance(value, XmlElement):
        # pycrdt's `__iter__` is typed `Iterable` instead of `Iterator`: call it directly.
        pairs: Iterator[tuple[str, Any]] = iter(value.attributes.__iter__())
        return {
            "element": value.tag or "",
            "attrs": dict(pairs),
            "children": [_encode(c) for c in value.children],
        }
    if isinstance(value, XmlText):
        return {"xmltext": _diff(value)}
    if isinstance(value, XmlFragment):
        return {"xml": [_encode(c) for c in value.children]}
    return {"value": value}


def unknown_roots(doc: Doc[Any]) -> list[str]:
    """Names at the top of the document this version cannot write out."""
    return sorted(name for name in doc.keys() if name not in ROOT_TYPES)  # noqa: SIM118 - a Doc


def encode_doc(doc: Doc[Any]) -> dict[str, Any]:
    """The shared types of a document, with their type; empty ones are left out. Numbers
    keep their kind (a JavaScript number is a float, `1.0`), so they read back as such."""
    present = set(doc.keys())
    out: dict[str, Any] = {}
    for name, kind in ROOT_TYPES.items():
        if name not in present:
            continue
        root = doc.get(name, type=kind)
        encoded = _encode(root)
        if encoded.get("map") or encoded.get("xml"):
            out[name] = encoded
    return out


# ---------------------------------------------------------------------------- decoding


class _Bad(ArchiveError):
    code = "trameo_archive_invalid"


def _bad() -> _Bad:
    return _Bad("This Trameo archive is damaged", code="trameo_archive_invalid")


def _prelim(value: Any) -> Any:
    """A value to insert: a new shared type (filled once attached) or a plain value."""
    if not isinstance(value, dict) or (len(value) != 1 and "element" not in value):
        raise _bad()
    if "value" in value:
        return value["value"]
    if "map" in value:
        return Map()
    if "array" in value:
        return Array()
    if "text" in value:
        return Text()
    if "element" in value:
        attrs = value.get("attrs") or {}
        if not isinstance(attrs, dict):
            raise _bad()
        return XmlElement(str(value["element"]), {k: v for k, v in attrs.items()})
    if "xmltext" in value:
        return XmlText()
    raise _bad()


def _insert_runs(text: Text | XmlText, runs: Any) -> None:
    if not isinstance(runs, list):
        raise _bad()
    # From the last one, always at the start: adding at the end would walk the whole text
    # for each of them.
    for run in reversed(runs):
        if not isinstance(run, list) or len(run) != 2:
            raise _bad()
        chunk, attrs = run
        if not isinstance(attrs, dict | None):
            raise _bad()
        if isinstance(chunk, str):
            text.insert(0, chunk, attrs)
        else:
            text.insert_embed(0, chunk, attrs)


def _fill(target: Any, value: dict[str, Any]) -> None:
    """Writes the content of `value` into `target`, once attached to the document."""
    if isinstance(target, Map):
        entries = value.get("map")
        if not isinstance(entries, dict):
            raise _bad()
        for key, item in entries.items():
            target[str(key)] = _prelim(item)
            _fill_attached(target[str(key)], item)
    elif isinstance(target, Array):
        items = value.get("array")
        if not isinstance(items, list):
            raise _bad()
        if len(items) > MAX_ARRAY:
            raise _bad()
        # From the last one, each put first: appending costs as much as what is there.
        for item in reversed(items):
            target.insert(0, _prelim(item))
            _fill_attached(target[0], item)
    elif isinstance(target, Text | XmlText):
        _insert_runs(target, value.get("text", value.get("xmltext")))
    elif isinstance(target, XmlElement | XmlFragment):
        children = value.get("children" if isinstance(target, XmlElement) else "xml")
        if not isinstance(children, list):
            raise _bad()
        # From the last one: appending would walk the whole list for each of them.
        end = len(target.children)
        for child in reversed(children):
            if not isinstance(child, dict) or not ({"element", "xmltext"} & child.keys()):
                raise _bad()
            _fill_attached(target.children.insert(end, _prelim(child)), child)


def _fill_attached(target: Any, value: dict[str, Any]) -> None:
    if "value" not in value:
        _fill(target, value)


def append_children(target: XmlFragment, source: XmlFragment) -> int:
    """Appends a copy of the children of `source` (another document's) at the end of
    `target`; returns how many."""
    encoded = _encode(source).get("xml") or []
    _fill(target, {"xml": encoded})
    return len(encoded)


def decode_doc(data: Mapping[str, Any]) -> Doc[Any]:
    """A new document holding what `encode_doc` wrote. Raises `ArchiveError` on a value it
    cannot read."""
    doc: Doc[Any] = Doc()
    if not isinstance(data, Mapping):
        raise _bad()
    for name, value in data.items():
        kind = ROOT_TYPES.get(name)
        if kind is None or not isinstance(value, dict):
            raise _bad()
        with doc.transaction():
            _fill(doc.get(name, type=kind), value)
    return doc


# The state vector of an empty document.
_NOTHING: Final = b"\x00"
# Items of the Yjs state of a page, past which the page is made again from its JSON.
MAX_ITEMS: Final = 500_000


def decode_state(state: bytes, data: Mapping[str, Any]) -> Doc[Any] | None:
    """The document as Yjs stored it, with the items its comments point at; None unless it
    holds exactly `data`, what `encode_doc` wrote of it, and nothing that waits."""
    try:
        shape = shape_of(state, _NOTHING, ROOT_TYPES)
        if shape.items > MAX_ITEMS:
            return None
        steps = steps_of(shape.loose, shape.items, shape.cuts, len(state), shape.values)
        if steps > FREE_STEPS and not affordable([state]):
            return None
        doc: Doc[Any] = Doc()
        doc.apply_update(state)
        same = json.loads(json.dumps(encode_doc(doc))) == data
    except BaseException as exc:
        # Whatever the check or pycrdt refuses, its own faults included.
        if not unexpected(exc):
            raise
        return None
    return doc if same else None


# ----------------------------------------------------------------------------- ids


def remap(value: Any, ids: Mapping[str, str]) -> Any:
    """`value` with every id of `ids` (lowercase keys) replaced, in strings and in keys:
    links (`/p/<id>`), attributes (`fileId`), keys (`<page id>` in a database)."""

    def swap(text: str) -> str:
        return _UUID.sub(lambda m: ids.get(m.group(0).lower(), m.group(0)), text)

    if isinstance(value, str):
        return swap(value)
    if isinstance(value, dict):
        return {swap(k): remap(v, ids) for k, v in value.items()}
    if isinstance(value, list):
        return [remap(v, ids) for v in value]
    return value


def encode_value(value: Any) -> dict[str, Any]:
    """One value of a document (a shared type or a plain value), as `encode_doc` writes it."""
    return _encode(value)


def set_encoded(target: Map[Any], key: str, value: dict[str, Any]) -> None:
    """Writes a value encoded by `encode_value` under `key` of a map of a document."""
    target[key] = _prelim(value)
    _fill_attached(target[key], value)


def _text_length(chunk: object) -> int:
    # pycrdt counts text positions in UTF-8 bytes; an embedded element counts for one.
    return len(chunk.encode()) if isinstance(chunk, str) else 1


_SHARED = (Map, Array, Text, XmlElement, XmlText, XmlFragment)


def remap_in_place(value: Any, ids: Mapping[str, str]) -> bool:
    """Replaces, in a shared type of a document, every id of `ids` (lowercase keys): in
    plain values and keys of maps, items of arrays, names and values of the attributes of
    elements, formatting and embedded elements of texts. Unlike `remap`, it keeps the
    document's items, so relative positions into it (comment anchors) stay valid, except in
    a text where thousands of runs change. Returns True if anything changed."""
    if isinstance(value, Map):
        return _remap_map(value, ids)
    if isinstance(value, Array):
        return _remap_array(value, ids)
    if isinstance(value, XmlElement):
        return _remap_element(value, ids)
    if isinstance(value, XmlFragment):
        return _remap_children(value, ids)
    if isinstance(value, Text | XmlText):
        return _remap_text(value, ids)
    return False


def _remap_map(value: Map[Any], ids: Mapping[str, str]) -> bool:
    changed = False
    for key, item in list(value.items()):
        new_key = remap(key, ids)
        if new_key != key:
            encoded = remap(_encode(item), ids)
            del value[key]
            set_encoded(value, new_key, encoded)
            changed = True
        elif isinstance(item, _SHARED):
            changed = remap_in_place(item, ids) or changed
        else:
            new_item = remap(item, ids)
            if new_item != item:
                value[key] = new_item
                changed = True
    return changed


def _remap_array(value: Array[Any], ids: Mapping[str, str]) -> bool:
    changed = False
    if len(value) > _LONG_ARRAY:
        return False
    for index in range(len(value)):
        item = value[index]
        if isinstance(item, _SHARED):
            changed = remap_in_place(item, ids) or changed
            continue
        new_item = remap(item, ids)
        if new_item != item:
            del value[index]
            value.insert(index, new_item)
            changed = True
    return changed


def _remap_element(value: XmlElement, ids: Mapping[str, str]) -> bool:
    changed = False
    pairs: Iterator[tuple[str, Any]] = iter(value.attributes.__iter__())
    for name, attr in list(pairs):
        new_name, new_attr = remap(name, ids), remap(attr, ids)
        if new_name != name:
            # An id in the attribute's name too (#568): renamed, not left behind.
            del value.attributes[name]
            value.attributes[new_name] = new_attr
            changed = True
        elif new_attr != attr:
            value.attributes[name] = new_attr
            changed = True
    return _remap_children(value, ids) or changed


def _remap_children(value: XmlElement | XmlFragment, ids: Mapping[str, str]) -> bool:
    changed = False
    for child in value.children:
        changed = remap_in_place(child, ids) or changed
    return changed


def _remap_text(value: Text | XmlText, ids: Mapping[str, str]) -> bool:
    changed = False
    offset = 0
    runs = list(value.diff())
    if not any(isinstance(chunk, _SHARED) for chunk, _ in runs):
        new_runs = [[chunk, remap(attrs, ids) if attrs else attrs] for chunk, attrs in runs]
        count = sum(new[1] != old[1] for new, old in zip(new_runs, runs, strict=True))
        if count == 0:
            return False
        rewritten = count * len(runs) > _MAX_CHANGING
    else:
        rewritten = False
    if rewritten:
        # Written again whole: changing a run goes past all those before it.
        end = sum(_text_length(chunk) for chunk, _ in runs)
        del value[0:end]
        _insert_runs(value, new_runs)
        return True
    # With shared types among the runs, it is not written again: as many are changed as a
    # text of that length allows.
    left = max(1, _MAX_CHANGING // max(1, len(runs)))
    for chunk, attrs in runs:
        length = _text_length(chunk)
        if isinstance(chunk, XmlElement):
            changed = remap_in_place(chunk, ids) or changed
        if attrs:
            new_attrs = remap(attrs, ids)
            if new_attrs != attrs:
                if not left:
                    # No editor writes such a text.
                    logger.warning("a long text that holds elements keeps some of its links")
                    break
                left -= 1
                # A formatting whose name held an id is removed, not left behind (#568).
                removed = dict.fromkeys(attrs.keys() - new_attrs.keys())
                value.format(offset, offset + length, {**removed, **new_attrs})
                changed = True
        offset += length
    return changed


def remapped_update(stored: bytes, ids: Mapping[str, str]) -> bytes | None:
    """What `remap_in_place` changes in all of a document, given and returned as updates, so
    that it can run in a thread; None when nothing does."""
    doc: Doc[Any] = Doc()
    doc.apply_update(stored)
    before = doc.get_state()
    present = set(doc.keys())
    changed = False
    with doc.transaction():
        for name, kind in ROOT_TYPES.items():
            if name in present:
                changed = remap_in_place(doc.get(name, type=kind), ids) or changed
    return doc.get_update(before) if changed else None


def mentioned_ids(value: Any) -> set[UUID]:
    """Every id written in a value: the export finds the files it cites this way."""
    found: set[UUID] = set()

    def walk(item: Any) -> None:
        if isinstance(item, str):
            found.update(UUID(m) for m in _UUID.findall(item))
        elif isinstance(item, dict):
            for key, child in item.items():
                walk(key)
                walk(child)
        elif isinstance(item, list):
            for child in item:
                walk(child)

    walk(value)
    return found


# ------------------------------------------------------------------------- manifest


@dataclass(frozen=True, slots=True)
class ArchivedDocument:
    id: str
    # "root", or the kind of the item of the tree ("page", "folder", "database"…), or
    # "synced" for the content of a synced block.
    kind: str


@dataclass(frozen=True, slots=True)
class ArchivedFile:
    id: str
    name: str
    media_type: str
    size: int


@dataclass(frozen=True, slots=True)
class ArchivedPerson:
    id: str
    name: str
    email: str


@dataclass(frozen=True, slots=True)
class Manifest:
    workspace_id: str
    name: str
    trameo: str
    exported_at: str
    documents: tuple[ArchivedDocument, ...]
    files: tuple[ArchivedFile, ...]
    people: tuple[ArchivedPerson, ...]
    # Width of the new pages (#1039); an archive made before has none.
    default_page_width: PageWidth = DEFAULT_PAGE_WIDTH
    # Pages with comments (#1237): apart from the documents, for the versions before.
    comments: tuple[str, ...] = ()

    def as_json(self) -> dict[str, Any]:
        return {
            "format": FORMAT,
            "version": VERSION,
            "trameo": self.trameo,
            "exported_at": self.exported_at,
            "workspace": {
                "id": self.workspace_id,
                "name": self.name,
                "default_page_width": self.default_page_width,
            },
            "documents": [{"id": d.id, "kind": d.kind} for d in self.documents],
            "comments": list(self.comments),
            "files": [
                {"id": f.id, "name": f.name, "media_type": f.media_type, "size": f.size}
                for f in self.files
            ],
            "people": [{"id": p.id, "name": p.name, "email": p.email} for p in self.people],
        }


def _uuid_text(value: object) -> str:
    try:
        return str(UUID(str(value)))
    except ValueError:
        raise _bad() from None


def parse_manifest(raw: bytes) -> Manifest:
    """Reads and checks a manifest. Raises `ArchiveError`: not a Trameo archive, damaged,
    or written by a newer version."""
    try:
        data = json.loads(raw)
    except ValueError:
        raise _bad() from None
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ArchiveError("This is not a Trameo archive", code="trameo_archive_invalid")
    version = data.get("version")
    if not isinstance(version, int):
        raise _bad()
    if version > VERSION:
        raise ArchiveError(
            "This Trameo archive comes from a newer version: update this server first",
            code="trameo_archive_newer",
        )
    try:
        workspace = data["workspace"]
        documents = tuple(
            ArchivedDocument(
                ROOT if d["id"] == ROOT else _uuid_text(d["id"]), str(d.get("kind") or "page")
            )
            for d in data["documents"]
        )
        files = tuple(
            ArchivedFile(_uuid_text(f["id"]), str(f["name"]), str(f["media_type"]), int(f["size"]))
            for f in data.get("files", [])
        )
        people = tuple(
            ArchivedPerson(_uuid_text(p["id"]), str(p.get("name") or ""), str(p.get("email") or ""))
            for p in data.get("people", [])
        )
        width = workspace.get("default_page_width")
        manifest = Manifest(
            workspace_id=_uuid_text(workspace["id"]),
            name=str(workspace["name"]),
            trameo=str(data.get("trameo") or ""),
            exported_at=str(data.get("exported_at") or ""),
            documents=documents,
            files=files,
            people=people,
            default_page_width=width if width in PAGE_WIDTHS else DEFAULT_PAGE_WIDTH,
            comments=tuple(dict.fromkeys(_uuid_text(i) for i in data.get("comments", []))),
        )
    except KeyError, TypeError, ValueError:
        raise _bad() from None
    if sum(d.id == ROOT for d in manifest.documents) != 1:
        raise _bad()
    return manifest


def read_manifest(archive: Archive) -> Manifest:
    """The manifest of an opened archive, checked."""
    entry = archive.get(MANIFEST)
    if entry is None:
        raise ArchiveError("This is not a Trameo archive", code="trameo_archive_invalid")
    if entry.size > MAX_MANIFEST:
        raise _bad()
    return parse_manifest(entry.read())


def read_document(archive: Archive, doc_id: str) -> dict[str, Any] | None:
    """A document of the archive as written by `encode_doc`; None if it is missing."""
    return _read_encoded(archive, document_path(doc_id))


def read_comments(archive: Archive, page_id: str) -> dict[str, Any] | None:
    """The comments of a page as written by `encode_doc`; None if they are missing."""
    return _read_encoded(archive, comments_path(page_id))


def read_state(archive: Archive, page_id: str) -> bytes | None:
    """A page as Yjs stored it, when the archive has it."""
    entry = archive.get(state_path(page_id))
    return None if entry is None or entry.size > MAX_DOCUMENT else entry.read()


def _read_encoded(archive: Archive, path: str) -> dict[str, Any] | None:
    entry = archive.get(path)
    if entry is None:
        return None
    if entry.size > MAX_DOCUMENT:
        raise _bad()
    raw = entry.read()
    # Lists and objects, however empty, take many times their size once read.
    if raw.count(b"[") + raw.count(b"{") > MAX_CONTAINERS:
        raise _bad()
    try:
        data = json.loads(raw)
    except ValueError:
        raise _bad() from None
    if not isinstance(data, dict):
        raise _bad()
    return data


__all__ = [
    "FORMAT",
    "MANIFEST",
    "ROOT",
    "ROOT_TYPES",
    "SUFFIX",
    "VERSION",
    "ArchivedDocument",
    "ArchivedFile",
    "ArchivedPerson",
    "Manifest",
    "comments_path",
    "decode_doc",
    "decode_state",
    "document_path",
    "encode_doc",
    "file_path",
    "mentioned_ids",
    "parse_manifest",
    "read_comments",
    "read_document",
    "read_manifest",
    "read_state",
    "remap",
    "state_path",
    "unknown_roots",
]
