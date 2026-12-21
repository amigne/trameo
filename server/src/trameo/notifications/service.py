"""Public service of the notifications module (ADR 0043): records what members are told
about, applies their choices, and delivers on their channels."""

import logging
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from typing import Any, Final, Protocol
from uuid import UUID, uuid7
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import Row, delete, func, insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from trameo.core.crypto import KeyBox, Unreadable
from trameo.core.i18n import speaking, tr
from trameo.core.notify import SEVERITIES, Event, Severity
from trameo.notifications.catalog import CHANNEL_FAILING, TEST
from trameo.notifications.models import (
    Notification,
    NotificationChannel,
    NotificationDelivery,
    NotificationPreference,
    NotificationSettings,
    PageWatch,
)
from trameo.notifications.registry import (
    BELL,
    BIT,
    LEVEL,
    ChannelGone,
    DeliveryError,
    EventType,
    Message,
    Recipient,
    Registry,
    severity_name,
)
from trameo.notifications.sealed import open_sealed, seal, sealed

logger = logging.getLogger(__name__)

# A failed delivery is tried again after these delays, then marked failed.
RETRIES: Final = (timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=30))
# After this many notifications in a row that failed on a channel, it is failing.
FAILING_AFTER: Final = 3
RETENTION: Final = timedelta(days=90)
# A delivery taken by a worker is not taken by another one for this long.
LEASE: Final = timedelta(minutes=10)
BATCH: Final = 200
DELIVERY_MODES: Final = ("immediate", "hourly", "daily")


class Directory(Protocol):
    """What the module needs to know of accounts and pages, given by the composition root
    (business modules are independent of each other)."""

    async def recipients(self, user_ids: Collection[UUID]) -> dict[UUID, Recipient]:
        """The active accounts among these, with their address, language and zone."""
        ...

    async def readers(self, page_id: UUID, user_ids: Collection[UUID]) -> set[UUID]:
        """Those of these accounts who may read the page (none if it is in the trash)."""
        ...

    async def page_title(self, page_id: UUID) -> str | None: ...

    async def page_workspace(self, page_id: UUID) -> UUID | None: ...

    async def names(self, actor_ids: Collection[str]) -> dict[str, str]:
        """Display names of accounts written as ids in documents."""
        ...


# Channels a member may add, besides the built-in ones.
MAX_CHANNELS: Final = 20


class NotFound(Exception):
    pass


class Refused(ValueError):
    """A change the settings do not allow (the bell cannot be disabled…)."""


@dataclass(frozen=True, slots=True)
class NotificationInfo:
    id: int
    event_type: str
    severity: Severity
    page_id: UUID | None
    actor_id: str | None
    payload: dict[str, Any]
    count: int
    created_at: datetime
    updated_at: datetime
    read_at: datetime | None


@dataclass(frozen=True, slots=True)
class ChannelInfo:
    id: UUID
    kind: str
    name: str
    builtin: bool
    enabled: bool
    available: bool
    delivery_mode: str
    digest_time: time
    failing_since: datetime | None
    last_error: str | None
    # What the member may see of its settings (never a secret).
    settings: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class QuietHours:
    enabled: bool = False
    start: time = time(22, 0)
    end: time = time(7, 0)
    urgent: bool = True


@dataclass(frozen=True, slots=True)
class SettingsInfo:
    channels: list[ChannelInfo]
    # (event type, channel id) → accepted severities, and whether it is the default.
    preferences: dict[tuple[str, UUID], tuple[int, bool]]
    quiet: QuietHours


@dataclass(slots=True)
class DeliveryReport:
    # Deliveries taken in this run (at most `BATCH`: run again while it is full).
    taken: int = 0
    sent: int = 0
    failed: int = 0
    retried: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError, ValueError:
        return ZoneInfo("UTC")


def after_quiet(due: datetime, zone: str, quiet: QuietHours, severity: Severity) -> datetime:
    """When a delivery due at `due` may go, given the member's quiet hours."""
    if not quiet.enabled or quiet.start == quiet.end:
        return due
    if severity == "urgent" and quiet.urgent:
        return due
    tz = _zone(zone)
    local = due.astimezone(tz)
    t = local.time().replace(tzinfo=None)
    if quiet.start < quiet.end:
        inside = quiet.start <= t < quiet.end
        end_day = local.date()
    else:
        inside = t >= quiet.start or t < quiet.end
        end_day = local.date() + timedelta(days=1) if t >= quiet.start else local.date()
    if not inside:
        return due
    return datetime.combine(end_day, quiet.end, tzinfo=tz).astimezone(UTC)


def next_digest(now: datetime, mode: str, at: time, zone: str) -> datetime:
    """When the next digest of a channel goes: the next hour, or the next day at `at`."""
    tz = _zone(zone)
    local = now.astimezone(tz)
    if mode == "hourly":
        top = local.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        return top.astimezone(UTC)
    today = datetime.combine(local.date(), at, tzinfo=tz)
    if today <= local:
        today = datetime.combine(local.date() + timedelta(days=1), at, tzinfo=tz)
    return today.astimezone(UTC)


def _info(row: Row[Any]) -> NotificationInfo:
    return NotificationInfo(
        id=row.id,
        event_type=row.event_type,
        severity=severity_name(row.severity),
        page_id=row.page_id,
        actor_id=row.actor_id,
        payload=dict(row.payload or {}),
        count=row._mapping["count"],
        created_at=row.created_at,
        updated_at=row.updated_at,
        read_at=row.read_at,
    )


_COLUMNS = (
    Notification.id,
    Notification.user_id,
    Notification.event_type,
    Notification.severity,
    Notification.page_id,
    Notification.actor_id,
    Notification.payload,
    Notification.count,
    Notification.created_at,
    Notification.updated_at,
    Notification.read_at,
)


async def forget_pages(conn: AsyncConnection, page_ids: Collection[UUID]) -> None:
    """Pages erased for good: their notifications go, with their deliveries."""
    ids = list(page_ids)
    if ids:
        await conn.execute(delete(Notification).where(Notification.page_id.in_(ids)))
        await conn.execute(delete(PageWatch).where(PageWatch.page_id.in_(ids)))


@dataclass(frozen=True, slots=True)
class Watch:
    """A page an account watches, with or without its subpages; no page: a workspace."""

    workspace_id: UUID
    page_id: UUID | None
    subpages: bool
    created_at: datetime


class NotificationService:
    def __init__(
        self,
        engine: AsyncEngine,
        registry: Registry,
        directory: Directory,
        public_url: str | None = None,
        kick: Callable[[], None] | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._engine = engine
        self.registry = registry
        self._directory = directory
        self._public_url = public_url.rstrip("/") if public_url else None
        self._kick = kick
        self._clock = clock or (lambda: datetime.now(UTC))

    # --- Emitting (the `Notifier` of trameo.core.notify) -------------------------------

    def kick(self) -> None:
        if self._kick is not None:
            try:
                self._kick()
            except Exception:
                logger.exception("could not ask for the notifications to be delivered")

    async def notify(self, events: Sequence[Event]) -> int:
        """Emits in a transaction of its own, then asks for the delivery."""
        async with self._engine.begin() as conn:
            made = await self.emit(conn, events)
        if made:
            self.kick()
        return made

    async def emit(self, conn: AsyncConnection, events: Sequence[Event]) -> int:
        now = self._clock()
        made = 0
        for event in events:
            event_type = self.registry.event_types.get(event.event_type)
            if event_type is None:
                raise ValueError(f"unknown event type {event.event_type}")
            made += await self._emit_one(conn, event_type, event, now)
        return made

    async def _emit_one(
        self, conn: AsyncConnection, event_type: EventType, event: Event, now: datetime
    ) -> int:
        if event_type.page_bound and event.page_id is None:
            # Its readers could not be checked: nobody is told (#558).
            logger.error("notification %s without a page: not sent", event_type.id)
            return 0
        severity: Severity = event.severity or event_type.default_severity
        users = {u for u in event.user_ids if str(u) != event.actor_id}
        if users and event.page_id is not None:
            users &= await self._directory.readers(event.page_id, users)
        if not users:
            return 0
        recipients = await self._directory.recipients(users)
        users &= set(recipients)
        if not users:
            return 0
        await self._ensure_builtin(conn, users)
        channels = (
            await conn.execute(
                select(NotificationChannel).where(NotificationChannel.user_id.in_(users))
            )
        ).all()
        prefs = {
            (row.user_id, row.channel_id): row.severities
            for row in await conn.execute(
                select(NotificationPreference).where(
                    NotificationPreference.user_id.in_(users),
                    NotificationPreference.event_type == event_type.id,
                )
            )
        }
        quiet = await self._quiet(conn, users)
        made = 0
        for user_id in sorted(users):
            mine = [c for c in channels if c.user_id == user_id]

            def accepts(channel: Any, user_id: UUID = user_id) -> bool:
                if channel.kind in event_type.locked:
                    return True
                mask = prefs.get((user_id, channel.id), event_type.default_for(channel.kind))
                return bool(mask & BIT[severity])

            in_bell = any(c.kind == BELL and accepts(c) for c in mine)
            if event_type.group_window is not None and event.group_key is not None:
                grouped = await conn.execute(
                    update(Notification)
                    .where(
                        Notification.id
                        == select(Notification.id)
                        .where(
                            Notification.user_id == user_id,
                            Notification.event_type == event_type.id,
                            Notification.group_key == event.group_key,
                            Notification.read_at.is_(None),
                            Notification.created_at >= now - event_type.group_window,
                        )
                        .order_by(Notification.created_at.desc())
                        .limit(1)
                        .scalar_subquery()
                    )
                    .values(
                        count=Notification.count + 1,
                        actor_id=event.actor_id,
                        payload=event.payload,
                        updated_at=now,
                        severity=func.greatest(Notification.severity, LEVEL[severity]),
                        in_bell=Notification.in_bell | in_bell,
                    )
                    .returning(Notification.id)
                )
                if grouped.first() is not None:
                    # Its pending deliveries will say the latest; sent ones are not repeated.
                    made += 1
                    continue
            inserted = await conn.execute(
                pg_insert(Notification)
                .values(
                    user_id=user_id,
                    event_type=event_type.id,
                    severity=LEVEL[severity],
                    page_id=event.page_id,
                    actor_id=event.actor_id,
                    payload=event.payload,
                    group_key=event.group_key,
                    dedup_key=event.dedup_key,
                    in_bell=in_bell,
                    created_at=now,
                    updated_at=now,
                )
                .on_conflict_do_nothing()
                .returning(Notification.id)
            )
            notification_id = inserted.scalar_one_or_none()
            if notification_id is None:
                continue
            made += 1
            recipient = recipients[user_id]
            for channel in mine:
                kind = self.registry.kinds.get(channel.kind)
                if channel.kind == BELL or kind is None or kind.send is None:
                    continue
                if not channel.enabled or not accepts(channel):
                    continue
                if event.channels is not None and channel.kind not in event.channels:
                    continue
                digest = (
                    kind.supports_digest
                    and channel.delivery_mode != "immediate"
                    and severity != "urgent"
                )
                due = (
                    next_digest(
                        now, channel.delivery_mode, channel.digest_time, recipient.time_zone
                    )
                    if digest
                    else now
                )
                due = after_quiet(due, recipient.time_zone, quiet[user_id], severity)
                await conn.execute(
                    insert(NotificationDelivery).values(
                        notification_id=notification_id,
                        channel_id=channel.id,
                        state="digest" if digest else "pending",
                        due_at=due,
                    )
                )
        return made

    async def withdraw(
        self, conn: AsyncConnection, event_types: Collection[str], dedup_keys: Collection[str]
    ) -> None:
        keys = list(dedup_keys)
        if not keys:
            return
        await conn.execute(
            delete(Notification).where(
                Notification.event_type.in_(list(event_types)), Notification.dedup_key.in_(keys)
            )
        )

    async def forget_pages(self, conn: AsyncConnection, page_ids: Collection[UUID]) -> None:
        await forget_pages(conn, page_ids)

    async def _ensure_builtin(self, conn: AsyncConnection, users: Collection[UUID]) -> None:
        """The bell and e-mail channels of these accounts, made on first use."""
        rows = [
            {"user_id": user_id, "kind": kind.id, "builtin": True}
            for user_id in users
            for kind in self.registry.kinds.values()
            if kind.builtin
        ]
        if rows:
            await conn.execute(
                pg_insert(NotificationChannel)
                .values(rows)
                .on_conflict_do_nothing(
                    index_elements=["user_id", "kind"], index_where=text("builtin")
                )
            )

    async def _quiet(
        self, conn: AsyncConnection, users: Collection[UUID]
    ) -> dict[UUID, QuietHours]:
        out = {user_id: QuietHours() for user_id in users}
        rows = await conn.execute(
            select(NotificationSettings).where(NotificationSettings.user_id.in_(list(users)))
        )
        for row in rows:
            out[row.user_id] = QuietHours(
                row.quiet_enabled, row.quiet_start, row.quiet_end, row.quiet_urgent
            )
        return out

    # --- The bell ----------------------------------------------------------------------

    async def bell(self, user_id: UUID, limit: int = 100) -> list[NotificationInfo]:
        """The latest notifications the bell accepted, the most recently updated first."""
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(*_COLUMNS)
                .where(Notification.user_id == user_id, Notification.in_bell)
                .order_by(Notification.updated_at.desc(), Notification.id.desc())
                .limit(limit)
            )
            return [_info(row) for row in rows]

    async def mark_read(self, user_id: UUID, ids: Collection[int] | None = None) -> int:
        stmt = update(Notification).where(
            Notification.user_id == user_id, Notification.read_at.is_(None)
        )
        if ids is not None:
            stmt = stmt.where(Notification.id.in_(list(ids)))
        async with self._engine.begin() as conn:
            result = await conn.execute(stmt.values(read_at=func.now()))
            return int(result.rowcount)

    async def failing(self, user_id: UUID) -> list[ChannelInfo]:
        """The channels of an account that keep failing (read only: the bell asks often)."""
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(NotificationChannel).where(
                    NotificationChannel.user_id == user_id,
                    NotificationChannel.failing_since.is_not(None),
                )
            )
            return [self._channel(row) for row in rows]

    # --- Settings ----------------------------------------------------------------------

    def _channel(self, row: Any) -> ChannelInfo:
        kind = self.registry.kinds.get(row.kind)
        available = kind is not None and (kind.id == BELL or kind.send is not None)
        return ChannelInfo(
            id=row.id,
            kind=row.kind,
            name=row.name,
            builtin=row.builtin,
            enabled=row.enabled,
            available=available,
            delivery_mode=row.delivery_mode,
            digest_time=row.digest_time,
            failing_since=row.failing_since,
            last_error=row.last_error,
            settings=kind.describe(row.config or {}) if kind and kind.describe else {},
        )

    def _configured(
        self,
        kind_id: str,
        incoming: Mapping[str, Any],
        previous: Mapping[str, Any],
        channel_id: UUID,
    ) -> dict[str, Any]:
        kind = self.registry.kinds.get(kind_id)
        if kind is None or kind.builtin or kind.configure is None:
            raise Refused(f"channels of kind {kind_id} cannot be added")
        try:
            return kind.configure(incoming, previous, channel_id)
        except ValueError as exc:
            raise Refused(str(exc)) from exc

    async def add_channel(
        self,
        user_id: UUID,
        kind: str,
        name: str,
        settings: Mapping[str, Any],
        *,
        delivery_mode: str = "immediate",
    ) -> ChannelInfo:
        """A channel the member adds (ntfy…), with its settings checked and sealed."""
        # Its id is chosen here: its secrets are sealed for it (#547).
        channel_id = uuid7()
        config = self._configured(kind, settings, {}, channel_id)
        if delivery_mode not in DELIVERY_MODES:
            raise Refused(f"unknown delivery mode {delivery_mode}")
        async with self._engine.begin() as conn:
            count = await conn.scalar(
                select(func.count())
                .select_from(NotificationChannel)
                .where(NotificationChannel.user_id == user_id, ~NotificationChannel.builtin)
            )
            if (count or 0) >= MAX_CHANNELS:
                raise Refused("too_many_channels")
            row = (
                await conn.execute(
                    insert(NotificationChannel)
                    .values(
                        id=channel_id,
                        user_id=user_id,
                        kind=kind,
                        name=name.strip()[:200],
                        config=config,
                        delivery_mode=delivery_mode,
                    )
                    .returning(NotificationChannel)
                )
            ).one()
        return self._channel(row)

    async def delete_channel(self, user_id: UUID, channel_id: UUID) -> None:
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    select(NotificationChannel).where(
                        NotificationChannel.id == channel_id,
                        NotificationChannel.user_id == user_id,
                    )
                )
            ).first()
            if row is None:
                raise NotFound(str(channel_id))
            if row.builtin:
                raise Refused("built-in channels cannot be removed")
            await conn.execute(delete(NotificationChannel).where(NotificationChannel.id == row.id))

    async def settings(self, user_id: UUID) -> SettingsInfo:
        async with self._engine.begin() as conn:
            await self._ensure_builtin(conn, [user_id])
            rows = (
                await conn.execute(
                    select(NotificationChannel)
                    .where(NotificationChannel.user_id == user_id)
                    .order_by(NotificationChannel.builtin.desc(), NotificationChannel.created_at)
                )
            ).all()
            stored = {
                (row.event_type, row.channel_id): row.severities
                for row in await conn.execute(
                    select(NotificationPreference).where(NotificationPreference.user_id == user_id)
                )
            }
            quiet = (await self._quiet(conn, [user_id]))[user_id]
        order = {kind: i for i, kind in enumerate(self.registry.kinds)}
        channels = sorted(
            (self._channel(row) for row in rows), key=lambda c: (order.get(c.kind, 99), c.name)
        )
        preferences: dict[tuple[str, UUID], tuple[int, bool]] = {}
        for event_type in self.registry.event_types.values():
            if not event_type.configurable:
                continue
            for channel in channels:
                key = (event_type.id, channel.id)
                if key in stored:
                    preferences[key] = (stored[key], False)
                else:
                    preferences[key] = (event_type.default_for(channel.kind), True)
        return SettingsInfo(channels, preferences, quiet)

    async def set_preferences(
        self, user_id: UUID, cells: Sequence[tuple[str, UUID, int | None]]
    ) -> None:
        """Sets cells of the grid; None (or the default value) goes back to the default."""
        async with self._engine.begin() as conn:
            kinds = {
                row.id: row.kind
                for row in await conn.execute(
                    select(NotificationChannel.id, NotificationChannel.kind).where(
                        NotificationChannel.user_id == user_id
                    )
                )
            }
            for type_id, channel_id, mask in cells:
                event_type = self.registry.event_types.get(type_id)
                if event_type is None or not event_type.configurable:
                    raise Refused(f"unknown event type {type_id}")
                kind = kinds.get(channel_id)
                if kind is None:
                    raise NotFound(str(channel_id))
                if kind in event_type.locked:
                    raise Refused(f"{type_id} cannot be refused on {kind}")
                where = (
                    NotificationPreference.user_id == user_id,
                    NotificationPreference.event_type == type_id,
                    NotificationPreference.channel_id == channel_id,
                )
                if mask is None or mask == event_type.default_for(kind):
                    await conn.execute(delete(NotificationPreference).where(*where))
                    continue
                await conn.execute(
                    pg_insert(NotificationPreference)
                    .values(
                        user_id=user_id,
                        event_type=type_id,
                        channel_id=channel_id,
                        severities=mask & 15,
                    )
                    .on_conflict_do_update(
                        index_elements=["user_id", "event_type", "channel_id"],
                        set_={"severities": mask & 15},
                    )
                )

    async def set_quiet(self, user_id: UUID, quiet: QuietHours) -> None:
        values = {
            "quiet_enabled": quiet.enabled,
            "quiet_start": quiet.start,
            "quiet_end": quiet.end,
            "quiet_urgent": quiet.urgent,
        }
        async with self._engine.begin() as conn:
            await conn.execute(
                pg_insert(NotificationSettings)
                .values(user_id=user_id, **values)
                .on_conflict_do_update(index_elements=["user_id"], set_=values)
            )

    async def update_channel(
        self,
        user_id: UUID,
        channel_id: UUID,
        *,
        enabled: bool | None = None,
        delivery_mode: str | None = None,
        digest_time: time | None = None,
        name: str | None = None,
        settings: Mapping[str, Any] | None = None,
    ) -> ChannelInfo:
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    select(NotificationChannel).where(
                        NotificationChannel.id == channel_id,
                        NotificationChannel.user_id == user_id,
                    )
                )
            ).first()
            if row is None:
                raise NotFound(str(channel_id))
            kind = self.registry.kinds.get(row.kind)
            values: dict[str, Any] = {}
            if enabled is not None and enabled != row.enabled:
                if row.kind == BELL:
                    raise Refused("the bell cannot be disabled")
                values["enabled"] = enabled
            if delivery_mode is not None and delivery_mode != row.delivery_mode:
                if delivery_mode not in DELIVERY_MODES:
                    raise Refused(f"unknown delivery mode {delivery_mode}")
                if delivery_mode != "immediate" and not (kind and kind.supports_digest):
                    raise Refused(f"{row.kind} has no digest")
                values["delivery_mode"] = delivery_mode
            if digest_time is not None:
                values["digest_time"] = digest_time.replace(second=0, microsecond=0)
            if name is not None and not row.builtin:
                values["name"] = name.strip()[:200]
            if settings is not None:
                values["config"] = self._configured(row.kind, settings, row.config or {}, row.id)
            if values:
                row = (
                    await conn.execute(
                        update(NotificationChannel)
                        .where(NotificationChannel.id == channel_id)
                        .values(**values)
                        .returning(NotificationChannel)
                    )
                ).one()
        return self._channel(row)

    async def test(self, user_id: UUID, channel_id: UUID, severity: Severity) -> str | None:
        """Sends a test to one channel, whatever the preferences and the quiet hours.
        Returns None when it went, else the error."""
        async with self._engine.begin() as conn:
            await self._ensure_builtin(conn, [user_id])
            row = (
                await conn.execute(
                    select(NotificationChannel).where(
                        NotificationChannel.id == channel_id,
                        NotificationChannel.user_id == user_id,
                    )
                )
            ).first()
            if row is None:
                raise NotFound(str(channel_id))
            if row.kind == BELL:
                await conn.execute(
                    insert(Notification).values(
                        user_id=user_id,
                        event_type=TEST,
                        severity=LEVEL[severity],
                        payload={"severity": severity},
                        in_bell=True,
                    )
                )
                return None
        kind = self.registry.kinds.get(row.kind)
        if kind is None or kind.send is None:
            return "unavailable"
        recipient = (await self._directory.recipients([user_id])).get(user_id)
        if recipient is None:
            return "unavailable"
        event_type = self.registry.event_types[TEST]
        rendered = event_type.render({"payload": {}}, {"severity": severity}, recipient.language)
        message = Message(
            rendered.title, rendered.body, severity, self._public_url, event_type=TEST
        )
        try:
            await kind.send(recipient, dict(row.config or {}), [message], False, row.id)
        except ChannelGone:
            async with self._engine.begin() as conn:
                await conn.execute(
                    delete(NotificationChannel).where(NotificationChannel.id == row.id)
                )
            return "gone"
        except DeliveryError as exc:
            return str(exc)
        async with self._engine.begin() as conn:
            await self._recovered(conn, channel_id)
        return None

    # --- Delivery (the worker) ---------------------------------------------------------

    async def deliver_due(self) -> DeliveryReport:
        """Sends the deliveries that are due: new ones, retries, ends of quiet hours and
        digests. Several workers may run it: each takes its deliveries with a lease."""
        report = DeliveryReport()
        now = self._clock()
        async with self._engine.begin() as conn:
            taken = (
                (
                    await conn.execute(
                        select(NotificationDelivery.id)
                        .where(
                            NotificationDelivery.state.in_(("pending", "digest")),
                            NotificationDelivery.due_at <= now,
                        )
                        .order_by(NotificationDelivery.due_at)
                        .limit(BATCH)
                        .with_for_update(skip_locked=True)
                    )
                )
                .scalars()
                .all()
            )
            if not taken:
                return report
            report.taken = len(taken)
            await conn.execute(
                update(NotificationDelivery)
                .where(NotificationDelivery.id.in_(taken))
                .values(due_at=now + LEASE)
            )
            rows = (
                await conn.execute(
                    select(
                        NotificationDelivery.id.label("delivery_id"),
                        NotificationDelivery.state,
                        NotificationDelivery.attempts,
                        NotificationDelivery.channel_id,
                        NotificationChannel.kind,
                        NotificationChannel.name.label("channel_name"),
                        NotificationChannel.config,
                        NotificationChannel.enabled,
                        *_COLUMNS,
                    )
                    .join(Notification, Notification.id == NotificationDelivery.notification_id)
                    .join(
                        NotificationChannel,
                        NotificationChannel.id == NotificationDelivery.channel_id,
                    )
                    .where(NotificationDelivery.id.in_(taken))
                    .order_by(NotificationDelivery.channel_id, Notification.created_at)
                )
            ).all()
        batches: dict[tuple[UUID, bool], list[Any]] = {}
        for row in rows:
            batches.setdefault((row.channel_id, row.state == "digest"), []).append(row)
        recipients = await self._directory.recipients({row.user_id for row in rows})
        for (channel_id, digest), batch in batches.items():
            await self._send_batch(channel_id, digest, batch, recipients, report)
        return report

    async def _send_batch(
        self,
        channel_id: UUID,
        digest: bool,
        batch: list[Any],
        recipients: Mapping[UUID, Recipient],
        report: DeliveryReport,
    ) -> None:
        first = batch[0]
        kind = self.registry.kinds.get(first.kind)
        recipient = recipients.get(first.user_id)
        keep: list[Any] = []
        skip: list[int] = []
        for row in batch:
            usable = row.enabled and kind is not None and kind.send is not None
            usable = usable and recipient is not None
            if usable and row.page_id is not None:
                usable = bool(await self._directory.readers(row.page_id, [row.user_id]))
            if usable:
                keep.append(row)
            else:
                skip.append(row.delivery_id)
        async with self._engine.begin() as conn:
            if skip:
                await conn.execute(
                    update(NotificationDelivery)
                    .where(NotificationDelivery.id.in_(skip))
                    .values(state="skipped")
                )
        report.skipped += len(skip)
        if not keep or kind is None or kind.send is None or recipient is None:
            return
        messages = [await self._message(row, recipient) for row in keep]
        ids = [row.delivery_id for row in keep]
        try:
            await kind.send(recipient, dict(first.config or {}), messages, digest, channel_id)
        except ChannelGone:
            # Its deliveries go with it.
            async with self._engine.begin() as conn:
                await conn.execute(
                    delete(NotificationChannel).where(NotificationChannel.id == channel_id)
                )
            report.skipped += len(ids)
            return
        except DeliveryError as exc:
            await self._failed(channel_id, first, keep, str(exc), report)
            return
        except Exception as exc:
            logger.exception("channel %s failed unexpectedly", first.kind)
            await self._failed(channel_id, first, keep, type(exc).__name__, report)
            return
        async with self._engine.begin() as conn:
            await conn.execute(
                update(NotificationDelivery)
                .where(NotificationDelivery.id.in_(ids))
                .values(state="sent", sent_at=self._clock(), last_error=None)
            )
            await self._recovered(conn, channel_id)
        report.sent += len(ids)

    async def _failed(
        self, channel_id: UUID, first: Any, rows: list[Any], error: str, report: DeliveryReport
    ) -> None:
        now = self._clock()
        report.errors.append(error)
        final = 0
        async with self._engine.begin() as conn:
            for row in rows:
                attempts = row.attempts + 1
                if attempts <= len(RETRIES):
                    await conn.execute(
                        update(NotificationDelivery)
                        .where(NotificationDelivery.id == row.delivery_id)
                        .values(
                            attempts=attempts, last_error=error, due_at=now + RETRIES[attempts - 1]
                        )
                    )
                    report.retried += 1
                else:
                    await conn.execute(
                        update(NotificationDelivery)
                        .where(NotificationDelivery.id == row.delivery_id)
                        .values(attempts=attempts, last_error=error, state="failed")
                    )
                    final += 1
            report.failed += final
            if not final:
                await conn.execute(
                    update(NotificationChannel)
                    .where(NotificationChannel.id == channel_id)
                    .values(last_error=error)
                )
                return
            channel = (
                await conn.execute(
                    update(NotificationChannel)
                    .where(NotificationChannel.id == channel_id)
                    .values(
                        consecutive_failures=NotificationChannel.consecutive_failures + final,
                        last_error=error,
                    )
                    .returning(
                        NotificationChannel.consecutive_failures,
                        NotificationChannel.failing_since,
                        NotificationChannel.name,
                        NotificationChannel.kind,
                    )
                )
            ).one()
            if channel.consecutive_failures < FAILING_AFTER or channel.failing_since is not None:
                return
            await conn.execute(
                update(NotificationChannel)
                .where(NotificationChannel.id == channel_id)
                .values(failing_since=now)
            )
            others = [k for k in self.registry.kinds if k != channel.kind]
            await self.emit(
                conn,
                [
                    Event(
                        CHANNEL_FAILING,
                        [first.user_id],
                        payload={"channel": channel.name, "kind": channel.kind, "error": error},
                        group_key=str(channel_id),
                        channels=others,
                    )
                ],
            )

    async def _recovered(self, conn: AsyncConnection, channel_id: UUID) -> None:
        await conn.execute(
            update(NotificationChannel)
            .where(NotificationChannel.id == channel_id)
            .values(consecutive_failures=0, failing_since=None, last_error=None)
        )

    async def _message(self, row: Any, recipient: Recipient) -> Message:
        event_type = self.registry.event_types.get(row.event_type)
        language = recipient.language
        context: dict[str, Any] = {}
        link = None
        with speaking(language):
            if row.actor_id:
                names = await self._directory.names([row.actor_id])
                context["actor"] = names.get(row.actor_id) or tr("A former member")
            if row.page_id is not None:
                title = (await self._directory.page_title(row.page_id) or "").strip()
                context["page"] = title or tr("Untitled")
                if self._public_url:
                    link = f"{self._public_url}/p/{row.page_id}"
        payload = dict(row.payload or {})
        data = {"payload": payload, "count": row._mapping["count"]}
        severity = severity_name(row.severity)
        extra: dict[str, Any] = {
            "event_type": row.event_type,
            "page_id": row.page_id,
            "workspace_id": (
                await self._directory.page_workspace(row.page_id)
                if row.page_id is not None
                else None
            ),
            "created_at": row.created_at,
        }
        if event_type is None:
            return Message(row.event_type, "", severity, link, **extra)
        rendered = event_type.render(data, context, language)
        return Message(rendered.title, rendered.body, severity, link, **extra)

    async def purge(self) -> int:
        """Removes the notifications older than the retention, with their deliveries."""
        async with self._engine.begin() as conn:
            result = await conn.execute(
                delete(Notification).where(Notification.created_at < self._clock() - RETENTION)
            )
            return int(result.rowcount)

    # --- Watched pages (#89) -------------------------------------------------------------

    async def watch(
        self, user_id: UUID, workspace_id: UUID, page_id: UUID | None, subpages: bool = False
    ) -> None:
        """Watches a page (or a workspace, without a page); again: changes `subpages`."""
        async with self._engine.begin() as conn:
            where = (
                PageWatch.page_id == page_id
                if page_id is not None
                else (PageWatch.workspace_id == workspace_id) & PageWatch.page_id.is_(None)
            )
            changed = await conn.execute(
                update(PageWatch)
                .where(PageWatch.user_id == user_id, where)
                .values(subpages=subpages)
                .returning(PageWatch.id)
            )
            if changed.first() is None:
                await conn.execute(
                    pg_insert(PageWatch)
                    .values(
                        user_id=user_id,
                        workspace_id=workspace_id,
                        page_id=page_id,
                        subpages=subpages and page_id is not None,
                    )
                    .on_conflict_do_nothing()
                )

    async def unwatch(self, user_id: UUID, workspace_id: UUID, page_id: UUID | None) -> None:
        where = (
            PageWatch.page_id == page_id
            if page_id is not None
            else (PageWatch.workspace_id == workspace_id) & PageWatch.page_id.is_(None)
        )
        async with self._engine.begin() as conn:
            await conn.execute(delete(PageWatch).where(PageWatch.user_id == user_id, where))

    async def watches(self, user_id: UUID, workspace_id: UUID | None = None) -> list[Watch]:
        query = select(
            PageWatch.workspace_id, PageWatch.page_id, PageWatch.subpages, PageWatch.created_at
        ).where(PageWatch.user_id == user_id)
        if workspace_id is not None:
            query = query.where(PageWatch.workspace_id == workspace_id)
        async with self._engine.connect() as conn:
            rows = await conn.execute(query.order_by(PageWatch.created_at))
            return [Watch(r.workspace_id, r.page_id, r.subpages, r.created_at) for r in rows]

    async def watchers(
        self, workspace_id: UUID, page_id: UUID, ancestors: Sequence[UUID]
    ) -> set[UUID]:
        """Accounts watching a page: itself, an ancestor with its subpages, or the
        workspace (whether they may still read it is checked when notifying)."""
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(PageWatch.user_id).where(
                    PageWatch.workspace_id == workspace_id,
                    (PageWatch.page_id.is_(None))
                    | (PageWatch.page_id == page_id)
                    | (PageWatch.page_id.in_(list(ancestors)) & PageWatch.subpages),
                )
            )
            return {row.user_id for row in rows}


__all__ = [
    "SEVERITIES",
    "ChannelInfo",
    "DeliveryReport",
    "Directory",
    "NotFound",
    "NotificationInfo",
    "NotificationService",
    "QuietHours",
    "Refused",
    "SettingsInfo",
    "after_quiet",
    "forget_pages",
    "next_digest",
]


async def rotate_channel_secrets(engine: AsyncEngine, box: KeyBox) -> tuple[int, int]:
    """Seals every secret of the channels' settings again, with the current master key and
    the channel's own context (#547): (sealed again, unreadable)."""
    done = failed = 0
    async with engine.begin() as conn:
        rows = (
            await conn.execute(
                select(NotificationChannel.id, NotificationChannel.kind, NotificationChannel.config)
            )
        ).all()
        for row in rows:
            config = dict(row.config or {})
            changed = False
            for name, value in config.items():
                if not sealed(value):
                    continue
                try:
                    secret = open_sealed(box, value, row.id, row.kind)
                except Unreadable, ValueError:
                    failed += 1
                    continue
                config[name] = seal(box, secret, row.id)
                changed = True
                done += 1
            if changed:
                await conn.execute(
                    update(NotificationChannel)
                    .where(NotificationChannel.id == row.id)
                    .values(config=config)
                )
    return done, failed
