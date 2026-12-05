"""Invitations (account creation) and user administration.

Only an administrator invites: an invitation link creates an account, with its personal
workspace, and can make it join a shared workspace with a given role. A workspace owner
adds existing accounts directly (`/workspaces/{id}/members`).
"""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Request, Response, status
from pydantic import BaseModel, Field

from trameo.access import Role, is_role
from trameo.api.bootstrap import create_workspace, personal_name
from trameo.api.errors import ApiError
from trameo.api.security import (
    CurrentAdmin,
    RateLimiter,
    ServicesDep,
    client_ip,
    set_session_cookie,
)
from trameo.api.v1.auth import UserOut, bad_request
from trameo.identity import IdentityError, InvitationInfo, WeakPassword

router = APIRouter(tags=["invitations"])

# Tokens cannot be guessed: this limit only slows down attempts in series.
accept_limiter = RateLimiter(limit=20, window=15 * 60)


class InvitationIn(BaseModel):
    email: str | None = Field(default=None, max_length=320)
    workspace_id: UUID | None = None
    role: Role = "editor"


class InvitationOut(BaseModel):
    id: UUID
    email: str | None
    workspace_id: UUID | None
    workspace_name: str | None
    role: Role | None
    created_at: datetime
    expires_at: datetime


class InvitationCreated(InvitationOut):
    # Shown only once: the database only keeps its digest.
    token: str


class InvitationPreview(BaseModel):
    email: str | None
    workspace_name: str | None
    inviter_name: str
    expires_at: datetime


class AcceptIn(BaseModel):
    email: str | None = Field(default=None, max_length=320)
    name: str = Field(max_length=200)
    password: str = Field(max_length=1024)


async def _out(services: ServicesDep, invitation: InvitationInfo) -> InvitationOut:
    workspace = (
        await services.workspaces.get(invitation.workspace_id) if invitation.workspace_id else None
    )
    return InvitationOut(
        id=invitation.id,
        email=invitation.email,
        workspace_id=invitation.workspace_id,
        workspace_name=workspace.name if workspace else None,
        role=invitation.role,  # type: ignore[arg-type]
        created_at=invitation.created_at,
        expires_at=invitation.expires_at,
    )


@router.get("/users", operation_id="listUsers", tags=["admin"])
async def list_users(services: ServicesDep, admin: CurrentAdmin) -> list[UserOut]:
    del admin
    return [UserOut.of(user) for user in await services.identity.list_users()]


@router.get("/invitations", operation_id="listInvitations")
async def list_invitations(services: ServicesDep, admin: CurrentAdmin) -> list[InvitationOut]:
    del admin
    return [await _out(services, i) for i in await services.identity.list_invitations()]


@router.post("/invitations", operation_id="createInvitation", status_code=201)
async def create_invitation(
    body: InvitationIn, services: ServicesDep, admin: CurrentAdmin
) -> InvitationCreated:
    if body.workspace_id is not None:
        workspace = await services.workspaces.get(body.workspace_id)
        if workspace is None or workspace.personal:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "shared_workspace_not_found",
                "Shared workspace not found",
            )
    try:
        invitation, token = await services.identity.create_invitation(
            admin.user.id, email=body.email, workspace_id=body.workspace_id, role=body.role
        )
    except IdentityError as exc:
        raise bad_request(exc) from exc
    out = await _out(services, invitation)
    return InvitationCreated(**out.model_dump(), token=token)


@router.delete("/invitations/{invitation_id}", operation_id="revokeInvitation", status_code=204)
async def revoke_invitation(
    invitation_id: UUID, services: ServicesDep, admin: CurrentAdmin
) -> None:
    del admin
    if not await services.identity.revoke_invitation(invitation_id):
        raise ApiError(status.HTTP_404_NOT_FOUND, "invitation_not_found", "Invitation not found")


@router.get("/invitations/token/{token}", operation_id="previewInvitation")
async def preview_invitation(token: str, services: ServicesDep) -> InvitationPreview:
    invitation = await services.identity.get_invitation(token)
    if invitation is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "invitation_invalid", "Invalid or expired invitation"
        )
    inviter = await services.identity.get_user(invitation.created_by)
    workspace = (
        await services.workspaces.get(invitation.workspace_id) if invitation.workspace_id else None
    )
    return InvitationPreview(
        email=invitation.email,
        workspace_name=workspace.name if workspace else None,
        inviter_name=inviter.name if inviter else "Trameo",
        expires_at=invitation.expires_at,
    )


@router.post("/invitations/token/{token}/accept", operation_id="acceptInvitation", status_code=201)
async def accept_invitation(
    token: str, body: AcceptIn, request: Request, response: Response, services: ServicesDep
) -> UserOut:
    key = f"ip:{client_ip(request)}"
    if accept_limiter.blocked(key):
        raise ApiError(status.HTTP_429_TOO_MANY_REQUESTS, "too_many_attempts", "Too many attempts")
    try:
        user, invitation = await services.identity.accept_invitation(
            token, email=body.email, name=body.name, password=body.password
        )
    except (IdentityError, WeakPassword) as exc:
        accept_limiter.hit(key)
        raise bad_request(exc) from exc
    await create_workspace(services, personal_name(user), user, personal=True)
    role = invitation.role
    if (
        invitation.workspace_id is not None
        and role is not None
        and is_role(role)
        and await services.workspaces.get(invitation.workspace_id) is not None
    ):
        await services.access.grant(invitation.workspace_id, user.id, role)
    session = await services.identity.open_session(user.id, request.headers.get("user-agent"))
    set_session_cookie(request, response, session)
    return UserOut.of(user)
