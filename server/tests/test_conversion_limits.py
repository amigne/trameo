"""What converting, writing and exporting content costs, whatever it holds."""

import bz2
import gzip
import io
import json
import lzma
import sqlite3
import tarfile
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from pycrdt import Doc, XmlFragment

from trameo.blocks import BlockRegistry, Node, fragment_to_json, installed_modules, write_fragment
from trameo.core.disk import Room
from trameo.documents.automation_ops import insert_blocks, replace_content, replace_section
from trameo.documents.row_template import (
    MAX_FILLED,
    RowVariables,
    expand_template_content,
    render_row_template,
)
from trameo.documents.tree import CONTENT
from trameo.transfer import affine
from trameo.transfer import archive as archive_module
from trameo.transfer.affine import Context, Snapshot
from trameo.transfer.affine_backup import Backup
from trameo.transfer.archive import Archive, ArchiveError
from trameo.transfer.common import natural_key, pretty_json
from trameo.transfer.markdown_in import (
    MAX_BLOCKS,
    Options,
    Outcome,
    PageTarget,
    convert,
    split_front_matter,
)
from trameo.transfer.sources import build_plan, front_matter_property

# Well above what these take, well below what they took.
SECONDS = 8


class _NoLinks:
    def page(self, target: str) -> None:
        return None

    def page_by_id(self, page_id: str) -> None:
        return None

    def file(self, target: str) -> None:
        return None


def _convert(text: str, origin: str = "api", **options: Any) -> Outcome:
    return convert(text, _NoLinks(), Options(origin=origin, **options))


def _size(node: Any) -> int:
    return len(json.dumps(node))


@pytest.mark.parametrize(
    "text",
    [
        "<b>a" * 25_000,
        "*a " * 15_000 + "b* " * 15_000,
        "> [!note] " + "*a* " * 25_000,
        "- [ ] a" + " " * 100_000 + "b",
        "- [ ] a" + "\t" * 100_000 + "b",
        "<br>" * 50_000 + "x",
        "<details>\n\n" * 20 + "a *b* " * 10_000 + "\n\n" + "</details>\n\n" * 20,
        "a\n\n" * 60_000,
    ],
    ids=["html", "emphasis", "callout", "spaces", "tabs", "breaks", "details", "blocks"],
)
def test_converting_takes_a_time_and_a_size_in_line_with_the_text(text: str) -> None:
    started = time.perf_counter()
    outcome = _convert(text)
    assert time.perf_counter() - started < SECONDS
    assert _size(outcome.doc) < 200 * len(text)


def test_tags_of_many_elements_are_kept_once() -> None:
    tags = " ".join(f"#a{i}" for i in range(20_000))
    outcome = _convert(f"<details>\n\n{tags}\n\n</details>\n\n#a1 #last", obsidian=True)
    assert len(outcome.tags) == 20_001


def test_marks_of_one_type_inside_each_other() -> None:
    outcome = _convert("<b>a<b>b</b>c</b>d <mark>e</mark>")
    texts = [
        (n["text"], [m["type"] for m in n.get("marks", [])])
        for n in outcome.doc["content"][0]["content"]
    ]
    assert texts == [
        ("a", ["bold"]),
        ("b", ["bold"]),
        ("c", ["bold"]),
        ("d ", []),
        ("e", ["highlight"]),
    ]


def test_a_due_date_and_the_spaces_before_it() -> None:
    [task] = _convert("- [ ] Call  📅 2026-01-02 back").doc["content"][0]["content"]
    assert task["attrs"]["due"] == "2026-01-02"
    assert task["content"][0]["content"][0]["text"] == "Call back"


def test_too_many_blocks_are_kept_as_markdown() -> None:
    text = "a\n\n" * (MAX_BLOCKS + 1)
    outcome = _convert(text)
    [block] = outcome.doc["content"]
    assert block["type"] == "importedBlock"
    assert block["attrs"]["source"] == text
    assert outcome.warnings


def _p(text: str) -> Node:
    return {"type": "paragraph", "content": [{"type": "text", "text": text}]}


def test_many_blocks_are_written_quickly_and_in_order() -> None:
    page: Doc[Any] = Doc()
    fragment = page.get(CONTENT, type=XmlFragment)
    many = [_p(str(i)) for i in range(20_000)]
    items = [{"type": "listItem", "content": [_p(str(i))]} for i in range(10_000)]
    started = time.perf_counter()
    write_fragment(fragment, {"type": "doc", "content": [{"type": "bulletList", "content": items}]})
    insert_blocks(page, many, "end")
    replace_content(page, [{**_p("H"), "type": "heading", "attrs": {"level": 1}}, *many])
    page_json = fragment_to_json(fragment)
    assert page_json["content"][1:] == many
    replace_section(page, "H", [_p("only")])
    assert time.perf_counter() - started < 2 * SECONDS
    assert fragment_to_json(fragment)["content"][1:] == [_p("only")]


def test_the_runs_of_a_text_keep_their_order_and_marks() -> None:
    bold = [{"type": "bold"}]
    runs = [
        {"type": "text", "text": "a"},
        {"type": "text", "text": "b", "marks": bold},
        {"type": "text", "text": "c"},
        {"type": "hardBreak"},
        {"type": "text", "text": "d", "marks": bold},
        {"type": "text", "text": "e", "marks": [*bold, {"type": "italic"}]},
        {"type": "text", "text": "f"},
    ]
    page: Doc[Any] = Doc()
    fragment = page.get(CONTENT, type=XmlFragment)
    write_fragment(fragment, {"type": "doc", "content": [{"type": "paragraph", "content": runs}]})
    [paragraph] = fragment_to_json(fragment)["content"]
    assert [n.get("text") for n in paragraph["content"]] == ["a", "b", "c", None, "d", "e", "f"]
    assert [sorted(m["type"] for m in n.get("marks", [])) for n in paragraph["content"]] == [
        [], ["bold"], [], [], ["bold"], ["bold", "italic"], [],
    ]  # fmt: skip


async def test_a_row_template_does_not_grow_without_limit() -> None:
    template = {"type": "doc", "content": [_p("{{name}}" * 100_000)]}
    row = RowVariables("n" * 20_000, "", "")
    rendered = render_row_template(template, row)
    text = rendered.content[0]["content"][0]["text"]
    assert text.startswith("n" * 20_000)
    assert len(text) <= MAX_FILLED + 800_000
    # Shown many times in the page either.

    async def render() -> Any:
        return rendered

    page = {"type": "doc", "content": [{"type": "templateContent"}] * 1000}
    shown = [b for b in (await expand_template_content(page, render))["content"] if "content" in b]
    assert 1 <= len(shown) < 5
    unknown = " ".join(f"{{{{prop:x{i}}}}}" for i in range(30_000))
    started = time.perf_counter()
    assert len(render_row_template({"content": [_p(unknown)]}, row).unknown) == 30_000
    assert time.perf_counter() - started < SECONDS


def _markdown(doc: Node) -> str:
    return BlockRegistry(installed_modules()).to_markdown(doc)


def test_a_wide_table_is_exported_without_its_merged_cells() -> None:
    wide = [{"type": "tableCell", "attrs": {"colspan": 1000}, "content": [_p("x")]}] * 1000
    row = {"type": "tableRow", "content": [{"type": "tableCell", "content": [_p("y")]}]}
    table = {"type": "table", "content": [{"type": "tableRow", "content": wide}, *[row] * 1000]}
    markdown = _markdown({"type": "doc", "content": [table]})
    assert len(markdown) < 50_000
    assert markdown.count("x") == 1000
    assert markdown.count("y") == 1000


def test_a_code_full_of_backticks_gets_a_longer_fence() -> None:
    code = "`" * 200_000
    block = {"type": "codeBlock", "content": [{"type": "text", "text": code}]}
    started = time.perf_counter()
    markdown = _markdown({"type": "doc", "content": [block]})
    assert time.perf_counter() - started < SECONDS
    assert markdown.startswith("`" * 200_001 + "\n")


# --- Imports -------------------------------------------------------------------------------


def _archive(tmp_path: Path, files: dict[str, str]) -> Archive:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as out:
        for name, text in files.items():
            out.writestr(name, text)
    path = tmp_path / "import.zip"
    path.write_bytes(data.getvalue())
    return Archive(path)


@pytest.mark.parametrize(
    "front",
    [
        "date: 2024-00-00",
        "date: 2024-13-45",
        "created: 2024-01-01 25:00:00",
        "n: " + "1" * 400,
        "n: " + "1" * 5000,
        "n: " + "[" * 2000,
    ],
    ids=["zero", "month", "hour", "long", "longer", "nested"],
)
def test_an_unreadable_front_matter_does_not_stop_an_import(tmp_path: Path, front: str) -> None:
    files = {"a.md": f"---\n{front}\n---\nText of A", "b.md": "Text of B", "5².md": "c"}
    plan, _ = build_plan("markdown", _archive(tmp_path, files), None)
    assert sorted(item.title for item in plan.items) == ["5²", "a", "b"]
    assert "Text of A" in json.dumps([item.content for item in plan.items])


def test_reading_values_and_names_that_are_very_long() -> None:
    started = time.perf_counter()
    found = front_matter_property("k", "a@" + "." * 60_000 + "@")
    assert found is not None
    assert found.type == "text"
    assert natural_key("a" + "1" * 9000)
    assert natural_key("²a10") > natural_key("²a9")
    assert split_front_matter("---\na: 1\n---\nx") == ({"a": 1}, "a: 1", "x")
    assert time.perf_counter() - started < SECONDS


def test_a_name_full_of_spaces_in_a_notion_export(tmp_path: Path) -> None:
    name = "a" + " " * 30_000 + "b.md"
    started = time.perf_counter()
    build_plan("notion", _archive(tmp_path, {name: "x"}), None)
    assert time.perf_counter() - started < SECONDS


def test_a_wide_csv_is_kept_as_it_is(tmp_path: Path) -> None:
    text = "," * 1999 + "\n" + "a\n" * 999
    plan, _ = build_plan("notion", _archive(tmp_path, {"Base.csv": text}), None)
    content = json.dumps([item.content for item in plan.items])
    assert "importedBlock" in content
    assert len(content) < 50_000


def test_a_large_affine_table_is_kept_as_json() -> None:
    context = Context(page=lambda _id: None, file=lambda _a, _b, _c: None)
    block = {
        "flavour": "affine:table",
        "props": {
            "rows": {str(i): {"rowId": str(i)} for i in range(1000)},
            "columns": {str(i): {"columnId": str(i)} for i in range(1000)},
            "cells": {},
        },
    }
    [kept] = Snapshot(context).blocks([block])
    assert kept["type"] == "importedBlock"
    assert context.warnings


def test_json_nested_deep_stays_on_one_line() -> None:
    value: Any = 1
    for _ in range(500):
        value = [value, 1]
    wide = [value] * 100
    assert len(pretty_json(wide)) < 11 * _size(wide) + 1000
    assert pretty_json({"a": [1]}) == '{\n  "a": [\n    1\n  ]\n}'


@pytest.mark.parametrize("computed", [True, False])
def test_a_backup_holds_what_it_says(tmp_path: Path, computed: bool) -> None:
    path = tmp_path / "x.affine"
    db = sqlite3.connect(path)
    data = "data blob as (zeroblob(200000000))" if computed else "data blob"
    db.executescript(
        f"""
        create table meta (space_id text);
        insert into meta values ('{uuid4()}');
        create table snapshots (doc_id text, data blob);
        create table blobs (key text, mime text, size int, deleted_at int, {data});
        """  # noqa: S608 - fixed values
    )
    db.close()
    if computed:
        with pytest.raises(ArchiveError):
            Backup(path)
    else:
        Backup(path).close()


@pytest.mark.parametrize("compress", [gzip.compress, bz2.compress, lzma.compress])
def test_a_tar_compressed_in_several_streams_is_read_whole(tmp_path: Path, compress: Any) -> None:
    plain = io.BytesIO()
    with tarfile.open(fileobj=plain, mode="w") as tar:
        for name in ("a.md", "b.md"):
            info = tarfile.TarInfo(name)
            info.size = 70_000
            tar.addfile(info, io.BytesIO(name.encode() * 17_500))
    data = plain.getvalue()
    for cut in (len(data), 50_000):
        packed = compress(data[:cut]) + (compress(data[cut:]) if cut < len(data) else b"")
        out = io.BytesIO()
        assert archive_module._uncompressed(io.BytesIO(packed), out, 10_000_000, Room(tmp_path))
        assert out.getvalue() == data


@pytest.mark.parametrize(
    "text",
    [
        "[^1] " * 6000 + "\n\n[^1]: " + "x" * 30_000,
        "[a] " * 6000 + "\n\n[a]: https://a.example/" + "x" * 30_000,
        "[a *b* " + "c *d* " * 5000 + "](https://a.example/" + "x" * 30_000 + ")",
        "![a] " * 6000 + "\n\n[a]: https://a.example/" + "x" * 30_000,
        "[a] " * 6000 + "\n\n[a]: Missing" + "x" * 30_000,
        "<u><sup><sub><mark><s><b><i>" + "a\n" * 50_000,
    ],
)
def test_what_a_page_repeats_does_not_multiply_its_size(text: str) -> None:
    made = json.dumps(convert(text, _NoLinks(), Options("api")).doc)
    assert len(made) < 8_000_000


def test_a_long_page_of_links_is_converted() -> None:
    """Addresses written once each, whatever the format of their text."""
    address = "https://a.example/" + "x" * 90
    signed = "https://a.example/?signature=" + "x" * 1300
    for text in (
        "\n".join(f"- [**A** b `c` d]({address}{i})" for i in range(3000)),
        "\n".join(f"- [file]({signed}{i})" for i in range(1500)),
        "\n".join(f"- [site {i}]({address}{i})" for i in range(9000)),
        "\n".join(f"- <{address}{i}>" for i in range(9000)),
        "\n\n".join("***a** b* `c` ~~d~~\n" * 5 for i in range(4000)),
    ):
        out = convert(text, _NoLinks(), Options("api"))
        assert out.imported_blocks == 0, out.warnings


def test_the_titles_of_linked_pages_are_counted() -> None:
    class Titled(_NoLinks):
        def page(self, target: str) -> Any:
            return PageTarget(uuid4(), "T" * 500)

    made = convert("[[p]] " * 30_000, Titled(), Options("obsidian", obsidian=True))
    assert len(json.dumps(made.doc)) < 12_000_000


def test_columns_of_the_same_name_are_numbered_quickly() -> None:
    start = time.perf_counter()
    columns = [{"id": str(i), "type": "rich-text", "name": "Same"} for i in range(20_000)]
    made = affine.Snapshot._planned_database(
        SimpleNamespace(c=None),  # type: ignore[arg-type]
        "Base",
        columns,
        {},
        {},
        [],
    )
    assert [c.name for c in made.columns[:3]] == ["Same", "Same (2)", "Same (3)"]
    assert len({c.name for c in made.columns}) == 20_000
    assert time.perf_counter() - start < SECONDS
