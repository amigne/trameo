"""Sign-in, sign-out, creation of the first account, current account."""

import asyncio
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import APIRouter, Body, Request, Response, status
from pydantic import BaseModel, Field, field_validator

from trameo.api.bootstrap import Services, adopt_or_create_personal
from trameo.api.errors import ApiError
from trameo.api.print_tickets import is_print_ticket
from trameo.api.security import (
    CurrentUser,
    OptionalUser,
    RateLimiter,
    ServicesDep,
    SessionOnlyUser,
    attempt,
    bearer_token,
    clear_session_cookie,
    client_ip,
    client_network,
    counted_attempt,
    set_session_cookie,
)
from trameo.core.page_width import PageWidth
from trameo.identity import (
    BadSetupCode,
    DateFormat,
    EmailTaken,
    HourCycle,
    IdentityError,
    Locale,
    NumberFormat,
    Preferences,
    SessionUser,
    SignIn,
    TemporaryPasswordExpired,
    UserInfo,
    WeakPassword,
    WrongPassword,
    is_time_zone,
)
from trameo.identity.preferences import (
    DEFAULT_SCRATCHPAD_DAYS,
    DEFAULT_SIDEBAR_WIDTH,
    MAX_SCRATCHPAD_DAYS,
    MAX_SIDEBAR_WIDTH,
    MIN_SIDEBAR_WIDTH,
)
from trameo.identity.tokens import MAX_TOKEN_NAME

router = APIRouter(tags=["auth"])

# 10 failures per quarter of an hour and per IP address.
login_limiter = RateLimiter(limit=10, window=15 * 60)
# Per targeted account and client network (IPv4 /24, IPv6 /48): guessing spread over the
# addresses of one network stops there, without touching the owner elsewhere (#469).
account_network_limiter = RateLimiter(limit=20, window=15 * 60)
# Per targeted account, every network: beyond it the account's sign-ins are slowed, one at
# a time `ACCOUNT_DELAY` apart (#469). Beyond `MAX_SLOWED` waiting, or past
# `account_ceiling`, they are refused for a while; not from a network where the account
# recently signed in, so failures from other networks cannot lock the owner out (#523).
account_limiter = RateLimiter(limit=50, window=15 * 60)
ACCOUNT_DELAY = 2.0
MAX_SLOWED = 20
_slowed: dict[str, tuple[asyncio.Lock, list[int]]] = {}
# Per targeted account, every network: beyond it, sign-ins are refused for a while, so that
# guessing spread over many networks stays bounded (#523). Not for a network where the
# account recently signed in: its owner there goes through (`_known`).
account_ceiling = RateLimiter(limit=100, window=15 * 60)
# Networks (IPv4 /24, IPv6 /48) where each account signed in, with when: a sign-in from
# one of them skips the account-wide limits above, still within those of its address
# and of its network (#523). Kept `KNOWN_FOR`, `MAX_KNOWN` networks per account at most.
KNOWN_FOR = 30 * 24 * 3600
MAX_KNOWN = 20
_known: dict[str, dict[str, float]] = {}


def _is_known(account: str, network: str) -> bool:
    seen = _known.get(account, {}).get(network)
    return seen is not None and time.monotonic() - seen < KNOWN_FOR


def _remember(account: str, network: str) -> None:
    now = time.monotonic()
    networks = {
        net: seen
        for net, seen in _known.get(account, {}).items()
        if now - seen < KNOWN_FOR and net != network
    }
    networks[network] = now
    _known[account] = dict(sorted(networks.items(), key=lambda item: item[1])[-MAX_KNOWN:])


@asynccontextmanager
async def _slowed_down(account: str) -> AsyncIterator[bool]:
    """One sign-in of `account` at a time, `ACCOUNT_DELAY` apart: yields False (nothing
    waited) when too many are already waiting."""
    lock, waiting = _slowed.setdefault(account, (asyncio.Lock(), [0]))
    if waiting[0] >= MAX_SLOWED:
        yield False
        return
    waiting[0] += 1
    try:
        async with lock:
            await asyncio.sleep(ACCOUNT_DELAY)
            yield True
    finally:
        waiting[0] -= 1
        if waiting[0] == 0:
            _slowed.pop(account, None)


class PreferencesOut(BaseModel):
    """Display preferences: they only change the rendering for this account."""

    date_format: DateFormat
    relative_dates: bool
    emoji_skin_tone: int
    # ADR 0027; null: the default (locale's formats, instance zone, browser language).
    locale: Locale | None
    time_zone: str | None
    hour_cycle: HourCycle | None
    number_format: NumberFormat | None
    # Confirm each AI request instead of a discreet indicator (ADR 0032).
    ai_confirm: bool
    # Properties shown at the top of pages, instead of behind a button (#157).
    show_properties: bool = False
    # Width of the sidebar, in CSS pixels (#325).
    sidebar_width: int = DEFAULT_SIDEBAR_WIDTH
    # Lifetime of a new scratchpad note, in days (#413).
    scratchpad_days: int = DEFAULT_SCRATCHPAD_DAYS
    # Width of the new pages of these lists (#1039); null: the personal workspace's.
    journal_width: PageWidth | None = None
    scratchpad_width: PageWidth | None = None
    reading_list_width: PageWidth | None = None


class UserOut(BaseModel):
    id: str
    email: str
    name: str
    is_admin: bool
    preferences: PreferencesOut
    # A temporary password issued by an administrator: a new one must be chosen before
    # anything else (#127).
    must_change_password: bool = False

    @classmethod
    def of(cls, user: UserInfo) -> UserOut:
        prefs = user.preferences
        return cls(
            id=str(user.id),
            email=user.email,
            name=user.name,
            is_admin=user.is_admin,
            preferences=PreferencesOut(**prefs.as_json()),
            must_change_password=user.must_change_password,
        )


class SessionOut(BaseModel):
    user: UserOut | None
    # No account exists yet: the first one must be created (code from the log).
    setup_required: bool


class LoginIn(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(max_length=1024)


class SetupIn(BaseModel):
    setup_code: str = Field(max_length=64)
    email: str = Field(max_length=320)
    name: str = Field(max_length=200)
    password: str = Field(max_length=1024)


class PreferencesIn(BaseModel):
    """Fields to change; the others keep their value. null resets a field to its default."""

    date_format: DateFormat | None = None
    relative_dates: bool | None = None
    emoji_skin_tone: int | None = Field(default=None, ge=0, le=5)
    locale: Locale | None = None
    time_zone: str | None = Field(default=None, max_length=64)
    hour_cycle: HourCycle | None = None
    number_format: NumberFormat | None = None
    ai_confirm: bool | None = None
    show_properties: bool | None = None
    sidebar_width: int | None = Field(default=None, ge=MIN_SIDEBAR_WIDTH, le=MAX_SIDEBAR_WIDTH)
    scratchpad_days: int | None = Field(default=None, ge=1, le=MAX_SCRATCHPAD_DAYS)
    journal_width: PageWidth | None = None
    scratchpad_width: PageWidth | None = None
    reading_list_width: PageWidth | None = None

    @field_validator("time_zone")
    @classmethod
    def _zone(cls, value: str | None) -> str | None:
        if value is not None and not is_time_zone(value):
            raise ValueError("unknown time zone")
        return value


class ProfileIn(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    preferences: PreferencesIn | None = None


class PasswordIn(BaseModel):
    current_password: str = Field(max_length=1024)
    new_password: str = Field(max_length=1024)


def bad_request(exc: IdentityError | WeakPassword) -> ApiError:
    code = status.HTTP_409_CONFLICT if isinstance(exc, EmailTaken) else 400
    return ApiError.of(code, exc)


@router.get("/auth/session", operation_id="getSession")
async def get_session(services: ServicesDep, user: OptionalUser) -> SessionOut:
    if user is not None:
        return SessionOut(user=UserOut.of(user.user), setup_required=False)
    return SessionOut(user=None, setup_required=await services.identity.count_users() == 0)


@router.post("/auth/setup", operation_id="setupInstance", status_code=201)
async def setup(
    body: SetupIn, request: Request, response: Response, services: ServicesDep
) -> UserOut:
    try:
        with counted_attempt(login_limiter, f"ip:{client_ip(request)}", counts=(BadSetupCode,)):
            user = await services.identity.create_first_admin(
                body.setup_code, body.email, body.name, body.password
            )
    except (IdentityError, WeakPassword) as exc:
        raise bad_request(exc) from exc
    await adopt_or_create_personal(services, user)
    token = await services.identity.open_session(user.id, request.headers.get("user-agent"))
    set_session_cookie(request, response, token)
    return UserOut.of(user)


def _too_many() -> ApiError:
    return ApiError(
        status.HTTP_429_TOO_MANY_REQUESTS,
        "too_many_attempts_wait",
        "Too many attempts, try again in a few minutes",
    )


def _bad_credentials() -> ApiError:
    return ApiError(
        status.HTTP_401_UNAUTHORIZED, "bad_credentials", "Incorrect address or password"
    )


async def checked_account(body: LoginIn, request: Request, services: Services) -> SignIn:
    """The account behind an address and a password, within the sign-in limits."""
    ip = f"ip:{client_ip(request)}"
    account = f"email:{body.email.strip().lower()}"
    network = client_network(request)
    near = f"{account}|net:{network}"
    # Counted before the password check, given back when the password is right (#205).
    tried = attempt((login_limiter, ip), (account_network_limiter, near))
    if tried is None:
        raise _too_many()
    known = _is_known(account, network)
    if not known and account_ceiling.blocked(account):
        tried.cancel()
        raise _too_many()
    slowed = not known and account_limiter.blocked(account)
    tried.also(account_limiter, account)
    tried.also(account_ceiling, account)
    try:
        if slowed:
            async with _slowed_down(account) as waited:
                if not waited:
                    raise _too_many()
                checked = await services.identity.authenticate(body.email, body.password)
        else:
            checked = await services.identity.authenticate(body.email, body.password)
    except TemporaryPasswordExpired as exc:
        # Said only to whoever knows the password.
        tried.cancel()
        account_limiter.reset(account)
        account_ceiling.reset(account)
        account_network_limiter.reset(near)
        raise ApiError.of(status.HTTP_403_FORBIDDEN, exc) from exc
    except BaseException:
        tried.cancel()
        raise
    if checked is None:
        raise _bad_credentials()
    tried.cancel()
    account_limiter.reset(account)
    account_ceiling.reset(account)
    account_network_limiter.reset(near)
    if checked.user.disabled:
        # Said only to whoever knows the password.
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "account_disabled",
            "This account is disabled: contact the administrator",
        )
    _remember(account, network)
    return checked


@router.post("/auth/login", operation_id="login")
async def login(
    body: LoginIn, request: Request, response: Response, services: ServicesDep
) -> UserOut:
    checked = await checked_account(body, request, services)
    user = checked.user
    try:
        token = await services.identity.open_session(
            user.id, request.headers.get("user-agent"), password_hash=checked.password_hash
        )
    except WrongPassword as exc:
        raise _bad_credentials() from exc
    set_session_cookie(request, response, token)
    return UserOut.of(user)


class DeviceIn(LoginIn):
    # Name of the device, given to its token: "Trameo for Windows (LAPTOP-ANA)".
    device: str = Field(max_length=200)


class DeviceOut(BaseModel):
    # The personal access token of the device: kept by the application, never shown.
    token: str
    user: UserOut


@router.post("/auth/device", operation_id="signInDevice", status_code=201)
async def sign_in_device(body: DeviceIn, request: Request, services: ServicesDep) -> DeviceOut:
    """Signs a native client in (#91, ADR 0041): a read-write personal access token for
    every workspace, without expiry, named after the device and revoked at sign-out."""
    checked = await checked_account(body, request, services)
    user = checked.user
    if user.must_change_password:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "password_change_in_browser",
            "Choose your own password in a browser first, then sign in here",
        )
    name = " ".join(body.device.split())[:MAX_TOKEN_NAME] or "Trameo"
    try:
        secret, _ = await services.tokens.create(
            user.id,
            name=name,
            access="write",
            workspace_ids=None,
            expires_at=None,
            password_hash=checked.password_hash,
        )
    except WrongPassword as exc:
        raise _bad_credentials() from exc
    except IdentityError as exc:
        raise ApiError.of(status.HTTP_409_CONFLICT, exc) from exc
    return DeviceOut(token=secret, user=UserOut.of(user))


@router.delete("/auth/device", operation_id="signOutDevice", status_code=204)
async def sign_out_device(request: Request, services: ServicesDep, user: CurrentUser) -> None:
    """Signs a native client out: revokes the token the request carries, and closes its
    sync connections."""
    bearer = bearer_token(request)
    if user.token is None or not bearer or is_print_ticket(bearer):
        raise ApiError(status.HTTP_400_BAD_REQUEST, "token_required", "Only with a token")
    await services.tokens.revoke(user.token.token_id, user_id=user.user.id)
    services.revoke_session(user.session)


class SyncTicketOut(BaseModel):
    # Opens one sync connection, `/sync?ticket=…`, within a minute.
    ticket: str


@router.post("/sync/ticket", operation_id="createSyncTicket")
async def create_sync_ticket(
    request: Request, services: ServicesDep, user: CurrentUser
) -> SyncTicketOut:
    """A ticket for the sync WebSocket, for a client holding a personal access token
    (ADR 0041): a browser session opens it with its cookie instead."""
    bearer = bearer_token(request)
    if user.token is None or not bearer or is_print_ticket(bearer):
        raise ApiError(status.HTTP_400_BAD_REQUEST, "token_required", "Only with a token")
    return SyncTicketOut(ticket=services.sync_tickets.issue(user.session))


@router.post("/auth/logout", operation_id="logout", status_code=204)
async def logout(
    request: Request, response: Response, services: ServicesDep, user: OptionalUser
) -> None:
    """Closes the browser session. Not available with an access token: a native client
    signs out with `DELETE /auth/device`, a script revokes its token."""
    if user is not None and user.token is not None:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "session_required",
            "Not available with an access token: sign in instead",
        )
    if user is not None:
        await services.identity.close_session(user.session)
        services.revoke_session(user.session)
    clear_session_cookie(request, response)
    # Files are kept by the browser for a year: not for whoever uses it next.
    response.headers["Clear-Site-Data"] = '"cache"'


@router.patch("/me", operation_id="updateProfile")
async def update_profile(body: ProfileIn, services: ServicesDep, user: CurrentUser) -> UserOut:
    updated: UserInfo | None = user.user
    try:
        if body.name is not None:
            updated = await services.identity.rename(user.user.id, body.name)
    except IdentityError as exc:
        raise bad_request(exc) from exc
    if updated is not None and body.preferences is not None:
        changes = body.preferences.model_dump(exclude_unset=True)
        merged = Preferences.of({**updated.preferences.as_json(), **changes})
        updated = await services.identity.set_preferences(user.user.id, merged)
    if updated is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "account_not_found", "Account not found")
    return UserOut.of(updated)


@router.post("/me/password", operation_id="changePassword", status_code=204)
async def change_password(
    body: Annotated[PasswordIn, Body()],
    services: ServicesDep,
    user: SessionOnlyUser,
) -> None:
    try:
        with counted_attempt(login_limiter, f"password:{user.user.id}", counts=(WrongPassword,)):
            await services.identity.change_password(
                user.user.id, body.current_password, body.new_password, keep_session=user.session
            )
    except (IdentityError, WeakPassword) as exc:
        raise bad_request(exc) from exc
    # The other devices are signed out and the tokens revoked: their sync connections too.
    services.hub.revoke(
        lambda p: (
            isinstance(p, SessionUser) and p.user.id == user.user.id and p.session != user.session
        )
    )
