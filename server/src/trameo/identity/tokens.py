"""Personal access tokens (ADR 0037): create, list, revoke, and resolve a request's token.

A token is `trm_` followed by 256 random bits; the database keeps only its digest and its
last four characters. It never grants more than its owner's rights: the scope returned with
the account (`TokenScope`) caps them for the request (`trameo.access.scope`).
"""

import secrets
from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final
from uuid import UUID

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncEngine

from trameo.core.token_scope import TOKEN_ACCESS, TokenAccess, TokenScope
from trameo.identity.credentials import token_hash
from trameo.identity.models import ApiToken, OAuthCode, User
from trameo.identity.service import (
    _USER_COLUMNS,
    IdentityError,
    SessionUser,
    _user,
    lock_account,
)

PREFIX: Final = "trm_"
MAX_TOKEN_NAME: Final = 100
# Tokens one account may hold.
MAX_TOKENS: Final = 50
# The last use is written at most this often, not on every request.
TOKEN_TOUCH: Final = timedelta(minutes=1)


class InvalidTokenName(IdentityError):
    code = "invalid_token_name"


class InvalidTokenAccess(IdentityError):
    code = "invalid_token_access"


class InvalidTokenExpiry(IdentityError):
    code = "invalid_token_expiry"


class CodeUsed(IdentityError):
    code = "code_used"


class TooManyTokens(IdentityError):
    code = "too_many_tokens"


@dataclass(frozen=True, slots=True)
class TokenInfo:
    id: UUID
    user_id: UUID
    name: str
    last_chars: str
    access: TokenAccess
    workspace_ids: tuple[UUID, ...] | None
    created_at: datetime
    expires_at: datetime | None
    last_used_at: datetime | None
    last_used_ip: str | None
    # Given to an application through OAuth (#498): renewed until `refresh_expires_at`.
    oauth_client_id: UUID | None = None
    refresh_expires_at: datetime | None = None

    @property
    def expired(self) -> bool:
        end = self.refresh_expires_at if self.oauth_client_id is not None else self.expires_at
        return end is not None and end <= datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class OwnedToken:
    """A token and its owner, for the administration of the instance."""

    token: TokenInfo
    owner_name: str
    owner_email: str


def new_secret() -> str:
    return PREFIX + secrets.token_urlsafe(32)


def looks_like_token(value: str) -> bool:
    return value.startswith(PREFIX) and 0 < len(value) <= 128


def normalize_token_name(name: str) -> str:
    value = " ".join(name.split())
    if not value or len(value) > MAX_TOKEN_NAME:
        raise InvalidTokenName(
            f"The name must have 1 to {MAX_TOKEN_NAME} characters", max=MAX_TOKEN_NAME
        )
    return value


_COLUMNS = (
    ApiToken.id,
    ApiToken.user_id,
    ApiToken.name,
    ApiToken.last_chars,
    ApiToken.access,
    ApiToken.workspace_ids,
    ApiToken.created_at,
    ApiToken.expires_at,
    ApiToken.last_used_at,
    ApiToken.last_used_ip,
    ApiToken.oauth_client_id,
    ApiToken.refresh_expires_at,
)


def _info(row: object) -> TokenInfo:
    ids = row.workspace_ids  # type: ignore[attr-defined]
    ip = row.last_used_ip  # type: ignore[attr-defined]
    return TokenInfo(
        id=row.id,  # type: ignore[attr-defined]
        user_id=row.user_id,  # type: ignore[attr-defined]
        name=row.name,  # type: ignore[attr-defined]
        last_chars=row.last_chars,  # type: ignore[attr-defined]
        access=row.access,  # type: ignore[attr-defined]
        workspace_ids=tuple(ids) if ids is not None else None,
        created_at=row.created_at,  # type: ignore[attr-defined]
        expires_at=row.expires_at,  # type: ignore[attr-defined]
        last_used_at=row.last_used_at,  # type: ignore[attr-defined]
        last_used_ip=str(ip) if ip is not None else None,
        oauth_client_id=row.oauth_client_id,  # type: ignore[attr-defined]
        refresh_expires_at=row.refresh_expires_at,  # type: ignore[attr-defined]
    )


class TokenService:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def create(
        self,
        user_id: UUID,
        *,
        name: str,
        access: str,
        workspace_ids: Collection[UUID] | None,
        expires_at: datetime | None,
        oauth: tuple[UUID, bytes, datetime] | None = None,
        code: bytes | None = None,
        password_hash: str | None = None,
        session: bytes | None = None,
        replaced: list[bytes] | None = None,
    ) -> tuple[str, TokenInfo]:
        """Creates a token; returns its secret, shown once, and what is kept of it. The
        caller checks that `workspace_ids` are workspaces of the account. `oauth`: the
        client, the digest of the refresh token and its end, for a token given to an
        application (#498). `code`: the digest of the authorization code it is given for,
        used up along with it: a password changed meanwhile removes one or the other.
        `password_hash`: the digest the password was checked against (`SignIn`).
        `session`: the session that asks; nothing is created once it has ended.
        `replaced`: with `oauth`, the previous grants of the application for the account go
        in the same transaction, so that they stay if it fails (#909); receives their
        digests."""
        name = normalize_token_name(name)
        if access not in TOKEN_ACCESS:
            raise InvalidTokenAccess("Unknown access")
        if expires_at is not None and expires_at <= datetime.now(UTC):
            raise InvalidTokenExpiry("The expiry date must be in the future")
        secret = new_secret()
        async with self._engine.begin() as conn:
            # One account at a time: two creations cannot both pass the limit.
            await lock_account(conn, user_id, password_hash, session)
            if code is not None:
                used = await conn.execute(delete(OAuthCode).where(OAuthCode.code_hash == code))
                if not used.rowcount:
                    raise CodeUsed("Invalid, expired or used authorization code")
            # Grants of applications whose refresh token has expired are dead; remove them so
            # they no longer count toward the account's limit (#675).
            await conn.execute(
                delete(ApiToken).where(
                    ApiToken.user_id == user_id,
                    ApiToken.oauth_client_id.is_not(None),
                    ApiToken.refresh_expires_at <= datetime.now(UTC),
                )
            )
            if oauth is not None and replaced is not None:
                gone = await conn.execute(
                    delete(ApiToken)
                    .where(ApiToken.user_id == user_id, ApiToken.oauth_client_id == oauth[0])
                    .returning(ApiToken.token_hash)
                )
                replaced.extend(bytes(digest) for digest in gone.scalars())
            held = (
                await conn.execute(
                    select(func.count()).select_from(ApiToken).where(ApiToken.user_id == user_id)
                )
            ).scalar_one()
            if held >= MAX_TOKENS:
                raise TooManyTokens(
                    f"An account may hold {MAX_TOKENS} tokens at most", max=MAX_TOKENS
                )
            row = (
                await conn.execute(
                    insert(ApiToken)
                    .values(
                        user_id=user_id,
                        name=name,
                        token_hash=token_hash(secret),
                        last_chars=secret[-4:],
                        access=access,
                        workspace_ids=sorted(set(workspace_ids))
                        if workspace_ids is not None
                        else None,
                        expires_at=expires_at,
                        oauth_client_id=oauth[0] if oauth else None,
                        refresh_hash=oauth[1] if oauth else None,
                        refresh_expires_at=oauth[2] if oauth else None,
                    )
                    .returning(*_COLUMNS)
                )
            ).one()
        return secret, _info(row)

    async def of_user(self, user_id: UUID) -> list[TokenInfo]:
        """The account's tokens, expired ones included, most recent first."""
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(*_COLUMNS)
                .where(ApiToken.user_id == user_id)
                .order_by(ApiToken.created_at.desc())
            )
            return [_info(row) for row in rows]

    async def of_user_token(self, token_id: UUID) -> TokenInfo | None:
        async with self._engine.connect() as conn:
            row = (await conn.execute(select(*_COLUMNS).where(ApiToken.id == token_id))).first()
        return _info(row) if row is not None else None

    async def all(self) -> list[OwnedToken]:
        """Every token of the instance with its owner, most recently used first."""
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(*_COLUMNS, User.name.label("owner_name"), User.email.label("owner_email"))
                .join(User, User.id == ApiToken.user_id)
                .order_by(ApiToken.last_used_at.desc().nulls_last(), ApiToken.created_at.desc())
            )
            return [OwnedToken(_info(row), row.owner_name, row.owner_email) for row in rows]

    async def revoke(self, token_id: UUID, *, user_id: UUID | None = None) -> bytes | None:
        """Deletes a token: one of `user_id`'s, or any one when None (administrator).
        Returns its digest, to close what it opened (`Services.revoke_session`); None when
        there was no such token."""
        async with self._engine.begin() as conn:
            stmt = delete(ApiToken).where(ApiToken.id == token_id)
            if user_id is not None:
                stmt = stmt.where(ApiToken.user_id == user_id)
            digest = (await conn.execute(stmt.returning(ApiToken.token_hash))).scalar_one_or_none()
            return bytes(digest) if digest is not None else None

    async def resolve(
        self, secret: str, ip: str | None = None, *, saving: bool = False
    ) -> SessionUser | None:
        """The account behind a token and the token's limits, if the token is valid and
        its owner may act: not disabled, no temporary password to change. `saving`: also a
        token that only saves to the reading list (ADR 0060), unknown everywhere else."""
        if not looks_like_token(secret):
            return None
        return await self.resolve_digest(token_hash(secret), ip, saving=saving)

    async def resolve_digest(
        self, digest: bytes, ip: str | None = None, *, saving: bool = False
    ) -> SessionUser | None:
        """Like `resolve`, from the digest of the token: the sync tickets of the native
        clients (ADR 0041) keep the digest, never the token."""
        now = datetime.now(UTC)
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    select(
                        *_USER_COLUMNS,
                        ApiToken.id.label("token_id"),
                        ApiToken.access,
                        ApiToken.workspace_ids,
                        ApiToken.last_used_at,
                        ApiToken.oauth_client_id,
                    )
                    .join(ApiToken, ApiToken.user_id == User.id)
                    .where(
                        ApiToken.token_hash == digest,
                        (ApiToken.expires_at.is_(None)) | (ApiToken.expires_at > now),
                        User.disabled_at.is_(None),
                    )
                )
            ).first()
        if row is None or (row.access == "save" and not saving):
            return None
        user = _user(row)
        if user.must_change_password:
            return None
        if row.last_used_at is None or now - row.last_used_at > TOKEN_TOUCH:
            async with self._engine.begin() as conn:
                await conn.execute(
                    update(ApiToken)
                    .where(ApiToken.id == row.token_id)
                    .values(last_used_at=now, last_used_ip=ip)
                )
        ids = row.workspace_ids
        scope = TokenScope(
            token_id=row.token_id,
            user_id=user.id,
            access=row.access,
            workspaces=frozenset(ids) if ids is not None else None,
            connector=row.oauth_client_id is not None,
            oauth_client_id=row.oauth_client_id,
        )
        return SessionUser(user, digest, scope)
