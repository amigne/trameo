"""Notifications of the signed-in account (ADR 0031, 0043): the bell, and the settings of
the channels, the preferences per event type and the quiet hours.

The bell lists the notifications it accepted; those of pages the account can no longer
read are left out."""

from collections.abc import Mapping
from datetime import datetime, time
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, status
from pydantic import BaseModel, Field

from trameo.access import allows
from trameo.api.bootstrap import Services
from trameo.api.errors import ApiError
from trameo.api.security import CurrentUser, RateLimiter, ServicesDep, WholeAccountUser, limited
from trameo.api.values import RowId
from trameo.core.i18n import current_language, tr
from trameo.core.notify import Severity
from trameo.core.webpush import b64url, vapid_of
from trameo.notifications import (
    BELL,
    ChannelInfo,
    NotFound,
    QuietHours,
    Refused,
    SettingsInfo,
    mask_of,
    severities_of,
)

router = APIRouter(prefix="/notifications", tags=["notifications"])

EXCERPT = 200
HHMM = Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$", examples=["08:00"])]


class NotificationOut(BaseModel):
    id: int
    event_type: str = Field(description="`comments.mention`, `comments.reply`, `ai.key_order`…")
    severity: Severity
    title: str = Field(description="The notification in words, in the account's language.")
    workspace_id: UUID | None
    page_id: UUID | None
    page_title: str
    thread_id: str | None
    comment_id: str | None
    actor_id: str | None
    actor_name: str | None = Field(description="Name of the account that caused it, if known.")
    excerpt: str
    count: int = Field(description="How many events were grouped into it.")
    created_at: datetime = Field(description="Date of its latest event.")
    read: bool


class FailingChannelOut(BaseModel):
    id: UUID
    kind: str
    name: str
    last_error: str | None


class NotificationsOut(BaseModel):
    items: list[NotificationOut]
    unread: int
    failing: list[FailingChannelOut] = Field(description="Channels that keep failing.")


class ReadIn(BaseModel):
    ids: list[RowId] | None = Field(default=None, description="Without ids: all of them.")


class NotificationEventTypeOut(BaseModel):
    id: str
    label: str
    description: str
    default_severity: Severity
    locked: list[str] = Field(description="Kinds of channels on which it cannot be refused.")


class ChannelKindOut(BaseModel):
    id: str
    label: str
    available: bool
    supports_digest: bool
    addable: bool = Field(default=False, description="A member can add channels of this kind.")


class NotificationChannelOut(BaseModel):
    id: UUID
    kind: str
    name: str
    builtin: bool
    enabled: bool
    available: bool = Field(description="False when the server cannot use it (no SMTP…).")
    delivery_mode: str = Field(description="`immediate`, `hourly` or `daily`.")
    digest_time: str
    failing_since: datetime | None
    last_error: str | None
    settings: dict[str, Any] = Field(
        default_factory=dict,
        description="What can be shown of its settings (Apprise: `summary`, `title_only`).",
    )

    @classmethod
    def of(cls, c: ChannelInfo) -> NotificationChannelOut:
        return cls(
            id=c.id,
            kind=c.kind,
            name=c.name,
            builtin=c.builtin,
            enabled=c.enabled,
            available=c.available,
            delivery_mode=c.delivery_mode,
            digest_time=c.digest_time.strftime("%H:%M"),
            failing_since=c.failing_since,
            last_error=c.last_error,
            settings=c.settings,
        )


class NotificationPreferenceOut(BaseModel):
    event_type: str
    channel_id: UUID
    severities: list[Severity]
    default: bool


class QuietHoursIO(BaseModel):
    enabled: bool
    start: HHMM
    end: HHMM
    urgent: bool = Field(description="Urgent notifications go through the quiet hours.")


class NotificationSettingsOut(BaseModel):
    event_types: list[NotificationEventTypeOut]
    kinds: list[ChannelKindOut]
    channels: list[NotificationChannelOut]
    preferences: list[NotificationPreferenceOut]
    quiet_hours: QuietHoursIO
    mail_links: bool = Field(description="Whether e-mails carry links (public URL set).")


class NotificationPreferenceIn(BaseModel):
    event_type: str
    channel_id: UUID
    severities: list[Severity] | None = Field(description="None: back to the default.")


class NotificationPreferencesIn(BaseModel):
    cells: list[NotificationPreferenceIn]


class NotificationChannelIn(BaseModel):
    enabled: bool | None = None
    delivery_mode: str | None = None
    digest_time: HHMM | None = None
    name: str | None = Field(default=None, max_length=200)
    settings: dict[str, Any] | None = Field(
        default=None,
        description="New settings of an added channel; an Apprise `url` left out is kept.",
    )


class NotificationChannelCreate(BaseModel):
    kind: str = Field(description="`apprise`, `webhook` or `webpush`.")
    name: str = Field(default="", max_length=200)
    settings: dict[str, Any] = Field(
        description=(
            "Apprise: `url`, `title_only`. Webhook: `url`, `headers`, `secret`, `title_only`."
            " Web Push: `endpoint`, `p256dh`, `auth` of the browser's subscription."
            " Secrets are sealed and never shown again."
        )
    )
    delivery_mode: str = "immediate"


# Reasons a channel's settings are refused, as error codes for the interface.
CHANNEL_REFUSALS = frozenset(
    {
        "invalid_url",
        "unsupported_service",
        "no_master_key",
        "too_many_channels",
        "invalid_headers",
        "invalid_secret",
        "invalid_subscription",
    }
)


def _refused(exc: Refused) -> ApiError:
    reason = str(exc)
    if reason in CHANNEL_REFUSALS:
        return ApiError(422, f"notification_channel_{reason}", reason)
    return ApiError(422, "notification_refused", reason)


class ChannelTestIn(BaseModel):
    severity: Severity = "normal"


class ChannelTestOut(BaseModel):
    ok: bool
    error: str | None


def _hhmm(value: str) -> time:
    hours, minutes = value.split(":")
    return time(int(hours), int(minutes))


def _not_found() -> ApiError:
    return ApiError(404, "notification_channel_not_found", "Channel not found")


def _workspace(payload: Mapping[str, Any]) -> UUID | None:
    try:
        return UUID(str(payload.get("workspace_id")))
    except ValueError:
        return None


@router.get("", operation_id="listNotifications")
async def list_notifications(services: ServicesDep, user: CurrentUser) -> NotificationsOut:
    """The latest notifications of the bell, the most recent first, how many are unread,
    and the channels that keep failing."""
    notifications = services.notifications
    found = await notifications.bell(user.user.id)
    pages = {
        page_id: page
        for page_id, page in (
            await services.documents.get_pages([n.page_id for n in found if n.page_id])
        ).items()
        if not page.in_trash
    }
    roles = {m.workspace_id: m.role for m in await services.access.memberships_of(user.user.id)}
    ids = []
    for n in found:
        try:
            ids.append(UUID(n.actor_id or ""))
        except ValueError:
            continue
    actors = {
        str(actor_id): (info.name or "").strip() or info.email
        for actor_id, info in (await services.identity.users_by_ids(ids)).items()
    }
    language = current_language()
    items: list[NotificationOut] = []
    for n in found:
        page = pages.get(n.page_id) if n.page_id is not None else None
        if n.page_id is not None and (
            page is None or not allows(roles.get(page.workspace_id), "read")
        ):
            continue
        if n.page_id is None and limited(user) and _workspace(n.payload) not in roles:
            continue
        actor_name = actors.get(n.actor_id or "")
        event_type = notifications.registry.event_types.get(n.event_type)
        context: dict[str, Any] = {
            "actor": actor_name or (tr("A former member") if n.actor_id else None),
            "page": (page.title.strip() or tr("Untitled")) if page is not None else None,
            "severity": n.severity,
        }
        title = (
            event_type.render({"payload": n.payload, "count": n.count}, context, language).title
            if event_type is not None
            else n.event_type
        )
        excerpt = " ".join(str(n.payload.get("excerpt") or "").split())
        items.append(
            NotificationOut(
                id=n.id,
                event_type=n.event_type,
                severity=n.severity,
                title=title,
                workspace_id=page.workspace_id if page is not None else None,
                page_id=n.page_id,
                page_title=page.title if page is not None else "",
                thread_id=n.payload.get("thread_id"),
                comment_id=n.payload.get("comment_id"),
                actor_id=n.actor_id,
                actor_name=actor_name,
                excerpt=excerpt[:EXCERPT] + ("…" if len(excerpt) > EXCERPT else ""),
                count=n.count,
                created_at=n.updated_at,
                read=n.read_at is not None,
            )
        )
    failing = [
        FailingChannelOut(id=c.id, kind=c.kind, name=c.name, last_error=c.last_error)
        for c in await notifications.failing(user.user.id)
    ]
    return NotificationsOut(items=items, unread=sum(not i.read for i in items), failing=failing)


@router.post("/read", operation_id="markNotificationsRead", status_code=204)
async def mark_read(body: ReadIn, services: ServicesDep, user: WholeAccountUser) -> None:
    """Marks notifications read: those given, or all of them."""
    await services.notifications.mark_read(user.user.id, body.ids)


def _settings_out(services: Services, info: SettingsInfo) -> NotificationSettingsOut:
    registry = services.notifications.registry
    return NotificationSettingsOut(
        event_types=[
            NotificationEventTypeOut(
                id=e.id,
                label=e.label,
                description=e.description,
                default_severity=e.default_severity,
                locked=sorted(e.locked),
            )
            for e in registry.event_types.values()
            if e.configurable
        ],
        kinds=[
            ChannelKindOut(
                id=k.id,
                label=k.label,
                available=k.id == BELL or k.send is not None,
                supports_digest=k.supports_digest,
                addable=not k.builtin and k.configure is not None,
            )
            for k in registry.kinds.values()
        ],
        channels=[NotificationChannelOut.of(c) for c in info.channels],
        preferences=[
            NotificationPreferenceOut(
                event_type=type_id,
                channel_id=channel_id,
                severities=severities_of(mask),
                default=default,
            )
            for (type_id, channel_id), (mask, default) in info.preferences.items()
        ],
        quiet_hours=QuietHoursIO(
            enabled=info.quiet.enabled,
            start=info.quiet.start.strftime("%H:%M"),
            end=info.quiet.end.strftime("%H:%M"),
            urgent=info.quiet.urgent,
        ),
        mail_links=bool(services.settings.public_url),
    )


@router.get("/settings", operation_id="getNotificationSettings")
async def get_settings(services: ServicesDep, user: CurrentUser) -> NotificationSettingsOut:
    """Event types, channels, the grid of accepted severities and the quiet hours."""
    return _settings_out(services, await services.notifications.settings(user.user.id))


@router.put("/preferences", operation_id="setNotificationPreferences")
async def set_preferences(
    body: NotificationPreferencesIn, services: ServicesDep, user: WholeAccountUser
) -> NotificationSettingsOut:
    """Sets cells of the grid: the severities accepted for an event type on a channel."""
    cells = [
        (c.event_type, c.channel_id, None if c.severities is None else mask_of(c.severities))
        for c in body.cells
    ]
    try:
        await services.notifications.set_preferences(user.user.id, cells)
    except NotFound as exc:
        raise _not_found() from exc
    except Refused as exc:
        raise ApiError(422, "notification_refused", str(exc)) from exc
    return _settings_out(services, await services.notifications.settings(user.user.id))


@router.put("/quiet-hours", operation_id="setQuietHours")
async def set_quiet_hours(
    body: QuietHoursIO, services: ServicesDep, user: WholeAccountUser
) -> NotificationSettingsOut:
    """Quiet hours, in the account's time zone: channels other than the bell wait."""
    await services.notifications.set_quiet(
        user.user.id, QuietHours(body.enabled, _hhmm(body.start), _hhmm(body.end), body.urgent)
    )
    return _settings_out(services, await services.notifications.settings(user.user.id))


@router.patch("/channels/{channel_id}", operation_id="updateNotificationChannel")
async def update_channel(
    channel_id: UUID, body: NotificationChannelIn, services: ServicesDep, user: WholeAccountUser
) -> NotificationChannelOut:
    """Turns a channel on or off, or changes its delivery mode (digests)."""
    try:
        channel = await services.notifications.update_channel(
            user.user.id,
            channel_id,
            enabled=body.enabled,
            delivery_mode=body.delivery_mode,
            digest_time=_hhmm(body.digest_time) if body.digest_time else None,
            name=body.name,
            settings=body.settings,
        )
    except NotFound as exc:
        raise _not_found() from exc
    except Refused as exc:
        raise _refused(exc) from exc
    return NotificationChannelOut.of(channel)


class PushKeyOut(BaseModel):
    public_key: str | None = Field(
        description="VAPID public key (base64url) for `PushManager.subscribe`; null when the "
        "server has no secrets key."
    )


@router.get("/push-key", operation_id="getPushKey")
async def push_key(services: ServicesDep, user: CurrentUser) -> PushKeyOut:
    """The key browsers subscribe with, to receive notifications by Web Push."""
    vapid = vapid_of(services.settings)
    return PushKeyOut(public_key=None if vapid is None else b64url(vapid.public_key))


@router.post("/channels", operation_id="addNotificationChannel", status_code=201)
async def add_channel(
    body: NotificationChannelCreate, services: ServicesDep, user: WholeAccountUser
) -> NotificationChannelOut:
    """Adds a channel (ntfy and other services through Apprise). It accepts high and
    urgent notifications until the preferences say otherwise."""
    try:
        channel = await services.notifications.add_channel(
            user.user.id, body.kind, body.name, body.settings, delivery_mode=body.delivery_mode
        )
    except Refused as exc:
        raise _refused(exc) from exc
    return NotificationChannelOut.of(channel)


@router.delete("/channels/{channel_id}", operation_id="deleteNotificationChannel", status_code=204)
async def delete_channel(channel_id: UUID, services: ServicesDep, user: WholeAccountUser) -> None:
    """Removes an added channel; the bell and e-mail cannot be removed."""
    try:
        await services.notifications.delete_channel(user.user.id, channel_id)
    except NotFound as exc:
        raise _not_found() from exc
    except Refused as exc:
        raise _refused(exc) from exc


# Tests sent per account (#578): each one reaches an outside service (webhook, ntfy, mail).
test_limiter = RateLimiter(limit=10, window=60)


@router.post("/channels/{channel_id}/test", operation_id="testNotificationChannel")
async def test_channel(
    channel_id: UUID, body: ChannelTestIn, services: ServicesDep, user: WholeAccountUser
) -> ChannelTestOut:
    """Sends a test to one channel, whatever the preferences and the quiet hours."""
    key = f"user:{user.user.id}"
    if test_limiter.attempt(key) is None:
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "too_many_attempts_wait",
            "Too many attempts, try again in a few minutes",
            headers={"Retry-After": str(test_limiter.retry_after(key))},
        )
    try:
        error = await services.notifications.test(user.user.id, channel_id, body.severity)
    except NotFound as exc:
        raise _not_found() from exc
    return ChannelTestOut(ok=error is None, error=error)
