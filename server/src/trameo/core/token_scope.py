"""Limits of the personal access token behind the current request (ADR 0037).

The scope lives in a context variable set when the request's credentials are resolved
(`trameo.api.security.optional_user`), like the request's language; `trameo.access.scope`
caps the roles of the token's owner with it.
"""

from contextvars import ContextVar
from dataclasses import dataclass
from typing import Final, Literal
from uuid import UUID

TokenAccess = Literal["read", "write"]
TOKEN_ACCESS: Final[tuple[TokenAccess, ...]] = ("read", "write")


@dataclass(frozen=True, slots=True)
class TokenScope:
    token_id: UUID
    user_id: UUID
    access: TokenAccess
    # None: every workspace of the owner, now and later.
    workspaces: frozenset[UUID] | None

    @property
    def read_only(self) -> bool:
        return self.access == "read"


_current: ContextVar[TokenScope | None] = ContextVar("token_scope", default=None)


def set_token_scope(scope: TokenScope | None) -> None:
    _current.set(scope)


def current_token_scope() -> TokenScope | None:
    return _current.get()
