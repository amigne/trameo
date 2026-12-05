"""Passwords (Argon2id) and random tokens.

Argon2 hashing takes several tens of milliseconds of computation: it runs in a separate
thread so as not to block the event loop.
"""

import asyncio
import hashlib
import hmac
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from trameo.core.errors import UserError

# Parameters recommended by RFC 9106 ("low memory" profile): 64 MiB, 3 passes.
_hasher = PasswordHasher()

# Digest of an arbitrary password: checking it when the address is unknown avoids
# revealing, through the response time, which addresses have an account.
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))

MIN_PASSWORD = 8
MAX_PASSWORD = 256


class WeakPassword(UserError, ValueError):
    code = "password_too_short"


def check_password_policy(password: str) -> None:
    if len(password) < MIN_PASSWORD:
        raise WeakPassword(f"At least {MIN_PASSWORD} characters", min=MIN_PASSWORD)
    if len(password) > MAX_PASSWORD:
        raise WeakPassword(
            f"At most {MAX_PASSWORD} characters", code="password_too_long", max=MAX_PASSWORD
        )


async def hash_password(password: str) -> str:
    return await asyncio.to_thread(_hasher.hash, password)


def _verify(password_hash: str | None, password: str) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except VerificationError, InvalidHashError:
        return False


async def verify_password(password_hash: str | None, password: str) -> bool:
    """True if the password matches. `None` (unknown account) takes the same time."""
    return await asyncio.to_thread(_verify, password_hash, password)


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def new_token() -> str:
    """256-bit token, safe in a URL or a cookie."""
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> bytes:
    """Digest stored in the database: a leak of the database does not give the tokens."""
    return hashlib.sha256(token.encode()).digest()


def new_setup_code() -> str:
    """Readable code, to copy from the log: 4 groups of 4 characters."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # without 0/O or 1/I
    raw = "".join(secrets.choice(alphabet) for _ in range(16))
    return "-".join(raw[i : i + 4] for i in range(0, 16, 4))


def new_temporary_password() -> str:
    """Password given by an administrator (#39): readable, about 80 bits."""
    return new_setup_code()


def normalize_setup_code(code: str) -> str:
    cleaned = "".join(c for c in code.upper() if c.isalnum())
    return "-".join(cleaned[i : i + 4] for i in range(0, len(cleaned), 4))


def same_hash(a: bytes, b: bytes) -> bool:
    return hmac.compare_digest(a, b)
