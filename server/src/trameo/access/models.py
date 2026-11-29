"""Tables du module access (migration 0004)."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import Boolean, DateTime, String, UniqueConstraint, Uuid, func, text
from sqlalchemy.orm import Mapped, mapped_column

from trameo.db.models import Base


class AclEntry(Base):
    """Un rôle accordé à un principal (utilisateur, plus tard groupe) sur une ressource.

    V1 : seuls les espaces portent des entrées. Les pages (restrictions et partages fins)
    et les groupes utiliseront la même table, sans migration.
    """

    __tablename__ = "acl_entries"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, server_default=text("uuidv7()"))
    resource_type: Mapped[str] = mapped_column(String(16))
    resource_id: Mapped[UUID] = mapped_column(Uuid)
    principal_type: Mapped[str] = mapped_column(String(16))
    principal_id: Mapped[UUID] = mapped_column(Uuid)
    role: Mapped[str] = mapped_column(String(16))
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
