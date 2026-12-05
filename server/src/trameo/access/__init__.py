"""Roles, per-resource ACLs and inheritance; the "does this role allow this action?" check."""

from trameo.access.policy import ROLES, Action, Role, allows, is_role
from trameo.access.service import AccessService, LastOwner, Membership

__all__ = [
    "ROLES",
    "AccessService",
    "Action",
    "LastOwner",
    "Membership",
    "Role",
    "allows",
    "is_role",
]
