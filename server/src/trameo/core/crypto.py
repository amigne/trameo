"""Encryption of the secrets stored by the server (ADR 0032): AI provider keys, and later
the settings of notification channels, webhooks…

Each secret is encrypted with AES-256-GCM under the instance master key `TRAMEO_SECRETS_KEY`
(formerly `TRAMEO_AI_KEY`), with a random nonce and a context as associated data: a
ciphertext copied onto another row, or used for another purpose, does not decrypt. A new
kind of secret starts its context with its purpose (`notification-channel:<id>`…); the AI
keys keep the context they had before (their row's identity, which starts with a UUID). A
ciphertext records the id of the master key that made it, so that secrets can be
re-encrypted under a new master key (`trameo rotate-secrets-key`).
"""

import base64
import binascii
import hashlib
import os
import secrets
from dataclasses import dataclass

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

KEY_BYTES = 32
NONCE_BYTES = 12


class MasterKeyError(ValueError):
    """The master key given in the environment is not 32 bytes in base64."""


class Unreadable(Exception):
    """A ciphertext made by a master key that is not configured, or altered."""


def generate_master_key() -> str:
    return base64.b64encode(secrets.token_bytes(KEY_BYTES)).decode("ascii")


def parse_master_key(text: str) -> bytes:
    try:
        raw = base64.b64decode(text.strip(), validate=True)
    except (binascii.Error, ValueError) as exc:
        raise MasterKeyError("TRAMEO_SECRETS_KEY is not valid base64") from exc
    if len(raw) != KEY_BYTES:
        raise MasterKeyError(f"TRAMEO_SECRETS_KEY must hold {KEY_BYTES} bytes, not {len(raw)}")
    return raw


def master_id(key: bytes) -> str:
    """A short, public fingerprint of a master key: which one encrypted a row. The prefix
    dates from when the key only served AI; changing it would orphan every stored secret."""
    return hashlib.sha256(b"trameo-ai-master:" + key).hexdigest()[:16]


@dataclass(frozen=True, slots=True)
class Sealed:
    master_id: str
    data: bytes


class KeyBox:
    """Encrypts with the current master key; decrypts with the current or the previous one."""

    def __init__(self, current: bytes, previous: bytes | None = None) -> None:
        self._current = (master_id(current), AESGCM(current))
        self._keys = {self._current[0]: self._current[1]}
        if previous is not None:
            self._keys.setdefault(master_id(previous), AESGCM(previous))

    @classmethod
    def from_settings(cls, current: str | None, previous: str | None = None) -> KeyBox | None:
        """None without a master key: features that store secrets are unavailable."""
        if not current or not current.strip():
            return None
        old = parse_master_key(previous) if previous and previous.strip() else None
        return cls(parse_master_key(current), old)

    @property
    def current_id(self) -> str:
        return self._current[0]

    def knows(self, key_id: str) -> bool:
        return key_id in self._keys

    def seal(self, secret: str, context: str) -> Sealed:
        nonce = os.urandom(NONCE_BYTES)
        data = self._current[1].encrypt(nonce, secret.encode("utf-8"), context.encode("utf-8"))
        return Sealed(self._current[0], nonce + data)

    def open(self, sealed: Sealed, context: str) -> str:
        cipher = self._keys.get(sealed.master_id)
        if cipher is None or len(sealed.data) <= NONCE_BYTES:
            raise Unreadable(sealed.master_id)
        nonce, data = sealed.data[:NONCE_BYTES], sealed.data[NONCE_BYTES:]
        try:
            return cipher.decrypt(nonce, data, context.encode("utf-8")).decode("utf-8")
        except InvalidTag as exc:
            raise Unreadable(sealed.master_id) from exc


def hint(secret: str) -> str:
    """The last four characters, shown to recognise a key; nothing for a short one."""
    secret = secret.strip()
    return secret[-4:] if len(secret) >= 12 else ""
