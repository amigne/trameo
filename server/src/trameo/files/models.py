"""Tables of the files module (ADR 0008).

- `blobs`: a content, stored by digest, only once even if it is attached several times.
- `attachments`: an attached file (id given by the client), its workspace, its name.
- `attachment_refs`: projection of the pages that hold each attached file. It is not
  authoritative and can be rebuilt from the documents.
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
    # Latest upload of this content: cleanup does not touch a content just uploaded.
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
    # When cleanup found it in no page; null if it is used.
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AttachmentRef(Base):
    __tablename__ = "attachment_refs"

    # No foreign key: a page may cite a file before it is uploaded.
    attachment_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    page_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    # Workspace of the page at projection time (null if the page was not there yet).
    workspace_id: Mapped[UUID | None] = mapped_column(Uuid)
    # The citation lets readers of this page's workspace read the file (ADR 0008). It is
    # granted only when everyone who wrote it could read the file at that moment: knowing
    # a file id is not enough to read it from another workspace.
    granted: Mapped[bool] = mapped_column(Boolean, server_default=false())

    __table_args__ = (Index("ix_attachment_refs_page_id", "page_id"),)


class AttachmentHistoryRef(Base):
    """A file a page has cited at some point (#87): its past versions keep showing it, so
    cleanup keeps it as long as the page exists (ADR 0008, ADR 0035). It gives no access by
    itself; see `granted`."""

    __tablename__ = "attachment_history_refs"

    attachment_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    page_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    # The page has cited it with a granted citation: the members of its workspace could read
    # it, so they keep it when they move it to another page of this workspace (#1070).
    granted: Mapped[bool] = mapped_column(Boolean, server_default=false())

    __table_args__ = (Index("ix_attachment_history_refs_page_id", "page_id"),)
