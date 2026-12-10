"""Tables of the sync module: append-only Yjs updates and compacted snapshots."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    DateTime,
    Identity,
    Index,
    LargeBinary,
    String,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from trameo.db.models import Base


class DocUpdate(Base):
    """A Yjs update received from a client. Never changed; deleted only with its workspace."""

    __tablename__ = "doc_updates"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    doc_id: Mapped[str] = mapped_column(String(64))
    data: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Account whose connection sent it (#87); None: unknown, or the server itself.
    author_id: Mapped[UUID | None] = mapped_column(Uuid)
    # Entries of the item map it changed, with their fields (`touched.py`); None: none.
    touched: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # The automation through which the change was made for its author (ADR 0038).
    automation_id: Mapped[UUID | None] = mapped_column(Uuid)
    # The run that made it (loops, depth), and the properties it changed with their values
    # before and after, and the entries it created (#247).
    automation_run_id: Mapped[UUID | None] = mapped_column(Uuid)
    # none_as_null: no change is SQL NULL (not JSON null), for the partial index.
    changes: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))

    __table_args__ = (
        Index("ix_doc_updates_doc_id_id", "doc_id", "id"),
        Index("ix_doc_updates_touched", "touched", postgresql_using="gin"),
        Index("ix_doc_updates_author_id_created_at", "author_id", "created_at"),
        Index("ix_doc_updates_changes", "id", postgresql_where=text("changes IS NOT NULL")),
    )


class DocSnapshot(Base):
    """Full state of a document, equivalent to all its updates up to `upto_update_id`."""

    __tablename__ = "doc_snapshots"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    doc_id: Mapped[str] = mapped_column(String(64))
    upto_update_id: Mapped[int] = mapped_column(BigInteger)
    state: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (Index("ix_doc_snapshots_doc_id_upto", "doc_id", "upto_update_id"),)
