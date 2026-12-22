"""Import tracking (ADR 0010): status, progress and report of each import."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    Uuid,
    func,
    insert,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.orm import Mapped, mapped_column

from trameo.db.models import Base

Status = Literal["pending", "running", "waiting", "done", "failed", "interrupted", "cancelled"]


class ImportJob(Base):
    __tablename__ = "import_jobs"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    workspace_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"))
    source: Mapped[str] = mapped_column(String(32))
    archive_name: Mapped[str] = mapped_column(Text)
    parent_id: Mapped[UUID | None] = mapped_column(Uuid)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    phase: Mapped[str] = mapped_column(String(32), default="")
    done: Mapped[int] = mapped_column(Integer, default=0)
    total: Mapped[int] = mapped_column(Integer, default=0)
    folder_id: Mapped[UUID | None] = mapped_column(Uuid)
    report: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    # The code of the error and its values, translated by the client (ADR 0027).
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_params: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


@dataclass(frozen=True, slots=True)
class ImportInfo:
    id: UUID
    workspace_id: UUID
    user_id: UUID | None
    source: str
    archive_name: str
    parent_id: UUID | None
    status: str
    phase: str
    done: int
    total: int
    folder_id: UUID | None
    report: dict[str, Any]
    error: str | None
    error_code: str | None
    error_params: dict[str, Any]
    created_at: datetime
    finished_at: datetime | None


def _info(row: Any) -> ImportInfo:
    return ImportInfo(**{name: getattr(row, name) for name in ImportInfo.__slots__})


class ImportJobs:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def create(
        self,
        workspace_id: UUID,
        user_id: UUID,
        source: str,
        archive_name: str,
        parent_id: UUID | None,
    ) -> ImportInfo:
        job_id = uuid4()
        async with self._engine.begin() as conn:
            await conn.execute(
                insert(ImportJob).values(
                    id=job_id,
                    workspace_id=workspace_id,
                    user_id=user_id,
                    source=source,
                    archive_name=archive_name[:500],
                    parent_id=parent_id,
                    status="pending",
                    phase="",
                    done=0,
                    total=0,
                    report={},
                )
            )
        found = await self.get(job_id)
        if found is None:
            raise RuntimeError("import missing right after its creation")
        return found

    async def get(self, job_id: UUID) -> ImportInfo | None:
        async with self._engine.connect() as conn:
            row = (await conn.execute(select(ImportJob).where(ImportJob.id == job_id))).first()
        return _info(row) if row is not None else None

    async def recent(self, workspace_id: UUID, limit: int = 20) -> list[ImportInfo]:
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(ImportJob)
                .where(ImportJob.workspace_id == workspace_id)
                .order_by(ImportJob.created_at.desc())
                .limit(limit)
            )
            return [_info(row) for row in rows]

    async def active(self, user_id: UUID) -> int:
        """Imports of an account still waiting or running (#290)."""
        async with self._engine.connect() as conn:
            count = await conn.execute(
                select(func.count())
                .select_from(ImportJob)
                .where(
                    ImportJob.user_id == user_id,
                    ImportJob.status.in_(("pending", "running", "waiting")),
                )
            )
            return int(count.scalar_one())

    async def update(self, job_id: UUID, **values: Any) -> None:
        if values.get("status") in ("done", "failed", "interrupted", "cancelled"):
            values.setdefault("finished_at", func.now())
        async with self._engine.begin() as conn:
            await conn.execute(update(ImportJob).where(ImportJob.id == job_id).values(**values))

    async def interrupt_unfinished(self) -> list[UUID]:
        """At startup: an import running or waiting will not resume on its own."""
        async with self._engine.begin() as conn:
            result = await conn.execute(
                update(ImportJob)
                .where(ImportJob.status.in_(("pending", "running", "waiting")))
                .values(
                    status="interrupted",
                    error="The server restarted during the import: send the archive again.",
                    error_code="import_interrupted",
                    error_params={},
                    finished_at=func.now(),
                )
                .returning(ImportJob.id)
            )
            return list(result.scalars())


__all__ = ["ImportInfo", "ImportJob", "ImportJobs", "Status"]
