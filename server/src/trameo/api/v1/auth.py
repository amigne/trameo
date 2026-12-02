"""Connexion, déconnexion, création du premier compte, compte courant."""

from typing import Annotated

from fastapi import APIRouter, Body, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from trameo.api.bootstrap import adopt_or_create_personal
from trameo.api.security import (
    CurrentUser,
    OptionalUser,
    RateLimiter,
    ServicesDep,
    clear_session_cookie,
    client_ip,
    set_session_cookie,
)
from trameo.identity import (
    BadSetupCode,
    DateFormat,
    EmailTaken,
    IdentityError,
    Preferences,
    SessionUser,
    UserInfo,
    WeakPassword,
    WrongPassword,
)

router = APIRouter(tags=["auth"])

# 10 échecs par quart d'heure et par adresse IP.
login_limiter = RateLimiter(limit=10, window=15 * 60)
# Per targeted account, a higher limit: it slows guessing spread over many addresses, but
# one address (stopped at 10) cannot lock someone out of their account.
account_limiter = RateLimiter(limit=50, window=15 * 60)


class PreferencesOut(BaseModel):
    """Préférences d'affichage : elles ne changent que le rendu pour ce compte."""

    date_format: DateFormat
    relative_dates: bool
    emoji_skin_tone: int


class UserOut(BaseModel):
    id: str
    email: str
    name: str
    is_admin: bool
    preferences: PreferencesOut

    @classmethod
    def of(cls, user: UserInfo) -> UserOut:
        prefs = user.preferences
        return cls(
            id=str(user.id),
            email=user.email,
            name=user.name,
            is_admin=user.is_admin,
            preferences=PreferencesOut(
                date_format=prefs.date_format,
                relative_dates=prefs.relative_dates,
                emoji_skin_tone=prefs.emoji_skin_tone,
            ),
        )


class SessionOut(BaseModel):
    user: UserOut | None
    # Aucun compte n'existe encore : il faut créer le premier (code du journal).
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
    """Champs à changer ; les autres gardent leur valeur."""

    date_format: DateFormat | None = None
    relative_dates: bool | None = None
    emoji_skin_tone: int | None = Field(default=None, ge=0, le=5)


class ProfileIn(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    preferences: PreferencesIn | None = None


class PasswordIn(BaseModel):
    current_password: str = Field(max_length=1024)
    new_password: str = Field(max_length=1024)


def bad_request(exc: Exception) -> HTTPException:
    code = status.HTTP_409_CONFLICT if isinstance(exc, EmailTaken) else 400
    return HTTPException(code, detail=str(exc))


@router.get("/auth/session", operation_id="getSession")
async def get_session(services: ServicesDep, user: OptionalUser) -> SessionOut:
    if user is not None:
        return SessionOut(user=UserOut.of(user.user), setup_required=False)
    return SessionOut(user=None, setup_required=await services.identity.count_users() == 0)


@router.post("/auth/setup", operation_id="setupInstance", status_code=201)
async def setup(
    body: SetupIn, request: Request, response: Response, services: ServicesDep
) -> UserOut:
    ip = client_ip(request)
    if login_limiter.blocked(f"ip:{ip}"):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, detail="trop de tentatives")
    try:
        user = await services.identity.create_first_admin(
            body.setup_code, body.email, body.name, body.password
        )
    except (IdentityError, WeakPassword) as exc:
        if isinstance(exc, BadSetupCode):
            login_limiter.hit(f"ip:{ip}")
        raise bad_request(exc) from exc
    await adopt_or_create_personal(services, user)
    token = await services.identity.open_session(user.id, request.headers.get("user-agent"))
    set_session_cookie(request, response, token)
    return UserOut.of(user)


@router.post("/auth/login", operation_id="login")
async def login(
    body: LoginIn, request: Request, response: Response, services: ServicesDep
) -> UserOut:
    ip = f"ip:{client_ip(request)}"
    account = f"email:{body.email.strip().lower()}"
    if login_limiter.blocked(ip) or account_limiter.blocked(account):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail="trop de tentatives, réessayez dans quelques minutes",
        )
    user = await services.identity.authenticate(body.email, body.password)
    if user is None:
        login_limiter.hit(ip)
        account_limiter.hit(account)
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, detail="adresse ou mot de passe incorrect"
        )
    account_limiter.reset(account)
    token = await services.identity.open_session(user.id, request.headers.get("user-agent"))
    set_session_cookie(request, response, token)
    return UserOut.of(user)


@router.post("/auth/logout", operation_id="logout", status_code=204)
async def logout(
    request: Request, response: Response, services: ServicesDep, user: OptionalUser
) -> None:
    if user is not None:
        await services.identity.close_session(user.session)
        services.revoke_session(user.session)
    clear_session_cookie(request, response)


@router.patch("/me", operation_id="updateProfile")
async def update_profile(body: ProfileIn, services: ServicesDep, user: CurrentUser) -> UserOut:
    updated: UserInfo | None = user.user
    try:
        if body.name is not None:
            updated = await services.identity.rename(user.user.id, body.name)
    except IdentityError as exc:
        raise bad_request(exc) from exc
    if updated is not None and body.preferences is not None:
        changes = body.preferences.model_dump(exclude_none=True)
        merged = Preferences.of({**updated.preferences.as_json(), **changes})
        updated = await services.identity.set_preferences(user.user.id, merged)
    if updated is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="compte introuvable")
    return UserOut.of(updated)


@router.post("/me/password", operation_id="changePassword", status_code=204)
async def change_password(
    body: Annotated[PasswordIn, Body()],
    services: ServicesDep,
    user: CurrentUser,
) -> None:
    key = f"password:{user.user.id}"
    if login_limiter.blocked(key):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, detail="trop de tentatives")
    try:
        await services.identity.change_password(
            user.user.id, body.current_password, body.new_password, keep_session=user.session
        )
    except (IdentityError, WeakPassword) as exc:
        if isinstance(exc, WrongPassword):
            login_limiter.hit(key)
        raise bad_request(exc) from exc
    # Les autres appareils sont déconnectés : leurs connexions de synchro aussi.
    services.hub.revoke(
        lambda p: (
            isinstance(p, SessionUser) and p.user.id == user.user.id and p.session != user.session
        )
    )
