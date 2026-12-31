"""Cookie session, current user, CSRF protection and attempt limits.

- The `trameo_session` cookie holds a random token; the database only keeps its digest.
  It is `HttpOnly`, `SameSite=Lax`, and `Secure` as soon as the request arrives over
  HTTPS (Caddy forwards the original scheme), and always in `prod` (`TRAMEO_SECURE_COOKIES`).
- Requests that change something must come from the same origin: a foreign `Origin`
  header is refused. With `SameSite=Lax`, this shuts the door on CSRF.
"""

import ipaddress
import logging
import time
from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated, Final
from urllib.parse import urlsplit

from fastapi import Depends, Request, Response, status
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from trameo.api.bootstrap import Services
from trameo.api.errors import ApiError
from trameo.api.print_tickets import is_print_ticket
from trameo.core.i18n import SOURCE_LANGUAGE, best_language, language_of, set_language
from trameo.core.token_scope import for_model, set_token_scope
from trameo.identity import SessionUser
from trameo.identity.service import SESSION_LIFETIME

logger = logging.getLogger(__name__)

COOKIE: Final = "trameo_session"
# Lifetime of the cookie in the browser: the absolute lifetime of a session (#158). The real
# expiry is handled in the database: 30 days without activity, extended on every visit,
# and never more than 90 days after sign-in.
COOKIE_MAX_AGE: Final = int(SESSION_LIFETIME.total_seconds())

UNSAFE_METHODS: Final = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def services_of(request: Request) -> Services:
    services: Services = request.app.state.services
    return services


ServicesDep = Annotated[Services, Depends(services_of)]


def cookie_secure(request: Request) -> bool:
    if request.url.scheme == "https":
        return True
    return services_of(request).settings.always_secure_cookies


def set_session_cookie(request: Request, response: Response, token: str) -> None:
    response.set_cookie(
        COOKIE,
        token,
        max_age=COOKIE_MAX_AGE,
        httponly=True,
        secure=cookie_secure(request),
        samesite="lax",
        path="/",
    )


def clear_session_cookie(request: Request, response: Response) -> None:
    response.delete_cookie(
        COOKIE, httponly=True, secure=cookie_secure(request), samesite="lax", path="/"
    )


def bearer_token(request: Request) -> str | None:
    """The personal access token of the `Authorization` header (ADR 0037): None without
    the header, "" for another scheme (refused like an unknown token)."""
    header = request.headers.get("authorization")
    if header is None:
        return None
    scheme, _, value = header.strip().partition(" ")
    return value.strip() if scheme.lower() == "bearer" else ""


def known_ip(request: Request) -> str | None:
    """The client address, for the last use of a token; None when it is not an address."""
    host = request.client.host if request.client else ""
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        return None


# What a token that only saves to the reading list may do (ADR 0060): save, and give itself
# up.
SAVING_ROUTES: Final = frozenset(
    {
        ("POST", "/api/v1/reading-list"),
        ("POST", "/api/v1/reading-list/images"),
        ("DELETE", "/api/v1/auth/device"),
    }
)


async def _ticket_user(services: Services, ticket: str) -> SessionUser | None:
    """The account behind a print ticket (ADR 0038), if it may still act."""
    scope = services.print_tickets.resolve(ticket)
    if scope is None:
        return None
    account = await services.identity.get_user(scope.user_id)
    if account is None or account.disabled or account.must_change_password:
        return None
    return SessionUser(account, scope.token_id.bytes, scope)


async def _token_user(request: Request, token: str) -> SessionUser:
    if request.cookies.get(COOKIE):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "ambiguous_credentials",
            "Send either a token or a session cookie, not both",
        )
    services = services_of(request)
    if is_print_ticket(token):
        user = await _ticket_user(services, token)
    else:
        user = await services.tokens.resolve(token, known_ip(request), saving=True)
    if user is None or user.token is None:
        raise ApiError(
            status.HTTP_401_UNAUTHORIZED,
            "token_invalid",
            "Invalid, expired or revoked token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    key = f"token:{user.token.token_id}"
    if token_limiter.attempt(key) is None:
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "too_many_requests",
            "Too many requests with this token",
            headers={"Retry-After": str(token_limiter.retry_after(key))},
        )
    # A token that only saves (ADR 0060): nothing else, whatever the route asks.
    if user.token.saving_only and (request.method, request.url.path) not in SAVING_ROUTES:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "token_for_saving",
            "This token only saves to the reading list",
        )
    if user.token.read_only and request.method in UNSAFE_METHODS:
        raise ApiError(status.HTTP_403_FORBIDDEN, "token_read_only", "This token is read-only")
    # A connected application reaches Trameo through the MCP server only (#696).
    if user.token.connector and not for_model():
        raise ApiError(
            status.HTTP_403_FORBIDDEN, "token_for_mcp", "This token is for the MCP server only"
        )
    return user


async def optional_user(request: Request) -> SessionUser | None:
    cached: SessionUser | None = getattr(request.state, "session_user", None)
    if cached is not None:
        return cached
    bearer = bearer_token(request)
    if bearer is not None:
        user: SessionUser | None = await _token_user(request, bearer)
    else:
        token = request.cookies.get(COOKIE)
        if not token:
            set_token_scope(None)
            return None
        user = await services_of(request).identity.resolve_session(token)
    # Roles read for this account during the request are capped by the token (ADR 0037).
    set_token_scope(user.token if user is not None else None)
    request.state.session_user = user
    # Text the server writes for this request takes the account's language (ADR 0027).
    language = language_of(user.user.preferences.locale) if user is not None else None
    if language is not None:
        set_language(language)
    return user


# What an account with a temporary password may do before choosing its own (#127): the
# session (`/auth/session`) and signing out do not require an account at all.
PASSWORD_CHANGE_PATHS: Final = frozenset({"/api/v1/me/password"})


def login_required() -> ApiError:
    return ApiError(status.HTTP_401_UNAUTHORIZED, "login_required", "Sign-in required")


async def current_user(
    request: Request,
    user: Annotated[SessionUser | None, Depends(optional_user)],
) -> SessionUser:
    if user is None:
        raise login_required()
    if user.user.must_change_password and request.url.path not in PASSWORD_CHANGE_PATHS:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "password_change_required",
            "Choose a new password before going on",
        )
    return user


def require_session(user: SessionUser) -> None:
    """Refuses a personal access token (ADR 0037)."""
    if user.token is not None:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "session_required",
            "Not available with an access token: sign in instead",
        )


def require_admin(user: SessionUser) -> None:
    if not user.user.is_admin:
        raise ApiError(status.HTTP_403_FORBIDDEN, "admin_only", "Reserved for administrators")


async def session_user(user: Annotated[SessionUser, Depends(current_user)]) -> SessionUser:
    """The account of a browser session: what a personal access token may never do
    (ADR 0037), such as managing tokens, the password or the devices."""
    require_session(user)
    return user


def limited(user: SessionUser) -> bool:
    """A personal access token limited to some workspaces."""
    return user.token is not None and user.token.workspaces is not None


def require_whole_account(user: SessionUser) -> None:
    """Refuses such a token what applies to every workspace of the account."""
    if limited(user):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "token_limited",
            "Not available with an access token limited to some workspaces",
        )


async def whole_account_user(
    user: Annotated[SessionUser, Depends(current_user)],
) -> SessionUser:
    """What applies to every workspace of the account, such as where its notifications go:
    not for a personal access token limited to some of them."""
    require_whole_account(user)
    return user


async def current_admin(user: Annotated[SessionUser, Depends(session_user)]) -> SessionUser:
    require_admin(user)
    return user


CurrentUser = Annotated[SessionUser, Depends(current_user)]
# A browser session, never a personal access token (ADR 0037).
SessionOnlyUser = Annotated[SessionUser, Depends(session_user)]
WholeAccountUser = Annotated[SessionUser, Depends(whole_account_user)]
CurrentAdmin = Annotated[SessionUser, Depends(current_admin)]
OptionalUser = Annotated[SessionUser | None, Depends(optional_user)]


def bearer_without_cookie(headers: dict[str, str]) -> bool:
    """A request authenticated by a personal access token alone: a browser never sends
    one by itself, so it cannot be forged by another site (ADR 0037)."""
    authorization = headers.get("authorization", "").lstrip().lower()
    return authorization.startswith("bearer ") and f"{COOKIE}=" not in headers.get("cookie", "")


# Asked by a browser add-on before it has a token (ADR 0060): they act for no account.
CONNECTION_ROUTES: Final = frozenset(
    {"/api/v1/reading-list/connections", "/api/v1/reading-list/connections/collect"}
)


def connection_without_cookie(scope: Scope, headers: dict[str, str]) -> bool:
    return scope.get("path") in CONNECTION_ROUTES and f"{COOKIE}=" not in headers.get("cookie", "")


def ticket_without_cookie(scope: Scope, headers: dict[str, str]) -> bool:
    """A sync WebSocket opened with a ticket alone (ADR 0041): a native client, whose page
    is served from the application itself, not from the server. The ticket is a secret a
    browser never adds by itself, like a bearer token."""
    query = scope.get("query_string", b"").decode("latin-1")
    has_ticket = any(part.startswith("ticket=") for part in query.split("&"))
    return has_ticket and f"{COOKIE}=" not in headers.get("cookie", "")


def same_origin(origin: str | None, host: str | None) -> bool:
    """True without an `Origin` header (a client outside a browser) or for the served host."""
    if origin is None:
        return True
    if host is None or origin == "null":
        return False
    return urlsplit(origin).netloc.lower() == host.lower()


class SameOriginMiddleware:
    """Refuses change requests and WebSockets coming from another origin."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        kind = scope["type"]
        if kind in ("http", "websocket"):
            headers = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope["headers"]}
            if kind == "websocket":
                unsafe = not ticket_without_cookie(scope, headers)
            else:
                unsafe = (
                    scope.get("method") in UNSAFE_METHODS
                    and not bearer_without_cookie(headers)
                    and not connection_without_cookie(scope, headers)
                )
            if unsafe and not same_origin(headers.get("origin"), headers.get("host")):
                if kind == "websocket":
                    await send({"type": "websocket.close", "code": 4403})
                    return
                response = JSONResponse(
                    {"detail": "Origin refused", "code": "origin_refused", "params": {}},
                    status_code=status.HTTP_403_FORBIDDEN,
                )
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


class PlainHttpWarningMiddleware:
    """In `prod`, warns once in the logs when a request arrives over plain HTTP (#146):
    TLS then ends at a proxy whose `X-Forwarded-Proto` does not get through
    (`TRAMEO_TRUSTED_PROXIES`), or there is no TLS at all."""

    def __init__(self, app: ASGIApp, secure_cookies: bool) -> None:
        self.app = app
        self.secure_cookies = secure_cookies
        self.warned = False

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if not self.warned and scope["type"] == "http" and scope.get("scheme") == "http":
            path = scope.get("path", "")
            # The calls the MCP server makes to the API stay inside the process (#977).
            if path.startswith(("/api/", "/sync")) and not for_model():
                self.warned = True
                cookie = (
                    "The session cookie stays Secure: browsers reject it on a site served"
                    " over plain HTTP (TRAMEO_SECURE_COOKIES=false for such a site)."
                    if self.secure_cookies
                    else "TRAMEO_SECURE_COOKIES=false: the session cookie may travel"
                    " over plain HTTP."
                )
                logger.warning(
                    "Request received over plain HTTP in prod. Behind a reverse proxy that"
                    " ends TLS, set TRAMEO_TRUSTED_PROXIES to its address or network:"
                    " until then every client shares the proxy's address for sign-in"
                    " limits. %s",
                    cookie,
                )
        await self.app(scope, receive, send)


class LanguageMiddleware:
    """Sets the language of a request (ADR 0027): the browser's, else the instance's. A
    signed-in account then gives its own (`optional_user`)."""

    def __init__(self, app: ASGIApp, default_locale: str) -> None:
        self.app = app
        self.default = language_of(default_locale) or SOURCE_LANGUAGE

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in ("http", "websocket"):
            accept = next(
                (v.decode("latin-1") for k, v in scope["headers"] if k == b"accept-language"),
                None,
            )
            set_language(best_language(accept) or self.default)
        await self.app(scope, receive, send)


class RateLimiter:
    """Sliding window in memory: `limit` attempts per key and per `window` seconds.

    Enough for one instance (one API process). Slows down password guessing in series,
    per IP address and per targeted account.

    An attempt is counted before it is checked (`attempt`), in the same step as the test
    against the limit, then given back (`Attempt.cancel`) when it turns out not to count:
    parallel requests cannot all pass the test before the first failure is recorded (#205).
    """

    def __init__(self, limit: int, window: float) -> None:
        self.limit = limit
        self.window = window
        self._hits: dict[str, deque[float]] = {}

    def _recent(self, key: str) -> deque[float]:
        hits = self._hits.setdefault(key, deque())
        horizon = time.monotonic() - self.window
        while hits and hits[0] < horizon:
            hits.popleft()
        if not hits:
            self._hits.pop(key, None)
        return hits

    def blocked(self, *keys: str) -> bool:
        return any(len(self._recent(key)) >= self.limit for key in keys)

    def hit(self, *keys: str) -> float:
        now = time.monotonic()
        for key in keys:
            self._hits.setdefault(key, deque()).append(now)
        if len(self._hits) > 10_000:
            for key in list(self._hits)[:5_000]:
                self._recent(key)
        return now

    def attempt(self, *keys: str) -> Attempt | None:
        """Counts an attempt on every key, or returns `None` if one of them is at its limit
        (nothing is counted then). Atomic: no `await` between the test and the count."""
        if self.blocked(*keys):
            return None
        return Attempt(((self, keys, self.hit(*keys)),))

    def unhit(self, stamp: float, *keys: str) -> None:
        for key in keys:
            hits = self._hits.get(key)
            if hits is None:
                continue
            try:
                hits.remove(stamp)
            except ValueError:
                continue
            if not hits:
                self._hits.pop(key, None)

    def reset(self, *keys: str) -> None:
        for key in keys:
            self._hits.pop(key, None)

    def retry_after(self, *keys: str) -> int:
        """Seconds until every blocked key is under its limit again (for `Retry-After`)."""
        now = time.monotonic()
        wait = 0.0
        for key in keys:
            hits = self._recent(key)
            if len(hits) >= self.limit:
                wait = max(wait, hits[len(hits) - self.limit] + self.window - now)
        return max(1, int(wait + 0.999))


class Attempt:
    """An attempt counted ahead by one or more limiters, given back by `cancel`."""

    def __init__(self, counted: tuple[tuple[RateLimiter, tuple[str, ...], float], ...]) -> None:
        self._counted = counted

    def cancel(self) -> None:
        for limiter, keys, stamp in self._counted:
            limiter.unhit(stamp, *keys)
        self._counted = ()

    def also(self, limiter: RateLimiter, key: str) -> None:
        """Counts this attempt on one more key, whatever its limit (given back by `cancel`)."""
        self._counted = (*self._counted, (limiter, (key,), limiter.hit(key)))


def attempt(*limits: tuple[RateLimiter, str]) -> Attempt | None:
    """Counts one attempt against several limiters at once, or none if any is at its limit."""
    if any(limiter.blocked(key) for limiter, key in limits):
        return None
    return Attempt(tuple((limiter, (key,), limiter.hit(key)) for limiter, key in limits))


@contextmanager
def counted_attempt(
    limiter: RateLimiter, key: str, *, counts: tuple[type[BaseException], ...] = ()
) -> Iterator[None]:
    """One attempt against `limiter` (429 at its limit). Only an attempt that ends with one
    of `counts` (a wrong guess) stays counted; success and any other error give it back."""
    tried = limiter.attempt(key)
    if tried is None:
        raise ApiError(status.HTTP_429_TOO_MANY_REQUESTS, "too_many_attempts", "Too many attempts")
    try:
        yield
    except counts:
        raise
    except BaseException:
        tried.cancel()
        raise
    tried.cancel()


def client_ip(request: Request) -> str:
    """The client address as a rate-limit key. An IPv6 address counts as its /64: one
    host usually holds a whole /64, and could otherwise change address at each try."""
    host = request.client.host if request.client else ""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host or "unknown"
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return str(address.ipv4_mapped)
        return str(ipaddress.ip_network(f"{address}/64", strict=False))
    return str(address)


def client_network(request: Request) -> str:
    """The client's network as a rate-limit key: its IPv4 /24 or its IPv6 /48 (#469)."""
    key = client_ip(request)
    try:
        network = ipaddress.ip_network(key, strict=False)
    except ValueError:
        return key
    prefix = 24 if network.version == 4 else 48
    return str(network.supernet(new_prefix=prefix))


# Requests per personal access token (ADR 0037).
token_limiter = RateLimiter(limit=600, window=60)
