"""API publique versionnée, servie sous `/api/v1`."""

from fastapi import APIRouter

from trameo.api.v1 import meta

router = APIRouter()
router.include_router(meta.router)
