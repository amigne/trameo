"""lib0-compatible encoding: reference values computed with lib0 (encoding.js)."""

import pytest

from trameo.sync.protocol import (
    MAX_AWARENESS_BYTES,
    AwarenessFrame,
    ProtocolError,
    SyncFrame,
    SyncStep,
    decode_frame,
    encode_awareness,
    encode_sync,
    encode_var_string,
    encode_var_uint,
)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0, b"\x00"),
        (127, b"\x7f"),
        (128, b"\x80\x01"),
        (300, b"\xac\x02"),
        (2**32, b"\x80\x80\x80\x80\x10"),
    ],
)
def test_var_uint_like_lib0(value: int, expected: bytes) -> None:
    assert encode_var_uint(value) == expected


def test_var_string_counts_utf8_bytes() -> None:
    # "é" is 1 character but 2 bytes: lib0 writes 2.
    assert encode_var_string("é") == b"\x02\xc3\xa9"


def test_sync_round_trip() -> None:
    frame = decode_frame(encode_sync("page-1", SyncStep.UPDATE, b"\x01\x02\x03"))
    assert frame == SyncFrame("page-1", SyncStep.UPDATE, b"\x01\x02\x03")


def test_awareness_round_trip() -> None:
    frame = decode_frame(encode_awareness("page-1", b"\x09"))
    assert frame == AwarenessFrame("page-1", b"\x09")


@pytest.mark.parametrize(
    "data",
    [
        b"",  # vide
        encode_var_string("../etc") + b"\x00\x00\x00",  # identifiant interdit
        encode_var_string("page") + b"\x07",  # type inconnu
        encode_var_string("page") + b"\x00\x09\x00",  # unknown step
        encode_var_string("page") + b"\x00\x02\x05\x01",  # announced length > data
    ],
)
def test_invalid_frames(data: bytes) -> None:
    with pytest.raises(ProtocolError):
        decode_frame(data)


def test_awareness_update_size_is_limited() -> None:
    """#206: presence is small; a bigger update would be copied to every peer."""
    assert decode_frame(encode_awareness("page-1", b"x" * MAX_AWARENESS_BYTES)).payload
    with pytest.raises(ProtocolError):
        decode_frame(encode_awareness("page-1", b"x" * (MAX_AWARENESS_BYTES + 1)))
