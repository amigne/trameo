"""Encryption of backups at rest (#295, ADR 0047): the former format.

New backups are sealed with age (`backup/age.py`, #590, ADR 0058). This format is kept to
read the backups it sealed, and to seal while the former settings are still used.

Two ways, chosen by the instance's settings:

- a secret key (`TRAMEO_BACKUP_KEY`): the server seals and reads back its backups, so the
  proof restores them like clear ones;
- a public key (`TRAMEO_BACKUP_PUBLIC_KEY`): the server seals but cannot read back; the
  private key (`TRAMEO_BACKUP_PRIVATE_KEY`) is given only to restore, or to prove an old
  backup again.

A sealed file: a header (magic, way, ephemeral public key, salt), then the content in
chunks of 1 MiB, each sealed with AES-256-GCM. The key of a file is derived (HKDF-SHA256)
from the secret key, or from an X25519 exchange with the public key, and a random salt:
it is never used for another file. The nonce counts the chunks, and the last chunk is
marked in the associated data, so that a file cut, reordered or changed does not open.
"""

import base64
import hashlib
import os
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Protocol

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

MAGIC = b"TRMBAK1\n"
SECRET, PUBLIC = 1, 2
_SALT = 16
_PUB = 32
HEADER = len(MAGIC) + 1 + _PUB + _SALT
CHUNK = 1024 * 1024
TAG = 16
_INFO = b"trameo backup v1"
# Prefixes of the keys as written in the settings: a key given in the wrong setting is
# recognized.
SECRET_PREFIX = "tbk-secret-"  # noqa: S105 - a prefix, not a key
PUBLIC_PREFIX = "tbk-public-"
PRIVATE_PREFIX = "tbk-private-"


class CryptoError(RuntimeError):
    pass


class Sealing(Protocol):
    """What the backup needs from a way of sealing: this format, or age."""

    @property
    def key_id(self) -> str: ...

    @property
    def can_open(self) -> bool: ...

    @property
    def mode_name(self) -> str: ...

    def sealed_size(self, size: int) -> int: ...

    def dump_name(self, clear: str) -> str: ...

    def seal_file(self, source: Path, target: Path) -> str: ...

    def open_file(self, source: Path, target: Path | None) -> str: ...


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(text: str, prefix: str, what: str) -> bytes:
    text = text.strip()
    if not text.startswith(prefix):
        raise CryptoError(f"{what}: expected a key starting with {prefix}")
    body = text[len(prefix) :]
    try:
        raw = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))
    except ValueError:
        raise CryptoError(f"{what}: not a valid key") from None
    if len(raw) != 32:
        raise CryptoError(f"{what}: not a valid key")
    return raw


def new_secret_key() -> str:
    return SECRET_PREFIX + _b64(secrets.token_bytes(32))


def new_key_pair() -> tuple[str, str]:
    """A private key and its public key, as written in the settings."""
    private = X25519PrivateKey.generate()
    raw_private = private.private_bytes(
        serialization.Encoding.Raw,
        serialization.PrivateFormat.Raw,
        serialization.NoEncryption(),
    )
    raw_public = private.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    return PRIVATE_PREFIX + _b64(raw_private), PUBLIC_PREFIX + _b64(raw_public)


def sealed_size(size: int) -> int:
    """Size of a sealed file holding `size` bytes."""
    chunks = max(1, -(-size // CHUNK))
    return HEADER + size + chunks * TAG


def _derive(material: bytes, salt: bytes, public: bytes) -> AESGCM:
    key = HKDF(hashes.SHA256(), 32, salt, _INFO + public).derive(material)
    return AESGCM(key)


def _nonce(index: int) -> bytes:
    return index.to_bytes(12, "big")


def _aad(last: bool) -> bytes:
    return b"last" if last else b"more"


@dataclass(frozen=True, slots=True)
class Sealer:
    """What the server holds: seals, and reads back when it has the means."""

    mode: int
    """`SECRET` or `PUBLIC`."""
    key: bytes
    """The secret key, or the public key."""
    private: bytes | None = None
    """The private key matching `key`, when given (`PUBLIC` only)."""

    @property
    def key_id(self) -> str:
        """Names the key (written in the manifest): never the key itself."""
        seen = self.key if self.mode == PUBLIC else hashlib.sha256(b"id" + self.key).digest()
        return hashlib.sha256(seen).hexdigest()[:16]

    @property
    def can_open(self) -> bool:
        return self.mode == SECRET or self.private is not None

    @property
    def mode_name(self) -> str:
        return "secret" if self.mode == SECRET else "public"

    def sealed_size(self, size: int) -> int:
        return sealed_size(size)

    def dump_name(self, clear: str) -> str:
        return clear + ".sealed"

    def _file_key(self, salt: bytes) -> tuple[AESGCM, bytes]:
        if self.mode == SECRET:
            return _derive(self.key, salt, b""), bytes(_PUB)
        ephemeral = X25519PrivateKey.generate()
        ephemeral_public = ephemeral.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )
        shared = ephemeral.exchange(X25519PublicKey.from_public_bytes(self.key))
        return _derive(shared, salt, ephemeral_public), ephemeral_public

    def seal(self, source: BinaryIO, target: BinaryIO) -> str:
        """Seals `source` into `target`; returns the digest of the clear content."""
        salt = secrets.token_bytes(_SALT)
        aead, ephemeral = self._file_key(salt)
        target.write(MAGIC + bytes([self.mode]) + ephemeral + salt)
        digest = hashlib.sha256()
        index = 0
        chunk = source.read(CHUNK)
        while True:
            following = source.read(CHUNK) if len(chunk) == CHUNK else b""
            last = not following
            digest.update(chunk)
            target.write(aead.encrypt(_nonce(index), chunk, _aad(last)))
            if last:
                return digest.hexdigest()
            chunk = following
            index += 1

    def open(self, source: BinaryIO, target: BinaryIO | None) -> str:
        """Opens a sealed `source` into `target` (or only checks it); returns the digest
        of the clear content. Raises `CryptoError` for a file changed, cut or sealed with
        another key."""
        header = source.read(HEADER)
        if len(header) != HEADER or not header.startswith(MAGIC):
            raise CryptoError("not a sealed backup file")
        mode = header[len(MAGIC)]
        ephemeral = header[len(MAGIC) + 1 : len(MAGIC) + 1 + _PUB]
        salt = header[-_SALT:]
        if mode != self.mode:
            raise CryptoError("sealed in another way than the one set")
        if mode == SECRET:
            aead = _derive(self.key, salt, b"")
        else:
            if self.private is None:
                raise CryptoError("the private key is needed to read this backup back")
            shared = X25519PrivateKey.from_private_bytes(self.private).exchange(
                X25519PublicKey.from_public_bytes(ephemeral)
            )
            aead = _derive(shared, salt, ephemeral)
        digest = hashlib.sha256()
        index = 0
        block = source.read(CHUNK + TAG)
        while True:
            following = source.read(CHUNK + TAG) if len(block) == CHUNK + TAG else b""
            last = not following
            try:
                clear = aead.decrypt(_nonce(index), block, _aad(last))
            except InvalidTag:
                raise CryptoError("sealed file changed, cut, or sealed with another key") from None
            digest.update(clear)
            if target is not None:
                target.write(clear)
            if last:
                return digest.hexdigest()
            block = following
            index += 1

    def seal_file(self, source: Path, target: Path) -> str:
        """Seals a file through a temporary one; returns the digest of the clear content."""
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f".{target.name}.{secrets.token_hex(4)}.tmp")
        try:
            with source.open("rb") as src, tmp.open("wb") as dst:
                digest = self.seal(src, dst)
            os.replace(tmp, target)
        finally:
            tmp.unlink(missing_ok=True)
        return digest

    def open_file(self, source: Path, target: Path | None) -> str:
        if target is None:
            with source.open("rb") as src:
                return self.open(src, None)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f".{target.name}.{secrets.token_hex(4)}.tmp")
        try:
            with source.open("rb") as src, tmp.open("wb") as dst:
                digest = self.open(src, dst)
            os.replace(tmp, target)
        finally:
            tmp.unlink(missing_ok=True)
        return digest


def sealer_from(
    secret_key: str | None, public_key: str | None, private_key: str | None = None
) -> Sealer | None:
    """The sealer the settings give, or None for clear backups. Raises `CryptoError` for
    a key that does not fit."""
    if secret_key and public_key:
        raise CryptoError("TRAMEO_BACKUP_KEY and TRAMEO_BACKUP_PUBLIC_KEY: set only one")
    if secret_key:
        return Sealer(SECRET, _unb64(secret_key, SECRET_PREFIX, "TRAMEO_BACKUP_KEY"))
    if public_key:
        public = _unb64(public_key, PUBLIC_PREFIX, "TRAMEO_BACKUP_PUBLIC_KEY")
        private = None
        if private_key:
            private = _unb64(private_key, PRIVATE_PREFIX, "TRAMEO_BACKUP_PRIVATE_KEY")
            matching = (
                X25519PrivateKey.from_private_bytes(private)
                .public_key()
                .public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
            )
            if matching != public:
                raise CryptoError("TRAMEO_BACKUP_PRIVATE_KEY does not match the public key")
        return Sealer(PUBLIC, public, private)
    if private_key:
        raise CryptoError("TRAMEO_BACKUP_PRIVATE_KEY needs TRAMEO_BACKUP_PUBLIC_KEY")
    return None
