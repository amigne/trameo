"""Tables of the sync module: append-only Yjs updates and compacted snapshots."""

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Identity, Index, LargeBinary, String, func
from sqlalchemy.orm import Mapped, mapped_column

from trameo.db.models import Base


class DocUpdate(Base):
    """A Yjs update received from a client. Never changed; deleted only with its workspace."""

    __tablename__ = "doc_updates"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    doc_id: Mapped[str] = mapped_column(String(64))
    data: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (Index("ix_doc_updates_doc_id_id", "doc_id", "id"),)


class DocSnapshot(Base):
    """Full state of a document, equivalent to all its updates up to `upto_update_id`."""

    __tablename__ = "doc_snapshots"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    doc_id: Mapped[str] = mapped_column(String(64))
    upto_update_id: Mapped[int] = mapped_column(BigInteger)
    state: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (Index("ix_doc_snapshots_doc_id_upto", "doc_id", "upto_update_id"),)
