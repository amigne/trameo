"""Notifications: event types, severities, channels, preferences, deliveries (#220,
ADR 0037)

Revision: 0006_notifications
Previous: 0005_history_and_activity
Created: 2026-12-10

- `notifications` leaves the comments module and becomes generic: `kind` becomes
  `event_type` (`mention` → `comments.mention`, `reply` → `comments.reply`,
  `ai_key_order` → `ai.key_order`), with a `severity` (0 low … 3 urgent), a `payload`
  (thread and comment ids, an excerpt of the comment, taken from `comment_index`), a
  `group_key`, a `dedup_key` (the comment id, unique per account and event type), a
  `count` of grouped events, `in_bell` and `updated_at`.
- `notification_channels`: where an account receives them; the bell and e-mail channels
  are made on first use, not here.
- `notification_preferences`: the severities an account accepts per event type and
  channel (a bit set); none at first, the defaults apply.
- `notification_deliveries`: one per notification and channel other than the bell.
- `notification_settings`: the quiet hours of an account.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0006_notifications"
down_revision: str | None = "0005_history_and_activity"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _now() -> sa.Column[object]:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    )


def upgrade() -> None:
    op.add_column("notifications", sa.Column("event_type", sa.String(64), nullable=True))
    op.add_column(
        "notifications",
        sa.Column("severity", sa.SmallInteger(), server_default=sa.text("1"), nullable=False),
    )
    op.add_column(
        "notifications",
        sa.Column("payload", JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
    )
    op.add_column("notifications", sa.Column("group_key", sa.String(200), nullable=True))
    op.add_column("notifications", sa.Column("dedup_key", sa.String(200), nullable=True))
    op.add_column(
        "notifications",
        sa.Column("count", sa.Integer(), server_default=sa.text("1"), nullable=False),
    )
    op.add_column(
        "notifications",
        sa.Column("in_bell", sa.Boolean(), server_default=sa.text("true"), nullable=False),
    )
    op.add_column(
        "notifications",
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.execute(
        """
        UPDATE notifications AS n SET
            event_type = CASE n.kind
                WHEN 'mention' THEN 'comments.mention'
                WHEN 'reply' THEN 'comments.reply'
                WHEN 'ai_key_order' THEN 'ai.key_order'
                ELSE n.kind END,
            severity = CASE n.kind WHEN 'reply' THEN 0 WHEN 'ai_key_order' THEN 2 ELSE 1 END,
            dedup_key = n.comment_id,
            updated_at = n.created_at,
            payload = CASE WHEN n.comment_id IS NULL THEN '{}'::jsonb ELSE jsonb_build_object(
                'thread_id', n.thread_id,
                'comment_id', n.comment_id,
                'excerpt', left(coalesce(
                    (SELECT c.text FROM comment_index AS c WHERE c.comment_id = n.comment_id),
                    ''), 500)
            ) END
        """
    )
    op.alter_column("notifications", "event_type", nullable=False)
    op.drop_constraint("uq_notifications_user_id", "notifications", type_="unique")
    op.drop_index("ix_notifications_comment_id", "notifications")
    op.drop_column("notifications", "kind")
    op.drop_column("notifications", "thread_id")
    op.drop_column("notifications", "comment_id")
    op.create_unique_constraint(
        "uq_notifications_user_id", "notifications", ["user_id", "event_type", "dedup_key"]
    )
    op.create_index("ix_notifications_dedup_key", "notifications", ["dedup_key"])
    op.create_index("ix_notifications_page_id", "notifications", ["page_id"])

    op.create_table(
        "notification_channels",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(64), nullable=False),
        sa.Column("builtin", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("name", sa.String(200), server_default=sa.text("''"), nullable=False),
        sa.Column("config", JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "delivery_mode", sa.String(16), server_default=sa.text("'immediate'"), nullable=False
        ),
        sa.Column("digest_time", sa.Time(), server_default=sa.text("'08:00'"), nullable=False),
        sa.Column("failing_since", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "consecutive_failures", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("last_error", sa.Text(), nullable=True),
        _now(),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_notification_channels_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notification_channels")),
    )
    op.create_index(
        "uq_notification_channels_builtin",
        "notification_channels",
        ["user_id", "kind"],
        unique=True,
        postgresql_where=sa.text("builtin"),
    )
    op.create_table(
        "notification_preferences",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("channel_id", sa.Uuid(), nullable=False),
        sa.Column("severities", sa.SmallInteger(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_notification_preferences_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["channel_id"],
            ["notification_channels.id"],
            name=op.f("fk_notification_preferences_channel_id_notification_channels"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "user_id", "event_type", "channel_id", name=op.f("pk_notification_preferences")
        ),
    )
    op.create_table(
        "notification_deliveries",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("notification_id", sa.BigInteger(), nullable=False),
        sa.Column("channel_id", sa.Uuid(), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["notification_id"],
            ["notifications.id"],
            name=op.f("fk_notification_deliveries_notification_id_notifications"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["channel_id"],
            ["notification_channels.id"],
            name=op.f("fk_notification_deliveries_channel_id_notification_channels"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notification_deliveries")),
        sa.UniqueConstraint(
            "notification_id",
            "channel_id",
            name=op.f("uq_notification_deliveries_notification_id"),
        ),
    )
    op.create_index(
        "ix_notification_deliveries_due",
        "notification_deliveries",
        ["due_at"],
        postgresql_where=sa.text("state IN ('pending', 'digest')"),
    )
    op.create_table(
        "notification_settings",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("quiet_enabled", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("quiet_start", sa.Time(), server_default=sa.text("'22:00'"), nullable=False),
        sa.Column("quiet_end", sa.Time(), server_default=sa.text("'07:00'"), nullable=False),
        sa.Column("quiet_urgent", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_notification_settings_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_notification_settings")),
    )


def downgrade() -> None:
    op.drop_table("notification_settings")
    op.drop_index("ix_notification_deliveries_due", "notification_deliveries")
    op.drop_table("notification_deliveries")
    op.drop_table("notification_preferences")
    op.drop_index("uq_notification_channels_builtin", "notification_channels")
    op.drop_table("notification_channels")
    op.drop_index("ix_notifications_page_id", "notifications")
    op.drop_index("ix_notifications_dedup_key", "notifications")
    op.drop_constraint("uq_notifications_user_id", "notifications", type_="unique")
    op.add_column("notifications", sa.Column("kind", sa.String(16), nullable=True))
    op.add_column("notifications", sa.Column("thread_id", sa.String(64), nullable=True))
    op.add_column("notifications", sa.Column("comment_id", sa.String(64), nullable=True))
    op.execute(
        """
        DELETE FROM notifications WHERE event_type NOT IN
            ('comments.mention', 'comments.reply', 'ai.key_order');
        UPDATE notifications SET
            kind = CASE event_type
                WHEN 'comments.mention' THEN 'mention'
                WHEN 'comments.reply' THEN 'reply'
                ELSE 'ai_key_order' END,
            thread_id = payload->>'thread_id',
            comment_id = payload->>'comment_id'
        """
    )
    op.alter_column("notifications", "kind", nullable=False)
    for column in (
        "updated_at",
        "in_bell",
        "count",
        "dedup_key",
        "group_key",
        "payload",
        "severity",
        "event_type",
    ):
        op.drop_column("notifications", column)
    op.create_unique_constraint(
        "uq_notifications_user_id", "notifications", ["user_id", "comment_id"]
    )
    op.create_index("ix_notifications_comment_id", "notifications", ["comment_id"])
