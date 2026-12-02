"""Tables du module files (ADR 0008).

- `blobs` : un contenu, rangé par empreinte, une seule fois même s'il est joint plusieurs fois.
- `attachments` : un fichier joint (identifiant donné par le client), son espace, son nom.
- `attachment_refs` : projection des pages qui contiennent chaque fichier joint. Elle ne
  fait pas autorité et se reconstruit à partir des documents.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    Uuid,
    false,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from trameo.db.models import Base


class Blob(Base):
    __tablename__ = "blobs"

    sha256: Mapped[str] = mapped_column(String(64), primary_key=True)
    size: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Dernier envoi de ce contenu : le ménage ne touche pas à un contenu tout juste envoyé.
    used_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Attachment(Base):
    __tablename__ = "attachments"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    workspace_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    sha256: Mapped[str] = mapped_column(String(64), ForeignKey("blobs.sha256"), index=True)
    name: Mapped[str] = mapped_column(Text)
    media_type: Mapped[str] = mapped_column(String(255))
    size: Mapped[int] = mapped_column(BigInteger)
    uploaded_by: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Moment où le ménage l'a trouvé dans aucune page ; null s'il est utilisé.
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AttachmentRef(Base):
    __tablename__ = "attachment_refs"

    # Pas de clé étrangère : une page peut citer un fichier avant qu'il soit envoyé.
    attachment_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    page_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    # Espace de la page au moment de la projection (null si la page n'y était pas encore).
    workspace_id: Mapped[UUID | None] = mapped_column(Uuid)
    # The citation lets readers of this page's workspace read the file (ADR 0008). It is
    # granted only when everyone who wrote it could read the file at that moment: knowing
    # a file id is not enough to read it from another workspace.
    granted: Mapped[bool] = mapped_column(Boolean, server_default=false())

    __table_args__ = (Index("ix_attachment_refs_page_id", "page_id"),)
