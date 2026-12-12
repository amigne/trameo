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

    @classmethod
    def of(cls, value: object) -> InstanceSettings:
        stored = value if isinstance(value, dict) else {}
        pdf = stored.get("pdf_export")
        return cls(pdf_export=pdf if pdf in PDF_EXPORTS else "browser")

    def as_json(self) -> dict[str, Any]:
        return {"pdf_export": self.pdf_export}


class SettingsService:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def get(self) -> InstanceSettings:
        async with self._engine.connect() as conn:
            value = (await conn.execute(select(InstanceSettingsRow.value))).scalar_one_or_none()
        return InstanceSettings.of(value)

    async def set_pdf_export(self, mode: PdfExport, by: UUID | None) -> InstanceSettings:
        async with self._engine.begin() as conn:
            current = (
                await conn.execute(select(InstanceSettingsRow.value).with_for_update())
            ).scalar_one_or_none()
            value = {**(current or {}), "pdf_export": mode}
            stmt = insert(InstanceSettingsRow).values(singleton=True, value=value, updated_by=by)
            await conn.execute(
                stmt.on_conflict_do_update(
                    index_elements=[InstanceSettingsRow.singleton],
                    set_={"value": value, "updated_by": by, "updated_at": func.now()},
                )
            )
        return InstanceSettings.of(value)
