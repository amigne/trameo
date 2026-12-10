"""Roles capped by the personal access token of the current request (ADR 0037).

A token never grants more than its owner's rights: while a request runs with a token, the
roles read for its owner are capped here. `read` tokens hold at most `viewer`, and a token
limited to some workspaces sees no role at all elsewhere.
"""

from uuid import UUID

from trameo.access.policy import ROLE_ACTIONS, Role
from trameo.core.token_scope import current_token_scope


def cap_role(user_id: UUID, workspace_id: UUID, role: Role | None) -> Role | None:
    """The role `user_id` may use on `workspace_id` in this request."""
    scope = current_token_scope()
    if role is None or scope is None or scope.user_id != user_id:
        return role
    if scope.workspaces is not None and workspace_id not in scope.workspaces:
        return None
    if scope.read_only and ROLE_ACTIONS[role] > ROLE_ACTIONS["viewer"]:
        return "viewer"
    return role
