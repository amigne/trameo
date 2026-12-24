"""Limits of the personal access token behind the current request (ADR 0037).

The scope lives in a context variable set when the request's credentials are resolved
(`trameo.api.security.optional_user`), like the request's language; `trameo.access.scope`
caps the roles of the token's owner with it.
"""

from collections.abc import Iterator
from contextlib import contextmanager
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
    # Given to a connected application (OAuth): for the MCP server only (#696).
    connector: bool = False
    # The application the token was given to, when it is a connector (#687).
    oauth_client_id: UUID | None = None

    @property
    def read_only(self) -> bool:
        return self.access == "read"


_current: ContextVar[TokenScope | None] = ContextVar("token_scope", default=None)


def set_token_scope(scope: TokenScope | None) -> None:
    _current.set(scope)


def current_token_scope() -> TokenScope | None:
    return _current.get()


_model_reader: ContextVar[bool] = ContextVar("model_reader", default=False)


@contextmanager
def reading_for_model() -> Iterator[None]:
    """The API calls made inside are the MCP server's (#671, #696): for an outside model.
    Set in the process, never from a request: a client cannot claim it."""
    reset = _model_reader.set(True)
    try:
        yield
    finally:
        _model_reader.reset(reset)


def for_model() -> bool:
    return _model_reader.get()
