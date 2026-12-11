"""The notifications module as the API and the worker use it (ADR 0037): accounts and
pages from the identity, access and documents modules, and the worker woken after a
notification is made."""

import asyncio
import logging
from collections.abc import Collection
from dataclasses import dataclass
from uuid import UUID

from procrastinate.exceptions import AlreadyEnqueued
from sqlalchemy.ext.asyncio import AsyncEngine

from trameo.access import AccessService, allows
from trameo.core.config import Settings
from trameo.core.crypto import KeyBox
from trameo.core.i18n import SOURCE_LANGUAGE, language_of
from trameo.core.mail import smtp_config
from trameo.core.network import AddressPolicy
from trameo.core.webpush import vapid_of
from trameo.documents import DocumentService
from trameo.identity import IdentityService
from trameo.notifications import NotificationService, Recipient, core_registry

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class NotificationDirectory:
    """Accounts and pages, as the notifications module needs them (ADR 0037)."""

    settings: Settings
    identity: IdentityService
    access: AccessService
    documents: DocumentService

    async def recipients(self, user_ids: Collection[UUID]) -> dict[UUID, Recipient]:
        users = await self.identity.users_by_ids(list(user_ids))
        default_language = language_of(self.settings.default_locale) or SOURCE_LANGUAGE
        return {
            uid: Recipient(
                user_id=uid,
                email=user.email,
                name=(user.name or "").strip() or user.email,
                language=language_of(user.preferences.locale) or default_language,
                time_zone=user.preferences.time_zone or self.settings.time_zone,
            )
            for uid, user in users.items()
            if not user.disabled
        }

    async def readers(self, page_id: UUID, user_ids: Collection[UUID]) -> set[UUID]:
        page = await self.documents.get_page(page_id)
        if page is None or page.trashed_at is not None:
            return set()
        wanted = set(user_ids)
        return {
            m.user_id
            for m in await self.access.members(page.workspace_id)
            if m.user_id in wanted and allows(m.role, "read")
        }

    async def page_title(self, page_id: UUID) -> str | None:
        page = await self.documents.get_page(page_id)
        return None if page is None else page.title

    async def page_workspace(self, page_id: UUID) -> UUID | None:
        page = await self.documents.get_page(page_id)
        return None if page is None else page.workspace_id

    async def names(self, actor_ids: Collection[str]) -> dict[str, str]:
        ids = []
        for actor_id in actor_ids:
            try:
                ids.append(UUID(actor_id))
            except ValueError:
                continue
        users = await self.identity.users_by_ids(ids)
        return {str(uid): (u.name or "").strip() or u.email for uid, u in users.items()}


_kicks: set[asyncio.Task[None]] = set()


def kick_delivery() -> None:
    """Asks the worker to deliver the notifications due now; without a queue (tests), the
    periodic job sends them within a minute."""

    async def defer() -> None:
        from trameo.jobs.app import app, notifications_deliver

        try:
            async with app.open_async():
                await notifications_deliver.defer_async()
        except AlreadyEnqueued:
            pass
        except Exception:
            logger.warning("could not ask the worker to deliver notifications", exc_info=True)

    try:
        task = asyncio.get_running_loop().create_task(defer())
    except RuntimeError:
        return
    _kicks.add(task)
    task.add_done_callback(_kicks.discard)


def build_notifications(
    engine: AsyncEngine,
    settings: Settings,
    identity: IdentityService | None = None,
    access: AccessService | None = None,
    documents: DocumentService | None = None,
) -> NotificationService:
    smtp = smtp_config(
        settings.smtp_host,
        settings.smtp_port,
        settings.smtp_user,
        settings.smtp_password,
        settings.smtp_from,
        settings.smtp_security,
    )
    directory = NotificationDirectory(
        settings,
        identity or IdentityService(engine),
        access or AccessService(engine),
        documents or DocumentService(engine),
    )
    return NotificationService(
        engine,
        core_registry(
            smtp,
            KeyBox.from_settings(settings.master_key, settings.master_key_previous),
            AddressPolicy.restricted(settings.notify_allowed_networks.split(",")),
            vapid_of(settings),
        ),
        directory,
        public_url=settings.public_url,
        kick=kick_delivery if settings.env != "test" else None,
    )
