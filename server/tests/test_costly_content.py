"""Small contents that ask for a lot: archives, formulas, rollups, transfers, conversions.
Each takes a time and a memory in line with its size."""

import bz2
import io
import tarfile
import time
import tracemalloc
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from itertools import pairwise
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from pycrdt import Doc, Map, Text

from trameo.api.page_transfer import TransferError, select_items, write_entries
from trameo.blocks import BlockRegistry, expand_synced, installed_modules
from trameo.documents import formula
from trameo.documents.history import block_diff
from trameo.documents.linked import load_linked
from trameo.documents.properties import (
    MAX_READ_OPTIONS,
    PropertyDef,
    ValueReader,
    normalize_value,
    read_properties,
)
from trameo.documents.rollup import MAX_LIST
from trameo.documents.search_text import body_text, root_props
from trameo.documents.tree import read_tags, read_tree
from trameo.jobs.reading import RowTemplates, render_row_template_of
from trameo.transfer.archive import Archive, ArchiveError
from trameo.transfer.images import image_size
from trameo.transfer.workspace_archive import decode_doc, encode_doc
from trameo.workspaces import root_doc_id


@contextmanager
def _quick(seconds: float = 5) -> Iterator[None]:
    start = time.perf_counter()
    yield
    assert time.perf_counter() - start < seconds


# --- Archives --------------------------------------------------------------------------


def _forged(tmp_path: Path, method: int, size: int) -> Path:
    """A zip whose entry says it is 100 bytes long, and is `size`."""
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", method) as archive:
        archive.writestr("a.md", b"\0" * size)
    raw = data.getvalue().replace(size.to_bytes(4, "little"), (100).to_bytes(4, "little"))
    path = tmp_path / "a.zip"
    path.write_bytes(raw)
    return path


@pytest.mark.parametrize("method", [zipfile.ZIP_DEFLATED, zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA])
def test_an_entry_larger_than_it_says_is_not_uncompressed(tmp_path: Path, method: int) -> None:
    path = _forged(tmp_path, method, 200_000_000)
    with Archive(path, 10_000_000) as archive:
        entry = archive.get("a.md")
        assert entry is not None
        tracemalloc.start()
        with suppress(ArchiveError, zipfile.BadZipFile):
            entry.read()
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
    assert peak < 20_000_000


def _tar(entries: dict[str, tuple[bytes, bytes]]) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for name, (kind, data) in entries.items():
            info = tarfile.TarInfo(name)
            info.type, info.size = kind, len(data)
            tar.addfile(info, io.BytesIO(data))
    return out.getvalue()


def test_a_compressed_tar_is_bounded_and_read_in_any_order(tmp_path: Path) -> None:
    path = tmp_path / "a.tar.bz2"
    files = {f"{i}.md": (tarfile.REGTYPE, str(i).encode()) for i in range(50)}
    path.write_bytes(bz2.compress(_tar(files)))
    with Archive(path, 1000) as archive:
        assert [archive.entries[f"{i}.md"].read() for i in range(49, -1, -1)] == [
            str(i).encode() for i in range(49, -1, -1)
        ]
    path.write_bytes(bz2.compress(_tar({"x": (b"Z", b"\0" * 200_000_000)})))
    with pytest.raises(ArchiveError):
        Archive(path)


def test_an_image_without_a_size_is_given_up() -> None:
    with _quick(1):
        assert image_size(b"\xff\xd8" * 20_000_000) is None


def test_a_text_of_many_runs_is_read_back() -> None:
    runs = [["a" if i % 2 else "é", {"bold": {}} if i % 3 else None] for i in range(20_000)]
    data = {"content": {"xml": [{"xmltext": runs}]}}
    with _quick():
        doc = decode_doc(data)
    text = "".join(r[0] for r in encode_doc(doc)["content"]["xml"][0]["xmltext"])
    assert text == "".join(str(r[0]) for r in runs)


# --- Databases -------------------------------------------------------------------------


def _root(nodes: list[dict[str, Any]]) -> Doc[Any]:
    root: Doc[Any] = Doc()
    pages = root.get("pages", type=Map)
    with root.transaction():
        for i, node in enumerate(nodes):
            entry = {"kind": "page", "parent": None, "order": f"a{i:06}", **node}
            key = str(entry.pop("id"))
            pages[key] = Map({**entry, "title": Text(entry.get("title", "x"))})
    return root


def _column(db: Doc[Any], name: str, kind: str, **fields: Any) -> str:
    key = str(uuid4())
    entry = {"name": name, "type": kind, "order": f"a{name:0>9}", **fields}
    db.get("properties", type=Map)[key] = Map(entry)
    return key


async def test_lists_of_linked_values_have_a_limit() -> None:
    a, b = uuid4(), uuid4()
    linked = [uuid4() for _ in range(50)]
    rows = [uuid4() for _ in range(60)]
    root = _root(
        [{"id": a, "kind": "database"}, {"id": b, "kind": "database"}]
        + [{"id": i, "parent": str(a), "title": "t" * 900} for i in linked]
        + [{"id": i, "parent": str(b)} for i in rows]
    )
    first, second = Doc[Any](), Doc[Any]()
    with first.transaction():
        text = _column(first, "Text", "text")
        for i in linked:
            first.get("pages", type=Map)[str(i)] = Map({"prop:" + text: "v" * 900})
    with second.transaction():
        to = _column(second, "To", "relation", relationTo=str(a))
        for n in range(300):
            read = {"rollupRelation": to, "rollupColumn": text, "rollupFunction": "list"}
            _column(second, f"R{n}", "rollup", **read)
            _column(second, f"V{n}", "reverseRelation", source=str(b), sourceProperty=to)
        for i in rows:
            second.get("pages", type=Map)[str(i)] = Map({"prop:" + to: [str(v) for v in linked]})

    async def load(doc_id: str) -> Doc[Any]:
        return first if doc_id == str(a) else second

    with _quick(20):
        found = await load_linked(root, b, second, load)
    value = found.values[str(rows[0])]
    texts = [v for v in value.values() if isinstance(v, str)]
    assert len(texts) > 100
    assert all(v.endswith("…") and len(v) <= MAX_LIST + 3 for v in texts)


def test_formulas_have_a_limit_in_steps_and_over_the_pages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    long = f"max({','.join(['+'.join('1' * 17)] * 50)})"
    props = [
        PropertyDef(str(i), f"f{i}", "formula", "filled", f"{i:04}", formula=long)
        for i in range(400)
    ]
    reader = ValueReader(props)
    with _quick():
        for _ in range(10):
            results = reader.formulas({})
    assert results["0"].value == 17
    assert results["399"].error is not None
    monkeypatch.setattr("trameo.documents.properties.MAX_READER_TEXT", 1500)
    text = '"' + "x" * 900 + '"'
    reader = ValueReader([PropertyDef("a", "a", "formula", "filled", "", formula=text)])
    kept = [reader.formulas({})["a"].error is None for _ in range(4)]
    assert kept == [True, True, False, False]


def test_a_formula_reads_the_first_property_of_a_name() -> None:
    props = [
        PropertyDef("a", "Same", "number", "filled", "1"),
        PropertyDef("b", "same", "number", "filled", "2"),
        PropertyDef("c", "F", "formula", "filled", "3", formula='prop("Same")'),
    ]
    results = ValueReader(props).formulas({"a": 1, "b": 2})
    assert results["c"] == formula.Result(1)


def test_many_options_are_read_once() -> None:
    root = _root([{"id": uuid4()} for _ in range(2000)])
    props = root.get("properties", type=Map)
    key = str(uuid4())
    options = [str(uuid4()) for _ in range(3000)]
    with root.transaction():
        props[key] = Map({"name": "P", "type": "multiSelect", "order": "a", "options": Map()})
        for n, option in enumerate(options):
            props[key]["options"][option] = Map({"name": f"o{n}", "order": f"a{n:05}"})
        for entry in root.get("pages", type=Map).values():
            entry["prop:" + key] = options[:50]
    with _quick():
        found = root_props(root, {})
    assert len(found) == 2000
    assert len(read_properties(root)[0].options) == MAX_READ_OPTIONS


def test_a_day_that_does_not_exist_is_no_date() -> None:
    prop = PropertyDef("d", "D", "date", "filled", "")
    assert normalize_value(prop, {"start": "2026-02-30"}) is None
    assert normalize_value(prop, {"start": "2024-99-99T10:00Z"}) is None
    day = {"start": "2026-02-28"}
    assert normalize_value(prop, {**day, "end": "2026-02-31"}) == day


async def test_the_template_of_a_database_is_read_once_for_its_rows() -> None:
    workspace, base, template = uuid4(), uuid4(), uuid4()
    rows = [uuid4() for _ in range(20)]
    root = _root(
        [{"id": base, "kind": "database", "contentTemplate": str(template)}]
        + [{"id": template, "template": True, "parent": str(base)}]
        + [{"id": i, "parent": str(base)} for i in rows]
    )
    loads: list[str] = []
    empty: Doc[Any] = Doc()

    async def load(doc_id: str) -> Doc[Any]:
        loads.append(doc_id)
        return root if doc_id == root_doc_id(workspace) else empty

    async def people() -> dict[str, str]:
        return {}

    shown = RowTemplates()

    async def render(row: UUID) -> Any:
        return await render_row_template_of(load, workspace, row, base, people, None, shown)

    assert all([await render(row) is not None for row in rows])
    assert loads.count(str(base)) == 1
    shown.changed(str(uuid4()))
    await render(rows[0])
    assert loads.count(str(base)) == 1
    shown.changed(str(base))
    await render(rows[0])
    assert loads.count(str(base)) == 2
    assert await render(uuid4()) is None


# --- Transfers -------------------------------------------------------------------------


def test_a_page_at_the_bottom_of_a_deep_tree_is_selected() -> None:
    ids = [uuid4() for _ in range(8000)]
    nodes = read_tree(
        _root([{"id": i, "parent": str(ids[n - 1]) if n else None} for n, i in enumerate(ids)])
    )
    with _quick():
        found = select_items(nodes, [ids[-1], ids[-2]])
        assert (found.tops, found.ids) == ([ids[-2]], [ids[-2], ids[-1]])
        with pytest.raises(TransferError, match="Too many"):
            select_items(nodes, [ids[0]])


def test_many_tags_properties_and_options_are_carried() -> None:
    page = uuid4()
    source = _root([{"id": page}])
    dest: Doc[Any] = Doc()
    entry = source.get("pages", type=Map)[str(page)]
    with source.transaction():
        for n in range(1500):
            tag, prop = str(uuid4()), str(uuid4())
            source.get("tags", type=Map)[tag] = Map({"name": f"t{n}", "color": "gray"})
            entry["tag:" + tag] = True
            source.get("properties", type=Map)[prop] = Map(
                {"name": f"p{n}", "type": "text", "order": f"a{n:05}"}
            )
            entry["prop:" + prop] = "v"
    selection = select_items(read_tree(source), [page])
    with _quick():
        write_entries(source, dest, selection, {str(page): str(uuid4())}, None, uuid4(), "copy")
    assert len(read_tags(dest).tags) == 1500
    orders = [e["order"] for e in dest.get("properties", type=Map).values()]
    assert len(set(orders)) == 1500


# --- Conversions -----------------------------------------------------------------------


def _quotes(depth: int, inner: list[Any]) -> dict[str, Any]:
    node: dict[str, Any] = {"type": "blockquote", "content": inner}
    for _ in range(depth - 1):
        node = {"type": "blockquote", "content": [node]}
    return {"type": "doc", "content": [node]}


async def test_synced_blocks_do_not_nest_past_the_depth_of_a_page() -> None:
    ids = [uuid4() for _ in range(6)]
    pages = {
        i: _quotes(90, [{"type": "syncedBlock", "attrs": {"syncId": str(after)}}])
        for i, after in pairwise(ids)
    }

    async def load(sync_id: UUID) -> Any:
        return pages.get(sync_id)

    blocks = BlockRegistry(installed_modules())
    with _quick():
        found = await expand_synced(pages[ids[0]], load)
        blocks.to_markdown(found)
        body_text(found, blocks)


def test_many_lines_nested_deep_do_not_grow_the_export() -> None:
    lines = [{"type": "text", "text": "a"}, {"type": "hardBreak"}] * 50_000
    page = _quotes(90, [{"type": "paragraph", "content": lines}])
    with _quick(10):
        out = BlockRegistry(installed_modules()).to_markdown(page)
    assert len(out) < 5_000_000


def test_versions_rewritten_whole_are_compared_quickly() -> None:
    old = [{"type": "paragraph", "attrs": {"n": n}} for n in range(20_000)]
    new = [{"type": "paragraph", "attrs": {"n": -n - 1}} for n in range(20_000)]
    with _quick():
        assert len(block_diff(old, new).edited) == 20_000
