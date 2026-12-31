"""Personal access tokens (#212, ADR 0037).

Each member manages their own tokens from a browser session (a token never manages
tokens); an administrator sees every token of the instance and can revoke any of them.
"""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Body, status
from pydantic import BaseModel, Field

from trameo.access import allows
from trameo.api.errors import ApiError
from trameo.api.security import CurrentAdmin, ServicesDep, SessionOnlyUser, login_required
from trameo.api.values import Moment
from trameo.identity import IdentityError
from trameo.identity.service import SessionEnded
from trameo.identity.tokens import MAX_TOKEN_NAME, OwnedToken, TokenInfo

router = APIRouter(tags=["tokens"])


class TokenOut(BaseModel):
    id: UUID
    name: str
    # The last characters of the token, to tell it apart ("trm_…abcd").
    last_chars: str
    # "save": only to the reading list (ADR 0060), given by its own consent page.
    access: Literal["read", "write", "save"]
    # None: every workspace of the owner.
    workspace_ids: list[UUID] | None
    created_at: datetime
    expires_at: datetime | None
    expired: bool
    last_used_at: datetime | None
    last_used_ip: str | None
    # Given to an application through OAuth (#498): renewed by it until `expires_at`.
    application: bool = False

    @classmethod
    def of(cls, token: TokenInfo) -> TokenOut:
        oauth = token.oauth_client_id is not None
        return cls(
            id=token.id,
            name=token.name,
            last_chars=token.last_chars,
            access=token.access,
            workspace_ids=list(token.workspace_ids) if token.workspace_ids is not None else None,
            created_at=token.created_at,
            expires_at=token.refresh_expires_at if oauth else token.expires_at,
            expired=token.expired,
            last_used_at=token.last_used_at,
            last_used_ip=token.last_used_ip,
            application=oauth,
        )


class NewTokenOut(TokenOut):
    # The token itself: shown once, never again.
    token: str


class OwnedTokenOut(TokenOut):
    owner_id: UUID
    owner_name: str
    owner_email: str

    @classmethod
    def of_owned(cls, owned: OwnedToken) -> OwnedTokenOut:
        return cls(
            **TokenOut.of(owned.token).model_dump(),
            owner_id=owned.token.user_id,
            owner_name=owned.owner_name,
            owner_email=owned.owner_email,
        )


class TokenIn(BaseModel):
    name: str = Field(max_length=MAX_TOKEN_NAME * 2)
    access: Literal["read", "write"]
    # None: every workspace, now and later. Otherwise at least one of one's workspaces.
    workspace_ids: list[UUID] | None = Field(default=None, max_length=500)
    # None: the token lasts until it is revoked.
    # With a time zone (#554): a naive date is refused (422).
    expires_at: Moment | None = None


@router.get("/me/tokens", operation_id="listOwnTokens")
async def list_tokens(services: ServicesDep, user: SessionOnlyUser) -> list[TokenOut]:
    return [TokenOut.of(t) for t in await services.tokens.of_user(user.user.id)]


@router.post("/me/tokens", operation_id="createOwnToken", status_code=status.HTTP_201_CREATED)
async def create_token(
    body: Annotated[TokenIn, Body()], services: ServicesDep, user: SessionOnlyUser
) -> NewTokenOut:
    if body.workspace_ids is not None:
        if not body.workspace_ids:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "token_without_workspace",
                "Choose at least one workspace, or all of them",
            )
        readable = {
            m.workspace_id
            for m in await services.access.memberships_of(user.user.id)
            if allows(m.role, "read")
        }
        if not set(body.workspace_ids) <= readable:
            raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "Workspace not found")
    try:
        secret, token = await services.tokens.create(
            user.user.id,
            name=body.name,
            access=body.access,
            workspace_ids=body.workspace_ids,
            expires_at=body.expires_at,
            session=user.session,
        )
    except SessionEnded as exc:
        raise login_required() from exc
    except IdentityError as exc:
        raise ApiError.of(status.HTTP_422_UNPROCESSABLE_CONTENT, exc) from exc
    return NewTokenOut(**TokenOut.of(token).model_dump(), token=secret)


@router.delete("/me/tokens/{token_id}", operation_id="revokeOwnToken", status_code=204)
async def revoke_token(token_id: UUID, services: ServicesDep, user: SessionOnlyUser) -> None:
    digest = await services.tokens.revoke(token_id, user_id=user.user.id)
    if digest is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "token_not_found", "Token not found")
    # Its sync connections too, at once (#468).
    services.revoke_session(digest)


@router.get("/admin/tokens", operation_id="listAllTokens", tags=["admin"])
async def list_all_tokens(services: ServicesDep, admin: CurrentAdmin) -> list[OwnedTokenOut]:
    return [OwnedTokenOut.of_owned(t) for t in await services.tokens.all()]


@router.delete(
    "/admin/tokens/{token_id}", operation_id="revokeAnyToken", status_code=204, tags=["admin"]
)
async def revoke_any_token(token_id: UUID, services: ServicesDep, admin: CurrentAdmin) -> None:
    digest = await services.tokens.revoke(token_id)
    if digest is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "token_not_found", "Token not found")
    services.revoke_session(digest)
