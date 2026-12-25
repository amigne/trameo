"""API errors with a stable code (ADR 0027): `{"detail": …, "code": …, "params": {…}}`."""

from collections.abc import Mapping

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from trameo.core.errors import UserError
from trameo.identity import PasswordWorkBusy
from trameo.sync.hub import DocumentRemoved


class ApiError(HTTPException):
    """An HTTP error with an English `detail`, a code and its parameters."""

    def __init__(
        self,
        status_code: int,
        code: str,
        detail: str,
        params: Mapping[str, object] | None = None,
        *,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(status_code, detail=detail, headers=headers)
        self.code = code
        self.params = dict(params or {})

    @classmethod
    def of(cls, status_code: int, error: UserError) -> ApiError:
        return cls(status_code, error.code, error.message, error.params)


async def _handle(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, ApiError):
        raise exc
    return JSONResponse(
        {"detail": exc.detail, "code": exc.code, "params": exc.params},
        status_code=exc.status_code,
        headers=exc.headers,
    )


async def _busy(request: Request, exc: Exception) -> JSONResponse:
    """Too many password checks at once (#205): the client may try again shortly."""
    if not isinstance(exc, PasswordWorkBusy):
        raise exc
    return await _handle(
        request,
        ApiError(503, exc.code, exc.message, exc.params, headers={"Retry-After": "2"}),
    )


async def _removed(request: Request, exc: Exception) -> JSONResponse:
    """The page went to another workspace while the request waited to write in it."""
    del exc
    return await _handle(request, ApiError(404, "page_not_found", "Page not found"))


def install_error_handler(app: FastAPI) -> None:
    app.add_exception_handler(ApiError, _handle)
    app.add_exception_handler(DocumentRemoved, _removed)
    app.add_exception_handler(PasswordWorkBusy, _busy)
