"""Encodage compatible lib0 : valeurs de référence calculées avec lib0 (encoding.js)."""

import pytest

from trameo.sync.protocol import (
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
def test_var_uint_comme_lib0(value: int, expected: bytes) -> None:
    assert encode_var_uint(value) == expected


def test_var_string_compte_les_octets_utf8() -> None:
    # « é » fait 1 caractère mais 2 octets : lib0 écrit 2.
    assert encode_var_string("é") == b"\x02\xc3\xa9"


def test_aller_retour_sync() -> None:
    frame = decode_frame(encode_sync("page-1", SyncStep.UPDATE, b"\x01\x02\x03"))
    assert frame == SyncFrame("page-1", SyncStep.UPDATE, b"\x01\x02\x03")


def test_aller_retour_awareness() -> None:
    frame = decode_frame(encode_awareness("page-1", b"\x09"))
    assert frame == AwarenessFrame("page-1", b"\x09")


@pytest.mark.parametrize(
    "data",
    [
        b"",  # vide
        encode_var_string("../etc") + b"\x00\x00\x00",  # identifiant interdit
        encode_var_string("page") + b"\x07",  # type inconnu
        encode_var_string("page") + b"\x00\x09\x00",  # étape inconnue
        encode_var_string("page") + b"\x00\x02\x05\x01",  # longueur annoncée > données
    ],
)
def test_trames_invalides(data: bytes) -> None:
    with pytest.raises(ProtocolError):
        decode_frame(data)
