"""Notifications, automations, watched pages, reviews, MCP servers, modules (v0.2.0)

Revision: 0007_notifications_automations
Previous: 0006_tokens_and_settings
Created: 2026-12-14

Squashes 0007_notifications to 0014_extension_modules, before release 0.2.0.

- `notifications` (#220; ADR 0043) leaves the comments module and becomes generic: `kind`
  becomes `event_type` (`mention` → `comments.mention`, `reply` → `comments.reply`,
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
- `automations` (#9; ADR 0044): a trigger and steps per workspace, their author and state;
  `hook_hash` (#215), the digest of the secret of an incoming webhook.
- `automation_runs`: the runs, resumable (cursor and variables), with their log;
  `source_key` (#247) makes a run per page change unique.
- `automation_holds`: the instance administrator's switches (a workspace, or the instance).
- `automation_cursor` (#247): how far the page triggers read the changes.
- `doc_updates.automation_id` and `automation_run_id`: the automation and run through which
  a change was made (history); `changes` (#247): the values before and after of a change.
- `page_watches` (#89): the pages, subpages or workspaces an account watches.
- `pages.review_at` and `review_owner` (#113): when a page is to be reviewed, and by whom.
- `ai_mcp_servers` (#217): the MCP servers the assistant may use, their secret encrypted;
  `ai_workspace_settings.mcp_servers`: those a workspace allows.
- `extension_modules` and `extension_events` (#108; ADR 0050): the modules installed from
  the interface, and what was done to them.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

revision: str = "0007_notifications_automations"
down_revision: str | None = "0006_tokens_and_settings"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _created_at() -> sa.Column[object]:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    )


def _updated_at() -> sa.Column[object]:
    return sa.Column(
        "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    )


def upgrade() -> None:
    _notifications()
    _automations()
    _page_watches()
    _page_reviews()
    _mcp_servers()
    _extension_modules()


def downgrade() -> None:
    op.drop_index("ix_extension_events_at", table_name="extension_events")
    op.drop_table("extension_events")
    op.drop_table("extension_modules")

    op.drop_column("ai_workspace_settings", "mcp_servers")
    op.drop_table("ai_mcp_servers")

    op.drop_index("ix_pages_review_at", table_name="pages")
    op.drop_column("pages", "review_owner")
    op.drop_column("pages", "review_at")

    op.drop_table("page_watches")

    op.drop_index("ix_doc_updates_changes", table_name="doc_updates")
    op.drop_column("doc_updates", "changes")
    op.drop_column("doc_updates", "automation_run_id")
    op.drop_column("doc_updates", "automation_id")
    op.drop_table("automation_cursor")
    op.drop_table("automation_holds")
    op.drop_table("automation_runs")
    op.drop_table("automations")

    op.drop_table("notification_settings")
    op.drop_table("notification_deliveries")
    op.drop_table("notification_preferences")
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


def _notifications() -> None:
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
    op.add_column("notifications", _updated_at())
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
        _created_at(),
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


def _automations() -> None:
    op.create_table(
        "automations",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), server_default="", nullable=False),
        sa.Column("trigger", JSONB(), nullable=False),
        sa.Column("steps", JSONB(), nullable=False),
        sa.Column("offline_mode", sa.String(16), server_default="online", nullable=False),
        sa.Column("author_id", sa.Uuid(), nullable=False),
        sa.Column("state", sa.String(16), server_default="active", nullable=False),
        sa.Column("suspended_reason", sa.String(32), nullable=True),
        sa.Column(
            "consecutive_failures", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        _created_at(),
        _updated_at(),
        sa.Column("hook_hash", sa.String(64), nullable=True),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_automations_workspace_id", "automations", ["workspace_id"])
    op.create_index(
        "uq_automations_hook_hash",
        "automations",
        ["hook_hash"],
        unique=True,
        postgresql_where=sa.text("hook_hash IS NOT NULL"),
    )
    op.create_table(
        "automation_runs",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("automation_id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("trigger_type", sa.String(100), nullable=False),
        sa.Column("triggered_by", sa.Uuid(), nullable=True),
        sa.Column("acting_id", sa.Uuid(), nullable=False),
        sa.Column("device", sa.String(200), nullable=True),
        sa.Column("depth", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("parent_run_id", sa.Uuid(), nullable=True),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("reason", sa.String(32), nullable=True),
        sa.Column("definition", JSONB(), nullable=False),
        sa.Column("cursor", JSONB(), nullable=False),
        sa.Column("variables", JSONB(), nullable=False),
        sa.Column("log", JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("spent_ms", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        _created_at(),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source_key", sa.String(200), nullable=True),
        sa.ForeignKeyConstraint(["automation_id"], ["automations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_automation_runs_automation_id_created_at",
        "automation_runs",
        ["automation_id", "created_at"],
    )
    op.create_index(
        "ix_automation_runs_due",
        "automation_runs",
        ["due_at"],
        postgresql_where=sa.text("state IN ('queued', 'running', 'waiting')"),
    )
    op.create_index(
        "uq_automation_runs_source_key",
        "automation_runs",
        ["automation_id", "source_key"],
        unique=True,
        postgresql_where=sa.text("source_key IS NOT NULL"),
    )
    op.create_table(
        "automation_holds",
        sa.Column("scope", sa.String(64), nullable=False),
        sa.Column("held_by", sa.Uuid(), nullable=True),
        _created_at(),
        sa.PrimaryKeyConstraint("scope"),
    )
    op.create_table(
        "automation_cursor",
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("position", sa.BigInteger(), nullable=False),
        sa.PrimaryKeyConstraint("name"),
    )
    op.add_column("doc_updates", sa.Column("automation_id", sa.Uuid(), nullable=True))
    op.add_column("doc_updates", sa.Column("automation_run_id", sa.Uuid(), nullable=True))
    op.add_column("doc_updates", sa.Column("changes", JSONB(), nullable=True))
    op.create_index(
        "ix_doc_updates_changes",
        "doc_updates",
        ["id"],
        postgresql_where=sa.text("changes IS NOT NULL"),
    )


def _page_watches() -> None:
    op.create_table(
        "page_watches",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "workspace_id",
            sa.Uuid(),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("page_id", sa.Uuid(), nullable=True),
        sa.Column("subpages", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        _created_at(),
    )
    op.create_index(
        "uq_page_watches_page",
        "page_watches",
        ["user_id", "page_id"],
        unique=True,
        postgresql_where=sa.text("page_id IS NOT NULL"),
    )
    op.create_index(
        "uq_page_watches_workspace",
        "page_watches",
        ["user_id", "workspace_id"],
        unique=True,
        postgresql_where=sa.text("page_id IS NULL"),
    )
    op.create_index("ix_page_watches_workspace_id", "page_watches", ["workspace_id"])


def _page_reviews() -> None:
    op.add_column("pages", sa.Column("review_at", sa.Date(), nullable=True))
    op.add_column("pages", sa.Column("review_owner", sa.Uuid(), nullable=True))
    op.create_index(
        "ix_pages_review_at",
        "pages",
        ["review_at"],
        postgresql_where=sa.text("review_at IS NOT NULL"),
    )


def _mcp_servers() -> None:
    op.create_table(
        "ai_mcp_servers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("url", sa.String(500), nullable=False),
        sa.Column("header", sa.String(100), server_default="Authorization", nullable=False),
        sa.Column("secret", sa.LargeBinary(), nullable=True),
        sa.Column("master_id", sa.String(16), nullable=True),
        sa.Column("hint", sa.String(8), server_default="", nullable=False),
        _created_at(),
        _updated_at(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_mcp_servers")),
    )
    op.add_column(
        "ai_workspace_settings",
        sa.Column("mcp_servers", ARRAY(sa.Uuid()), server_default="{}", nullable=False),
    )


def _extension_modules() -> None:
    op.create_table(
        "extension_modules",
        sa.Column("id", sa.String(40), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("version", sa.String(64), nullable=False),
        sa.Column("author", sa.String(200), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("license", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), server_default="", nullable=False),
        sa.Column("api", sa.String(64), nullable=False),
        sa.Column("manifest", JSONB(), nullable=False),
        sa.Column("permissions", JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column("signature", sa.String(16), nullable=False),
        sa.Column("signer", sa.String(64), nullable=True),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("workspace_ids", JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("installed_by", sa.Uuid(), nullable=True),
        sa.Column(
            "installed_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        _updated_at(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_extension_modules")),
    )
    op.create_table(
        "extension_events",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("module_id", sa.String(40), nullable=False),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.Column("version", sa.String(64), nullable=True),
        sa.Column("sha256", sa.String(64), nullable=True),
        sa.Column("details", JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_extension_events")),
    )
    op.create_index("ix_extension_events_at", "extension_events", ["at"])
