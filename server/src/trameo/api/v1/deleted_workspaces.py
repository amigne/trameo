"""Deleted workspaces (#42), for administrators only.

An owner deletes a shared workspace from its settings; its members lose access at once.
Until it is erased for good, after `workspaces_grace_days`, an administrator can give it
back to its members from here.
"""

from datetime import datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, status
from pydantic import BaseModel

from trameo.api.bootstrap import restore_workspace
from trameo.api.errors import ApiError
from trameo.api.security import CurrentAdmin, ServicesDep

router = APIRouter(prefix="/deleted-workspaces", tags=["admin"])


class Person(BaseModel):
    name: str
    email: str


class DeletedWorkspaceOut(BaseModel):
    id: UUID
    name: str
    deleted_at: datetime
    # Who deleted it, if the account still exists.
    deleted_by: Person | None
    # When it will be erased for good.
    erased_at: datetime


@router.get("", operation_id="listDeletedWorkspaces")
async def list_deleted(services: ServicesDep, admin: CurrentAdmin) -> list[DeletedWorkspaceOut]:
    del admin
    grace = timedelta(days=services.settings.workspaces_grace_days)
    deleted = await services.workspaces.deleted()
    people = await services.identity.users_by_ids(
        [w.deleted_by for w in deleted if w.deleted_by is not None]
    )
    out = []
    for workspace in deleted:
        by = people.get(workspace.deleted_by) if workspace.deleted_by else None
        out.append(
            DeletedWorkspaceOut(
                id=workspace.id,
                name=workspace.name,
                deleted_at=workspace.deleted_at,
                deleted_by=None if by is None else Person(name=by.name, email=by.email),
                erased_at=workspace.deleted_at + grace,
            )
        )
    return out


@router.post("/{workspace_id}/restore", operation_id="restoreWorkspace", status_code=204)
async def restore(workspace_id: UUID, services: ServicesDep, admin: CurrentAdmin) -> None:
    if await restore_workspace(services, workspace_id, admin.user) is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "deleted_workspace_not_found",
            "Deleted workspace not found",
        )
