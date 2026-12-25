"""Moving or copying pages to another workspace (#414, ADR 0052)."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, status
from pydantic import BaseModel, Field

from trameo.api.errors import ApiError
from trameo.api.page_transfer import TransferError, transfer
from trameo.api.security import CurrentUser, ServicesDep
from trameo.api.v1.workspaces import require

router = APIRouter(tags=["pages"])


class TransferIn(BaseModel):
    page_ids: list[UUID] = Field(min_length=1, max_length=500)
    destination_workspace_id: UUID
    parent_id: UUID | None = Field(
        default=None, description="A page or folder of the destination; none: its root."
    )
    mode: Literal["move", "copy"] = "move"


class TransferOut(BaseModel):
    workspace_id: UUID
    ids: dict[UUID, UUID] = Field(description="Each chosen page → its copy.")


@router.post(
    "/workspaces/{workspace_id}/transfers",
    operation_id="transferPages",
    responses={
        403: {"description": "the role does not allow it, in one of the workspaces"},
        404: {"description": "unknown workspace"},
        422: {"description": "unknown page or destination, page in the trash, too many pages"},
    },
)
async def transfer_pages(
    workspace_id: UUID, body: TransferIn, services: ServicesDep, user: CurrentUser
) -> TransferOut:
    """Moves pages (with their subpages) to another workspace, or copies them there. A
    move needs the right to delete the pages in their workspace; both need the right to
    write in the destination."""

    async def allowed() -> None:
        account = await services.identity.get_user(user.user.id)
        revoked = user.token and await services.tokens.resolve_digest(user.session) is None
        if account is None or account.disabled or revoked:
            raise ApiError(status.HTTP_401_UNAUTHORIZED, "login_required", "Sign-in required")
        await require(services, user, workspace_id, "write" if body.mode == "move" else "read")
        await require(services, user, body.destination_workspace_id, "write")

    await allowed()
    try:
        outcome = await transfer(
            services,
            user,
            workspace_id,
            body.page_ids,
            body.destination_workspace_id,
            body.parent_id,
            body.mode,
            allowed,
        )
    except TransferError as exc:
        raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, exc.code, str(exc)) from exc
    return TransferOut(workspace_id=outcome.workspace_id, ids=outcome.ids)
