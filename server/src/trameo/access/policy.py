"""Rôles et actions.

Un rôle est un ensemble d'actions, défini ici et nulle part ailleurs. Le reste du code ne
teste jamais un rôle directement : il demande si une action est permise (`allows`).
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
