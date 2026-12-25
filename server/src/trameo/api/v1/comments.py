"""Comments of a page (ADR 0031): threads on the whole page or on a passage, replies,
edits, deletion, resolution. Writes go through the sync hub, like a device's: open
clients see them at once, and mentions and replies are notified the same way."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Response, status
from pycrdt import Doc
from pydantic import BaseModel, Field, model_validator

from trameo.access import allows
from trameo.api.bootstrap import Services
from trameo.api.errors import ApiError
from trameo.api.security import CurrentUser, ServicesDep
from trameo.api.v1.pages import page_access
from trameo.comments import (
    Comment,
    CommentError,
    Thread,
    add_comment,
    body_from_text,
    check_body,
    comments_doc_id,
    edit_comment,
    find_comment,
    find_thread,
    plain_text,
    read_threads,
    remove_comment,
    resolve_thread,
    whole,
)
from trameo.documents.models import Page
from trameo.identity import SessionUser

router = APIRouter(prefix="/pages", tags=["comments"])


def _at(ms: float) -> datetime:
    return datetime.fromtimestamp(ms / 1000, tz=UTC)


def _time(ms: float | None) -> datetime | None:
    return _at(ms) if ms is not None else None


class CommentOut(BaseModel):
    id: str
    author: str
    created_at: datetime
    edited_at: datetime | None
    text: str = Field(description="Plain text: one line per paragraph, mentions as `@name`.")
    body: dict[str, Any] = Field(
        description="ProseMirror JSON: doc > paragraph > text (marks), hardBreak, mention."
    )

    @classmethod
    def of(cls, comment: Comment) -> CommentOut:
        return cls(
            id=comment.id,
            author=comment.author,
            created_at=_at(comment.created_at_ms),
            edited_at=_time(comment.edited_at_ms),
            text=plain_text(comment.body),
            body=comment.body,
        )


class ThreadOut(BaseModel):
    id: str
    created_at: datetime
    created_by: str
    quote: str | None = Field(description="Commented passage; null for a page comment.")
    resolved_at: datetime | None
    resolved_by: str | None
    comments: list[CommentOut]

    @classmethod
    def of(cls, thread: Thread) -> ThreadOut:
        return cls(
            id=thread.id,
            created_at=_at(thread.created_at_ms),
            created_by=thread.created_by,
            quote=thread.anchor.quote if thread.anchor is not None else None,
            resolved_at=_time(thread.resolved_at_ms),
            resolved_by=thread.resolved_by,
            comments=[CommentOut.of(c) for c in thread.comments],
        )


class CommentsOut(BaseModel):
    threads: list[ThreadOut]


class CommentBody(BaseModel):
    text: str | None = Field(default=None, max_length=10_000)
    body: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _one(self) -> CommentBody:
        if (self.text is None) == (self.body is None):
            raise ValueError("give either `text` or `body`")
        return self

    def content(self) -> dict[str, Any]:
        return check_body(body_from_text(self.text) if self.text is not None else self.body)


class CommentIn(CommentBody):
    thread_id: str | None = Field(
        default=None, description="Thread to reply in; without it, a new page comment."
    )


class ThreadPatch(BaseModel):
    resolved: bool


async def _page(services: Services, user: SessionUser, page_id: UUID, action: str) -> Page:
    page, _ = await page_access(
        services, user, page_id, "read" if action == "read" else "comment", kind="page"
    )
    return page


async def _role_may_manage(services: Services, user: SessionUser, page: Page) -> bool:
    role = await services.access.workspace_role(user.user.id, page.workspace_id)
    return allows(role, "manage")


def _content(body: CommentBody) -> dict[str, Any]:
    try:
        return body.content()
    except CommentError as exc:
        raise ApiError.of(status.HTTP_422_UNPROCESSABLE_CONTENT, exc) from exc


async def _write(services: Services, page: Page, update: bytes, user: SessionUser) -> None:
    await services.hub.apply_server_update(comments_doc_id(page.id), update, user)


def _thread_or_404(doc: Any, thread_id: str) -> Thread:
    thread = find_thread(doc, thread_id)
    if thread is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "thread_not_found", "Thread not found")
    return thread


async def _comments(services: Services, page: Page) -> Doc[Any]:
    return whole((await services.store.load(comments_doc_id(page.id))).doc)


@router.get(
    "/{page_id}/comments",
    operation_id="listComments",
    responses={404: {"description": "unknown page"}},
)
async def list_comments(page_id: UUID, services: ServicesDep, user: CurrentUser) -> CommentsOut:
    """The threads of a page and their comments, oldest first, resolved ones included."""
    page = await _page(services, user, page_id, "read")
    doc = await _comments(services, page)
    return CommentsOut(threads=[ThreadOut.of(t) for t in read_threads(doc)])


@router.post(
    "/{page_id}/comments",
    operation_id="addComment",
    status_code=201,
    responses={
        403: {"description": "role without the comment right"},
        404: {"description": "unknown page or thread"},
        422: {"description": "empty, too long or unsupported content"},
    },
)
async def add_page_comment(
    page_id: UUID, body: CommentIn, services: ServicesDep, user: CurrentUser
) -> ThreadOut:
    """A new comment on the whole page, or a reply in `thread_id`. Returns its thread."""
    page = await _page(services, user, page_id, "comment")
    content = _content(body)
    doc = await _comments(services, page)
    if body.thread_id is not None:
        _thread_or_404(doc, body.thread_id)
    try:
        thread_id, update = add_comment(doc, str(user.user.id), content, body.thread_id)
    except CommentError as exc:
        raise ApiError.of(status.HTTP_422_UNPROCESSABLE_CONTENT, exc) from exc
    await _write(services, page, update, user)
    return ThreadOut.of(_thread_or_404(doc, thread_id))


@router.patch(
    "/{page_id}/comments/threads/{thread_id}",
    operation_id="updateCommentThread",
    responses={
        403: {"description": "role without the comment right"},
        404: {"description": "unknown page or thread"},
    },
)
async def update_thread(
    page_id: UUID, thread_id: str, body: ThreadPatch, services: ServicesDep, user: CurrentUser
) -> ThreadOut:
    """Resolves or reopens a thread."""
    page = await _page(services, user, page_id, "comment")
    doc = await _comments(services, page)
    _thread_or_404(doc, thread_id)
    update = resolve_thread(doc, thread_id, str(user.user.id), body.resolved)
    if update is not None:
        await _write(services, page, update, user)
    return ThreadOut.of(_thread_or_404(doc, thread_id))


async def _own_comment(
    services: Services, user: SessionUser, page: Page, comment_id: str, *, manage: bool
) -> tuple[Any, Comment]:
    doc = await _comments(services, page)
    comment = find_comment(doc, comment_id)
    if comment is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "comment_not_found", "Comment not found")
    if comment.author != str(user.user.id) and not (
        manage and await _role_may_manage(services, user, page)
    ):
        raise ApiError(status.HTTP_403_FORBIDDEN, "comment_not_own", "Only its author may do this")
    return doc, comment


@router.patch(
    "/{page_id}/comments/{comment_id}",
    operation_id="updateComment",
    responses={
        403: {"description": "a comment of someone else"},
        404: {"description": "unknown page or comment"},
        422: {"description": "empty, too long or unsupported content"},
    },
)
async def update_comment(
    page_id: UUID, comment_id: str, body: CommentBody, services: ServicesDep, user: CurrentUser
) -> CommentOut:
    """Changes the text of one's own comment."""
    page = await _page(services, user, page_id, "comment")
    content = _content(body)
    doc, comment = await _own_comment(services, user, page, comment_id, manage=False)
    try:
        update = edit_comment(doc, comment, content)
    except CommentError as exc:
        raise ApiError.of(status.HTTP_422_UNPROCESSABLE_CONTENT, exc) from exc
    await _write(services, page, update, user)
    return CommentOut.of(find_comment(doc, comment_id) or comment)


@router.delete(
    "/{page_id}/comments/{comment_id}",
    operation_id="deleteComment",
    status_code=204,
    responses={
        403: {"description": "a comment of someone else, for a non-owner"},
        404: {"description": "unknown page or comment"},
    },
)
async def delete_comment(
    page_id: UUID, comment_id: str, services: ServicesDep, user: CurrentUser
) -> Response:
    """Deletes one's own comment; owners may delete any. A thread goes with its last
    comment."""
    page = await _page(services, user, page_id, "comment")
    doc, comment = await _own_comment(services, user, page, comment_id, manage=True)
    await _write(services, page, remove_comment(doc, comment), user)
    return Response(status_code=204)
