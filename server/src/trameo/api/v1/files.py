"""Fichiers joints : envoi et lecture (ADR 0008).

L'identifiant est donné par le client, ce qui permet d'écrire le bloc hors ligne puis
d'envoyer le fichier plus tard. L'envoi est rejouable.
"""

from datetime import datetime
from typing import Annotated, Final
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, Request, Response, status
from fastapi.responses import FileResponse
from pydantic import BaseModel

from trameo.api.bootstrap import can_read_file
from trameo.api.security import CurrentUser, ServicesDep
from trameo.api.v1.workspaces import require
from trameo.files import AttachmentConflict, AttachmentInfo, TooLarge, is_inline

router = APIRouter(tags=["files"])

NOT_FOUND: Final = "fichier introuvable"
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
        201: {"description": "fichier reçu"},
        404: {"description": "espace inconnu"},
        409: {"description": "identifiant déjà pris par un autre contenu ou un autre espace"},
        413: {"description": "fichier trop volumineux"},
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
    """Envoie le contenu d'un fichier joint, corps brut. Le même contenu renvoyé sous le même
    identifiant répond 200."""
    await require(services, user, workspace_id, "write")
    if content_length is not None and content_length > services.files.max_size:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, detail="fichier trop volumineux")
    try:
        info, created = await services.files.upload(
            workspace_id,
            file_id,
            name=name,
            media_type=content_type,
            chunks=request.stream(),
            user_id=user.user.id,
        )
    except TooLarge as exc:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE, detail="fichier trop volumineux"
        ) from exc
    except AttachmentConflict as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="cet identifiant désigne déjà un autre fichier"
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
        304: {"description": "inchangé"},
        404: {"description": "fichier inconnu, inaccessible ou pas encore envoyé"},
    },
)
async def get_file(
    file_id: UUID,
    request: Request,
    services: ServicesDep,
    user: CurrentUser,
    download: bool = False,
) -> Response:
    """Contenu d'un fichier joint. Images, son, vidéo et PDF s'affichent ; le reste se
    télécharge. `download=true` force le téléchargement."""
    info = await services.files.get(file_id)
    if info is None or not await can_read_file(services, user.user, info):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=NOT_FOUND)
    etag = f'"{info.sha256}"'
    headers = {
        "Cache-Control": "private, max-age=31536000, immutable",
        "ETag": etag,
        "X-Content-Type-Options": "nosniff",
    }
    pdf = info.media_type == "application/pdf"
    if pdf:
        # Le lecteur PDF du navigateur ne s'ouvre pas dans un contexte isolé (ADR 0008).
        headers["Content-Security-Policy"] = "frame-ancestors 'self'"
        headers["X-Frame-Options"] = "SAMEORIGIN"
    else:
        headers["Content-Security-Policy"] = SANDBOX
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=headers)
    path = services.files.storage.path(info.sha256)
    if not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=NOT_FOUND)
    inline = is_inline(info.media_type) and not download
    headers["Content-Disposition"] = content_disposition(
        "inline" if inline else "attachment", info.name
    )
    return FileResponse(path, media_type=info.media_type, headers=headers)
