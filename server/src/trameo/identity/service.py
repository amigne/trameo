"""Public service of the identity module: accounts, sessions, invitations, first account."""

import hashlib
import logging
import re
from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, func, insert, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from trameo.core.errors import UserError
from trameo.core.token_scope import TokenScope
from trameo.identity.credentials import (
    check_password_policy,
    hash_password,
    needs_rehash,
    new_setup_code,
    new_temporary_password,
    new_token,
    normalize_setup_code,
    same_hash,
    token_hash,
    verify_password,
)
from trameo.identity.models import ApiToken, Invitation, OAuthCode, Session, SetupCode, User
from trameo.identity.preferences import DEFAULT_PREFERENCES, Preferences

logger = logging.getLogger(__name__)

# A session without activity for this long expires; each visit extends it.
SESSION_IDLE = timedelta(days=30)
# A session expires this long after sign-in, even in daily use (#158).
SESSION_LIFETIME = timedelta(days=90)
# The last-visit date is written only once per period, not on every request.
SESSION_TOUCH = timedelta(hours=1)
INVITATION_TTL = timedelta(days=7)
# A temporary password issued by an administrator signs in for this long (#127).
TEMPORARY_PASSWORD_TTL = timedelta(days=7)

# Advisory lock that serializes the creation of the first account.
_SETUP_LOCK = 0x7472_616D_656F_0004
# Advisory lock that serializes the changes of administrators: one always remains.
_ADMIN_LOCK = 0x7472_616D_656F_0039

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_EMAIL = 320
MAX_NAME = 200


class IdentityError(UserError):
    """An expected error, shown to the person (ADR 0027)."""


class InvalidEmail(IdentityError):
    code = "invalid_email"


class InvalidName(IdentityError):
    code = "invalid_name"


class EmailTaken(IdentityError):
    code = "email_taken"


class SetupClosed(IdentityError):
    code = "setup_closed"


class BadSetupCode(IdentityError):
    code = "bad_setup_code"


class InvitationInvalid(IdentityError):
    code = "invitation_invalid"


class TemporaryPasswordExpired(IdentityError):
    """The temporary password issued by an administrator is past its lifetime (#127)."""

    code = "temporary_password_expired"


class WrongPassword(IdentityError):
    code = "wrong_password"


class LastAdmin(IdentityError):
    code = "last_admin"


def normalize_email(email: str) -> str:
    value = email.strip().lower()
    if len(value) > MAX_EMAIL or not _EMAIL.match(value):
        raise InvalidEmail("Invalid email address")
    return value


def normalize_name(name: str) -> str:
    value = " ".join(name.split())
    if not value or len(value) > MAX_NAME:
        raise InvalidName(f"The name must have 1 to {MAX_NAME} characters", max=MAX_NAME)
    return value


@dataclass(frozen=True, slots=True)
class UserInfo:
    id: UUID
    email: str
    name: str
    is_admin: bool
    preferences: Preferences = DEFAULT_PREFERENCES
    disabled: bool = False
    created_at: datetime | None = None
    # Set while the password is a temporary one (#127).
    temporary_password_until: datetime | None = None

    @property
    def must_change_password(self) -> bool:
        return self.temporary_password_until is not None


@dataclass(frozen=True, slots=True)
class SignIn:
    """An account whose password was just checked, with the digest it was checked against:
    what is opened for it is refused once that password is no longer the account's."""

    user: UserInfo
    password_hash: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class SessionUser:
    """User of a request, with the digest of their session (to close it), or of the
    personal access token it runs with (ADR 0037): `token` is then set."""

    user: UserInfo
    session: bytes
    token: TokenScope | None = None


@dataclass(frozen=True, slots=True)
class SessionInfo:
    """An open session of an account, as its owner sees it (#148)."""

    id: str
    user_agent: str | None
    signed_in_at: datetime
    last_seen_at: datetime
    digest: bytes


def session_id(digest: bytes) -> str:
    """Public id of a session: derived from its digest, which never leaves the server."""
    return hashlib.sha256(b"trameo-session:" + digest).hexdigest()[:32]


@dataclass(frozen=True, slots=True)
class InvitationInfo:
    id: UUID
    email: str | None
    workspace_id: UUID | None
    role: str | None
    created_by: UUID
    created_at: datetime
    expires_at: datetime
    accepted_at: datetime | None


class SessionEnded(IdentityError):
    code = "session_ended"


async def lock_account(
    conn: AsyncConnection,
    user_id: UUID,
    password_hash: str | None = None,
    session: bytes | None = None,
) -> None:
    """Holds the account until the end of the transaction. `password_hash`: the digest its
    password was checked against; `session`: the session that asks. A change of password, or
    an account disabled, then comes either before, and is seen here, or after, and removes
    what this transaction adds."""
    row = (
        await conn.execute(
            select(User.password_hash, User.disabled_at).where(User.id == user_id).with_for_update()
        )
    ).first()
    if password_hash is not None and (
        row is None or row.password_hash != password_hash or row.disabled_at is not None
    ):
        raise WrongPassword("Incorrect address or password")
    if session is not None:
        open_still = await conn.scalar(
            select(Session.user_id).where(Session.token_hash == session, Session.user_id == user_id)
        )
        if open_still is None or row is None or row.disabled_at is not None:
            raise SessionEnded("This session has ended: sign in again")


def _user(row: object) -> UserInfo:
    return UserInfo(
        id=row.id,  # type: ignore[attr-defined]
        email=row.email,  # type: ignore[attr-defined]
        name=row.name,  # type: ignore[attr-defined]
        is_admin=row.is_admin,  # type: ignore[attr-defined]
        preferences=Preferences.of(row.preferences),  # type: ignore[attr-defined]
        disabled=row.disabled_at is not None,  # type: ignore[attr-defined]
        created_at=row.created_at,  # type: ignore[attr-defined]
        temporary_password_until=row.temporary_password_until,  # type: ignore[attr-defined]
    )


def _invitation(row: object) -> InvitationInfo:
    return InvitationInfo(
        id=row.id,  # type: ignore[attr-defined]
        email=row.email,  # type: ignore[attr-defined]
        workspace_id=row.workspace_id,  # type: ignore[attr-defined]
        role=row.role,  # type: ignore[attr-defined]
        created_by=row.created_by,  # type: ignore[attr-defined]
        created_at=row.created_at,  # type: ignore[attr-defined]
        expires_at=row.expires_at,  # type: ignore[attr-defined]
        accepted_at=row.accepted_at,  # type: ignore[attr-defined]
    )


_USER_COLUMNS = (
    User.id,
    User.email,
    User.name,
    User.is_admin,
    User.preferences,
    User.disabled_at,
    User.created_at,
    User.temporary_password_until,
)
# An administrator who can act: a disabled one does not count.
_ACTIVE_ADMIN = User.is_admin.is_(True) & User.disabled_at.is_(None)


class IdentityService:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    # --- accounts ---------------------------------------------------------------

    async def count_users(self) -> int:
        async with self._engine.connect() as conn:
            return int((await conn.execute(select(func.count()).select_from(User))).scalar_one())

    async def get_user(self, user_id: UUID) -> UserInfo | None:
        async with self._engine.connect() as conn:
            row = (await conn.execute(select(*_USER_COLUMNS).where(User.id == user_id))).first()
            return None if row is None else _user(row)

    async def find_by_email(self, email: str) -> UserInfo | None:
        try:
            value = normalize_email(email)
        except InvalidEmail:
            return None
        async with self._engine.connect() as conn:
            row = (await conn.execute(select(*_USER_COLUMNS).where(User.email == value))).first()
            return None if row is None else _user(row)

    async def users_by_ids(self, ids: list[UUID]) -> dict[UUID, UserInfo]:
        if not ids:
            return {}
        async with self._engine.connect() as conn:
            rows = await conn.execute(select(*_USER_COLUMNS).where(User.id.in_(ids)))
            return {row.id: _user(row) for row in rows}

    @staticmethod
    async def active_among(conn: AsyncConnection, ids: Collection[UUID]) -> set[UUID]:
        """The accounts, among `ids`, that are not disabled."""
        rows = await conn.execute(
            select(User.id).where(User.id.in_(ids), User.disabled_at.is_(None))
        )
        return set(rows.scalars())

    async def list_users(self) -> list[UserInfo]:
        async with self._engine.connect() as conn:
            rows = await conn.execute(select(*_USER_COLUMNS).order_by(User.created_at, User.id))
            return [_user(row) for row in rows]

    async def _insert_user(
        self, conn: AsyncConnection, email: str, name: str, password: str, *, is_admin: bool
    ) -> UserInfo:
        email = normalize_email(email)
        name = normalize_name(name)
        check_password_policy(password)
        password_hash = await hash_password(password)
        try:
            async with conn.begin_nested():
                row = (
                    await conn.execute(
                        insert(User)
                        .values(
                            email=email, name=name, password_hash=password_hash, is_admin=is_admin
                        )
                        .returning(*_USER_COLUMNS)
                    )
                ).one()
        except IntegrityError as exc:
            raise EmailTaken("An account already exists with this address") from exc
        return _user(row)

    async def rename(self, user_id: UUID, name: str) -> UserInfo | None:
        value = normalize_name(name)
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    update(User)
                    .where(User.id == user_id)
                    .values(name=value)
                    .returning(*_USER_COLUMNS)
                )
            ).first()
            return None if row is None else _user(row)

    async def set_preferences(self, user_id: UUID, preferences: Preferences) -> UserInfo | None:
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    update(User)
                    .where(User.id == user_id)
                    .values(preferences=preferences.as_json())
                    .returning(*_USER_COLUMNS)
                )
            ).first()
            return None if row is None else _user(row)

    async def authenticate(self, email: str, password: str) -> SignIn | None:
        try:
            value = normalize_email(email)
        except InvalidEmail:
            value = None
        row = None
        if value is not None:
            async with self._engine.connect() as conn:
                row = (
                    await conn.execute(
                        select(*_USER_COLUMNS, User.password_hash).where(User.email == value)
                    )
                ).first()
        if not await verify_password(row.password_hash if row else None, password[:1024]):
            return None
        if row is None:  # impossible: verify_password refuses an unknown account
            return None
        until = row.temporary_password_until
        if until is not None and until <= datetime.now(UTC):
            raise TemporaryPasswordExpired(
                "This temporary password has expired: ask the administrator for a new one"
            )
        checked = row.password_hash
        if needs_rehash(checked):
            stored = await self._store_password(
                row.id, password, temporary_until=until, replaces=checked
            )
            checked = stored or checked
        return SignIn(_user(row), checked)

    async def _store_password(
        self,
        user_id: UUID,
        password: str,
        *,
        temporary_until: datetime | None = None,
        replaces: str | None = None,
    ) -> str | None:
        """Stores a password, and returns its digest; `temporary_until` marks it as temporary
        (#127), otherwise it is the person's own. `replaces`: the digest it takes the place
        of; nothing is stored, and None returned, when another one came meanwhile."""
        password_hash = await hash_password(password)
        change = update(User).where(User.id == user_id)
        if replaces is not None:
            change = change.where(User.password_hash == replaces)
        async with self._engine.begin() as conn:
            stored = await conn.execute(
                change.values(password_hash=password_hash, temporary_password_until=temporary_until)
            )
        return password_hash if stored.rowcount else None

    async def change_password(
        self, user_id: UUID, current: str, new: str, *, keep_session: bytes | None
    ) -> None:
        """Changes the password, closes the account's other sessions and revokes its
        personal access tokens, devices included (#286)."""
        check_password_policy(new)
        async with self._engine.connect() as conn:
            stored = (
                await conn.execute(select(User.password_hash).where(User.id == user_id))
            ).scalar_one_or_none()
        if stored is None or not await verify_password(stored, current[:1024]):
            raise WrongPassword("Current password is incorrect")
        if await self._store_password(user_id, new, replaces=stored) is None:
            raise WrongPassword("Current password is incorrect")
        await self.close_sessions(user_id, keep=keep_session)
        await self.revoke_tokens(user_id)

    async def reset_password(self, email: str, new: str) -> UserInfo | None:
        """For the machine's administrator (`trameo reset-password`)."""
        check_password_policy(new)
        user = await self.find_by_email(email)
        if user is None:
            return None
        await self._store_password(user.id, new)
        await self.close_sessions(user.id)
        await self.revoke_tokens(user.id)
        return user

    # --- administration (#39) ------------------------------------------------------

    async def _ensure_other_admin(self, conn: AsyncConnection, user_id: UUID) -> None:
        """Refuses a change that would leave the instance without an active administrator."""
        await conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _ADMIN_LOCK})
        active = (
            await conn.execute(
                select(func.count()).select_from(User).where(_ACTIVE_ADMIN, User.id == user_id)
            )
        ).scalar_one()
        if not active:
            return
        others = (
            await conn.execute(
                select(func.count()).select_from(User).where(_ACTIVE_ADMIN, User.id != user_id)
            )
        ).scalar_one()
        if not others:
            raise LastAdmin("The instance must keep at least one administrator")

    async def set_admin(self, user_id: UUID, is_admin: bool) -> UserInfo | None:
        async with self._engine.begin() as conn:
            if not is_admin:
                await self._ensure_other_admin(conn, user_id)
            row = (
                await conn.execute(
                    update(User)
                    .where(User.id == user_id)
                    .values(is_admin=is_admin)
                    .returning(*_USER_COLUMNS)
                )
            ).first()
            return None if row is None else _user(row)

    async def set_disabled(self, user_id: UUID, disabled: bool) -> UserInfo | None:
        """Disables (signs out, revokes its personal access tokens) or re-enables an
        account: re-enabled, it does not get its old tokens back (#473)."""
        async with self._engine.begin() as conn:
            if disabled:
                await self._ensure_other_admin(conn, user_id)
            row = (
                await conn.execute(
                    update(User)
                    .where(User.id == user_id)
                    .values(
                        disabled_at=func.coalesce(User.disabled_at, func.now())
                        if disabled
                        else None
                    )
                    .returning(*_USER_COLUMNS)
                )
            ).first()
            if row is not None and disabled:
                await conn.execute(delete(Session).where(Session.user_id == user_id))
                await conn.execute(delete(OAuthCode).where(OAuthCode.user_id == user_id))
                await conn.execute(delete(ApiToken).where(ApiToken.user_id == user_id))
            return None if row is None else _user(row)

    async def issue_temporary_password(self, user_id: UUID) -> str | None:
        """A new password for the account, shown once; its sessions are closed."""
        if await self.get_user(user_id) is None:
            return None
        password = new_temporary_password()
        until = datetime.now(UTC) + TEMPORARY_PASSWORD_TTL
        await self._store_password(user_id, password, temporary_until=until)
        await self.close_sessions(user_id)
        await self.revoke_tokens(user_id)
        return password

    async def check_password(self, user_id: UUID, password: str) -> bool:
        """Whether `password` is the account's: confirms a sensitive action (#43)."""
        async with self._engine.connect() as conn:
            stored = (
                await conn.execute(select(User.password_hash).where(User.id == user_id))
            ).scalar_one_or_none()
        return stored is not None and await verify_password(stored, password[:1024])

    async def is_last_admin(self, user_id: UUID) -> bool:
        """Whether the account is the only active administrator of the instance."""
        try:
            async with self._engine.begin() as conn:
                await self._ensure_other_admin(conn, user_id)
        except LastAdmin:
            return True
        return False

    async def delete_user(self, user_id: UUID) -> bool:
        """Deletes the account; its sessions and the invitations it created go with it."""
        async with self._engine.begin() as conn:
            await self._ensure_other_admin(conn, user_id)
            result = await conn.execute(delete(User).where(User.id == user_id))
            return bool(result.rowcount)

    # --- first account -------------------------------------------------------------

    async def issue_setup_code(self) -> str | None:
        """New setup code, or None if the instance already has accounts."""
        code = new_setup_code()
        async with self._engine.begin() as conn:
            await conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _SETUP_LOCK})
            if (await conn.execute(select(func.count()).select_from(User))).scalar_one():
                return None
            stmt = insert(SetupCode).values(code_hash=token_hash(code))
            await conn.execute(delete(SetupCode))
            await conn.execute(stmt)
        return code

    async def create_first_admin(
        self, setup_code: str, email: str, name: str, password: str
    ) -> UserInfo:
        async with self._engine.begin() as conn:
            await conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _SETUP_LOCK})
            if (await conn.execute(select(func.count()).select_from(User))).scalar_one():
                raise SetupClosed("The instance is already set up")
            stored = (await conn.execute(select(SetupCode.code_hash))).scalar_one_or_none()
            given = token_hash(normalize_setup_code(setup_code))
            if stored is None or not same_hash(stored, given):
                raise BadSetupCode("Incorrect setup code")
            user = await self._insert_user(conn, email, name, password, is_admin=True)
            await conn.execute(delete(SetupCode))
            return user

    # --- sessions -------------------------------------------------------------------

    async def open_session(
        self, user_id: UUID, user_agent: str | None, *, password_hash: str | None = None
    ) -> str:
        """`password_hash`: the digest the password was checked against (`SignIn`)."""
        token = new_token()
        now = datetime.now(UTC)
        async with self._engine.begin() as conn:
            await lock_account(conn, user_id, password_hash)
            await conn.execute(
                insert(Session).values(
                    token_hash=token_hash(token),
                    user_id=user_id,
                    created_at=now,
                    last_seen_at=now,
                    expires_at=now + SESSION_IDLE,
                    user_agent=(user_agent or "")[:300] or None,
                )
            )
        return token

    async def resolve_session(self, token: str, *, touch: bool = True) -> SessionUser | None:
        """The account behind a session token, if the session is still valid. `touch`
        counts it as activity: the idle expiry moves forward (at most once per hour)."""
        if not token or len(token) > 128:
            return None
        digest = token_hash(token)
        now = datetime.now(UTC)
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    select(
                        *_USER_COLUMNS,
                        Session.last_seen_at,
                        Session.created_at.label("signed_in_at"),
                    )
                    .join(Session, Session.user_id == User.id)
                    .where(
                        Session.token_hash == digest,
                        Session.expires_at > now,
                        Session.created_at > now - SESSION_LIFETIME,
                        User.disabled_at.is_(None),
                    )
                )
            ).first()
        if row is None:
            return None
        if touch and now - row.last_seen_at > SESSION_TOUCH:
            async with self._engine.begin() as conn:
                await conn.execute(
                    update(Session)
                    .where(Session.token_hash == digest)
                    .values(
                        last_seen_at=now,
                        expires_at=min(now + SESSION_IDLE, row.signed_in_at + SESSION_LIFETIME),
                    )
                )
        return SessionUser(_user(row), digest)

    async def close_session(self, session: bytes) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(delete(Session).where(Session.token_hash == session))

    async def close_sessions(self, user_id: UUID, *, keep: bytes | None = None) -> None:
        async with self._engine.begin() as conn:
            stmt = delete(Session).where(Session.user_id == user_id)
            if keep is not None:
                stmt = stmt.where(Session.token_hash != keep)
            await conn.execute(stmt)

    async def revoke_tokens(self, user_id: UUID) -> int:
        """Revokes every personal access token of the account (ADR 0037), those of its
        devices included (ADR 0041): a new password is no use while a token made with the
        old one still works (#286). The authorization codes not used yet go too: each one
        gives a token."""
        async with self._engine.begin() as conn:
            await conn.execute(delete(OAuthCode).where(OAuthCode.user_id == user_id))
            result = await conn.execute(delete(ApiToken).where(ApiToken.user_id == user_id))
            return int(result.rowcount or 0)

    async def sessions(self, user_id: UUID) -> list[SessionInfo]:
        """The account's valid sessions, most recently used first."""
        now = datetime.now(UTC)
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    select(
                        Session.token_hash,
                        Session.user_agent,
                        Session.created_at,
                        Session.last_seen_at,
                    )
                    .where(
                        Session.user_id == user_id,
                        Session.expires_at > now,
                        Session.created_at > now - SESSION_LIFETIME,
                    )
                    .order_by(Session.last_seen_at.desc(), Session.created_at.desc())
                )
            ).all()
        return [
            SessionInfo(
                session_id(row.token_hash),
                row.user_agent,
                row.created_at,
                row.last_seen_at,
                row.token_hash,
            )
            for row in rows
        ]

    async def purge_expired_sessions(self) -> int:
        now = datetime.now(UTC)
        async with self._engine.begin() as conn:
            result = await conn.execute(
                delete(Session).where(
                    (Session.expires_at <= now) | (Session.created_at <= now - SESSION_LIFETIME)
                )
            )
            return int(result.rowcount or 0)

    # --- invitations ----------------------------------------------------------------

    async def create_invitation(
        self,
        created_by: UUID,
        *,
        email: str | None,
        workspace_id: UUID | None,
        role: str | None,
    ) -> tuple[InvitationInfo, str]:
        value = normalize_email(email) if email else None
        if value is not None and await self.find_by_email(value) is not None:
            raise EmailTaken("An account already exists with this address")
        token = new_token()
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    insert(Invitation)
                    .values(
                        token_hash=token_hash(token),
                        email=value,
                        workspace_id=workspace_id,
                        role=role if workspace_id else None,
                        created_by=created_by,
                        expires_at=datetime.now(UTC) + INVITATION_TTL,
                    )
                    .returning(Invitation)
                )
            ).one()
        return _invitation(row), token

    async def get_invitation(self, token: str) -> InvitationInfo | None:
        """The still valid invitation (neither accepted nor expired) of this token."""
        if not token or len(token) > 128:
            return None
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    select(Invitation).where(
                        Invitation.token_hash == token_hash(token),
                        Invitation.accepted_at.is_(None),
                        Invitation.expires_at > datetime.now(UTC),
                    )
                )
            ).first()
            return None if row is None else _invitation(row)

    async def list_invitations(self) -> list[InvitationInfo]:
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(Invitation)
                .where(Invitation.accepted_at.is_(None), Invitation.expires_at > func.now())
                .order_by(Invitation.created_at.desc())
            )
            return [_invitation(row) for row in rows]

    async def revoke_invitation(self, invitation_id: UUID) -> bool:
        async with self._engine.begin() as conn:
            result = await conn.execute(
                delete(Invitation).where(
                    Invitation.id == invitation_id, Invitation.accepted_at.is_(None)
                )
            )
            return bool(result.rowcount)

    async def accept_invitation(
        self, token: str, *, email: str | None, name: str, password: str
    ) -> tuple[UserInfo, InvitationInfo]:
        """Creates the account and consumes the invitation, in a single transaction."""
        if not token or len(token) > 128:
            raise InvitationInvalid("Invalid or expired invitation")
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    select(Invitation)
                    .where(
                        Invitation.token_hash == token_hash(token),
                        Invitation.accepted_at.is_(None),
                        Invitation.expires_at > datetime.now(UTC),
                    )
                    .with_for_update()
                )
            ).first()
            if row is None:
                raise InvitationInvalid("Invalid or expired invitation")
            invitation = _invitation(row)
            address = invitation.email or email
            if not address:
                raise InvalidEmail("Email address required", code="email_required")
            user = await self._insert_user(conn, address, name, password, is_admin=False)
            await conn.execute(
                update(Invitation)
                .where(Invitation.id == invitation.id)
                .values(accepted_at=datetime.now(UTC), accepted_by=user.id)
            )
        logger.info("invitation %s accepted", invitation.id)
        return user, invitation
