"""Archives and replies that take more room or time than their size says."""

import gzip
import io
import tarfile
import time
import zipfile
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from pycrdt import Doc, Map, XmlElement, XmlFragment

from trameo.ai.providers.base import ProviderError, read_body, read_lines
from trameo.api import page_merge
from trameo.api.page_merge import MergeError, merged_update
from trameo.core.network import ACCEPT_ENCODING, AddressPolicy, body_pieces, client_for
from trameo.transfer import archive as archive_module
from trameo.transfer import build_plan, workspace_archive
from trameo.transfer.archive import Archive, ArchiveError
from trameo.transfer.workspace_archive import (
    MAX_ARRAY,
    decode_doc,
    encode_doc,
    read_document,
    remapped_update,
)

MERGED = "11111111-1111-4111-8111-111111111111"
KEPT = "22222222-2222-4222-8222-222222222222"


def _tar(files: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return out.getvalue()


def _zip(files: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zipped:
        for name, data in files.items():
            zipped.writestr(name, data)
    return out.getvalue()


def _written(tmp_path: Path, data: bytes) -> Path:
    path = tmp_path / "archive"
    path.write_bytes(data)
    return path


def test_a_part_of_an_archive_is_a_zip(tmp_path: Path) -> None:
    part = gzip.compress(_tar({"a.md": b"a"}) + bytes(50_000_000))
    with pytest.raises(ArchiveError):
        Archive(_written(tmp_path, _zip({"Part-1.zip": part, "Part-2.zip": part})))
    # Parts that are zips are still read.
    inner = _zip({"a.md": b"a"})
    with Archive(_written(tmp_path, _zip({"Part-1.zip": inner}))) as archive:
        assert list(archive.entries) == ["a.md"]


def test_a_tar_of_many_small_streams_is_read_once(tmp_path: Path) -> None:
    path = _written(tmp_path, gzip.compress(b"") * 50_000)
    start = time.perf_counter()
    with pytest.raises(ArchiveError):
        Archive(path)
    assert time.perf_counter() - start < 5
    # Streams one after the other, with padding between them, still make one tar.
    tar = _tar({"a.md": b"a" * 3000, "b.md": b"b"})
    pieces = [tar[i : i + 700] for i in range(0, len(tar), 700)]
    data = b"\0\0\0".join(gzip.compress(piece) for piece in pieces)
    with Archive(_written(tmp_path, data)) as archive:
        assert sorted(archive.entries) == ["a.md", "b.md"]
        assert archive.entries["a.md"].read() == b"a" * 3000


def test_the_entries_of_a_zip_are_counted_before_they_are_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = bytearray(_zip({f"{i}.md": b"a" for i in range(5)}))
    end = data.rindex(b"PK\x05\x06")
    # It says it holds one entry.
    data[end + 8 : end + 12] = b"\x01\x00\x01\x00"
    monkeypatch.setattr(archive_module, "MAX_MEMBERS", 3)
    with pytest.raises(ArchiveError):
        Archive(_written(tmp_path, bytes(data)))
    # And that its directory is elsewhere.
    data[end + 16 : end + 20] = b"\xff\xff\xff\x7f"
    with pytest.raises(ArchiveError):
        Archive(_written(tmp_path, bytes(data)))


async def test_what_follows_a_compressed_reply_is_not_read() -> None:
    sent = 0

    async def body() -> AsyncIterator[bytes]:
        nonlocal sent
        yield gzip.compress(b"abc")
        for _ in range(1000):
            sent += 1
            yield bytes(64 * 1024)

    def reply(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-encoding": "gzip"}, content=body())

    async with (
        client_for(AddressPolicy.restricted(()), httpx.MockTransport(reply)) as client,
        client.stream("GET", "https://example.org/") as response,
    ):
        assert b"".join([piece async for piece in body_pieces(response)]) == b"abc"
    assert sent <= 1


def test_a_long_array_of_an_archive_is_refused_and_a_short_one_read_quickly() -> None:
    def document(count: int) -> dict[str, object]:
        return {"pages": {"map": {"k": {"array": [{"value": 1}] * count}}}}

    with pytest.raises(ArchiveError):
        decode_doc(document(MAX_ARRAY + 1))
    start = time.perf_counter()
    doc = decode_doc(document(MAX_ARRAY))
    assert time.perf_counter() - start < 2
    assert len(doc.get("pages", type=Map)["k"]) == MAX_ARRAY
    mixed = {
        "pages": {
            "map": {"k": {"array": [{"value": 1}, {"map": {"a": {"value": 2}}}, {"value": 3}]}}
        }
    }
    assert decode_doc(mixed).get("pages", type=Map)["k"].to_py() == [1.0, {"a": 2.0}, 3.0]


def _replying(body: bytes, encoding: str | None) -> httpx.AsyncClient:
    def reply(request: httpx.Request) -> httpx.Response:
        assert request.headers["accept-encoding"] == ACCEPT_ENCODING
        headers = {"content-encoding": encoding} if encoding else {}
        return httpx.Response(200, headers=headers, stream=httpx.ByteStream(body))

    return client_for(AddressPolicy.restricted(()), httpx.MockTransport(reply))


async def test_a_compressed_reply_is_uncompressed_piece_by_piece() -> None:
    plain = bytes(8 * 1024 * 1024)
    async with (
        _replying(gzip.compress(plain), "gzip") as client,
        client.stream("GET", "https://example.org/") as response,
    ):
        sizes = [len(piece) async for piece in body_pieces(response)]
    assert sum(sizes) == len(plain)
    assert max(sizes) <= 64 * 1024
    async with (
        _replying(gzip.compress(plain), "gzip") as client,
        client.stream("GET", "https://example.org/") as response,
    ):
        with pytest.raises(ProviderError):
            await read_body(response, 1000)
    async with (
        _replying(b"a\nb\n", None) as client,
        client.stream("GET", "https://example.org/") as response,
    ):
        assert [line async for line in read_lines(response)] == ["a", "b"]


async def test_the_lines_of_a_stream_do_not_depend_on_its_pieces() -> None:
    text = "a\r\nb\rc\n\n\u00e9d\r\n\r\ne".encode()
    expected = ["a", "b", "c", "", "\u00e9d", "", "e"]
    for step in range(1, len(text) + 1):

        async def pieces(step: int = step) -> AsyncIterator[bytes]:
            for start in range(0, len(text), step):
                yield text[start : start + step]

        response = httpx.Response(200, content=pieces())
        assert [line async for line in read_lines(response)] == expected


async def test_a_long_line_in_many_pieces_is_read_at_once() -> None:
    async def pieces() -> AsyncIterator[bytes]:
        for _ in range(300_000):
            yield b"a"

    started = time.perf_counter()
    lines = [line async for line in read_lines(httpx.Response(200, content=pieces()))]
    assert [len(line) for line in lines] == [300_000]
    assert time.perf_counter() - started < 10


@pytest.mark.parametrize("encoding", ["gzip, gzip", "br", "zstd", "gzip, br"])
async def test_a_reply_compressed_otherwise_is_not_read(encoding: str) -> None:
    body = gzip.compress(gzip.compress(bytes(1024 * 1024)))
    async with (
        _replying(body, encoding) as client,
        client.stream("GET", "https://example.org/") as response,
    ):
        with pytest.raises(httpx.DecodingError):
            async for _ in body_pieces(response):
                pass


def _linked(links: int, page: str) -> Doc[Any]:
    runs = [["é" if i % 2 else "b", {"link": {"href": f"/p/{page}?{i}"}}] for i in range(links)]
    paragraph = {"element": "paragraph", "attrs": {}, "children": [{"xmltext": runs}]}
    return decode_doc({"content": {"xml": [paragraph]}})


@pytest.mark.parametrize("links", [3, 8000])
def test_links_to_a_merged_page_are_rewritten_in_a_time_in_line_with_their_number(
    links: int,
) -> None:
    doc = _linked(links, MERGED)
    start = time.perf_counter()
    update = remapped_update(doc.get_update(), {MERGED: KEPT})
    assert time.perf_counter() - start < 3
    assert update is not None
    doc.apply_update(update)
    assert encode_doc(doc) == encode_doc(_linked(links, KEPT))
    assert remapped_update(doc.get_update(), {MERGED: KEPT}) is None


def test_a_merge_too_long_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    page = _linked(3, MERGED).get_update()
    target = Doc[Any]()
    target.apply_update(page)
    target.apply_update(merged_update(page, page, {MERGED: KEPT}))
    assert (
        encode_doc(target)["content"]["xml"] == 2 * (encode_doc(_linked(3, KEPT))["content"]["xml"])
    )
    monkeypatch.setattr(page_merge, "MAX_MERGED_BLOCKS", 0)
    with pytest.raises(MergeError):
        merged_update(page, page, {})


def test_a_long_text_with_one_link_keeps_its_items() -> None:
    runs: list[list[Any]] = [["ab", {"bold": True} if i % 2 else None] for i in range(2000)]
    runs.append(["c", {"link": {"href": f"/p/{MERGED}"}}])
    paragraph = {"element": "paragraph", "attrs": {}, "children": [{"xmltext": runs}]}
    doc = decode_doc({"content": {"xml": [paragraph]}})
    size = len(doc.get_update())
    update = remapped_update(doc.get_update(), {MERGED: KEPT})
    # Only the link is written, not the text: what points into it stays valid.
    assert update is not None
    assert len(update) < 1000 < size


def test_a_text_that_holds_an_element_is_changed_in_bounded_time() -> None:
    doc = _linked(8000, MERGED)
    text = doc.get("content", type=XmlFragment).children[0].children[0]
    text.insert_embed(0, XmlElement("mention"))
    start = time.perf_counter()
    assert remapped_update(doc.get_update(), {MERGED: KEPT}) is not None
    assert time.perf_counter() - start < 3


def test_a_document_of_empty_lists_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(workspace_archive, "MAX_CONTAINERS", 10)
    data = _zip(
        {
            "documents/a.json": b'{"pages": {"map": {}}}',
            "documents/b.json": b'{"pages": {"map": {"x": {"value": [' + b"[]," * 9 + b"[]]}}}}",
        }
    )
    with Archive(_written(tmp_path, data)) as archive:
        assert read_document(archive, "a") == {"pages": {"map": {}}}
        with pytest.raises(ArchiveError):
            read_document(archive, "b")


def test_the_folders_of_an_archive_are_counted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("trameo.transfer.sources.MAX_ENTRIES", 50)
    few = _written(tmp_path, _zip({f"{i}/a/b/n.md": b"x" for i in range(12)}))
    with Archive(few) as archive:
        plan, _ = build_plan("markdown", archive, 10**6)
    assert len(plan.items) == 48
    many = _written(tmp_path, _zip({f"{i}/a/b/n.md": b"x" for i in range(13)}))
    with Archive(many) as archive, pytest.raises(ArchiveError):
        build_plan("markdown", archive, 10**6)


def test_notes_of_very_deep_folders_are_kept(tmp_path: Path) -> None:
    path = _written(tmp_path, _zip({"a.md": b"x", "/".join(["d"] * 1_500) + "/n.md": b"x"}))
    with Archive(path) as archive:
        plan, _ = build_plan("markdown", archive, 10**6)
    assert len([i for i in plan.items if i.kind == "folder"]) == 100
    assert {i.title for i in plan.items if i.kind == "page"} == {"a", "n"}


def test_a_path_too_long_is_refused(tmp_path: Path) -> None:
    path = _written(tmp_path, _zip({"a" * 5_000 + "/n.md": b"x"}))
    with pytest.raises(ArchiveError, match="too long"):
        Archive(path)
