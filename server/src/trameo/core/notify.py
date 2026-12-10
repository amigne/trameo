"""What a module needs to notify members (ADR 0037), without depending on the
notifications module: business modules are independent of each other, so they receive a
`Notifier` from the composition root and describe what happened with `Event`s."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection

Severity = Literal["low", "normal", "high", "urgent"]
SEVERITIES: tuple[Severity, ...] = ("low", "normal", "high", "urgent")


@dataclass(frozen=True, slots=True)
class Event:
    """Something to tell some accounts about.

    - `event_type`: an id declared in the notifications registry (`comments.mention`…).
    - `severity`: None takes the event type's default.
    - `actor_id`: the account that caused it (an id as written in documents); it is never
      notified of its own actions.
    - `page_id`: the page it is about, if any; nobody who cannot read it is notified.
    - `payload`: what the message needs (ids, an excerpt…), JSON-serialisable.
    - `group_key`: events of one type and key are grouped within the type's window.
    - `dedup_key`: an event of one type and key is made once per account.
    - `channels`: kinds of channels suggested; it only narrows the delivery, never widens
      what the member accepts.
    """

    event_type: str
    user_ids: Collection[UUID]
    severity: Severity | None = None
    actor_id: str | None = None
    page_id: UUID | None = None
    payload: dict[str, Any] = field(default_factory=dict)
    group_key: str | None = None
    dedup_key: str | None = None
    channels: Collection[str] | None = None


class Notifier(Protocol):
    async def emit(self, conn: AsyncConnection, events: Sequence[Event]) -> int:
        """Records the notifications in the caller's transaction; returns how many were
        made or grouped. Their delivery starts once the transaction is committed."""
        ...

    async def withdraw(
        self, conn: AsyncConnection, event_types: Collection[str], dedup_keys: Collection[str]
    ) -> None:
        """Removes the notifications made for what no longer exists (a deleted comment)."""
        ...

    async def forget_pages(self, conn: AsyncConnection, page_ids: Collection[UUID]) -> None:
        """Pages erased for good: their notifications go."""
        ...

    def kick(self) -> None:
        """Asks for the deliveries due now to be sent soon (after a commit)."""
        ...
