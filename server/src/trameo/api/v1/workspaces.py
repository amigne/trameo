"""Workspaces, their members and the projection of their tree.

The tree itself is read and changed through sync, in the workspace's root Yjs document
(`root_doc_id`). The pages returned here are a read-only copy of it.
"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, status
from pydantic import BaseModel, Field

from trameo.access import Action, LastOwner, Role, allows
from trameo.api.bootstrap import Services, create_workspace, delete_workspace
from trameo.api.errors import ApiError
from trameo.api.security import CurrentUser, RateLimiter, ServicesDep
from trameo.core.page_width import DEFAULT_PAGE_WIDTH, PageWidth
from trameo.identity import SessionUser
from trameo.workspaces import InvalidWorkspaceName, WorkspaceInfo

router = APIRouter(prefix="/workspaces", tags=["workspaces"])

# Attempts to add a member, per account (#159): enough for filling a workspace, not for
# testing which addresses have an account.
member_limiter = RateLimiter(limit=20, window=10 * 60)


class WorkspaceOut(BaseModel):
    id: UUID
    name: str
    root_doc_id: str
    personal: bool
    role: Role
    home_page_id: UUID | None = Field(
        default=None, description="The page Home opens (#99); None: the first page."
    )
    default_page_width: PageWidth = Field(
        default=DEFAULT_PAGE_WIDTH, description="Width given to the new pages (#1039)."
    )

    @classmethod
    def of(cls, workspace: WorkspaceInfo, role: Role) -> WorkspaceOut:
        return cls(
            id=workspace.id,
            name=workspace.name,
            root_doc_id=workspace.root_doc_id,
            personal=workspace.personal,
            role=role,
            home_page_id=workspace.home_page_id,
            default_page_width=workspace.default_page_width,
        )


class HomeIn(BaseModel):
    page_id: UUID | None = Field(description="None: Home opens the first page again.")


class PageWidthIn(BaseModel):
    width: PageWidth


class WorkspaceIn(BaseModel):
    name: str = Field(max_length=200)


class MemberOut(BaseModel):
    user_id: UUID
    name: str
    email: str
    role: Role
    manages_automations: bool = Field(
        default=False,
        description='Granted "Manage automations" (#211): an editor who manages their own '
        "automations of the workspace. Owners manage them all without it.",
    )


class AutomationsGrantIn(BaseModel):
    granted: bool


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


class GraphNodeOut(BaseModel):
    """An item of the tree: a page, a database, a folder… (`kind`)."""

    id: UUID
    title: str
    icon: str | None
    kind: str
    parent_id: UUID | None
    tags: list[UUID]
    """Ids of its tags (`listTags`)."""


class GraphEdgeOut(BaseModel):
    """A link from `source` to `target`: by its content, or by a relation property."""

    source: UUID
    target: UUID
    kind: Literal["content", "relation"]


class WorkspaceGraphOut(BaseModel):
    nodes: list[GraphNodeOut]
    edges: list[GraphEdgeOut]
    truncated: bool = Field(
        default=False, description="Too many items: only the 2000 most linked are given."
    )


class TagOut(BaseModel):
    id: UUID
    name: str
    color: str
    pages: int


async def require(
    services: Services,
    user: SessionUser,
    workspace_id: UUID,
    action: Action,
    *,
    missing: ApiError | None = None,
    denied: ApiError | None = None,
) -> tuple[WorkspaceInfo, Role]:
    """The workspace and the user's role. A non-member gets `missing` (404 by default): the
    existence of a workspace one has no access to is not revealed. A member whose role does
    not allow the action gets `denied` (403 `role_forbidden` by default)."""
    role = await services.access.workspace_role(user.user.id, workspace_id)
    workspace = await services.workspaces.get(workspace_id) if role is not None else None
    if workspace is None or role is None:
        raise missing or ApiError(
            status.HTTP_404_NOT_FOUND, "workspace_not_found", "Workspace not found"
        )
    if not allows(role, action):
        raise denied or ApiError(
            status.HTTP_403_FORBIDDEN, "role_forbidden", "Action reserved for another role"
        )
    return workspace, role


@router.get("", operation_id="listWorkspaces")
async def list_workspaces(services: ServicesDep, user: CurrentUser) -> list[WorkspaceOut]:
    """The user's workspaces: their personal workspace first, then the shared ones."""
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
        raise ApiError.of(status.HTTP_400_BAD_REQUEST, exc) from exc
    return WorkspaceOut.of(workspace, "owner")


@router.patch("/{workspace_id}", operation_id="renameWorkspace")
async def rename(
    workspace_id: UUID, body: WorkspaceIn, services: ServicesDep, user: CurrentUser
) -> WorkspaceOut:
    _, role = await require(services, user, workspace_id, "manage")
    try:
        workspace = await services.workspaces.rename(workspace_id, body.name)
    except InvalidWorkspaceName as exc:
        raise ApiError.of(status.HTTP_400_BAD_REQUEST, exc) from exc
    if workspace is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "Workspace not found")
    return WorkspaceOut.of(workspace, role)


@router.delete("/{workspace_id}", operation_id="deleteWorkspace", status_code=204)
async def delete(workspace_id: UUID, services: ServicesDep, user: CurrentUser) -> None:
    """Deletes a shared workspace (owners): every member loses access at once. An
    administrator may restore it until it is erased for good (#42)."""
    workspace, _ = await require(services, user, workspace_id, "manage")
    if workspace.personal:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "personal_not_deleted",
            "A personal workspace cannot be deleted",
        )
    if not await delete_workspace(services, workspace, user.user):
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "Workspace not found")


@router.get("/{workspace_id}/members", operation_id="listMembers")
async def list_members(
    workspace_id: UUID, services: ServicesDep, user: CurrentUser
) -> list[MemberOut]:
    await require(services, user, workspace_id, "read")
    members = await services.access.members(workspace_id)
    users = await services.identity.users_by_ids([m.user_id for m in members])
    managers = await services.automations.managers(workspace_id)
    return [
        MemberOut(
            user_id=m.user_id,
            name=users[m.user_id].name,
            email=users[m.user_id].email,
            role=m.role,
            manages_automations=m.role == "editor" and m.user_id in managers,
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
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "personal_not_shared",
            "A personal workspace cannot be shared",
        )
    # Each attempt tells whether an address has an account: limited per account, whatever
    # the workspace and the answer (#159).
    key = f"user:{user.user.id}"
    if member_limiter.blocked(key):
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "too_many_attempts_wait",
            "Too many attempts, try again in a few minutes",
            headers={"Retry-After": str(member_limiter.retry_after(key))},
        )
    member_limiter.hit(key)
    member = await services.identity.find_by_email(body.email)
    if member is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "no_account_with_email",
            "No account with this address: ask the administrator for an invitation",
        )
    if await services.access.workspace_role(member.id, workspace_id) is not None:
        raise ApiError(
            status.HTTP_409_CONFLICT, "already_member", "Already a member of this workspace"
        )
    try:
        await services.access.grant(workspace_id, member.id, body.role)
    except LastOwner as exc:  # added and made the only owner meanwhile
        raise ApiError.of(status.HTTP_409_CONFLICT, exc) from exc
    services.revoke_user(member.id)
    return MemberOut(user_id=member.id, name=member.name, email=member.email, role=body.role)


@router.put(
    "/{workspace_id}/home",
    operation_id="setWorkspaceHome",
    responses={
        403: {"description": "only the workspace's owners choose it"},
        422: {"description": "not a page, folder or database of the workspace"},
    },
)
async def set_home(
    workspace_id: UUID, body: HomeIn, services: ServicesDep, user: CurrentUser
) -> WorkspaceOut:
    """Chooses the page Home opens in a workspace (#99), or clears it (owners)."""
    _, role = await require(services, user, workspace_id, "manage")
    if body.page_id is not None:
        page = await services.documents.get_page(body.page_id)
        if (
            page is None
            or page.workspace_id != workspace_id
            or page.kind not in ("page", "folder", "database")
            or page.in_trash
        ):
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "home_not_a_page",
                "Choose a page of this workspace",
            )
    workspace = await services.workspaces.set_home(workspace_id, body.page_id)
    if workspace is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "Workspace not found")
    return WorkspaceOut.of(workspace, role)


@router.put(
    "/{workspace_id}/page-width",
    operation_id="setWorkspacePageWidth",
    responses={403: {"description": "only the workspace's owners choose it"}},
)
async def set_page_width(
    workspace_id: UUID, body: PageWidthIn, services: ServicesDep, user: CurrentUser
) -> WorkspaceOut:
    """Chooses the width of the pages created from now on in a workspace (#1039, owners).
    Those that exist keep theirs."""
    _, role = await require(services, user, workspace_id, "manage")
    workspace = await services.workspaces.set_page_width(workspace_id, body.width)
    if workspace is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "Workspace not found")
    return WorkspaceOut.of(workspace, role)


@router.patch("/{workspace_id}/members/{user_id}", operation_id="changeMemberRole")
async def change_role(
    workspace_id: UUID, user_id: UUID, body: RoleIn, services: ServicesDep, user: CurrentUser
) -> MemberOut:
    workspace, _ = await require(services, user, workspace_id, "manage")
    if await services.access.workspace_role(user_id, workspace_id) is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "member_not_found", "Member not found")
    if workspace.personal_owner_id == user_id and body.role != "owner":
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "personal_owner",
            "You remain the owner of your personal workspace",
        )
    try:
        await services.access.grant(workspace_id, user_id, body.role)
    except LastOwner as exc:
        raise ApiError.of(status.HTTP_409_CONFLICT, exc) from exc
    services.revoke_user(user_id)
    # "Manage automations" is for editors (#211): another role drops it.
    if body.role != "editor":
        await services.automations.set_manager(workspace_id, user_id, False)
    # Their automations need an author who manages the workspace (ADR 0044).
    await services.automations.suspend_authors_who_left(workspace_id, user_id)
    member = (await services.identity.users_by_ids([user_id]))[user_id]
    managers = await services.automations.managers(workspace_id)
    return MemberOut(
        user_id=user_id,
        name=member.name,
        email=member.email,
        role=body.role,
        manages_automations=body.role == "editor" and user_id in managers,
    )


@router.put(
    "/{workspace_id}/members/{user_id}/automations",
    operation_id="setMemberAutomations",
    responses={
        403: {"description": "only the workspace's owners grant it"},
        404: {"description": "not a member"},
        422: {"description": "the member is not an editor"},
    },
)
async def set_member_automations(
    workspace_id: UUID,
    user_id: UUID,
    body: AutomationsGrantIn,
    services: ServicesDep,
    user: CurrentUser,
) -> MemberOut:
    """Grants or revokes "Manage automations" (#211, owners): an editor holding it creates
    and manages their own automations of the workspace. Revoked, their automations are
    suspended until someone who manages them becomes their author."""
    await require(services, user, workspace_id, "manage")
    role = await services.access.stored_role(user_id, workspace_id)
    if role is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "member_not_found", "Member not found")
    if body.granted and role != "editor":
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "automations_for_editors",
            "Only an editor can be allowed to manage automations",
        )
    await services.automations.set_manager(workspace_id, user_id, body.granted, user.user.id)
    member = (await services.identity.users_by_ids([user_id]))[user_id]
    return MemberOut(
        user_id=user_id,
        name=member.name,
        email=member.email,
        role=role,
        manages_automations=body.granted and role == "editor",
    )


@router.delete("/{workspace_id}/members/{user_id}", operation_id="removeMember", status_code=204)
async def remove_member(
    workspace_id: UUID, user_id: UUID, services: ServicesDep, user: CurrentUser
) -> None:
    """Removes a member (owner), or leaves the workspace (oneself)."""
    leaving = user_id == user.user.id
    workspace, _ = await require(services, user, workspace_id, "read" if leaving else "manage")
    if workspace.personal_owner_id == user_id:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "personal_not_left",
            "You cannot leave your personal workspace",
        )
    try:
        removed = await services.access.revoke(workspace_id, user_id)
    except LastOwner as exc:
        raise ApiError.of(status.HTTP_409_CONFLICT, exc) from exc
    if not removed:
        raise ApiError(status.HTTP_404_NOT_FOUND, "member_not_found", "Member not found")
    services.revoke_user(user_id)
    await services.automations.set_manager(workspace_id, user_id, False)
    await services.automations.suspend_authors_who_left(workspace_id, user_id)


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
    """Tags of the workspace, with the number of pages outside the trash that carry them."""
    await require(services, user, workspace_id, "read")
    return [
        TagOut(id=t.id, name=t.name, color=t.color, pages=t.pages)
        for t in await services.documents.list_tags(workspace_id)
    ]


@router.get("/{workspace_id}/graph", operation_id="workspaceGraph")
async def workspace_graph(
    workspace_id: UUID, services: ServicesDep, user: CurrentUser
) -> WorkspaceGraphOut:
    """The graph of a workspace (#105): its pages and folders outside the trash, linked or
    not (templates and synced contents left out), and the links between them, once per
    pair and kind, links of a page to itself left out. Read from projections of the
    documents: a change of the last seconds may be missing for a moment."""
    await require(services, user, workspace_id, "read")
    graph = await services.links.graph(workspace_id)
    return WorkspaceGraphOut(
        nodes=[
            GraphNodeOut(
                id=n.page_id,
                title=n.title,
                icon=n.icon,
                kind=n.kind,
                parent_id=n.parent_id,
                tags=n.tag_ids,
            )
            for n in graph.nodes
        ],
        edges=[
            GraphEdgeOut(source=e.source_id, target=e.target_id, kind=e.kind) for e in graph.edges
        ],
        truncated=graph.truncated,
    )
