"""Administration of the accounts of the instance (#39), for administrators only.

An administrator can make or remove administrators, disable or re-enable an account,
give it a temporary password and delete it. The instance always keeps an active
administrator, and nobody disables or deletes their own account from here.

Deleting an account loses no content: its personal workspace becomes a shared workspace
owned by the administrator who deletes it, and so do the shared workspaces of which it was
the only owner. It leaves the other workspaces.
"""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, status
from pydantic import BaseModel

from trameo.api.bootstrap import Services
from trameo.api.errors import ApiError
from trameo.api.security import CurrentAdmin, ServicesDep
from trameo.api.v1.auth import UserOut
from trameo.identity import IdentityError, SessionUser, UserInfo

router = APIRouter(prefix="/users", tags=["admin"])


class AccountOut(UserOut):
    disabled: bool
    created_at: datetime | None
    # Bytes of the attached files the account added, in every workspace (#290).
    storage_bytes: int = 0
    # The storage quota of each account in bytes; null: no limit (#290).
    storage_quota_bytes: int | None = None

    @classmethod
    def of_account(cls, user: UserInfo, storage: int = 0, quota: int | None = None) -> AccountOut:
        return cls(
            **UserOut.of(user).model_dump(),
            disabled=user.disabled,
            created_at=user.created_at,
            storage_bytes=storage,
            storage_quota_bytes=quota,
        )


async def _accounts_out(services: Services, users: list[UserInfo]) -> list[AccountOut]:
    used = await services.files.used_by([user.id for user in users])
    quota = services.settings.storage_quota_bytes
    return [AccountOut.of_account(user, used[user.id], quota) for user in users]


class AccountIn(BaseModel):
    """Fields to change; the others keep their value."""

    is_admin: bool | None = None
    disabled: bool | None = None


class TemporaryPassword(BaseModel):
    # Shown only once: the database only keeps its digest.
    password: str


class WorkspaceName(BaseModel):
    id: UUID
    name: str


class DeletionPreview(BaseModel):
    """What deleting the account does to its workspaces."""

    # Its personal workspace, which becomes a shared workspace owned by the administrator.
    personal_workspace: WorkspaceName | None
    # Shared workspaces it alone owns: the administrator becomes their owner.
    handed_over: list[WorkspaceName]
    # Shared workspaces it leaves; they keep their other owners.
    left: list[WorkspaceName]


def _not_found() -> ApiError:
    return ApiError(status.HTTP_404_NOT_FOUND, "account_not_found", "Account not found")


def _not_self(admin: SessionUser, user_id: UUID) -> None:
    if admin.user.id == user_id:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "own_account",
            "You cannot do this to your own account",
        )


async def _account(services: Services, user_id: UUID) -> UserInfo:
    user = await services.identity.get_user(user_id)
    if user is None:
        raise _not_found()
    return user


async def deletion_preview(services: Services, user: UserInfo) -> DeletionPreview:
    """How the account's workspaces stand: also used when one deletes their own (#43)."""
    memberships = await services.access.memberships_of(user.id)
    found = await services.workspaces.get_many([m.workspace_id for m in memberships])
    owners_of = await services.access.owners_of(list(found))
    accounts = await services.identity.users_by_ids(list(set().union(*owners_of.values())))
    personal: WorkspaceName | None = None
    handed_over: list[WorkspaceName] = []
    left: list[WorkspaceName] = []
    for membership in memberships:
        workspace = found.get(membership.workspace_id)
        if workspace is None:
            continue
        item = WorkspaceName(id=workspace.id, name=workspace.name)
        if workspace.personal_owner_id == user.id:
            personal = item
            continue
        owners = owners_of.get(workspace.id, set())
        # A disabled owner cannot take it over (#900).
        others = [i for i in owners - {user.id} if i in accounts and not accounts[i].disabled]
        (handed_over if user.id in owners and not others else left).append(item)
    return DeletionPreview(personal_workspace=personal, handed_over=handed_over, left=left)


@router.get("", operation_id="listUsers")
async def list_users(services: ServicesDep, admin: CurrentAdmin) -> list[AccountOut]:
    del admin
    return await _accounts_out(services, await services.identity.list_users())


@router.patch("/{user_id}", operation_id="updateUser")
async def update_user(
    user_id: UUID, body: AccountIn, services: ServicesDep, admin: CurrentAdmin
) -> AccountOut:
    """Makes or removes an administrator; disables (signs out) or re-enables an account."""
    user = await _account(services, user_id)
    if body.disabled is not None and body.disabled != user.disabled:
        _not_self(admin, user_id)
    try:
        if body.is_admin is not None and body.is_admin != user.is_admin:
            user = await services.identity.set_admin(user_id, body.is_admin) or user
        if body.disabled is not None and body.disabled != user.disabled:
            user = await services.identity.set_disabled(user_id, body.disabled) or user
            if body.disabled:
                services.revoke_user(user_id)
    except IdentityError as exc:
        raise ApiError.of(status.HTTP_409_CONFLICT, exc) from exc
    [out] = await _accounts_out(services, [user])
    return out


@router.post("/{user_id}/password", operation_id="resetUserPassword")
async def reset_user_password(
    user_id: UUID, services: ServicesDep, admin: CurrentAdmin
) -> TemporaryPassword:
    """A temporary password, to give to the person; the account is signed out."""
    _not_self(admin, user_id)
    password = await services.identity.issue_temporary_password(user_id)
    if password is None:
        raise _not_found()
    services.revoke_user(user_id)
    return TemporaryPassword(password=password)


@router.get("/{user_id}/deletion", operation_id="previewUserDeletion")
async def preview_user_deletion(
    user_id: UUID, services: ServicesDep, admin: CurrentAdmin
) -> DeletionPreview:
    del admin
    return await deletion_preview(services, await _account(services, user_id))


@router.delete("/{user_id}", operation_id="deleteUser", status_code=204)
async def delete_user(user_id: UUID, services: ServicesDep, admin: CurrentAdmin) -> None:
    _not_self(admin, user_id)
    user = await _account(services, user_id)
    preview = await deletion_preview(services, user)
    # Content is handed over before the account leaves: an interruption loses nothing.
    if preview.personal_workspace is not None:
        await services.workspaces.make_shared(preview.personal_workspace.id)
    for workspace in [
        *([preview.personal_workspace] if preview.personal_workspace else []),
        *preview.handed_over,
    ]:
        await services.access.grant(workspace.id, admin.user.id, "owner")
    for workspace in [
        *([preview.personal_workspace] if preview.personal_workspace else []),
        *preview.handed_over,
        *preview.left,
    ]:
        await services.access.revoke(workspace.id, user_id)
    try:
        await services.identity.delete_user(user_id)
    except IdentityError as exc:
        raise ApiError.of(status.HTTP_409_CONFLICT, exc) from exc
    services.revoke_user(user_id)
    services.revoke_user(admin.user.id)
