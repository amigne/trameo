"""Session par cookie, utilisateur courant, protections CSRF et limite de tentatives.

- Le cookie `trameo_session` contient un jeton aléatoire ; la base n'en garde que
  l'empreinte. Il est `HttpOnly`, `SameSite=Lax`, et `Secure` dès que la requête arrive
  en HTTPS (Caddy transmet le schéma d'origine).
- Les requêtes qui modifient quelque chose doivent venir de la même origine : un en-tête
  `Origin` étranger est refusé. Avec `SameSite=Lax`, cela ferme la porte au CSRF.
"""

import ipaddress
import time
from collections import deque
from typing import Annotated, Final
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from trameo.api.bootstrap import Services
from trameo.identity import SessionUser

COOKIE: Final = "trameo_session"
# Durée de vie du cookie dans le navigateur ; l'expiration réelle est gérée en base
# (30 jours sans activité), et prolongée à chaque visite.
COOKIE_MAX_AGE: Final = 400 * 24 * 3600

UNSAFE_METHODS: Final = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def services_of(request: Request) -> Services:
    services: Services = request.app.state.services
    return services


ServicesDep = Annotated[Services, Depends(services_of)]


def set_session_cookie(request: Request, response: Response, token: str) -> None:
    response.set_cookie(
        COOKIE,
        token,
        max_age=COOKIE_MAX_AGE,
        httponly=True,
        secure=request.url.scheme == "https",
        samesite="lax",
        path="/",
    )


def clear_session_cookie(request: Request, response: Response) -> None:
    response.delete_cookie(
        COOKIE, httponly=True, secure=request.url.scheme == "https", samesite="lax", path="/"
    )


async def optional_user(request: Request) -> SessionUser | None:
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    cached: SessionUser | None = getattr(request.state, "session_user", None)
    if cached is not None:
        return cached
    user = await services_of(request).identity.resolve_session(token)
    request.state.session_user = user
    return user


async def current_user(
    user: Annotated[SessionUser | None, Depends(optional_user)],
) -> SessionUser:
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="connexion requise")
    return user


async def current_admin(user: Annotated[SessionUser, Depends(current_user)]) -> SessionUser:
    if not user.user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="réservé aux administrateurs")
    return user


CurrentUser = Annotated[SessionUser, Depends(current_user)]
CurrentAdmin = Annotated[SessionUser, Depends(current_admin)]
OptionalUser = Annotated[SessionUser | None, Depends(optional_user)]


def same_origin(origin: str | None, host: str | None) -> bool:
    """Vrai sans en-tête `Origin` (client hors navigateur) ou si l'origine est l'hôte servi."""
    if origin is None:
        return True
    if host is None or origin == "null":
        return False
    return urlsplit(origin).netloc.lower() == host.lower()


class SameOriginMiddleware:
    """Refuse les requêtes de modification et les WebSocket venues d'une autre origine."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        kind = scope["type"]
        if kind in ("http", "websocket"):
            headers = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope["headers"]}
            unsafe = kind == "websocket" or scope.get("method") in UNSAFE_METHODS
            if unsafe and not same_origin(headers.get("origin"), headers.get("host")):
                if kind == "websocket":
                    await send({"type": "websocket.close", "code": 4403})
                    return
                response = JSONResponse(
                    {"detail": "origine refusée"}, status_code=status.HTTP_403_FORBIDDEN
                )
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


class RateLimiter:
    """Fenêtre glissante en mémoire : `limit` échecs par clé et par `window` secondes.

    Suffisant pour une instance (un processus API). Freine les essais de mots de passe
    en série, par adresse IP et par compte visé.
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

    def hit(self, *keys: str) -> None:
        now = time.monotonic()
        for key in keys:
            self._hits.setdefault(key, deque()).append(now)
        if len(self._hits) > 10_000:
            for key in list(self._hits)[:5_000]:
                self._recent(key)

    def reset(self, *keys: str) -> None:
        for key in keys:
            self._hits.pop(key, None)


def client_ip(request: Request) -> str:
    """The client address as a rate-limit key. An IPv6 address counts as its /64: one
    host usually holds a whole /64, and could otherwise change address at each try."""
    host = request.client.host if request.client else ""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host or "inconnu"
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return str(address.ipv4_mapped)
        return str(ipaddress.ip_network(f"{address}/64", strict=False))
    return str(address)
