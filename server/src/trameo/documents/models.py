"""Tables of the documents module.

`pages`, `tags` and `page_tags` are a projection of each workspace's root Yjs document:
they are not authoritative and can be rebuilt. They serve rights (going up the parents
to the workspace), search and server jobs, which do not have to decode the Yjs
documents.
"""

from datetime import date, datetime
from uuid import UUID

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Index, String, Text, Uuid, func, text
from sqlalchemy.orm import Mapped, mapped_column

from trameo.db.models import Base


class Page(Base):
    __tablename__ = "pages"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    workspace_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("workspaces.id", ondelete="CASCADE")
    )
    # Effective parent (broken cycles, missing parents brought back to the root), without
    # a foreign key: a tree's projection is replaced in one go.
    parent_id: Mapped[UUID | None] = mapped_column(Uuid)
    # `page`, `folder`, or a type added by a newer version.
    kind: Mapped[str] = mapped_column(String(32), server_default=text("'page'"))
    position: Mapped[str] = mapped_column(String(128))
    title: Mapped[str] = mapped_column(Text)
    icon: Mapped[str | None] = mapped_column(String(64))
    trashed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The page or one of its ancestors is in the trash (#549); only the trashed item
    # itself has `trashed_at`.
    in_trash: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    # Who may read it with AI (#112), inherited from its ancestors: all, local, off.
    ai_access: Mapped[str] = mapped_column(String(8), server_default=text("'all'"))
    # Review due on that day (#113), and the account reminded.
    review_at: Mapped[date | None] = mapped_column(Date)
    review_owner: Mapped[UUID | None] = mapped_column(Uuid)
    # Reminder day of a scratchpad note (#413); null for any other page.
    scratchpad_at: Mapped[date | None] = mapped_column(Date)
    projected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        Index("ix_pages_workspace_id_parent_id", "workspace_id", "parent_id"),
        Index("ix_pages_review_at", "review_at", postgresql_where=text("review_at IS NOT NULL")),
        Index(
            "ix_pages_scratchpad_at",
            "scratchpad_at",
            postgresql_where=text("scratchpad_at IS NOT NULL"),
        ),
    )


class Tag(Base):
    __tablename__ = "tags"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    workspace_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(60))
    color: Mapped[str] = mapped_column(String(16))


class PageTag(Base):
    __tablename__ = "page_tags"

    page_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("pages.id", ondelete="CASCADE"), primary_key=True
    )
    tag_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True, index=True
    )


class PageOwner(Base):
    """The workspace that first held each page id, kept after the page is deleted for good.

    A page never changes workspace. Its content stays in the sync store after it leaves the
    tree (emptied trash), so its id must never be claimed by another workspace: whoever
    could add the id to their own tree would read that content. `workspace_id` is null for
    content found without a known workspace, which no workspace may claim.
    """

    __tablename__ = "page_owners"

    page_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    workspace_id: Mapped[UUID | None] = mapped_column(Uuid, index=True)
