"""Rotation of the master key (ADR 0032, #547): every sealed secret is sealed again, and
can still be read once the previous key is removed."""

import base64
import os
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from sqlalchemy import delete, insert, select, update

from tests.conftest import Account
from trameo.ai import AiService
from trameo.api.secrets_rotation import rotate_secrets
from trameo.automations import Action, AutomationService, Draft, Setting, core_registry
from trameo.core.crypto import KeyBox, Sealed
from trameo.notifications.models import NotificationChannel
from trameo.notifications.sealed import channel_context, kind_context, seal

SECRET = "s3cret-value"  # noqa: S105 (test)


async def _noop(context: Any, config: dict[str, Any]) -> None:
    return None


async def _channel(engine: Any, user_id: UUID, box: KeyBox, *, legacy: bool) -> UUID:
    """A webhook channel whose URL is sealed for its id, or for its kind (before 0.3.5)."""
    async with engine.begin() as conn:
        channel_id: UUID = (
            await conn.execute(
                insert(NotificationChannel)
                .values(user_id=user_id, kind="webhook", config={})
                .returning(NotificationChannel.id)
            )
        ).scalar_one()
        if legacy:
            sealed = box.seal(SECRET, kind_context("webhook"))
            url = {"master_id": sealed.master_id, "data": base64.b64encode(sealed.data).decode()}
        else:
            url = seal(box, SECRET, channel_id)
        await conn.execute(
            update(NotificationChannel)
            .where(NotificationChannel.id == channel_id)
            .values(config={"url": url})
        )
    return channel_id


@pytest.mark.db
async def test_rotation_covers_every_sealed_secret(app: FastAPI, alice: Account) -> None:
    services = app.state.services
    engine, user_id = services.engine, UUID(alice.user_id)
    old_key, new_key = os.urandom(32), os.urandom(32)
    old = KeyBox(old_key)

    ai = AiService(engine, old)
    key = await ai.add_key(
        level="personal",
        workspace_id=None,
        owner_id=user_id,
        provider="openai",
        label="",
        base_url=None,
        secret=SECRET,
        roles=[],
        models=[],
        default_model=None,
    )
    server = await ai.add_mcp_server(
        name="Tools", url="https://mcp.example.org", header="Authorization", secret=SECRET
    )
    registry = core_registry()
    registry.add_action(
        Action("test.sealed", "Sealed", settings=(Setting("token", secret=True),), run=_noop)
    )
    rights = services.automations.rights
    step = {"id": "s", "type": "action", "action": "test.sealed", "config": {"token": SECRET}}
    automation = await AutomationService(engine, registry, rights, box=old).create(
        UUID(alice.workspace_id),
        user_id,
        Draft(name="Sealed", trigger={"type": "core.manual"}, steps=[step]),
    )
    channels = [await _channel(engine, user_id, old, legacy=legacy) for legacy in (False, True)]

    try:
        # Other tests leave secrets sealed with keys of their own: counted as unreadable.
        report = await rotate_secrets(engine, KeyBox(new_key, old_key))
        assert report["AI keys and MCP servers"][0] >= 2
        assert report["automation secrets"][0] >= 1
        assert report["notification channel settings"][0] >= 2

        # The previous key is removed: every secret still opens.
        only_new = KeyBox(new_key)
        new_ai = AiService(engine, only_new)
        assert await new_ai.key_secret(key.id) == SECRET
        assert await new_ai.mcp_headers(server.id) == {"Authorization": SECRET}
        new_automations = AutomationService(engine, registry, rights, box=only_new)
        stored = await new_automations.get(automation.id)
        assert new_automations.reveal(automation.id, stored.steps[0]["config"]["token"]) == SECRET
        async with engine.connect() as conn:
            rows = (
                await conn.execute(
                    select(NotificationChannel.id, NotificationChannel.config).where(
                        NotificationChannel.id.in_(channels)
                    )
                )
            ).all()
        for row in rows:
            url = row.config["url"]
            # Sealed for the channel itself, the one sealed for its kind included.
            sealed = Sealed(url["master_id"], base64.b64decode(url["data"]))
            assert only_new.open(sealed, channel_context(row.id)) == SECRET
    finally:
        await ai.delete_key(key.id)
        await ai.delete_mcp_server(server.id)
        await AutomationService(engine, registry, rights).delete(automation.id)
        async with engine.begin() as conn:
            await conn.execute(
                delete(NotificationChannel).where(NotificationChannel.id.in_(channels))
            )
