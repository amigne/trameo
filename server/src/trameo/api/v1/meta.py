"""Information about the instance, shown by the frontend."""

from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import text

from trameo import __version__
from trameo.api.security import OptionalUser
from trameo.build_info import RELEASES, build_info
from trameo.instance import PdfExport

router = APIRouter(tags=["instance"])


class BuildDetails(BaseModel):
    # Commit the server was built from (12 characters), empty when unknown.
    commit: str
    # Built from a release tag.
    release: bool
    # ISO date of the build, empty when unknown.
    date: str


class Release(BaseModel):
    version: str
    # ISO day of the release.
    day: str


class InstanceInfo(BaseModel):
    name: str
    # What identifies this build, for signed-in accounts only (#210, #236).
    version: str | None
    build: BuildDetails | None
    # Releases of Trameo, oldest first.
    releases: list[Release] | None
    instance_id: UUID
    # Changes at each backup restore (ADR 0019): local copies of another one are discarded.
    generation: UUID
    max_upload_bytes: int
    max_import_bytes: int
    # Interface defaults (ADR 0027), before any personal choice.
    default_locale: str
    time_zone: str
    # How a page becomes a PDF (#2, ADR 0038): `server` only while the administrator chose
    # it and the rendering service answers; for signed-in accounts only.
    pdf_export: PdfExport | None = None


@router.get("/instance", operation_id="getInstance")
async def get_instance(request: Request, user: OptionalUser) -> InstanceInfo:
    async with request.app.state.engine.connect() as conn:
        instance_id, generation = (
            await conn.execute(text("SELECT id, generation FROM instance"))
        ).one()
    signed_in = user is not None
    info = build_info()
    services = request.app.state.services
    pdf_export: PdfExport | None = None
    if signed_in:
        chosen = (await services.instance.get()).pdf_export
        pdf_export = (
            "server" if chosen == "server" and await services.pdf.available() else "browser"
        )
    return InstanceInfo(
        name="Trameo",
        version=__version__ if signed_in else None,
        build=BuildDetails(commit=info.commit, release=info.release, date=info.date)
        if signed_in
        else None,
        releases=[Release(version=v, day=d) for v, d in RELEASES] if signed_in else None,
        instance_id=instance_id,
        generation=generation,
        max_upload_bytes=request.app.state.services.settings.max_upload_bytes,
        max_import_bytes=request.app.state.services.settings.max_import_bytes,
        default_locale=request.app.state.services.settings.default_locale,
        time_zone=request.app.state.services.settings.time_zone,
        pdf_export=pdf_export,
    )
