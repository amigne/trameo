"""Sync tickets (#91, ADR 0041): how a native client opens the sync WebSocket.

A browser cannot put an `Authorization` header on a WebSocket, and the native clients hold
a personal access token, not a session cookie. They exchange the token for a ticket
(`POST /api/v1/sync/ticket`), then open `/sync?ticket=…`. A ticket is kept in memory only,
lasts one minute, and opens a single connection: the connection then runs as the token,
and is checked against the token, not the ticket, for as long as it stays open.
"""

import secrets
import time
from dataclasses import dataclass
from typing import Final

from trameo.identity.credentials import token_hash

PREFIX: Final = "trs_"
TICKET_TTL: Final = 60.0


@dataclass(frozen=True, slots=True)
class SyncTicket:
    # Digest of the personal access token the ticket stands for.
    token_digest: bytes
    expires: float


class SyncTickets:
    def __init__(self) -> None:
        self._tickets: dict[bytes, SyncTicket] = {}

    def issue(self, token_digest: bytes) -> str:
        self._sweep()
        secret = PREFIX + secrets.token_urlsafe(32)
        self._tickets[token_hash(secret)] = SyncTicket(token_digest, time.monotonic() + TICKET_TTL)
        return secret

    def consume(self, secret: str) -> bytes | None:
        """The digest of the token behind a valid ticket, which can no longer be used."""
        if not secret.startswith(PREFIX) or len(secret) > 128:
            return None
        ticket = self._tickets.pop(token_hash(secret), None)
        if ticket is None or ticket.expires <= time.monotonic():
            return None
        return ticket.token_digest

    def _sweep(self) -> None:
        now = time.monotonic()
        for digest in [d for d, t in self._tickets.items() if t.expires <= now]:
            del self._tickets[digest]
