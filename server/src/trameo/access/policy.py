"""Roles and actions.

A role is a set of actions, defined here and nowhere else. The rest of the code never
tests a role directly: it asks whether an action is allowed (`allows`).
"""

from typing import Final, Literal, TypeGuard, get_args

Role = Literal["owner", "editor", "commenter", "viewer"]
Action = Literal["read", "comment", "write", "manage"]

ROLES: Final[tuple[Role, ...]] = get_args(Role)

ROLE_ACTIONS: Final[dict[Role, frozenset[Action]]] = {
    "owner": frozenset({"read", "comment", "write", "manage"}),
    "editor": frozenset({"read", "comment", "write"}),
    "commenter": frozenset({"read", "comment"}),
    "viewer": frozenset({"read"}),
}


def is_role(value: str) -> TypeGuard[Role]:
    return value in ROLE_ACTIONS


def allows(role: Role | None, action: Action) -> bool:
    return role is not None and action in ROLE_ACTIONS[role]
