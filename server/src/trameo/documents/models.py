"""Tables du module documents.

`pages`, `tags` et `page_tags` sont une projection du document Yjs racine de chaque
espace : elles ne font pas autorité et se reconstruisent. Elles servent aux droits
(remonter les parents jusqu'à l'espace), à la recherche et aux tâches serveur, qui n'ont
pas à décoder les documents Yjs.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, Uuid, func, text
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
    # `page`, `folder`, ou un type ajouté par une version plus récente.
    kind: Mapped[str] = mapped_column(String(32), server_default=text("'page'"))
    position: Mapped[str] = mapped_column(String(128))
    title: Mapped[str] = mapped_column(Text)
    icon: Mapped[str | None] = mapped_column(String(32))
    trashed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    projected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (Index("ix_pages_workspace_id_parent_id", "workspace_id", "parent_id"),)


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
