"""Secrets of channel settings, sealed with the instance master key and stored as JSON."""

import base64
from collections.abc import Mapping
from typing import Any

from trameo.core.crypto import KeyBox, Sealed, Unreadable
from trameo.notifications.registry import DeliveryError


def seal(box: KeyBox, secret: str, context: str) -> dict[str, str]:
    sealed = box.seal(secret, context)
    return {"master_id": sealed.master_id, "data": base64.b64encode(sealed.data).decode("ascii")}


def unseal(box: KeyBox, stored: Mapping[str, Any] | None, context: str) -> str:
    """Raises `DeliveryError` when the secret can no longer be read (master key changed)."""
    if not stored:
        raise DeliveryError("the settings can no longer be read; enter them again")
    try:
        return box.open(
            Sealed(str(stored.get("master_id")), base64.b64decode(stored.get("data", ""))),
            context,
        )
    except (Unreadable, ValueError) as exc:
        raise DeliveryError("the settings can no longer be read; enter them again") from exc
