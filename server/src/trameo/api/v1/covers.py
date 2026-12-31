"""External cover images, relayed by the server (#129).

A cover given by address would make every reader's browser contact that host, which
would learn their address and when they read the page. The browser asks the server
instead, which fetches the image like the files of a Notion import: through the address
guard (never the server's own network), redirects followed hop by hop, images only, with
a size limit. The page's Content-Security-Policy then allows images from Trameo only.
"""

import asyncio
import contextlib
from collections.abc import AsyncIterator
from typing import Annotated, Final, Literal
from urllib.parse import urljoin
from uuid import UUID
from weakref import WeakValueDictionary

import httpx
from fastapi import APIRouter, Query, Request, Response, status
from fastapi.responses import FileResponse
from pydantic import BaseModel

from trameo.api.errors import ApiError
from trameo.api.security import CurrentUser, RateLimiter, attempt, client_ip
from trameo.core.network import (
    ACCEPT_ENCODING,
    AddressPolicy,
    BlockedAddress,
    GuardedTransport,
    body_pieces,
)
from trameo.core.planned import MAX_COVER_URL, is_cover_url
from trameo.documents.cover_gallery import GALLERY, gallery_path

router = APIRouter(tags=["files"])

MAX_COVER_IMAGE: Final = 10 * 1024 * 1024
MAX_REDIRECTS: Final = 3
# Fetches per account and per address (#291): a gallery of covers loads at once, the
# browser then keeps each image for a day.
account_limiter = RateLimiter(limit=300, window=60)
ip_limiter = RateLimiter(limit=600, window=60)
# Raster images only: an SVG may carry scripts.
IMAGE_TYPES: Final = frozenset({"image/png", "image/jpeg", "image/gif", "image/webp", "image/avif"})
TIMEOUT: Final = httpx.Timeout(20.0, connect=5.0)
# From the first connection to the last byte: a host could otherwise hold a request, and the
# image it has already sent, for as long as it likes.
MAX_SECONDS: Final = 30.0
# For all of it, the wait for a turn included.
MAX_WAIT: Final = 90.0
# Images fetched at once, each held in memory: for an account, and for the instance.
MAX_AT_ONCE: Final = 16
MAX_PER_ACCOUNT: Final = 6
SANDBOX: Final = "default-src 'none'; sandbox; frame-ancestors 'none'"

# Replaces the network in tests.
transport: httpx.AsyncBaseTransport | None = None


class _Turns:
    def __init__(self) -> None:
        self._all = asyncio.Semaphore(MAX_AT_ONCE)
        self._accounts: WeakValueDictionary[UUID, asyncio.Semaphore] = WeakValueDictionary()

    @contextlib.asynccontextmanager
    async def turn(self, account: UUID) -> AsyncIterator[None]:
        own = self._accounts.get(account)
        if own is None:
            own = self._accounts[account] = asyncio.Semaphore(MAX_PER_ACCOUNT)
        async with own, self._all:
            yield


_turns = _Turns()


def _unavailable() -> ApiError:
    return ApiError(status.HTTP_502_BAD_GATEWAY, "cover_unavailable", "Cover image unavailable")


@router.get(
    "/covers/external",
    operation_id="externalCover",
    response_class=Response,
    responses={
        200: {"content": {"image/*": {}}},
        429: {"description": "too many cover images requested"},
        502: {"description": "image unavailable"},
    },
)
async def external_cover(
    url: Annotated[str, Query(max_length=MAX_COVER_URL)], request: Request, user: CurrentUser
) -> Response:
    """The image of a cover given by address, fetched by the server for the reader."""
    invalid = ApiError(422, "invalid_cover_url", "Invalid cover address")
    if not is_cover_url(url):
        raise invalid
    try:
        httpx.URL(url)
    except httpx.InvalidURL as exc:
        raise invalid from exc
    limits = ((account_limiter, f"user:{user.user.id}"), (ip_limiter, f"ip:{client_ip(request)}"))
    if attempt(*limits) is None:
        wait = max(limiter.retry_after(key) for limiter, key in limits)
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "too_many_requests",
            "Too many cover images requested: try again in a moment",
            headers={"Retry-After": str(wait)},
        )
    try:
        async with (
            asyncio.timeout(MAX_WAIT),
            _turns.turn(user.user.id),
            asyncio.timeout(MAX_SECONDS),
        ):
            return await _fetch(url)
    except TimeoutError as exc:
        raise _unavailable() from exc


async def _fetch(url: str) -> Response:
    async with httpx.AsyncClient(
        transport=transport or GuardedTransport(AddressPolicy.restricted(())),
        timeout=TIMEOUT,
        follow_redirects=False,
        trust_env=False,
        headers={"Accept": ", ".join(sorted(IMAGE_TYPES)), "Accept-Encoding": ACCEPT_ENCODING},
    ) as client:
        try:
            for _hop in range(MAX_REDIRECTS + 1):
                if not is_cover_url(url):
                    raise _unavailable()
                async with client.stream("GET", url) as response:
                    if response.is_redirect:
                        location = response.headers.get("location")
                        if not location:
                            raise _unavailable()
                        url = urljoin(url, location)
                        continue
                    kind = (response.headers.get("content-type") or "").split(";")[0].strip()
                    if response.status_code != 200 or kind.lower() not in IMAGE_TYPES:
                        raise _unavailable()
                    body = bytearray()
                    async for chunk in body_pieces(response):
                        body += chunk
                        if len(body) > MAX_COVER_IMAGE:
                            raise _unavailable()
                    return Response(
                        bytes(body),
                        media_type=kind.lower(),
                        headers={
                            "Cache-Control": "private, max-age=86400",
                            "X-Content-Type-Options": "nosniff",
                            "Content-Security-Policy": SANDBOX,
                        },
                    )
        except (httpx.HTTPError, httpx.InvalidURL, ValueError, BlockedAddress) as exc:
            raise _unavailable() from exc
    raise _unavailable()


class GalleryCoverOut(BaseModel):
    name: str
    kind: Literal["color", "gradient", "photo"]
    credit: str | None
    source: str | None


@router.get("/covers/gallery", operation_id="listGalleryCovers")
async def list_gallery(user: CurrentUser) -> list[GalleryCoverOut]:
    """The covers shipped with Trameo (#29): a page takes one as `{"gallery": name}`."""
    return [
        GalleryCoverOut(name=c.name, kind=c.kind, credit=c.credit, source=c.source) for c in GALLERY
    ]


@router.get(
    "/covers/gallery/{name}.jpg",
    operation_id="getGalleryCover",
    response_class=FileResponse,
    responses={200: {"content": {"image/jpeg": {}}}, 404: {"description": "unknown cover"}},
)
async def gallery_cover(name: str) -> FileResponse:
    """The image of a cover shipped with Trameo; the same for everyone, so public and kept
    by the browser."""
    path = gallery_path(name)
    if path is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "cover_not_found", "Unknown cover")
    return FileResponse(
        path,
        media_type="image/jpeg",
        headers={"Cache-Control": "public, max-age=604800", "X-Content-Type-Options": "nosniff"},
    )
