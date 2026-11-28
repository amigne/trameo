"""API publique versionnée, servie sous `/api/v1`."""

from fastapi import APIRouter

from trameo.api.v1 import meta, workspaces

router = APIRouter()
router.include_router(meta.router)
router.include_router(workspaces.router)
