"""Settings of the instance (ADR 0038): one row, values as JSON.

Unknown or invalid values read as their default: a setting written by a later version, or
by hand, never breaks an older one.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final, Literal, get_args
from uuid import UUID

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Uuid, func, select, text
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.orm import Mapped, mapped_column

from trameo.db.models import Base

# How a page becomes a PDF (#2): the browser's print window, or the rendering service.
PdfExport = Literal["browser", "server"]
PDF_EXPORTS: Final[tuple[PdfExport, ...]] = get_args(PdfExport)

# Who may register an application for MCP through OAuth (#498): nobody (OAuth off), any
# application, those whose redirect addresses are on the administrator's list, or each one
# once an administrator approved it.
OAuthPolicy = Literal["off", "open", "allowlist", "approval"]
OAUTH_POLICIES: Final[tuple[OAuthPolicy, ...]] = get_args(OAuthPolicy)
MAX_OAUTH_HOSTS: Final = 50


class InstanceSettingsRow(Base):
    __tablename__ = "instance_settings"
    __table_args__ = (CheckConstraint("singleton", name="singleton"),)

    singleton: Mapped[bool] = mapped_column(Boolean, primary_key=True, server_default=text("true"))
    value: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_by: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )


@dataclass(frozen=True, slots=True)
class InstanceSettings:
    pdf_export: PdfExport = "browser"
    oauth_policy: OAuthPolicy = "off"
    # Hosts of the redirect addresses allowed by the "allowlist" policy; `*.example.org`
    # for its subdomains.
    oauth_hosts: tuple[str, ...] = ()

    @classmethod
    def of(cls, value: object) -> InstanceSettings:
        stored = value if isinstance(value, dict) else {}
        pdf = stored.get("pdf_export")
        policy = stored.get("oauth_policy")
        hosts = stored.get("oauth_hosts")
        return cls(
            pdf_export=pdf if pdf in PDF_EXPORTS else "browser",
            oauth_policy=policy if policy in OAUTH_POLICIES else "off",
            oauth_hosts=tuple(h for h in hosts if isinstance(h, str))[:MAX_OAUTH_HOSTS]
            if isinstance(hosts, list)
            else (),
        )

    def as_json(self) -> dict[str, Any]:
        return {
            "pdf_export": self.pdf_export,
            "oauth_policy": self.oauth_policy,
            "oauth_hosts": list(self.oauth_hosts),
        }


class SettingsService:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def get(self) -> InstanceSettings:
        async with self._engine.connect() as conn:
            value = (await conn.execute(select(InstanceSettingsRow.value))).scalar_one_or_none()
        return InstanceSettings.of(value)

    async def set_pdf_export(self, mode: PdfExport, by: UUID | None) -> InstanceSettings:
        return await self._set({"pdf_export": mode}, by)

    async def set_oauth(
        self, policy: OAuthPolicy, hosts: tuple[str, ...], by: UUID | None
    ) -> InstanceSettings:
        return await self._set({"oauth_policy": policy, "oauth_hosts": list(hosts)}, by)

    async def _set(self, changes: dict[str, Any], by: UUID | None) -> InstanceSettings:
        async with self._engine.begin() as conn:
            current = (
                await conn.execute(select(InstanceSettingsRow.value).with_for_update())
            ).scalar_one_or_none()
            value = {**(current or {}), **changes}
            stmt = insert(InstanceSettingsRow).values(singleton=True, value=value, updated_by=by)
            await conn.execute(
                stmt.on_conflict_do_update(
                    index_elements=[InstanceSettingsRow.singleton],
                    set_={"value": value, "updated_by": by, "updated_at": func.now()},
                )
            )
        return InstanceSettings.of(value)
