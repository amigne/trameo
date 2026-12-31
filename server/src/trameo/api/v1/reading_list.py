"""The reading list (#889, ADR 0060): save a web page, and connect a client that only saves."""

import asyncio
import time
from collections.abc import AsyncIterator
from typing import Annotated, Any, Final, Literal
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from fastapi import APIRouter, Query, Request, Response, status
from pycrdt import Doc, Map
from pydantic import BaseModel, Field

from trameo.api.bootstrap import Services
from trameo.api.errors import ApiError
from trameo.api.reading_list import (
    CONNECTION_TTL,
    MAX_URL,
    POLL_SECONDS,
    Connection,
    SavedFiles,
    clean_url,
    image_ids,
    image_type,
    source_block,
    without_sources,
)
from trameo.api.security import (
    CurrentUser,
    RateLimiter,
    ServicesDep,
    SessionOnlyUser,
    client_ip,
)
from trameo.api.storage import ensure_free_space, ensure_quota, quota_exceeded, storage_full
from trameo.api.v1.workspaces import require
from trameo.core.disk import DiskFull
from trameo.documents.automation_ops import create_page, write_content
from trameo.documents.tree import PAGES, READ_AT, SAVED_AT, SAVED_URL, read_tree
from trameo.files import AttachmentInfo, QuotaExceeded, TooLarge
from trameo.identity import IdentityError, SessionUser
from trameo.identity.service import SessionEnded
from trameo.identity.tokens import MAX_TOKEN_NAME
from trameo.transfer.images import image_size
from trameo.transfer.markdown_in import Options, convert
from trameo.workspaces import WorkspaceInfo
from trameo.workspaces.service import root_doc_id

router = APIRouter(tags=["reading-list"])

MAX_MARKDOWN: Final = 1_000_000
MAX_IMAGES: Final = 100
# The size of an image is read from its first bytes.
_HEADER: Final = 256 * 1024

# Requests to connect a client, and the answers awaited, per address.
start_limiter = RateLimiter(limit=20, window=10 * 60)
collect_limiter = RateLimiter(limit=120, window=60)
# Codes typed by an account.
code_limiter = RateLimiter(limit=30, window=10 * 60)


class SavedPageIn(BaseModel):
    url: str = Field(max_length=MAX_URL, description="The address of the page, http or https.")
    title: str = Field(default="", max_length=2000)
    markdown: str = Field(
        default="",
        max_length=MAX_MARKDOWN,
        description=(
            "The main text, in Markdown. `![text](images/<id>)` shows an image sent with "
            "`saveReadingImage`. HTML is not interpreted."
        ),
    )


class SavedPageOut(BaseModel):
    id: UUID
    # False: the address was already in the list, and its item is to read again.
    created: bool


class SavedImageOut(BaseModel):
    id: UUID


def _too_many() -> ApiError:
    return ApiError(status.HTTP_429_TOO_MANY_REQUESTS, "too_many_requests", "Too many requests")


async def _personal(services: Services, user: SessionUser) -> WorkspaceInfo:
    """The personal workspace of the account, which it may write to. A token that only
    saves holds no role anywhere: it reaches this workspace because it is its owner's."""
    workspace = await services.workspaces.personal_of(user.user.id)
    if workspace is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "no_personal_workspace", "No personal workspace")
    if user.token is None or not user.token.saving_only:
        await require(services, user, workspace.id, "write")
    return workspace


@router.post(
    "/reading-list/images",
    operation_id="saveReadingImage",
    status_code=status.HTTP_201_CREATED,
    responses={
        413: {"description": "image too large, or the account's storage quota used up"},
        422: {"description": "not an image Trameo shows"},
        507: {"description": "the server is running out of disk space"},
    },
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"image/*": {"schema": {"type": "string", "format": "binary"}}},
        }
    },
)
async def save_image(
    request: Request,
    services: ServicesDep,
    user: CurrentUser,
    name: Annotated[str, Query(max_length=1000)] = "image",
) -> SavedImageOut:
    """An image of a page about to be saved, raw body: PNG, JPEG, GIF, WebP or AVIF,
    recognized by its content. One no saved page names is removed like any unused file."""
    workspace = await _personal(services, user)
    data = await request.body()
    media_type = image_type(data)
    if media_type is None:
        raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "not_an_image", "Not an image")
    ensure_free_space(services, services.settings.files_dir, len(data))
    await ensure_quota(services, user.user.id, len(data))

    async def chunks() -> AsyncIterator[bytes]:
        yield data

    try:
        info, _ = await services.files.upload(
            workspace.id,
            uuid4(),
            name=name,
            media_type=media_type,
            chunks=chunks(),
            user_id=user.user.id,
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
    return SavedImageOut(id=info.id)


def _saved_before(root: Doc[Any], url: str) -> UUID | None:
    """The item of the list with this address, if any."""
    return next((n.id for n in read_tree(root) if n.reading and n.saved_url == url), None)


async def _blocks(
    services: Services, workspace_id: UUID, url: str, markdown: str
) -> list[dict[str, Any]]:
    wanted = image_ids(markdown)
    if len(wanted) > MAX_IMAGES:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "too_many_images",
            "At most {max} images",
            {"max": MAX_IMAGES},
        )
    files = {
        i: f
        for i, f in (await services.files.get_many(wanted)).items()
        if f.workspace_id == workspace_id
    }
    outcome = await asyncio.to_thread(convert, markdown, SavedFiles(files), Options(origin="web"))
    blocks = await asyncio.to_thread(without_sources, outcome.doc.get("content", []))
    sizes = await asyncio.to_thread(_sizes, services, files)
    for block in blocks:
        _set_sizes(block, sizes)
    return [source_block(url), *blocks]


def _sizes(services: Services, files: dict[UUID, AttachmentInfo]) -> dict[str, tuple[int, int]]:
    found: dict[str, tuple[int, int]] = {}
    for file in files.values():
        try:
            with services.files.storage.path(file.sha256).open("rb") as content:
                size = image_size(content.read(_HEADER))
        except OSError:
            continue
        if size is not None:
            found[str(file.id)] = size
    return found


def _set_sizes(node: dict[str, Any], sizes: dict[str, tuple[int, int]]) -> None:
    attrs = node.get("attrs") or {}
    size = sizes.get(str(attrs.get("fileId"))) if node.get("type") == "image" else None
    if size is not None:
        attrs["naturalWidth"], attrs["naturalHeight"] = size
    for child in node.get("content") or []:
        _set_sizes(child, sizes)


@router.post(
    "/reading-list",
    operation_id="saveToReadingList",
    status_code=status.HTTP_201_CREATED,
    responses={
        200: {"description": "already in the list: to read again", "model": SavedPageOut},
        422: {"description": "not a web address, or too many images"},
    },
)
async def save_page(
    body: SavedPageIn, response: Response, services: ServicesDep, user: CurrentUser
) -> SavedPageOut:
    """Saves a web page to the reading list of the account. An address already in the list
    makes no other item: the one there, content unchanged, is to read again. The server
    never opens the address."""
    url = clean_url(body.url)
    if url is None:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "not_a_web_address",
            "Only an http or https address can be saved",
        )
    workspace = await _personal(services, user)
    blocks = await _blocks(services, workspace.id, url, body.markdown)
    title = " ".join(body.title.replace("\x00", "").split())[:500] or urlsplit(url).netloc
    root_id = root_doc_id(workspace.id)
    now = float(int(time.time() * 1000))
    async with services.reading.saving:
        root: Doc[Any] = Doc()
        root.apply_update((await services.load_doc(root_id)).get_update())
        before = _saved_before(root, url)
        if before is not None:
            state = root.get_state()
            entry = root.get(PAGES, type=Map)[str(before)]
            with root.transaction():
                entry[SAVED_AT] = now
                entry[READ_AT] = None
            await services.hub.apply_server_update(
                root_id, root.get_update(state), user, item=before
            )
            response.status_code = status.HTTP_200_OK
            return SavedPageOut(id=before, created=False)
        page_id, _, update = create_page(
            root,
            title=title,
            parent=None,
            template_id=None,
            created_by=user.user.id,
            variables={},
            extra={SAVED_URL: url, SAVED_AT: now, READ_AT: None},
            width=user.user.preferences.reading_list_width or workspace.default_page_width,
        )
        await services.hub.apply_server_update(root_id, update, user)
    await services.projector.flush()
    content = write_content(Doc(), blocks)
    if content is not None:
        await services.hub.apply_server_update(str(page_id), content, user)
    return SavedPageOut(id=page_id, created=True)


# --- Connecting a client -----------------------------------------------------------------


class ConnectionIn(BaseModel):
    name: str = Field(
        min_length=1, max_length=200, description="How the account settings will call it."
    )


class ConnectionStartedOut(BaseModel):
    # Kept by the client, to collect its token.
    secret: str
    # Shown by the client and by Trameo: the person checks they are the same.
    code: str
    # The page of this server to open, where the person answers.
    path: str
    expires_in: int
    # Seconds to leave between two questions.
    interval: int


class CollectIn(BaseModel):
    secret: str = Field(max_length=200)


class CollectOut(BaseModel):
    state: Literal["pending", "allowed", "refused", "expired"]
    # The token, given once, with `allowed`.
    token: str | None = None


class ConnectionOut(BaseModel):
    name: str
    code: str


class ConnectionAnswerIn(BaseModel):
    allow: bool


def shown_code(code: str) -> str:
    return f"{code[:4]}-{code[4:]}"


@router.post(
    "/reading-list/connections",
    operation_id="startReadingConnection",
    status_code=status.HTTP_201_CREATED,
)
async def start_connection(
    body: ConnectionIn, request: Request, services: ServicesDep
) -> ConnectionStartedOut:
    """Asks to connect a client that saves to the reading list. Without an account: the
    person opens `path`, signs in and allows it; the client then collects its token."""
    if start_limiter.attempt(f"ip:{client_ip(request)}") is None:
        raise _too_many()
    name = " ".join("".join(c if c.isprintable() else " " for c in body.name).split())
    if not name:
        raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_token_name", "Invalid name")
    started = services.reading.start(name[:MAX_TOKEN_NAME])
    if started is None:
        raise _too_many()
    secret, connection = started
    code = shown_code(connection.code)
    return ConnectionStartedOut(
        secret=secret,
        code=code,
        path=f"/connect?code={code}",
        expires_in=int(CONNECTION_TTL),
        interval=POLL_SECONDS,
    )


@router.post("/reading-list/connections/collect", operation_id="collectReadingConnection")
async def collect_connection(
    body: CollectIn, request: Request, services: ServicesDep
) -> CollectOut:
    """Whether the person has answered, and the token once they have allowed the client.
    It is given once; asked again, the request is `expired`."""
    if collect_limiter.attempt(f"ip:{client_ip(request)}") is None:
        raise _too_many()
    connection = services.reading.by_secret(body.secret)
    if connection is None:
        return CollectOut(state="expired")
    if connection.state == "pending":
        return CollectOut(state="pending")
    services.reading.forget(body.secret)
    if connection.state == "refused" or connection.user_id is None:
        return CollectOut(state="refused")
    try:
        token, _ = await services.tokens.create(
            connection.user_id,
            name=connection.name,
            access="save",
            workspace_ids=None,
            expires_at=None,
            session=connection.session,
        )
    except SessionEnded:
        return CollectOut(state="expired")
    except IdentityError as exc:
        raise ApiError.of(status.HTTP_409_CONFLICT, exc) from exc
    return CollectOut(state="allowed", token=token)


def _asked(services: Services, user: SessionUser, code: str) -> Connection:
    if code_limiter.attempt(f"user:{user.user.id}") is None:
        raise _too_many()
    connection = services.reading.by_code(code)
    if connection is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "connection_not_found",
            "This request has expired or was already answered: start again from the application",
        )
    return connection


@router.get("/reading-list/connections/{code}", operation_id="getReadingConnection")
async def get_connection(code: str, services: ServicesDep, user: SessionOnlyUser) -> ConnectionOut:
    """What asks to be connected, for the page where the person answers."""
    connection = _asked(services, user, code)
    return ConnectionOut(name=connection.name, code=shown_code(connection.code))


@router.post(
    "/reading-list/connections/{code}", operation_id="answerReadingConnection", status_code=204
)
async def answer_connection(
    code: str, body: ConnectionAnswerIn, services: ServicesDep, user: SessionOnlyUser
) -> None:
    """The person's answer. A browser session only: a token never gives another token."""
    connection = _asked(services, user, code)
    if not body.allow:
        connection.state = "refused"
        return
    if await services.workspaces.personal_of(user.user.id) is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "no_personal_workspace", "No personal workspace")
    connection.user_id, connection.session = user.user.id, user.session
    connection.state = "allowed"


__all__ = ["router"]
