"""Print tickets (#2, ADR 0038): the short-lived credential the rendering service prints with.

A ticket is a bearer token (`trp_…`) kept in memory only. It reads, and only in the
workspace of the page being printed, as the person who asked for the PDF: a personal
access token in all but storage, capped the same way (ADR 0037). It expires after two
minutes, and is dropped once the PDF is made.
"""

import secrets
import time
from dataclasses import dataclass
from typing import Final
from uuid import UUID, uuid4

from trameo.core.token_scope import TokenScope
from trameo.identity.credentials import token_hash

PREFIX: Final = "trp_"
TICKET_TTL: Final = 120.0


@dataclass(frozen=True, slots=True)
class PrintTicket:
    scope: TokenScope
    expires: float


class PrintTickets:
    def __init__(self) -> None:
        self._tickets: dict[bytes, PrintTicket] = {}

    def issue(self, user_id: UUID, workspace_id: UUID) -> str:
        self._sweep()
        secret = PREFIX + secrets.token_urlsafe(32)
        scope = TokenScope(uuid4(), user_id, "read", frozenset({workspace_id}))
        self._tickets[token_hash(secret)] = PrintTicket(scope, time.monotonic() + TICKET_TTL)
        return secret

    def resolve(self, secret: str) -> TokenScope | None:
        if not secret.startswith(PREFIX) or len(secret) > 128:
            return None
        ticket = self._tickets.get(token_hash(secret))
        if ticket is None or ticket.expires <= time.monotonic():
            return None
        return ticket.scope

    def drop(self, secret: str) -> None:
        self._tickets.pop(token_hash(secret), None)

    def _sweep(self) -> None:
        now = time.monotonic()
        for digest in [d for d, t in self._tickets.items() if t.expires <= now]:
            del self._tickets[digest]


def is_print_ticket(value: str) -> bool:
    return value.startswith(PREFIX)
