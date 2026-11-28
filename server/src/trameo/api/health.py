"""Sondes de santé pour Docker et Caddy."""

from typing import Literal

from fastapi import APIRouter, Request, Response, status
from pydantic import BaseModel

from trameo.db.engine import ping

router = APIRouter(tags=["santé"])


class Health(BaseModel):
    status: Literal["ok", "unavailable"]


@router.get("/healthz")
async def healthz() -> Health:
    """Le processus répond."""
    return Health(status="ok")


@router.get("/readyz", responses={503: {"model": Health}})
async def readyz(request: Request, response: Response) -> Health:
    """Le processus peut servir des requêtes : la base répond."""
    if await ping(request.app.state.engine):
        return Health(status="ok")
    response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return Health(status="unavailable")
