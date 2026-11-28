"""Tables du module documents.

`pages` est une projection du document Yjs racine de chaque espace : elle ne fait pas
autorité et se reconstruit. Elle sert aux droits (remonter les parents jusqu'à l'espace),
à la recherche et aux tâches serveur, qui n'ont pas à décoder les documents Yjs.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from trameo.db.models import Base


class Page(Base):
    __tablename__ = "pages"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    workspace_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("workspaces.id", ondelete="CASCADE")
    )
    # Parent effectif (cycles cassés, parents absents ramenés à la racine), sans clé
    # étrangère : la projection d'un arbre se remplace d'un bloc.
    parent_id: Mapped[UUID | None] = mapped_column(Uuid)
    position: Mapped[str] = mapped_column(String(128))
    title: Mapped[str] = mapped_column(Text)
    icon: Mapped[str | None] = mapped_column(String(32))
    trashed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    projected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (Index("ix_pages_workspace_id_parent_id", "workspace_id", "parent_id"),)
