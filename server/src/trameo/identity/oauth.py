"""OAuth 2.1 for MCP connectors (#498, ADR 0059): applications register themselves
(dynamic client registration), a person consents, the application gets a personal access
token of that person (ADR 0037), short-lived and renewed with a rotating refresh token.

Clients are public (no secret): the authorization code is bound to PKCE (S256) and to the
redirect address given at registration. Which applications may register, and whether OAuth
is offered at all, is the instance's policy, checked by the API.
"""

import base64
import hashlib
import ipaddress
import re
import secrets
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID

from sqlalchemy import delete, exists, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncEngine

from trameo.identity.credentials import token_hash
from trameo.identity.models import ApiToken, OAuthClient, OAuthCode, User
from trameo.identity.service import IdentityError, lock_account
from trameo.identity.tokens import MAX_TOKEN_NAME, TokenInfo, TokenService, new_secret

ACCESS_LIFETIME: Final = timedelta(hours=1)
# A refresh token lasts this long after its last use: an application left unused for longer
# must be authorised again.
REFRESH_LIFETIME: Final = timedelta(days=30)
CODE_LIFETIME: Final = timedelta(minutes=5)
MAX_CLIENTS: Final = 1000
MAX_REDIRECT_URIS: Final = 10
MAX_REDIRECT_URI: Final = 2000
# A client registered this long ago that holds no token is forgotten: a registration is
# followed by consent within minutes, so an unused one is soon abandoned (#674).
UNUSED_CLIENT: Final = timedelta(days=1)
REFRESH_PREFIX: Final = "trr_"
CODE_PREFIX: Final = "trc_"
_VERIFIER = re.compile(r"[A-Za-z0-9\-._~]{43,128}")
_CHALLENGE = re.compile(r"[A-Za-z0-9\-_]{43}")
# A private-use scheme (RFC 8252, 7.1): a reversed domain name, e.g. com.example.app.
_PRIVATE_SCHEME = re.compile(r"[a-z][a-z0-9+\-]*(\.[a-z0-9+\-]+)+")
# The authority of a web redirect address: a host name or an address, and a port. Nothing
# else (user part, backslash, escapes) that browsers and Python could read differently (#669).
_AUTHORITY = re.compile(
    r"(?:[A-Za-z0-9](?:[A-Za-z0-9\-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9\-]*[A-Za-z0-9])?)*"
    r"|\[[0-9A-Fa-f:.]+\])(?::[0-9]{1,5})?"
)
# What a redirect address may hold at all: printable ASCII without spaces nor backslashes.
_URI_CHARS = re.compile(r"[!-\[\]-~]+")


def _root(refresh_token: str) -> str:
    """The part every refresh token of a grant starts with: its first refresh token. The
    ones that follow add a new secret to it, after a dot."""
    return refresh_token.partition(".")[0]


class OAuthError(IdentityError):
    code = "invalid_request"


class InvalidClientMetadata(OAuthError):
    code = "invalid_client_metadata"


class InvalidRedirectUri(OAuthError):
    code = "invalid_redirect_uri"


class TooManyClients(OAuthError):
    code = "too_many_clients"


class InvalidGrant(OAuthError):
    code = "invalid_grant"


@dataclass(frozen=True, slots=True)
class ClientInfo:
    id: UUID
    name: str
    redirect_uris: tuple[str, ...]
    approved: bool
    created_at: datetime
    last_used_at: datetime | None
    # Tokens given to it, expired ones included.
    grants: int = 0

    @property
    def hosts(self) -> tuple[str, ...]:
        return tuple(sorted({redirect_host(uri) for uri in self.redirect_uris}))


@dataclass(frozen=True, slots=True)
class Grant:
    """What the token endpoint answers: the token, its refresh token, what is kept."""

    access_token: str
    refresh_token: str
    token: TokenInfo


def _loopback(host: str | None) -> bool:
    if host is None:
        return False
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _link_local(host: str | None) -> bool:
    try:
        return host is not None and ipaddress.ip_address(host).is_link_local
    except ValueError:
        return False


def redirect_host(uri: str) -> str:
    """The host a redirect address leads to, as shown to the person and checked against
    the administrator's list; for a private-use scheme, the scheme and a colon, whatever
    follows it: the application that owns the scheme is the one that receives the code
    (#669), and `claude.ai:` is never taken for the host `claude.ai` (#724)."""
    parts = urlsplit(uri)
    scheme = parts.scheme.lower()
    if scheme in ("http", "https"):
        return (parts.hostname or scheme).lower()
    return f"{scheme}:"


def check_redirect_uri(uri: object) -> str:
    """A redirect address an application may register: https, http on the loopback
    interface only, or a private-use scheme (native applications); never a fragment."""
    if not isinstance(uri, str) or not uri or len(uri) > MAX_REDIRECT_URI:
        raise InvalidRedirectUri("A redirect address is a URL")
    if not _URI_CHARS.fullmatch(uri):
        raise InvalidRedirectUri("A redirect address is a URL")
    try:
        parts = urlsplit(uri)
        parts.port  # noqa: B018 - checks the port
    except ValueError:
        raise InvalidRedirectUri("A redirect address is a URL") from None
    if parts.fragment or "#" in uri:
        raise InvalidRedirectUri("A redirect address has no fragment")
    # Read back unchanged, so that what is checked is what a browser opens (#669).
    if urlunsplit(parts) != uri:
        raise InvalidRedirectUri("A redirect address is a URL")
    scheme = parts.scheme.lower()
    if scheme in ("http", "https") and not _AUTHORITY.fullmatch(parts.netloc):
        raise InvalidRedirectUri("A redirect address is a URL")
    if parts.port == 0 or _link_local(parts.hostname):
        raise InvalidRedirectUri("A redirect address is a URL")
    if scheme == "https" and parts.hostname:
        return uri
    if scheme == "http" and _loopback(parts.hostname):
        return uri
    if _PRIVATE_SCHEME.fullmatch(scheme):
        return uri
    raise InvalidRedirectUri("Redirect addresses use https, or http on the loopback interface")


def _still_registrable(uri: str) -> bool:
    try:
        check_redirect_uri(uri)
        return True
    except InvalidRedirectUri:
        return False


def redirect_matches(registered: tuple[str, ...], given: str) -> bool:
    """The address given is one registered; on the loopback interface any port (RFC 8252,
    7.3: a native application listens on the port it gets). The address given is checked
    as at registration first: its host is then the one a browser opens (#695).

    Registered addresses are checked again against the current rules, so an address
    accepted under an older, looser check is no longer matched (#707)."""
    registered = tuple(uri for uri in registered if _still_registrable(uri))
    if given in registered:
        return True
    try:
        check_redirect_uri(given)
        asked = urlsplit(given)
        if asked.scheme != "http" or not _loopback(asked.hostname):
            return False
        for uri in registered:
            known = urlsplit(uri)
            if (
                known.scheme == "http"
                and known.hostname == asked.hostname
                and known.path == asked.path
                and known.query == asked.query
            ):
                return True
    except ValueError, InvalidRedirectUri:
        return False
    return False


def host_allowed(host: str, allowed: tuple[str, ...]) -> bool:
    """`host` (see `redirect_host`) is in the administrator's list: a host, `*.` and a
    domain for its subdomains, or a private-use scheme written with its colon."""
    for entry in allowed:
        entry = entry.lower()
        if (
            entry.startswith("*.")
            and not host.endswith(":")
            and host.endswith(entry[1:])
            and host != entry[2:]
        ):
            return True
        if host == entry:
            return True
    return False


def check_challenge(challenge: object, method: object) -> str:
    if method != "S256":
        raise OAuthError("PKCE with S256 is required")
    if not isinstance(challenge, str) or not _CHALLENGE.fullmatch(challenge):
        raise OAuthError("Invalid code_challenge")
    return challenge


def _pkce_ok(verifier: str, challenge: str) -> bool:
    if not _VERIFIER.fullmatch(verifier):
        return False
    digest = hashlib.sha256(verifier.encode()).digest()
    expected = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    return secrets.compare_digest(expected, challenge)


def normalize_client_name(name: object) -> str:
    value = " ".join(name.split()) if isinstance(name, str) else ""
    value = "".join(ch for ch in value if ch.isprintable())
    if not value:
        raise InvalidClientMetadata("client_name is required")
    return value[:MAX_TOKEN_NAME]


_CLIENT_COLUMNS = (
    OAuthClient.id,
    OAuthClient.name,
    OAuthClient.redirect_uris,
    OAuthClient.approved,
    OAuthClient.created_at,
    OAuthClient.last_used_at,
)


def _client(row: object, grants: int = 0) -> ClientInfo:
    return ClientInfo(
        id=row.id,  # type: ignore[attr-defined]
        name=row.name,  # type: ignore[attr-defined]
        redirect_uris=tuple(row.redirect_uris),  # type: ignore[attr-defined]
        approved=row.approved,  # type: ignore[attr-defined]
        created_at=row.created_at,  # type: ignore[attr-defined]
        last_used_at=row.last_used_at,  # type: ignore[attr-defined]
        grants=grants,
    )


class OAuthService:
    def __init__(self, engine: AsyncEngine, tokens: TokenService) -> None:
        self._engine = engine
        self._tokens = tokens

    # Clients.

    async def register(
        self, name: object, redirect_uris: object, *, approved: bool, ip: str | None
    ) -> ClientInfo:
        client_name = normalize_client_name(name)
        if not isinstance(redirect_uris, list) or not redirect_uris:
            raise InvalidRedirectUri("redirect_uris is required")
        if len(redirect_uris) > MAX_REDIRECT_URIS:
            raise InvalidRedirectUri(f"At most {MAX_REDIRECT_URIS} redirect addresses")
        uris = list(dict.fromkeys(check_redirect_uri(uri) for uri in redirect_uris))
        now = datetime.now(UTC)
        async with self._engine.begin() as conn:
            # Applications that registered and never got a token are forgotten.
            await conn.execute(
                delete(OAuthClient).where(
                    OAuthClient.created_at < now - UNUSED_CLIENT,
                    ~exists().where(ApiToken.oauth_client_id == OAuthClient.id),
                )
            )
            await conn.execute(delete(OAuthCode).where(OAuthCode.expires_at < now))
            # Grants whose refresh token has expired are dead; forget them (#675). Kept after
            # the sweep above, so a client still counts as used while its grant lingers.
            await conn.execute(
                delete(ApiToken).where(
                    ApiToken.oauth_client_id.is_not(None),
                    ApiToken.refresh_expires_at < now,
                )
            )
            await conn.execute(select(func.pg_advisory_xact_lock(0x0A07)))
            count = (await conn.execute(select(func.count()).select_from(OAuthClient))).scalar_one()
            if count >= MAX_CLIENTS:
                # Keep room for applications in use: forget the oldest registration that
                # never got a token rather than refuse a new one (#674). Only when every
                # registration is in use is a new one refused.
                oldest_unused = (
                    select(OAuthClient.id)
                    .where(~exists().where(ApiToken.oauth_client_id == OAuthClient.id))
                    .order_by(OAuthClient.created_at)
                    .limit(1)
                    .scalar_subquery()
                )
                freed = await conn.execute(
                    delete(OAuthClient).where(OAuthClient.id == oldest_unused)
                )
                if not freed.rowcount:
                    raise TooManyClients("Too many applications are registered")
            row = (
                await conn.execute(
                    insert(OAuthClient)
                    .values(name=client_name, redirect_uris=uris, approved=approved, created_ip=ip)
                    .returning(*_CLIENT_COLUMNS)
                )
            ).one()
        return _client(row)

    async def client(self, client_id: object) -> ClientInfo | None:
        try:
            ident = UUID(str(client_id))
        except ValueError:
            return None
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(select(*_CLIENT_COLUMNS).where(OAuthClient.id == ident))
            ).first()
        return _client(row) if row is not None else None

    async def clients(self) -> list[ClientInfo]:
        """Every registered application, those waiting for approval first."""
        grants = (
            select(func.count())
            .select_from(ApiToken)
            .where(ApiToken.oauth_client_id == OAuthClient.id)
            .scalar_subquery()
        )
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(*_CLIENT_COLUMNS, grants.label("grants")).order_by(
                    OAuthClient.approved, OAuthClient.created_at.desc()
                )
            )
            return [_client(row, row.grants) for row in rows]

    async def approve(self, client_id: UUID) -> bool:
        async with self._engine.begin() as conn:
            done = await conn.execute(
                update(OAuthClient).where(OAuthClient.id == client_id).values(approved=True)
            )
        return bool(done.rowcount)

    async def delete(self, client_id: UUID) -> list[bytes] | None:
        """Forgets an application and the tokens given to it; their digests, to close what
        they opened. None when there was no such application."""
        async with self._engine.begin() as conn:
            digests = (
                await conn.execute(
                    select(ApiToken.token_hash).where(ApiToken.oauth_client_id == client_id)
                )
            ).scalars()
            found = list(digests)
            gone = await conn.execute(delete(OAuthClient).where(OAuthClient.id == client_id))
        if not gone.rowcount:
            return None
        return [bytes(d) for d in found]

    async def revoke_grants(self, client_ids: Sequence[UUID]) -> list[bytes]:
        """Removes the grants of these applications, keeping the applications; returns the
        digests of the tokens removed, to close what they opened (#687)."""
        if not client_ids:
            return []
        async with self._engine.begin() as conn:
            removed = (
                await conn.execute(
                    delete(ApiToken)
                    .where(ApiToken.oauth_client_id.in_(client_ids))
                    .returning(ApiToken.token_hash)
                )
            ).scalars()
            return [bytes(d) for d in removed]

    # Authorization.

    async def issue_code(
        self,
        client: ClientInfo,
        user_id: UUID,
        *,
        redirect_uri: str,
        challenge: str,
        access: str,
        workspace_ids: list[UUID] | None,
        session: bytes,
    ) -> str:
        """`session`: the session that agrees; no code is given once it has ended."""
        code = CODE_PREFIX + secrets.token_urlsafe(32)
        now = datetime.now(UTC)
        async with self._engine.begin() as conn:
            await lock_account(conn, user_id, session=session)
            await conn.execute(
                insert(OAuthCode).values(
                    code_hash=token_hash(code),
                    client_id=client.id,
                    user_id=user_id,
                    redirect_uri=redirect_uri,
                    code_challenge=challenge,
                    access=access,
                    workspace_ids=sorted(set(workspace_ids)) if workspace_ids is not None else None,
                    expires_at=now + CODE_LIFETIME,
                )
            )
            await conn.execute(
                update(OAuthClient).where(OAuthClient.id == client.id).values(last_used_at=now)
            )
        return code

    async def exchange(
        self, client: ClientInfo, code: str, *, redirect_uri: str, verifier: str
    ) -> tuple[Grant, list[bytes]]:
        """The token for an authorization code, used once; and the digests of the grants it
        replaces, so their sessions close. A new consent of the same application for the
        person replaces the previous grant (#675)."""
        now = datetime.now(UTC)
        digest = token_hash(code)
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    select(*OAuthCode.__table__.c).where(OAuthCode.code_hash == digest)
                )
            ).first()
        if (
            row is None
            or row.client_id != client.id
            or row.expires_at <= now
            or row.redirect_uri != redirect_uri
            or not _pkce_ok(verifier, row.code_challenge)
        ):
            await self._forget_code(digest)
            raise InvalidGrant("Invalid, expired or used authorization code")
        async with self._engine.begin() as conn:
            replaced = (
                await conn.execute(
                    delete(ApiToken)
                    .where(
                        ApiToken.user_id == row.user_id,
                        ApiToken.oauth_client_id == client.id,
                    )
                    .returning(ApiToken.token_hash)
                )
            ).scalars()
            digests = [bytes(d) for d in replaced]
        refresh = REFRESH_PREFIX + secrets.token_urlsafe(32)
        try:
            secret, token = await self._tokens.create(
                row.user_id,
                name=client.name,
                access=row.access,
                workspace_ids=row.workspace_ids,
                expires_at=now + ACCESS_LIFETIME,
                oauth=(client.id, token_hash(refresh), now + REFRESH_LIFETIME),
                code=digest,
            )
        except IdentityError as exc:
            await self._forget_code(digest)
            raise InvalidGrant(str(exc)) from exc
        return Grant(secret, refresh, token), digests

    async def _forget_code(self, digest: bytes) -> None:
        """A code serves once, even badly."""
        async with self._engine.begin() as conn:
            await conn.execute(delete(OAuthCode).where(OAuthCode.code_hash == digest))

    async def refresh(self, client: ClientInfo, refresh_token: str) -> tuple[Grant, bytes]:
        """A new token and refresh token for a refresh token, which is used up; and the
        digest of the token replaced. A refresh token already used, however long ago, revokes
        the grant: one of the two holders stole it."""
        now = datetime.now(UTC)
        digest = token_hash(refresh_token)
        access = new_secret()
        root = _root(refresh_token)
        renewed = f"{root}.{secrets.token_urlsafe(32)}"
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    select(ApiToken.id, ApiToken.token_hash, ApiToken.refresh_expires_at)
                    .join(User, User.id == ApiToken.user_id)
                    .where(
                        ApiToken.refresh_hash == digest,
                        ApiToken.oauth_client_id == client.id,
                        User.disabled_at.is_(None),
                    )
                    .with_for_update(of=ApiToken)
                )
            ).first()
            if row is None:
                # Used before: whoever holds the current one may be the thief.
                await conn.execute(
                    delete(ApiToken).where(
                        ApiToken.previous_refresh_hash.in_((digest, token_hash(root))),
                        ApiToken.oauth_client_id == client.id,
                    )
                )
            elif row.refresh_expires_at is not None and row.refresh_expires_at > now:
                await conn.execute(
                    update(ApiToken)
                    .where(ApiToken.id == row.id)
                    .values(
                        token_hash=token_hash(access),
                        last_chars=access[-4:],
                        expires_at=now + ACCESS_LIFETIME,
                        refresh_hash=token_hash(renewed),
                        previous_refresh_hash=token_hash(root),
                        refresh_expires_at=now + REFRESH_LIFETIME,
                    )
                )
                await conn.execute(
                    update(OAuthClient).where(OAuthClient.id == client.id).values(last_used_at=now)
                )
        if row is None:
            raise InvalidGrant("Invalid or revoked refresh token")
        if row.refresh_expires_at is None or row.refresh_expires_at <= now:
            raise InvalidGrant("The refresh token has expired")
        token = await self._tokens.of_user_token(row.id)
        if token is None:  # revoked meanwhile
            raise InvalidGrant("Invalid or revoked refresh token")
        return Grant(access, renewed, token), bytes(row.token_hash)

    async def revoke(self, client: ClientInfo, token: str) -> bytes | None:
        """Revokes the grant of a token or refresh token of this client (RFC 7009)."""
        digest = token_hash(token)
        async with self._engine.begin() as conn:
            found = (
                await conn.execute(
                    delete(ApiToken)
                    .where(
                        ApiToken.oauth_client_id == client.id,
                        (ApiToken.token_hash == digest) | (ApiToken.refresh_hash == digest),
                    )
                    .returning(ApiToken.token_hash)
                )
            ).scalar_one_or_none()
        return bytes(found) if found is not None else None
