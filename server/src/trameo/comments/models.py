"""Tables of the comments module (ADR 0031).

- `comment_index`: a projection of the comments documents, one row per comment. It is not
  authoritative: compared with a document, it tells which comments and mentions are new.
- `notifications`: what an account is told about (mentioned, reply in a thread it is in).
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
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


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))
    # `mention` or `reply`; `ai_key_order` (ADR 0032) concerns no page.
    kind: Mapped[str] = mapped_column(String(16))
    page_id: Mapped[UUID | None] = mapped_column(Uuid)
    thread_id: Mapped[str | None] = mapped_column(String(64))
    comment_id: Mapped[str | None] = mapped_column(String(64), index=True)
    # Author of the comment (an account id as written in the document), or the account
    # that caused the notification.
    actor_id: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("user_id", "comment_id"),
        Index("ix_notifications_user_id_created_at", "user_id", "created_at"),
    )
