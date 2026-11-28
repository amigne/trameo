"""Création de l'application FastAPI."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from trameo import __version__
from trameo.access.policy import can_access_document
from trameo.api import health, sync
from trameo.api.v1 import router as v1_router
from trameo.core.config import Settings, get_settings
from trameo.db.engine import lifespan_engine
from trameo.sync import DocStore, SyncHub


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with lifespan_engine(str(settings.database_url)) as engine:
            app.state.engine = engine
            app.state.sync_hub = SyncHub(DocStore(engine), can_access_document)
            yield

    app = FastAPI(
        title="Trameo",
        version=__version__,
        lifespan=lifespan,
        openapi_url="/api/v1/openapi.json",
        docs_url="/api/docs" if settings.env != "prod" else None,
        redoc_url=None,
    )
    app.include_router(health.router)
    app.include_router(v1_router, prefix="/api/v1")
    app.include_router(sync.router)
    return app
