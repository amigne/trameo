"""Deleting one's own account (#43), from "My account".

The password confirms it. Shared workspaces of which the account is the only owner must
first be handed over or deleted, and the last administrator of the instance cannot leave.
The personal workspace is deleted like a shared one (#42): an administrator may still
restore it until it is erased for good. The account leaves its other workspaces.
"""

from typing import Annotated

from fastapi import APIRouter, Body, Request, Response, status
from pydantic import BaseModel, Field

from trameo.access import LastOwner
from trameo.api.bootstrap import Services, delete_workspace
from trameo.api.errors import ApiError
from trameo.api.security import (
    CurrentUser,
    ServicesDep,
    SessionOnlyUser,
    clear_session_cookie,
)
from trameo.api.v1.auth import login_limiter
from trameo.api.v1.users import WorkspaceName, deletion_preview
from trameo.identity import IdentityError, SessionUser

router = APIRouter(prefix="/me", tags=["auth"])


class OwnDeletionPreview(BaseModel):
    """What deleting one's own account does, and what still prevents it."""

    # Deleted with the account.
    personal_workspace: WorkspaceName | None
    # Shared workspaces it leaves; they keep their other owners.
    left: list[WorkspaceName]
    # Shared workspaces it alone owns: to hand over or delete first.
    owned: list[WorkspaceName]
    # The only administrator of the instance cannot delete their account.
    last_admin: bool


class OwnDeletionIn(BaseModel):
    password: str = Field(max_length=1024)


async def _own_preview(services: Services, user: SessionUser) -> OwnDeletionPreview:
    preview = await deletion_preview(services, user.user)
    return OwnDeletionPreview(
        personal_workspace=preview.personal_workspace,
        left=preview.left,
        owned=preview.handed_over,
        last_admin=user.user.is_admin and await services.identity.is_last_admin(user.user.id),
    )


@router.get("/deletion", operation_id="previewOwnDeletion")
async def preview_own_deletion(services: ServicesDep, user: CurrentUser) -> OwnDeletionPreview:
    return await _own_preview(services, user)


@router.delete("", operation_id="deleteOwnAccount", status_code=204)
async def delete_own_account(
    body: Annotated[OwnDeletionIn, Body()],
    request: Request,
    response: Response,
    services: ServicesDep,
    user: SessionOnlyUser,
) -> None:
    account = user.user
    tried = login_limiter.attempt(f"password:{account.id}")
    if tried is None:
        raise ApiError(status.HTTP_429_TOO_MANY_REQUESTS, "too_many_attempts", "Too many attempts")
    try:
        right = await services.identity.check_password(account.id, body.password)
    except BaseException:
        tried.cancel()
        raise
    if not right:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "wrong_password", "Current password is incorrect"
        )
    tried.cancel()
    preview = await _own_preview(services, user)
    if preview.last_admin:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "last_admin",
            "The instance must keep at least one administrator",
        )
    if preview.owned:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "owned_workspaces",
            "Hand over or delete the shared workspaces you alone own first",
            {"workspaces": ", ".join(w.name for w in preview.owned)},
        )
    try:
        for workspace in preview.left:
            await services.access.revoke(workspace.id, account.id)
    except LastOwner as exc:  # an owner left in the meantime
        raise ApiError.of(status.HTTP_409_CONFLICT, exc) from exc
    if preview.personal_workspace is not None:
        personal = await services.workspaces.get(preview.personal_workspace.id)
        if personal is not None:
            # Shared first: only a shared workspace is deleted, and restored to an
            # administrator once its account is gone.
            await services.workspaces.make_shared(personal.id)
            await delete_workspace(services, personal, account)
    try:
        await services.identity.delete_user(account.id)
    except IdentityError as exc:
        raise ApiError.of(status.HTTP_409_CONFLICT, exc) from exc
    services.revoke_user(account.id)
    clear_session_cookie(request, response)
