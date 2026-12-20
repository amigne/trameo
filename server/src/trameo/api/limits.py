"""Size limit of request bodies (#539).

FastAPI reads a JSON body whole before the route runs, so before any sign-in check or
rate limit applies. Without a bound, anyone could make the server hold an arbitrarily
large body in memory. Every body is therefore capped at `MAX_REQUEST_BYTES`, refused with
413 as soon as the declared length or the bytes received go past it.

The routes that receive a file stream it to disk with their own limit (attached files,
archive imports, module packages): they are left out here. The bundled Caddy applies the
same rule (deploy/Caddyfile), so the limit also holds before the request reaches the API.
"""

import re
from typing import Final

from fastapi import status
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from trameo.api.errors import ApiError

# The largest body a route reads whole: a page written as Markdown (`MAX_MARKDOWN`, one
# million characters, at most about 4 MB in UTF-8) leaves room for JSON escaping.
MAX_REQUEST_BYTES: Final = 8 * 1024 * 1024

# Routes that stream their body with a limit of their own (keep in step with the Caddyfile).
STREAMED: Final = re.compile(
    r"^/api/v1/(?:workspaces/[^/]+/(?:files/[^/]+|imports)|workspace-imports"
    r"|admin/modules/inspect)$"
)

CODE: Final = "request_too_large"
DETAIL: Final = "Request too large"


def too_large() -> ApiError:
    return ApiError(status.HTTP_413_CONTENT_TOO_LARGE, CODE, DETAIL)


class BodyLimitMiddleware:
    """Refuses request bodies larger than `limit`, except on the streamed routes."""

    def __init__(self, app: ASGIApp, limit: int = MAX_REQUEST_BYTES) -> None:
        self.app = app
        self.limit = limit

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or STREAMED.match(scope["path"]):
            await self.app(scope, receive, send)
            return
        declared = _content_length(scope)
        if declared is not None and declared > self.limit:
            response = JSONResponse(
                {"detail": DETAIL, "code": CODE, "params": {}},
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                headers={"Connection": "close"},
            )
            await response(scope, receive, send)
            return
        received = 0

        async def limited() -> Message:
            # Without a Content-Length (chunked), or a body longer than it says.
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.limit:
                    raise too_large()
            return message

        await self.app(scope, limited, send)


def _content_length(scope: Scope) -> int | None:
    for name, value in scope["headers"]:
        if name == b"content-length":
            text = value.decode("latin-1").strip()
            return int(text) if text.isdigit() else None
    return None
