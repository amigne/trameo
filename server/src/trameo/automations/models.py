"""Tables of the automations module (ADR 0044)."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from trameo.db.models import Base


class Automation(Base):
    """A definition: a trigger and steps, in a workspace."""

    __tablename__ = "automations"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, server_default=text("uuidv7()"))
    workspace_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, server_default="")
    # {type, config}; secret settings encrypted (ADR 0032).
    trigger: Mapped[dict[str, Any]] = mapped_column(JSONB)
    steps: Mapped[list[Any]] = mapped_column(JSONB)
    offline_mode: Mapped[str] = mapped_column(String(16), server_default="online")
    author_id: Mapped[UUID] = mapped_column(Uuid)
    # active, paused (by a manager) or suspended (by a guard: `suspended_reason`).
    state: Mapped[str] = mapped_column(String(16), server_default="active")
    suspended_reason: Mapped[str | None] = mapped_column(String(32))
    consecutive_failures: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # SHA-256 of the secret of its incoming webhook URL (#215); the secret is not kept.
    hook_hash: Mapped[str | None] = mapped_column(String(64))

    __table_args__ = (
        Index(
            "uq_automations_hook_hash",
            "hook_hash",
            unique=True,
            postgresql_where=text("hook_hash IS NOT NULL"),
        ),
    )


class AutomationRun(Base):
    """A run: its definition as it started, where it is, what it did."""

    __tablename__ = "automation_runs"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, server_default=text("uuidv7()"))
    automation_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("automations.id", ondelete="CASCADE")
    )
    workspace_id: Mapped[UUID] = mapped_column(Uuid)
    trigger_type: Mapped[str] = mapped_column(String(100))
    # The person behind the run (button, page change), and the account it acts for.
    triggered_by: Mapped[UUID | None] = mapped_column(Uuid)
    acting_id: Mapped[UUID] = mapped_column(Uuid)
    device: Mapped[str | None] = mapped_column(String(200))
    depth: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    parent_run_id: Mapped[UUID | None] = mapped_column(Uuid)
    # queued, running, waiting, succeeded, failed, stopped, refused.
    state: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str | None] = mapped_column(String(32))
    definition: Mapped[list[Any]] = mapped_column(JSONB)
    # Stack of frames {path, i, attempts}, and the variables (trigger, steps, error).
    cursor: Mapped[list[Any]] = mapped_column(JSONB)
    variables: Mapped[dict[str, Any]] = mapped_column(JSONB)
    log: Mapped[list[Any]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    error: Mapped[str | None] = mapped_column(Text)
    # Running time spent so far (waits excluded), in milliseconds.
    spent_ms: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # What started it from a change (update, entry, field): a change starts it once.
    source_key: Mapped[str | None] = mapped_column(String(200))

    __table_args__ = (
        Index("ix_automation_runs_automation_id_created_at", "automation_id", "created_at"),
        Index(
            "ix_automation_runs_due",
            "due_at",
            postgresql_where=text("state IN ('queued', 'running', 'waiting')"),
        ),
        Index(
            "uq_automation_runs_source_key",
            "automation_id",
            "source_key",
            unique=True,
            postgresql_where=text("source_key IS NOT NULL"),
        ),
    )


class AutomationManager(Base):
    """A member an owner allowed to manage their own automations of a workspace (#211)."""

    __tablename__ = "automation_managers"

    workspace_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    granted_by: Mapped[UUID | None] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AutomationButton(Base):
    """A button that may run an automation, by its block: a copy of the button, in a page
    made from a template for example, keeps its block's identifier, and still runs it once
    the person who clicks confirms."""

    __tablename__ = "automation_buttons"

    automation_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("automations.id", ondelete="CASCADE"), primary_key=True
    )
    block_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    # Who chose the automation; None for a button placed before this was recorded (0.4.3),
    # accepted until the automation is edited.
    linked_by: Mapped[UUID | None] = mapped_column(Uuid)
    # The page it was chosen in; None when a button placed before was in several.
    page_id: Mapped[UUID | None] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AutomationHold(Base):
    """An instance administrator's switch: every automation of a workspace, or of the
    instance (`scope` = 'instance'), is held."""

    __tablename__ = "automation_holds"

    scope: Mapped[str] = mapped_column(String(64), primary_key=True)
    held_by: Mapped[UUID | None] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AutomationCursor(Base):
    """How far the dispatcher of page triggers has read the stored updates (#247), and since
    when dates reached wait for the rate of an automation (#906)."""

    __tablename__ = "automation_cursor"

    name: Mapped[str] = mapped_column(String(64), primary_key=True)
    position: Mapped[int] = mapped_column(BigInteger)
