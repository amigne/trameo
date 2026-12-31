"""Attached files: upload and download (ADR 0008).

The id is given by the client, which lets it write the block offline and send the file
later. Uploads can be replayed.
"""

from datetime import datetime
from typing import Annotated, Final
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request, Response, status
from fastapi.responses import FileResponse
from pydantic import BaseModel

from trameo.api.bootstrap import can_read_file
from trameo.api.errors import ApiError
from trameo.api.security import CurrentUser, ServicesDep
from trameo.api.storage import ensure_free_space, ensure_quota, quota_exceeded, storage_full
from trameo.api.v1.workspaces import require
from trameo.api.values import RowId
from trameo.core.disk import DiskFull
from trameo.files import AttachmentConflict, AttachmentInfo, QuotaExceeded, TooLarge, is_inline

router = APIRouter(tags=["files"])

SANDBOX: Final = (
    "default-src 'none'; img-src 'self' data:; media-src 'self'; "
    "style-src 'unsafe-inline'; sandbox; frame-ancestors 'none'"
)


class AttachmentOut(BaseModel):
    id: UUID
    workspace_id: UUID
    name: str
    media_type: str
    size: int
    created_at: datetime

    @classmethod
    def of(cls, info: AttachmentInfo) -> AttachmentOut:
        return cls(
            id=info.id,
            workspace_id=info.workspace_id,
            name=info.name,
            media_type=info.media_type,
            size=info.size,
            created_at=info.created_at,
        )


@router.put(
    "/workspaces/{workspace_id}/files/{file_id}",
    operation_id="uploadFile",
    responses={
        201: {"description": "file received"},
        404: {"description": "unknown workspace"},
        409: {"description": "id already taken by another content or another workspace"},
        413: {"description": "file too large, or the account's storage quota used up"},
        507: {"description": "the server is running out of disk space"},
    },
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"*/*": {"schema": {"type": "string", "format": "binary"}}},
        }
    },
)
async def upload(
    workspace_id: UUID,
    file_id: UUID,
    request: Request,
    response: Response,
    services: ServicesDep,
    user: CurrentUser,
    name: Annotated[str, Query(max_length=1000)],
    content_type: Annotated[str | None, Header()] = None,
    content_length: Annotated[int | None, Header()] = None,
) -> AttachmentOut:
    """Uploads the content of an attached file, raw body. The same content sent again under
    the same id answers 200."""
    await require(services, user, workspace_id, "write")
    if content_length is not None and content_length > services.files.max_size:
        raise ApiError(status.HTTP_413_CONTENT_TOO_LARGE, "file_too_large", "File too large")
    # Disk space kept free and the account's quota (#290).
    ensure_free_space(
        services,
        services.settings.files_dir,
        content_length if content_length is not None else services.files.max_size,
    )
    await ensure_quota(services, user.user.id, content_length or 0)
    try:
        info, created = await services.files.upload(
            workspace_id,
            file_id,
            name=name,
            media_type=content_type,
            chunks=request.stream(),
            user_id=user.user.id,
            # Also without a Content-Length, and against parallel uploads (#470).
            quota=services.settings.storage_quota_bytes,
        )
    except DiskFull as exc:
        raise storage_full() from exc
    except QuotaExceeded as exc:
        raise quota_exceeded(services) from exc
    except TooLarge as exc:
        raise ApiError(
            status.HTTP_413_CONTENT_TOO_LARGE, "file_too_large", "File too large"
        ) from exc
    except AttachmentConflict as exc:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "file_id_taken",
            "This identifier already refers to another file",
        ) from exc
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return AttachmentOut.of(info)


def content_disposition(kind: str, name: str) -> str:
    fallback = "".join(
        c if c.isascii() and c.isprintable() and c not in '"\\' else "_" for c in name
    )
    return f"{kind}; filename=\"{fallback}\"; filename*=UTF-8''{quote(name, safe='')}"


@router.get(
    "/files/{file_id}",
    operation_id="getFile",
    response_class=FileResponse,
    responses={
        200: {"content": {"application/octet-stream": {}}},
        304: {"description": "unchanged"},
        404: {"description": "unknown file, not accessible or not uploaded yet"},
    },
)
async def get_file(
    file_id: UUID,
    request: Request,
    services: ServicesDep,
    user: CurrentUser,
    download: bool = False,
) -> Response:
    """Content of an attached file. Images, audio, video and PDF are displayed; anything
    else is downloaded. `download=true` forces the download."""
    info = await services.files.get(file_id)
    if info is None or not await can_read_file(services, user.user, info):
        raise ApiError(status.HTTP_404_NOT_FOUND, "file_not_found", "File not found")
    etag = f'"{info.sha256}"'
    headers = {
        "Cache-Control": "private, max-age=31536000, immutable",
        "ETag": etag,
        "X-Content-Type-Options": "nosniff",
    }
    pdf = info.media_type == "application/pdf"
    if pdf:
        # The browser's PDF viewer does not open in a sandboxed context (ADR 0008).
        headers["Content-Security-Policy"] = "frame-ancestors 'self'"
        headers["X-Frame-Options"] = "SAMEORIGIN"
    else:
        headers["Content-Security-Policy"] = SANDBOX
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=headers)
    path = services.files.storage.path(info.sha256)
    if not path.is_file():
        raise ApiError(status.HTTP_404_NOT_FOUND, "file_not_found", "File not found")
    inline = is_inline(info.media_type) and not download
    headers["Content-Disposition"] = content_disposition(
        "inline" if inline else "attachment", info.name
    )
    return FileResponse(path, media_type=info.media_type, headers=headers)


class WorkspaceImageOut(BaseModel):
    id: UUID
    name: str
    media_type: str
    created_at: datetime


@router.get("/workspaces/{workspace_id}/images", operation_id="listWorkspaceImages")
async def list_images(
    workspace_id: UUID,
    services: ServicesDep,
    user: CurrentUser,
    q: Annotated[str, Query(max_length=200)] = "",
    offset: RowId = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 40,
) -> list[WorkspaceImageOut]:
    """The images the pages of a workspace use (#29), most recent first, their name
    containing `q`: to reuse one as a cover without uploading it again."""
    await require(services, user, workspace_id, "read")
    return [
        WorkspaceImageOut(id=i.id, name=i.name, media_type=i.media_type, created_at=i.created_at)
        for i in await services.files.images(workspace_id, q, offset, limit)
    ]
