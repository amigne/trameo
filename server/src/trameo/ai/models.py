"""Tables of the AI module (ADR 0032).

- `ai_settings`: the instance settings, one JSON row; a setting added later needs no
  migration.
- `ai_workspace_settings`: AI turned off in a workspace by its owner.
- `ai_keys`: API keys at three levels (global, workspace, personal), encrypted, with an
  optional quota per person and period (#81), in tokens and/or money (#76).
- `ai_conversations`, `ai_messages`: chat history, readable by its author only.
- `page_translations`: translations of pages, kept until the page changes (ADR 0063).
- `ai_usage`: one row per request, in tokens, and its cost when the model has a price
  (#76).
"""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from trameo.db.models import Base


class AiSettingsRow(Base):
    __tablename__ = "ai_settings"

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False)
    value: Mapped[dict[str, object]] = mapped_column(JSONB, server_default="{}")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AiWorkspaceSettings(Base):
    __tablename__ = "ai_workspace_settings"

    workspace_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True
    )
    disabled: Mapped[bool] = mapped_column(Boolean, server_default="false")
    # MCP servers of the instance the assistant may use here (#217).
    mcp_servers: Mapped[list[UUID]] = mapped_column(ARRAY(Uuid), server_default="{}")
    # The page telling AI how the workspace is organised (#499).
    guidelines_page_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("pages.id", ondelete="SET NULL")
    )
    updated_by: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AiMcpServer(Base):
    """An MCP server declared by the administrator (#217): its tools are offered to the
    assistant in the workspaces that chose it. The value of its authentication header is
    sealed like the keys' secrets."""

    __tablename__ = "ai_mcp_servers"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    url: Mapped[str] = mapped_column(String(500))
    header: Mapped[str] = mapped_column(String(100), server_default="Authorization")
    secret: Mapped[bytes | None] = mapped_column(LargeBinary)
    master_id: Mapped[str | None] = mapped_column(String(16))
    hint: Mapped[str] = mapped_column(String(8), server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AiKey(Base):
    __tablename__ = "ai_keys"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    # `global`, `workspace` or `personal`.
    level: Mapped[str] = mapped_column(String(16))
    workspace_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("workspaces.id", ondelete="CASCADE")
    )
    # Who added it: the account of a personal key, the owner of a workspace key (only they
    # see it), the administrator of a global key.
    owner_id: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))
    provider: Mapped[str] = mapped_column(String(16))
    label: Mapped[str] = mapped_column(String(100))
    # A custom endpoint; None: the provider's.
    base_url: Mapped[str | None] = mapped_column(String(500))
    # Nonce and ciphertext (AES-256-GCM), and the master key that made them. None: a
    # self-hosted model without a key.
    secret: Mapped[bytes | None] = mapped_column(LargeBinary)
    master_id: Mapped[str | None] = mapped_column(String(16))
    hint: Mapped[str] = mapped_column(String(8), server_default="")
    # Roles that may use it (global and workspace keys).
    roles: Mapped[list[str]] = mapped_column(ARRAY(String(16)), server_default="{}")
    # The models of the key, as listed by the provider: [{id, label, context, chat}].
    models: Mapped[list[dict[str, object]]] = mapped_column(JSONB, server_default="[]")
    default_model: Mapped[str | None] = mapped_column(String(200))
    # Tokens each person may use with it per period (`day`, `week`, `month`); None: no
    # limit. Global and workspace keys only.
    quota_tokens: Mapped[int | None] = mapped_column(BigInteger)
    # The same in money, in the instance's currency (#76): the first quota reached blocks.
    quota_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    quota_period: Mapped[str | None] = mapped_column(String(8))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("ix_ai_keys_level_workspace_id", "level", "workspace_id"),
        Index("ix_ai_keys_owner_id", "owner_id"),
    )


class AiConversation(Base):
    __tablename__ = "ai_conversations"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    user_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))
    workspace_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("workspaces.id", ondelete="CASCADE")
    )
    # The page it was started from (no foreign key: pages are a projection).
    page_id: Mapped[UUID | None] = mapped_column(Uuid)
    title: Mapped[str] = mapped_column(String(200))
    # Started with a local model only (#683): it cannot be continued with an online key.
    local_only: Mapped[bool] = mapped_column(Boolean, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("ix_ai_conversations_user_workspace", "user_id", "workspace_id", "updated_at"),
    )


class AiMessage(Base):
    __tablename__ = "ai_messages"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    conversation_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("ai_conversations.id", ondelete="CASCADE"), index=True
    )
    # `user` or `assistant`.
    role: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text)
    # Pages sent with the question.
    pages: Mapped[list[UUID]] = mapped_column(ARRAY(Uuid), server_default="{}")
    model: Mapped[str | None] = mapped_column(String(200))
    # Why an answer stopped early: a provider error, or the person stopped it.
    error: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class PageTranslation(Base):
    """The translation of a page into a language (ADR 0063)."""

    __tablename__ = "page_translations"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    page_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("pages.id", ondelete="CASCADE"))
    language: Mapped[str] = mapped_column(String(16))
    # None: for every reader of the page. A person: for them only, made by a model at an
    # address they chose themselves.
    user_id: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))
    # What was translated: the translation expires when the page no longer gives this digest.
    source: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    # The translated content, as the state of a Yjs document.
    content: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint(
            "page_id",
            "language",
            "user_id",
            name="uq_page_translations_page_language_user",
            postgresql_nulls_not_distinct=True,
        ),
        Index("ix_page_translations_user_id", "user_id"),
    )


class AiUsage(Base):
    __tablename__ = "ai_usage"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"))
    workspace_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("workspaces.id", ondelete="SET NULL")
    )
    key_id: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("ai_keys.id", ondelete="SET NULL"))
    level: Mapped[str] = mapped_column(String(16))
    provider: Mapped[str] = mapped_column(String(16))
    model: Mapped[str] = mapped_column(String(200))
    # `chat`, `write`, `edit` or `image`.
    feature: Mapped[str] = mapped_column(String(16))
    input_tokens: Mapped[int] = mapped_column(Integer, server_default="0")
    output_tokens: Mapped[int] = mapped_column(Integer, server_default="0")
    images: Mapped[int] = mapped_column(Integer, server_default="0")
    estimated: Mapped[bool] = mapped_column(Boolean, server_default="false")
    # What it cost, in the instance's currency when it was made (#76); None: unknown.
    cost: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("ix_ai_usage_key_id_created_at", "key_id", "created_at"),
        Index("ix_ai_usage_user_id_created_at", "user_id", "created_at"),
        Index("ix_ai_usage_user_key_created_at", "user_id", "key_id", "created_at"),
    )
