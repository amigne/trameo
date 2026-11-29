"""Mots de passe (Argon2id) et jetons aléatoires.

Le hachage Argon2 prend plusieurs dizaines de millisecondes de calcul : il s'exécute dans
un fil séparé pour ne pas bloquer la boucle d'événements.
"""

import asyncio
import hashlib
import hmac
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

# Paramètres recommandés par la RFC 9106 (profil « mémoire réduite ») : 64 Mio, 3 passes.
_hasher = PasswordHasher()

# Empreinte d'un mot de passe quelconque : la vérifier quand l'adresse est inconnue évite
# de révéler, par le temps de réponse, quelles adresses ont un compte.
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))

MIN_PASSWORD = 8
MAX_PASSWORD = 256


class WeakPassword(ValueError):
    pass


def check_password_policy(password: str) -> None:
    if len(password) < MIN_PASSWORD:
        raise WeakPassword(f"au moins {MIN_PASSWORD} caractères")
    if len(password) > MAX_PASSWORD:
        raise WeakPassword(f"au plus {MAX_PASSWORD} caractères")


async def hash_password(password: str) -> str:
    return await asyncio.to_thread(_hasher.hash, password)


def _verify(password_hash: str | None, password: str) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except VerificationError, InvalidHashError:
        return False


async def verify_password(password_hash: str | None, password: str) -> bool:
    """Vrai si le mot de passe correspond. `None` (compte inconnu) prend le même temps."""
    return await asyncio.to_thread(_verify, password_hash, password)


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def new_token() -> str:
    """Jeton de 256 bits, sûr dans une URL ou un cookie."""
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> bytes:
    """Empreinte stockée en base : une fuite de la base ne donne pas les jetons."""
    return hashlib.sha256(token.encode()).digest()


def new_setup_code() -> str:
    """Code lisible, à recopier depuis le journal : 4 groupes de 4 caractères."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # sans 0/O ni 1/I
    raw = "".join(secrets.choice(alphabet) for _ in range(16))
    return "-".join(raw[i : i + 4] for i in range(0, 16, 4))


def normalize_setup_code(code: str) -> str:
    cleaned = "".join(c for c in code.upper() if c.isalnum())
    return "-".join(cleaned[i : i + 4] for i in range(0, len(cleaned), 4))


def same_hash(a: bytes, b: bytes) -> bool:
    return hmac.compare_digest(a, b)
