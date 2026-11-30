"""Espaces de travail, leurs membres et la projection de leur arborescence.

L'arborescence elle-même se lit et se modifie par la synchro, dans le document Yjs
racine de l'espace (`root_doc_id`). Les pages renvoyées ici en sont une copie en lecture.
"""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from trameo.access import Action, LastOwner, Role, allows
from trameo.api.bootstrap import Services, create_workspace
from trameo.api.security import CurrentUser, ServicesDep
from trameo.workspaces import InvalidWorkspaceName, WorkspaceInfo

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


class WorkspaceOut(BaseModel):
    id: UUID
    name: str
    root_doc_id: str
    personal: bool
    role: Role

    @classmethod
    def of(cls, workspace: WorkspaceInfo, role: Role) -> WorkspaceOut:
        return cls(
            id=workspace.id,
            name=workspace.name,
            root_doc_id=workspace.root_doc_id,
            personal=workspace.personal,
            role=role,
        )


class WorkspaceIn(BaseModel):
    name: str = Field(max_length=200)


class MemberOut(BaseModel):
    user_id: UUID
    name: str
    email: str
    role: Role


class MemberIn(BaseModel):
    email: str = Field(max_length=320)
    role: Role


class RoleIn(BaseModel):
    role: Role


class PageOut(BaseModel):
    id: UUID
    kind: str
    parent_id: UUID | None
    position: str
    title: str
    icon: str | None
    trashed_at: datetime | None
    tag_ids: list[UUID]


class TagOut(BaseModel):
    id: UUID
    name: str
    color: str
    pages: int


NOT_FOUND = "espace introuvable"


async def require(
    services: Services, user: CurrentUser, workspace_id: UUID, action: Action
) -> tuple[WorkspaceInfo, Role]:
    """L'espace et le rôle de l'utilisateur. 404 pour un non-membre : on ne révèle pas
    l'existence d'un espace auquel on n'a pas accès."""
    role = await services.access.workspace_role(user.user.id, workspace_id)
    workspace = await services.workspaces.get(workspace_id) if role is not None else None
    if workspace is None or role is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=NOT_FOUND)
    if not allows(role, action):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="action réservée à un autre rôle")
    return workspace, role


@router.get("", operation_id="listWorkspaces")
async def list_workspaces(services: ServicesDep, user: CurrentUser) -> list[WorkspaceOut]:
    """Les espaces de l'utilisateur : son espace personnel d'abord, puis les partagés."""
    memberships = await services.access.memberships_of(user.user.id)
    found = await services.workspaces.get_many([m.workspace_id for m in memberships])
    out = [
        WorkspaceOut.of(found[m.workspace_id], m.role)
        for m in memberships
        if m.workspace_id in found
    ]
    out.sort(key=lambda w: not (w.personal and found[w.id].personal_owner_id == user.user.id))
    return out


@router.post("", operation_id="createWorkspace", status_code=201)
async def create(body: WorkspaceIn, services: ServicesDep, user: CurrentUser) -> WorkspaceOut:
    try:
        workspace = await create_workspace(services, body.name, user.user, personal=False)
    except InvalidWorkspaceName as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return WorkspaceOut.of(workspace, "owner")


@router.patch("/{workspace_id}", operation_id="renameWorkspace")
async def rename(
    workspace_id: UUID, body: WorkspaceIn, services: ServicesDep, user: CurrentUser
) -> WorkspaceOut:
    _, role = await require(services, user, workspace_id, "manage")
    try:
        workspace = await services.workspaces.rename(workspace_id, body.name)
    except InvalidWorkspaceName as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    if workspace is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=NOT_FOUND)
    return WorkspaceOut.of(workspace, role)


@router.get("/{workspace_id}/members", operation_id="listMembers")
async def list_members(
    workspace_id: UUID, services: ServicesDep, user: CurrentUser
) -> list[MemberOut]:
    await require(services, user, workspace_id, "read")
    members = await services.access.members(workspace_id)
    users = await services.identity.users_by_ids([m.user_id for m in members])
    return [
        MemberOut(
            user_id=m.user_id, name=users[m.user_id].name, email=users[m.user_id].email, role=m.role
        )
        for m in members
        if m.user_id in users
    ]


@router.post("/{workspace_id}/members", operation_id="addMember", status_code=201)
async def add_member(
    workspace_id: UUID, body: MemberIn, services: ServicesDep, user: CurrentUser
) -> MemberOut:
    workspace, _ = await require(services, user, workspace_id, "manage")
    if workspace.personal:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail="un espace personnel ne se partage pas"
        )
    member = await services.identity.find_by_email(body.email)
    if member is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail="aucun compte avec cette adresse : demandez une invitation à l'administrateur",
        )
    if await services.access.workspace_role(member.id, workspace_id) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="déjà membre de cet espace")
    await services.access.grant(workspace_id, member.id, body.role)
    services.revoke_user(member.id)
    return MemberOut(user_id=member.id, name=member.name, email=member.email, role=body.role)


@router.patch("/{workspace_id}/members/{user_id}", operation_id="changeMemberRole")
async def change_role(
    workspace_id: UUID, user_id: UUID, body: RoleIn, services: ServicesDep, user: CurrentUser
) -> MemberOut:
    workspace, _ = await require(services, user, workspace_id, "manage")
    if await services.access.workspace_role(user_id, workspace_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="membre introuvable")
    if workspace.personal_owner_id == user_id and body.role != "owner":
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail="on reste propriétaire de son espace personnel"
        )
    try:
        await services.access.grant(workspace_id, user_id, body.role)
    except LastOwner as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    services.revoke_user(user_id)
    member = (await services.identity.users_by_ids([user_id]))[user_id]
    return MemberOut(user_id=user_id, name=member.name, email=member.email, role=body.role)


@router.delete("/{workspace_id}/members/{user_id}", operation_id="removeMember", status_code=204)
async def remove_member(
    workspace_id: UUID, user_id: UUID, services: ServicesDep, user: CurrentUser
) -> None:
    """Retire un membre (propriétaire), ou quitte l'espace (soi-même)."""
    leaving = user_id == user.user.id
    workspace, _ = await require(services, user, workspace_id, "read" if leaving else "manage")
    if workspace.personal_owner_id == user_id:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail="on ne quitte pas son espace personnel"
        )
    try:
        removed = await services.access.revoke(workspace_id, user_id)
    except LastOwner as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if not removed:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="membre introuvable")
    services.revoke_user(user_id)


@router.get("/{workspace_id}/pages", operation_id="listPages")
async def list_pages(workspace_id: UUID, services: ServicesDep, user: CurrentUser) -> list[PageOut]:
    await require(services, user, workspace_id, "read")
    pages = await services.documents.list_pages(workspace_id)
    tags = await services.documents.page_tags(workspace_id)
    return [
        PageOut(
            id=p.id,
            kind=p.kind,
            parent_id=p.parent_id,
            position=p.position,
            title=p.title,
            icon=p.icon,
            trashed_at=p.trashed_at,
            tag_ids=sorted(tags.get(p.id, []), key=str),
        )
        for p in pages
    ]


@router.get("/{workspace_id}/tags", operation_id="listTags")
async def list_tags(workspace_id: UUID, services: ServicesDep, user: CurrentUser) -> list[TagOut]:
    """Tags de l'espace, avec le nombre de pages hors corbeille qui les portent."""
    await require(services, user, workspace_id, "read")
    return [
        TagOut(id=t.id, name=t.name, color=t.color, pages=t.pages)
        for t in await services.documents.list_tags(workspace_id)
    ]
