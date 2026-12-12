"""Settings of the instance changed from the interface (ADR 0038), for administrators.

The first one chooses how a page becomes a PDF (#2): the browser's print window, or the
rendering service of the server, offered only while that service answers.
"""

from fastapi import APIRouter, status
from pydantic import BaseModel

from trameo.api.errors import ApiError
from trameo.api.security import CurrentAdmin, ServicesDep
from trameo.instance import PdfExport

router = APIRouter(prefix="/admin/pdf", tags=["admin"])


class PdfSettingsOut(BaseModel):
    # What the administrator chose.
    mode: PdfExport
    # Whether the rendering service answers now.
    renderer_available: bool


class PdfSettingsIn(BaseModel):
    mode: PdfExport


@router.get("", operation_id="getPdfSettings")
async def get_pdf_settings(services: ServicesDep, admin: CurrentAdmin) -> PdfSettingsOut:
    services.pdf.forget_health()
    settings = await services.instance.get()
    return PdfSettingsOut(
        mode=settings.pdf_export, renderer_available=await services.pdf.available()
    )


@router.put("", operation_id="setPdfSettings")
async def set_pdf_settings(
    body: PdfSettingsIn, services: ServicesDep, admin: CurrentAdmin
) -> PdfSettingsOut:
    services.pdf.forget_health()
    available = await services.pdf.available()
    if body.mode == "server" and not available:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "pdf_renderer_unavailable",
            "The rendering service does not answer",
        )
    settings = await services.instance.set_pdf_export(body.mode, admin.user.id)
    return PdfSettingsOut(mode=settings.pdf_export, renderer_available=available)
