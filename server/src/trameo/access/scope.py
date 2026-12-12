"""Roles capped by the personal access token of the current request (ADR 0037).

A token never grants more than its owner's rights: while a request runs with a token, the
roles read for its owner are capped here. `read` tokens hold at most `viewer`, and a token
limited to some workspaces sees no role at all elsewhere.
"""

from enum import Enum
from typing import Final, Literal
from uuid import UUID

from trameo.access.policy import ROLE_ACTIONS, Role
from trameo.core.token_scope import TokenScope, current_token_scope


class _Current(Enum):
    RUNNING = "running"


# The token of the running request or connection (its context variable).
CURRENT: Final = _Current.RUNNING
# A token that caps roles: a given one, none (`None`), or the running task's (`CURRENT`).
type ScopeArg = TokenScope | Literal[_Current.RUNNING] | None


def cap_role(
    user_id: UUID,
    workspace_id: UUID,
    role: Role | None,
    scope: ScopeArg = CURRENT,
) -> Role | None:
    """The role `user_id` may use on `workspace_id`: capped by `scope`, the token of the
    request that asks, by default the one of the running task. A decision taken for a
    connection from another task (sync, #287) passes the connection's own token."""
    if scope is CURRENT:
        scope = current_token_scope()
    if role is None or scope is None or scope.user_id != user_id:
        return role
    if scope.workspaces is not None and workspace_id not in scope.workspaces:
        return None
    if scope.read_only and ROLE_ACTIONS[role] > ROLE_ACTIONS["viewer"]:
        return "viewer"
    return role
