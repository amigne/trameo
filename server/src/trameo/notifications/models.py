"""Tables of the notifications module (ADR 0043).

- `notifications`: what an account is told about; the bell lists those with `in_bell`.
- `notification_channels`: where an account receives them (bell, e-mail, later others).
- `notification_preferences`: the severities an account accepts, per event type and
  channel; a missing cell takes the event type's default.
- `notification_deliveries`: one per notification and channel other than the bell.
- `notification_settings`: the quiet hours of an account.
- `page_watches`: pages (with or without their subpages) and workspaces an account
  watches (#89).
"""

from datetime import datetime, time
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    Time,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from trameo.db.models import Base


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))
    event_type: Mapped[str] = mapped_column(String(64))
    # 0 low, 1 normal, 2 high, 3 urgent.
    severity: Mapped[int] = mapped_column(SmallInteger, server_default=text("1"))
    page_id: Mapped[UUID | None] = mapped_column(Uuid, index=True)
    # The account that caused it, as written in documents (an id as text).
    actor_id: Mapped[str | None] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    group_key: Mapped[str | None] = mapped_column(String(200))
    dedup_key: Mapped[str | None] = mapped_column(String(200))
    # How many events were grouped into it.
    count: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    in_bell: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("user_id", "event_type", "dedup_key"),
        Index("ix_notifications_user_id_created_at", "user_id", "created_at"),
        Index("ix_notifications_dedup_key", "dedup_key"),
    )


class NotificationChannel(Base):
    __tablename__ = "notification_channels"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, server_default=text("uuidv7()"))
    user_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(64))
    # Built-in channels (bell, e-mail) exist once per account and cannot be removed.
    builtin: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    name: Mapped[str] = mapped_column(String(200), server_default=text("''"))
    # Settings of its kind; secret fields are sealed with the instance master key.
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    # `immediate`, `hourly` or `daily` (kinds that support digests).
    delivery_mode: Mapped[str] = mapped_column(String(16), server_default=text("'immediate'"))
    digest_time: Mapped[time] = mapped_column(Time, server_default=text("'08:00'"))
    failing_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consecutive_failures: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index(
            "uq_notification_channels_builtin",
            "user_id",
            "kind",
            unique=True,
            postgresql_where=text("builtin"),
        ),
    )


class NotificationPreference(Base):
    __tablename__ = "notification_preferences"

    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    event_type: Mapped[str] = mapped_column(String(64), primary_key=True)
    channel_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("notification_channels.id", ondelete="CASCADE"), primary_key=True
    )
    # Bit set of the accepted severities: 1 low, 2 normal, 4 high, 8 urgent.
    severities: Mapped[int] = mapped_column(SmallInteger)


class NotificationDelivery(Base):
    __tablename__ = "notification_deliveries"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    notification_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("notifications.id", ondelete="CASCADE")
    )
    channel_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("notification_channels.id", ondelete="CASCADE")
    )
    # `pending`, `digest`, `sent`, `failed` or `skipped`.
    state: Mapped[str] = mapped_column(String(16))
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    last_error: Mapped[str | None] = mapped_column(Text)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("notification_id", "channel_id"),
        Index(
            "ix_notification_deliveries_due",
            "due_at",
            postgresql_where=text("state IN ('pending', 'digest')"),
        ),
    )


class NotificationSettings(Base):
    __tablename__ = "notification_settings"

    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    quiet_enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    quiet_start: Mapped[time] = mapped_column(Time, server_default=text("'22:00'"))
    quiet_end: Mapped[time] = mapped_column(Time, server_default=text("'07:00'"))
    # Urgent notifications go through the quiet hours unless the member holds them too.
    quiet_urgent: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))


class PageWatch(Base):
    """A page (and, with `subpages`, all below it) or, without a page, a whole workspace
    whose changes by others an account is told about (#89)."""

    __tablename__ = "page_watches"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))
    workspace_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("workspaces.id", ondelete="CASCADE")
    )
    page_id: Mapped[UUID | None] = mapped_column(Uuid)
    subpages: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index(
            "uq_page_watches_page",
            "user_id",
            "page_id",
            unique=True,
            postgresql_where=text("page_id IS NOT NULL"),
        ),
        Index(
            "uq_page_watches_workspace",
            "user_id",
            "workspace_id",
            unique=True,
            postgresql_where=text("page_id IS NULL"),
        ),
        Index("ix_page_watches_workspace_id", "workspace_id"),
    )
