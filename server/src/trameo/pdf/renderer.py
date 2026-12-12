"""Client of the PDF rendering service (#2, ADR 0038).

The service is Gotenberg, an optional container (`docker compose --profile pdf`). Its
Chromium opens the printable page of the instance through Caddy's internal listener, with
a short-lived print ticket as bearer token, and may load nothing else (allow-list set on
the container).

One rendering at a time per API process; the others wait their turn, up to a limit.
"""

import asyncio
import json
import logging
import time
from typing import Final

import httpx

logger = logging.getLogger(__name__)

# How long an answer of the health probe is trusted.
HEALTH_TTL: Final = 30.0
HEALTH_TIMEOUT: Final = 3.0
# The longest a rendering may take, waiting included.
RENDER_TIMEOUT: Final = 90.0
# Renderings waiting for their turn, beyond the one running.
MAX_WAITING: Final = 4
# Set by the printable page once its content, images and fonts are there.
READY_EXPRESSION: Final = "window.trameoPrintReady === true"


class RenderFailed(Exception):
    """The service did not make the PDF."""


class RendererBusy(Exception):
    """Too many renderings are waiting."""


class PdfRenderer:
    def __init__(
        self,
        service_url: str | None,
        page_url: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._service = service_url.rstrip("/") if service_url else None
        self._page = page_url.rstrip("/")
        self._transport = transport
        self._health: tuple[float, bool] | None = None
        self._turn = asyncio.Semaphore(1)
        self._waiting = 0

    @property
    def configured(self) -> bool:
        return self._service is not None

    def _client(self, timeout: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=timeout, transport=self._transport)

    async def available(self) -> bool:
        """Whether the service answers (checked at most every 30 seconds)."""
        if self._service is None:
            return False
        now = time.monotonic()
        if self._health is not None and self._health[0] > now:
            return self._health[1]
        try:
            async with self._client(HEALTH_TIMEOUT) as client:
                ok = (await client.get(f"{self._service}/health")).status_code == 200
        except httpx.HTTPError:
            ok = False
        self._health = (now + HEALTH_TTL, ok)
        return ok

    def forget_health(self) -> None:
        self._health = None

    async def render(self, page_id: str, ticket: str, language: str) -> bytes:
        """The PDF of a page, printed as the ticket's owner sees it."""
        if self._service is None:
            raise RenderFailed("No rendering service")
        if self._waiting >= MAX_WAITING:
            raise RendererBusy
        self._waiting += 1
        try:
            async with asyncio.timeout(RENDER_TIMEOUT), self._turn:
                return await self._convert(page_id, ticket, language)
        except TimeoutError as exc:
            raise RenderFailed("The rendering took too long") from exc
        finally:
            self._waiting -= 1

    async def _convert(self, page_id: str, ticket: str, language: str) -> bytes:
        form = {
            "url": f"{self._page}/print/{page_id}",
            "extraHttpHeaders": json.dumps(
                {"Authorization": f"Bearer {ticket}", "Accept-Language": language}
            ),
            "waitForExpression": READY_EXPRESSION,
            "emulatedMediaType": "print",
            "printBackground": "true",
            "preferCssPageSize": "true",
            "failOnHttpStatusCodes": "[499,599]",
            "failOnConsoleExceptions": "false",
        }
        try:
            async with self._client(RENDER_TIMEOUT) as client:
                response = await client.post(
                    f"{self._service}/forms/chromium/convert/url",
                    files={key: (None, value) for key, value in form.items()},
                )
        except httpx.HTTPError as exc:
            self.forget_health()
            raise RenderFailed(f"The rendering service did not answer: {exc}") from exc
        if response.status_code != 200 or not response.content.startswith(b"%PDF"):
            logger.warning(
                "pdf: rendering failed (%s): %s", response.status_code, response.text[:300]
            )
            raise RenderFailed(f"The rendering service answered {response.status_code}")
        return response.content
