"""Information about the instance, shown by the frontend."""

from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import text

from trameo import __version__

router = APIRouter(tags=["instance"])


class InstanceInfo(BaseModel):
    name: str
    version: str
    instance_id: UUID
    # Changes at each backup restore (ADR 0019): local copies of another one are discarded.
    generation: UUID
    max_upload_bytes: int
    max_import_bytes: int
    # Interface defaults (ADR 0027), before any personal choice.
    default_locale: str
    time_zone: str


@router.get("/instance", operation_id="getInstance")
async def get_instance(request: Request) -> InstanceInfo:
    async with request.app.state.engine.connect() as conn:
        instance_id, generation = (
            await conn.execute(text("SELECT id, generation FROM instance"))
        ).one()
    return InstanceInfo(
        name="Trameo",
        version=__version__,
        instance_id=instance_id,
        generation=generation,
        max_upload_bytes=request.app.state.services.settings.max_upload_bytes,
        max_import_bytes=request.app.state.services.settings.max_import_bytes,
        default_locale=request.app.state.services.settings.default_locale,
        time_zone=request.app.state.services.settings.time_zone,
    )
