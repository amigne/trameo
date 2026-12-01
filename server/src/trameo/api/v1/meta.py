"""Informations sur l'instance, affichées par le frontend."""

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
    max_upload_bytes: int
    max_import_bytes: int


@router.get("/instance", operation_id="getInstance")
async def get_instance(request: Request) -> InstanceInfo:
    async with request.app.state.engine.connect() as conn:
        instance_id = (await conn.execute(text("SELECT id FROM instance"))).scalar_one()
    return InstanceInfo(
        name="Trameo",
        version=__version__,
        instance_id=instance_id,
        max_upload_bytes=request.app.state.services.settings.max_upload_bytes,
        max_import_bytes=request.app.state.services.settings.max_import_bytes,
    )
