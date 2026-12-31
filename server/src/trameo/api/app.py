"""Creation of the FastAPI application."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta

from fastapi import FastAPI

from trameo import __version__
from trameo.api import health, mcp, oauth, sync
from trameo.api.automation_runner import AutomationRunner
from trameo.api.bootstrap import build_services, prepare_instance
from trameo.api.errors import install_error_handler
from trameo.api.importer import Importer, prepare_imports
from trameo.api.limits import BodyLimitMiddleware
from trameo.api.page_translation import TranslationCleaner
from trameo.api.page_triggers import PageTriggers
from trameo.api.page_watches import PageWatchers
from trameo.api.review_reminders import ReviewReminders
from trameo.api.security import (
    LanguageMiddleware,
    PlainHttpWarningMiddleware,
    SameOriginMiddleware,
)
from trameo.api.synced_cleanup import SyncedCleaner
from trameo.api.time_triggers import TimeTriggers
from trameo.api.v1 import router as v1_router
from trameo.api.v1.buttons import list_placed_buttons
from trameo.core.config import Settings, get_settings
from trameo.db.engine import lifespan_engine
from trameo.plugins.loader import activate, watch_state


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    # Extension modules (#108): checked and added before anything reads the entry points.
    activate(
        settings.modules_dir,
        safe_mode=settings.modules_safe_mode,
        limit_mb=settings.modules_max_mb,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with lifespan_engine(str(settings.database_url)) as engine:
            services = build_services(engine, settings)
            await prepare_instance(services)
            await list_placed_buttons(services)
            importer = Importer(services)
            services.importer = importer
            await prepare_imports(services)
            importer.start()
            # Automations run here, next to the sync hub; tests advance them by hand.
            runner = AutomationRunner(services.automations)
            page_triggers = PageTriggers(services)
            page_watchers = PageWatchers(services)
            review_reminders = ReviewReminders(services)
            time_triggers = TimeTriggers(services)
            if settings.env != "test":
                watch_state(settings.modules_dir)
                runner.start()
                page_triggers.start()
                page_watchers.start()
                review_reminders.start()
                time_triggers.start()
            app.state.engine = engine
            app.state.services = services
            app.state.sync_hub = services.hub
            # Pages never indexed yet (first start with search, restored backup).
            services.indexer.start_catch_up()
            # Documents whose links were never read (#98: existing pages, restored backup).
            services.link_projector.start_catch_up()
            cleaner = SyncedCleaner(services, timedelta(days=settings.synced_grace_days))
            translation_cleaner = TranslationCleaner(services)
            if settings.env != "test":
                cleaner.start()
                translation_cleaner.start()
            try:
                yield
            finally:
                await translation_cleaner.stop()
                await cleaner.stop()
                await importer.stop()
                await page_triggers.stop()
                await page_watchers.stop()
                await review_reminders.stop()
                await time_triggers.stop()
                await runner.stop()
                await services.projector.flush()
                await services.references.flush()
                await services.covers.flush()
                await services.indexer.flush()
                await services.link_projector.flush()
                await services.comment_projector.flush()

    app = FastAPI(
        title="Trameo",
        version=__version__,
        lifespan=lifespan,
        # Not served in production: it gives the exact version (#236). The repository
        # holds it for tooling (packages/api-client/openapi.json).
        openapi_url="/api/v1/openapi.json" if settings.env != "prod" else None,
        docs_url="/api/docs" if settings.env != "prod" else None,
        redoc_url=None,
    )
    install_error_handler(app)
    app.add_middleware(SameOriginMiddleware)
    app.add_middleware(LanguageMiddleware, default_locale=settings.default_locale)
    if settings.env == "prod":
        app.add_middleware(
            PlainHttpWarningMiddleware, secure_cookies=settings.always_secure_cookies
        )
    # Outermost: a body too large is refused before anything else reads it (#539).
    app.add_middleware(BodyLimitMiddleware)
    app.include_router(health.router)
    app.include_router(v1_router, prefix="/api/v1")
    app.include_router(sync.router)
    app.include_router(mcp.router)
    app.include_router(oauth.router)
    return app
