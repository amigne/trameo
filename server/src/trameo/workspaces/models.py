"""Tables of the workspaces module."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, String, Uuid, func, text
from sqlalchemy.orm import Mapped, mapped_column

from trameo.db.models import Base


class Workspace(Base):
    __tablename__ = "workspaces"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, server_default=text("uuidv7()"))
    name: Mapped[str] = mapped_column(String(200))
    # Personal workspace of this user (only one per account), or NULL for a shared workspace.
    personal_owner_id: Mapped[UUID | None] = mapped_column(Uuid, unique=True)
    # The page Home opens (#99), chosen by an owner; None: the first page of the tree. No
    # foreign key: pages are a projection.
    home_page_id: Mapped[UUID | None] = mapped_column(Uuid)
    # Width of the new pages (#1039), chosen by an owner: `trameo.core.page_width`.
    default_page_width: Mapped[str] = mapped_column(String(16), server_default="narrow")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Set while the workspace is deleted (#42): its members have lost access, and an
    # administrator may restore it until it is erased for good.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_by: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )
    # Set when the worker starts to erase it for good: it can no longer be restored (#897),
    # even if the erasure is cut short and taken up again later.
    erasing_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
