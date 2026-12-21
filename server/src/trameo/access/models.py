"""Tables of the access module (migration 0004)."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import Boolean, DateTime, String, UniqueConstraint, Uuid, func, text
from sqlalchemy.orm import Mapped, mapped_column

from trameo.db.models import Base


class AclEntry(Base):
    """A role granted to a principal (a user, later a group) on a resource.

    V1: only workspaces carry entries. Pages (restrictions and fine-grained sharing) and
    groups will use the same table, without a migration.
    """

    __tablename__ = "acl_entries"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, server_default=text("uuidv7()"))
    resource_type: Mapped[str] = mapped_column(String(16))
    resource_id: Mapped[UUID] = mapped_column(Uuid)
    principal_type: Mapped[str] = mapped_column(String(16))
    principal_id: Mapped[UUID] = mapped_column(Uuid)
    role: Mapped[str] = mapped_column(String(16))
    # Reserved for page restrictions (#107): whether the entry reaches the subpages. Not
    # read yet: every entry is inherited.
    inherit: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint(
            "resource_type",
            "resource_id",
            "principal_type",
            "principal_id",
            name="uq_acl_entries_resource_principal",
        ),
    )
