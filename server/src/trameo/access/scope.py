"""Limits of the personal access token behind the current request (ADR 0037).

A token never grants more than its owner's rights: while a request runs with a token, the
roles read for its owner are capped here. `read` tokens hold at most `viewer`, and a token
limited to some workspaces sees no role at all elsewhere.

The scope lives in a context variable set when the request's credentials are resolved
(`trameo.api.security.optional_user`), like the request's language.
"""

from contextvars import ContextVar
from dataclasses import dataclass
from typing import Final, Literal
from uuid import UUID

from trameo.access.policy import ROLE_ACTIONS, Role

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


def cap_role(user_id: UUID, workspace_id: UUID, role: Role | None) -> Role | None:
    """The role `user_id` may use on `workspace_id` in this request."""
    scope = _current.get()
    if role is None or scope is None or scope.user_id != user_id:
        return role
    if scope.workspaces is not None and workspace_id not in scope.workspaces:
        return None
    if scope.read_only and ROLE_ACTIONS[role] > ROLE_ACTIONS["viewer"]:
        return "viewer"
    return role
