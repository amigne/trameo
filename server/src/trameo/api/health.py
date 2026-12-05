"""Health probes for Docker and Caddy."""

from typing import Literal

from fastapi import APIRouter, Request, Response, status
from pydantic import BaseModel

from trameo.db.engine import ping

router = APIRouter(tags=["health"])


class Health(BaseModel):
    status: Literal["ok", "unavailable"]


@router.get("/healthz")
async def healthz() -> Health:
    """The process answers."""
    return Health(status="ok")


@router.get("/readyz", responses={503: {"model": Health}})
async def readyz(request: Request, response: Response) -> Health:
    """The process can serve requests: the database answers."""
    if await ping(request.app.state.engine):
        return Health(status="ok")
    response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return Health(status="unavailable")
