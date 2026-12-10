"""Tables of the comments module (ADR 0031).

- `comment_index`: a projection of the comments documents, one row per comment. It is not
  authoritative: compared with a document, it tells which comments and mentions are new.
The notifications they give belong to the notifications module (ADR 0037).
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    DateTime,
    String,
    Text,
    Uuid,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from trameo.db.models import Base


class CommentIndex(Base):
    __tablename__ = "comment_index"

    # Ids made by the clients (UUIDs as text: an id is never trusted to parse).
    comment_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    # No foreign key: a page may be commented before its tree reaches the server.
    page_id: Mapped[UUID] = mapped_column(Uuid, index=True)
    thread_id: Mapped[str] = mapped_column(String(64))
    author_id: Mapped[str] = mapped_column(String(64))
    mentions: Mapped[list[str]] = mapped_column(ARRAY(String(64)))
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
