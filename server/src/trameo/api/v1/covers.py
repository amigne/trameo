"""External cover images, relayed by the server (#129).

A cover given by address would make every reader's browser contact that host, which
would learn their address and when they read the page. The browser asks the server
instead, which fetches the image like the files of a Notion import: through the address
guard (never the server's own network), redirects followed hop by hop, images only, with
a size limit. The page's Content-Security-Policy then allows images from Trameo only.
"""

from typing import Annotated, Final
from urllib.parse import urljoin

import httpx
from fastapi import APIRouter, Query, Response, status

from trameo.api.errors import ApiError
from trameo.api.security import CurrentUser
from trameo.core.network import AddressPolicy, BlockedAddress, GuardedTransport
from trameo.core.planned import MAX_COVER_URL, is_cover_url

router = APIRouter(tags=["files"])

MAX_COVER_IMAGE: Final = 10 * 1024 * 1024
MAX_REDIRECTS: Final = 3
# Raster images only: an SVG may carry scripts.
IMAGE_TYPES: Final = frozenset({"image/png", "image/jpeg", "image/gif", "image/webp", "image/avif"})
TIMEOUT: Final = httpx.Timeout(20.0, connect=10.0)
SANDBOX: Final = "default-src 'none'; sandbox; frame-ancestors 'none'"

# Replaces the network in tests.
transport: httpx.AsyncBaseTransport | None = None


def _unavailable() -> ApiError:
    return ApiError(status.HTTP_502_BAD_GATEWAY, "cover_unavailable", "Cover image unavailable")


@router.get(
    "/covers/external",
    operation_id="externalCover",
    response_class=Response,
    responses={200: {"content": {"image/*": {}}}, 502: {"description": "image unavailable"}},
)
async def external_cover(
    url: Annotated[str, Query(max_length=MAX_COVER_URL)], user: CurrentUser
) -> Response:
    """The image of a cover given by address, fetched by the server for the reader."""
    if not is_cover_url(url):
        raise ApiError(422, "invalid_cover_url", "Invalid cover address")
    async with httpx.AsyncClient(
        transport=transport or GuardedTransport(AddressPolicy.restricted(())),
        timeout=TIMEOUT,
        follow_redirects=False,
        trust_env=False,
        headers={"Accept": ", ".join(sorted(IMAGE_TYPES))},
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
                    async for chunk in response.aiter_bytes():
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
        except (httpx.HTTPError, BlockedAddress) as exc:
            raise _unavailable() from exc
    raise _unavailable()
