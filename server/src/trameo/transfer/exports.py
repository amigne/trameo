"""Export tracking (#12, ADR 0029): status and progress of each workspace export.

The archive itself is a file of `TRAMEO_FILES_DIR/exports/`, named after the export id,
written by the worker and deleted after `KEEP` (or with its workspace).
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    Uuid,
    delete,
    func,
    insert,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.orm import Mapped, mapped_column

from trameo.db.models import Base

ExportStatus = Literal["pending", "running", "done", "failed", "expired"]
# Markdown files (ADR 0029), a Trameo archive of the whole workspace (ADR 0034), or HTML
# files (ADR 0064).
ExportFormat = Literal["markdown", "trameo", "html"]
# How long a finished archive stays downloadable.
KEEP = timedelta(days=1)
# An export still running after this long was stopped with its worker.
STALLED = timedelta(hours=6)


class ExportJob(Base):
    __tablename__ = "export_jobs"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    workspace_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(16), default="pending")
    format: Mapped[str] = mapped_column(String(16), default="markdown", server_default="markdown")
    # The page or folder exported (HTML only), with what is under it or not; NULL: the
    # whole workspace.
    page_id: Mapped[UUID | None] = mapped_column(Uuid)
    subpages: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    done: Mapped[int] = mapped_column(Integer, default=0)
    total: Mapped[int] = mapped_column(Integer, default=0)
    size: Mapped[int] = mapped_column(BigInteger, default=0)
    # Pages, folders and files written, and the files left out.
    report: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    error: Mapped[str | None] = mapped_column(Text)
    error_code: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


@dataclass(frozen=True, slots=True)
class ExportInfo:
    id: UUID
    workspace_id: UUID
    user_id: UUID
    status: str
    format: str
    page_id: UUID | None
    subpages: bool
    done: int
    total: int
    size: int
    report: dict[str, Any]
    error: str | None
    error_code: str | None
    created_at: datetime
    finished_at: datetime | None


def _info(row: Any) -> ExportInfo:
    return ExportInfo(**{name: getattr(row, name) for name in ExportInfo.__slots__})


class ExportJobs:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def create(
        self,
        workspace_id: UUID,
        user_id: UUID,
        format: ExportFormat = "markdown",
        page_id: UUID | None = None,
        subpages: bool = True,
    ) -> ExportInfo:
        job_id = uuid4()
        async with self._engine.begin() as conn:
            await conn.execute(
                insert(ExportJob).values(
                    id=job_id,
                    workspace_id=workspace_id,
                    user_id=user_id,
                    status="pending",
                    format=format,
                    page_id=page_id,
                    subpages=subpages,
                )
            )
        found = await self.get(job_id)
        if found is None:
            raise RuntimeError("export missing right after its creation")
        return found

    async def get(self, job_id: UUID) -> ExportInfo | None:
        async with self._engine.connect() as conn:
            row = (await conn.execute(select(ExportJob).where(ExportJob.id == job_id))).first()
        return _info(row) if row is not None else None

    async def unfinished(
        self,
        workspace_id: UUID,
        user_id: UUID,
        format: ExportFormat = "markdown",
        page_id: UUID | None = None,
        subpages: bool = True,
    ) -> ExportInfo | None:
        """The export of this workspace (or page), in this format, this person is waiting
        for."""
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    select(ExportJob)
                    .where(
                        ExportJob.workspace_id == workspace_id,
                        ExportJob.user_id == user_id,
                        ExportJob.format == format,
                        ExportJob.page_id.is_not_distinct_from(page_id),
                        ExportJob.subpages == subpages,
                        ExportJob.status.in_(("pending", "running")),
                    )
                    .order_by(ExportJob.created_at.desc())
                    .limit(1)
                )
            ).first()
        return _info(row) if row is not None else None

    async def recent(
        self,
        workspace_id: UUID,
        user_id: UUID,
        limit: int = 10,
        format: ExportFormat | None = None,
        page_id: UUID | None = None,
    ) -> list[ExportInfo]:
        """The latest exports of a workspace (or of one of its pages) asked by this person
        (in this format, if given), newest first."""
        query = select(ExportJob).where(
            ExportJob.workspace_id == workspace_id,
            ExportJob.user_id == user_id,
            ExportJob.page_id.is_not_distinct_from(page_id),
        )
        if format is not None:
            query = query.where(ExportJob.format == format)
        async with self._engine.connect() as conn:
            rows = await conn.execute(query.order_by(ExportJob.created_at.desc()).limit(limit))
            return [_info(row) for row in rows]

    async def update(self, job_id: UUID, **values: Any) -> None:
        if values.get("status") in ("done", "failed"):
            values.setdefault("finished_at", func.now())
        async with self._engine.begin() as conn:
            await conn.execute(update(ExportJob).where(ExportJob.id == job_id).values(**values))

    async def running_pages(self, user_id: UUID) -> int:
        """How many exports of pages this person is waiting for."""
        async with self._engine.connect() as conn:
            return int(
                await conn.scalar(
                    select(func.count()).where(
                        ExportJob.user_id == user_id,
                        ExportJob.page_id.is_not(None),
                        ExportJob.status.in_(("pending", "running")),
                    )
                )
                or 0
            )

    async def replace_pages(self, user_id: UUID) -> list[UUID]:
        """Marks as expired the ready exports of pages of this person: anyone who may read
        a page may export it, so each keeps one archive at a time. Returns the ids whose
        archive can be deleted."""
        async with self._engine.begin() as conn:
            rows = await conn.execute(
                update(ExportJob)
                .where(
                    ExportJob.user_id == user_id,
                    ExportJob.page_id.is_not(None),
                    ExportJob.status == "done",
                )
                .values(status="expired")
                .returning(ExportJob.id)
            )
            return list(rows.scalars())

    async def expire(self) -> list[UUID]:
        """Marks as expired the archives older than `KEEP`, and as failed the exports
        stalled for `STALLED`. Returns the ids whose archive can be deleted."""
        async with self._engine.begin() as conn:
            expired = await conn.execute(
                update(ExportJob)
                .where(
                    ExportJob.status == "done",
                    ExportJob.finished_at < func.now() - KEEP,
                )
                .values(status="expired")
                .returning(ExportJob.id)
            )
            ids = list(expired.scalars())
            stalled = await conn.execute(
                update(ExportJob)
                .where(
                    ExportJob.status.in_(("pending", "running")),
                    ExportJob.created_at < func.now() - STALLED,
                )
                .values(
                    status="failed",
                    error="The export was interrupted: start it again.",
                    error_code="export_interrupted",
                    finished_at=func.now(),
                )
                .returning(ExportJob.id)
            )
            ids += list(stalled.scalars())
            # Rows are kept a month, for the list shown to their author.
            await conn.execute(
                delete(ExportJob).where(ExportJob.created_at < func.now() - timedelta(days=30))
            )
        return ids

    async def live_ids(self) -> set[UUID]:
        """Exports whose archive is still wanted (waiting, running or downloadable)."""
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(ExportJob.id).where(ExportJob.status.in_(("pending", "running", "done")))
            )
            return set(rows.scalars())


__all__ = ["KEEP", "ExportFormat", "ExportInfo", "ExportJob", "ExportJobs", "ExportStatus"]
