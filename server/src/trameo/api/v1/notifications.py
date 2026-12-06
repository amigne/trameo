"""Notifications of the signed-in account (ADR 0031): mentioned in a comment, reply in a
thread one is in. Those of pages the account can no longer read are left out.

`ai_key_order` (ADR 0032) concerns no page: an administrator changed the order in which the
levels of AI keys are used."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, Field

from trameo.access import allows
from trameo.api.security import CurrentUser, ServicesDep

router = APIRouter(prefix="/notifications", tags=["notifications"])

EXCERPT = 200


class NotificationOut(BaseModel):
    id: int
    kind: Literal["mention", "reply", "ai_key_order"]
    workspace_id: UUID | None
    page_id: UUID | None
    page_title: str
    thread_id: str | None
    comment_id: str | None
    actor_id: str | None
    actor_name: str | None = Field(description="Name of the comment's author, if known.")
    excerpt: str
    created_at: datetime
    read: bool


class NotificationsOut(BaseModel):
    items: list[NotificationOut]
    unread: int


class ReadIn(BaseModel):
    ids: list[int] | None = Field(default=None, description="Without ids: all of them.")


@router.get("", operation_id="listNotifications")
async def list_notifications(services: ServicesDep, user: CurrentUser) -> NotificationsOut:
    """The latest notifications, the most recent first, and how many are unread."""
    found = await services.comments.notifications(user.user.id)
    pages = {}
    for page_id in {n.page_id for n in found if n.page_id is not None}:
        page = await services.documents.get_page(page_id)
        if page is not None and page.trashed_at is None:
            pages[page_id] = page
    roles = {m.workspace_id: m.role for m in await services.access.memberships_of(user.user.id)}
    actors: dict[UUID, str] = {}
    ids = []
    for n in found:
        try:
            ids.append(UUID(n.actor_id or ""))
        except ValueError:
            continue
    for actor_id, info in (await services.identity.users_by_ids(ids)).items():
        actors[actor_id] = (info.name or "").strip() or info.email
    items: list[NotificationOut] = []
    for n in found:
        try:
            actor_name = actors.get(UUID(n.actor_id or ""))
        except ValueError:
            actor_name = None
        if n.kind == "ai_key_order":
            items.append(
                NotificationOut(
                    id=n.id,
                    kind="ai_key_order",
                    workspace_id=None,
                    page_id=None,
                    page_title="",
                    thread_id=None,
                    comment_id=None,
                    actor_id=n.actor_id,
                    actor_name=actor_name,
                    excerpt="",
                    created_at=n.created_at,
                    read=n.read_at is not None,
                )
            )
            continue
        page = pages.get(n.page_id) if n.page_id is not None else None
        if page is None or not allows(roles.get(page.workspace_id), "read"):
            continue
        excerpt = " ".join(n.text.split())
        items.append(
            NotificationOut(
                id=n.id,
                kind="mention" if n.kind == "mention" else "reply",
                workspace_id=page.workspace_id,
                page_id=n.page_id,
                page_title=page.title,
                thread_id=n.thread_id,
                comment_id=n.comment_id,
                actor_id=n.actor_id,
                actor_name=actor_name,
                excerpt=excerpt[:EXCERPT] + ("…" if len(excerpt) > EXCERPT else ""),
                created_at=n.created_at,
                read=n.read_at is not None,
            )
        )
    return NotificationsOut(items=items, unread=sum(not i.read for i in items))


@router.post("/read", operation_id="markNotificationsRead", status_code=204)
async def mark_read(body: ReadIn, services: ServicesDep, user: CurrentUser) -> None:
    """Marks notifications read: those given, or all of them."""
    await services.comments.mark_read(user.user.id, body.ids)
