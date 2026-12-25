"""Archives and replies that take more room or time than their size says."""

import gzip
import io
import tarfile
import time
import zipfile
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from pycrdt import Map

from trameo.ai.providers.base import ProviderError, read_body, read_lines
from trameo.core.network import ACCEPT_ENCODING, AddressPolicy, body_pieces, client_for
from trameo.transfer import archive as archive_module
from trameo.transfer.archive import Archive, ArchiveError
from trameo.transfer.workspace_archive import MAX_ARRAY, decode_doc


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
