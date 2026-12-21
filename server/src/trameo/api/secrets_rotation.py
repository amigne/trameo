"""Rotation of the instance master key (ADR 0032, #547): every sealed secret, whichever
module stores it, is sealed again with the current key."""

from sqlalchemy.ext.asyncio import AsyncEngine

from trameo.ai import AiService
from trameo.automations.service import rotate_automation_secrets
from trameo.core.crypto import KeyBox
from trameo.notifications.service import rotate_channel_secrets


async def rotate_secrets(engine: AsyncEngine, box: KeyBox) -> dict[str, tuple[int, int]]:
    """For each store: (secrets sealed again, secrets that could not be read)."""
    return {
        "AI keys and MCP servers": await AiService(engine, box).rotate(),
        "automation secrets": await rotate_automation_secrets(engine, box),
        "notification channel settings": await rotate_channel_secrets(engine, box),
    }
