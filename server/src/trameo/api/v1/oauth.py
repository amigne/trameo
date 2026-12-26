"""The consent of OAuth for MCP connectors (#498, ADR 0059), and its administration.

The page `/oauth/authorize` of the web application reads what an application asks
(`getOAuthAuthorization`), shows it with the host it redirects to, and sends the person's
answer (`answerOAuthAuthorization`): the address to go back to the application, with a
code or a refusal. A browser session only: a token never gives another token.
"""

from datetime import datetime
from typing import Literal
from urllib.parse import urlencode, urlsplit, urlunsplit
from uuid import UUID

from fastapi import APIRouter, Request, status
from pydantic import BaseModel, Field

from trameo.access import allows
from trameo.api.errors import ApiError
from trameo.api.oauth import client_allowed, mcp_resource, public_base
from trameo.api.security import (
    CurrentAdmin,
    RateLimiter,
    ServicesDep,
    SessionOnlyUser,
    login_required,
)
from trameo.identity.oauth import (
    ClientInfo,
    OAuthError,
    check_challenge,
    redirect_host,
    redirect_matches,
)
from trameo.identity.service import SessionEnded
from trameo.instance import MAX_OAUTH_HOSTS, OAuthPolicy

router = APIRouter(tags=["oauth"])

consent_limiter = RateLimiter(limit=30, window=10 * 60)


class AuthorizationOut(BaseModel):
    client_name: str
    # Where the person goes back: the host of the redirect address.
    redirect_host: str
    # What the application asks; the person chooses.
    access: Literal["read", "write"]


class AuthorizationIn(BaseModel):
    client_id: str = Field(max_length=100)
    redirect_uri: str = Field(max_length=2000)
    response_type: str = Field(max_length=20)
    code_challenge: str = Field(max_length=200)
    code_challenge_method: str = Field(max_length=20)
    state: str | None = Field(default=None, max_length=2000)
    resource: str | None = Field(default=None, max_length=2000)
    allow: bool
    access: Literal["read", "write"] = "read"
    # None: every workspace, now and later.
    workspace_ids: list[UUID] | None = Field(default=None, max_length=500)


class AnswerOut(BaseModel):
    # The address to open: the application's, with the code or the refusal.
    redirect_to: str


def _refused(code: str, detail: str, status_code: int = status.HTTP_400_BAD_REQUEST) -> ApiError:
    return ApiError(status_code, code, detail)


async def _client(
    services: ServicesDep,
    request: Request,
    client_id: str,
    redirect_uri: str,
    response_type: str,
    challenge: str,
    method: str,
    resource: str | None,
) -> ClientInfo:
    """The application, once its request is valid. Errors are shown in the page, never
    sent to an address that was not checked."""
    settings = await services.instance.get()
    if settings.oauth_policy == "off":
        raise _refused("oauth_disabled", "OAuth is turned off on this instance", 403)
    base = public_base(request)
    if base is None:
        # OAuth needs a stable public address; without it, it is not served (#686).
        raise _refused("oauth_disabled", "OAuth is not fully configured on this instance", 503)
    client = await services.oauth.client(client_id)
    if client is None:
        raise _refused("oauth_unknown_client", "Unknown application")
    if not redirect_matches(client.redirect_uris, redirect_uri):
        raise _refused("oauth_bad_redirect", "This redirect address was not registered")
    if not client_allowed(settings, client):
        if settings.oauth_policy == "approval" and not client.approved:
            raise _refused(
                "oauth_client_pending", "The administrator has not approved this application", 403
            )
        raise _refused("oauth_client_not_allowed", "This application is not allowed", 403)
    if response_type != "code":
        raise _refused("oauth_invalid_request", "Only the authorization code flow")
    try:
        check_challenge(challenge, method)
    except OAuthError as exc:
        raise _refused("oauth_invalid_request", exc.message) from exc
    if resource and resource.rstrip("/") != mcp_resource(base):
        raise _refused("oauth_invalid_request", "Unknown resource")
    return client


@router.get("/oauth/authorization", operation_id="getOAuthAuthorization")
async def get_authorization(
    request: Request,
    services: ServicesDep,
    user: SessionOnlyUser,
    client_id: str = "",
    redirect_uri: str = "",
    response_type: str = "",
    code_challenge: str = "",
    code_challenge_method: str = "",
    scope: str = "",
    resource: str | None = None,
) -> AuthorizationOut:
    """What an application asks, for the consent page."""
    client = await _client(
        services,
        request,
        client_id,
        redirect_uri,
        response_type,
        code_challenge,
        code_challenge_method,
        resource,
    )
    return AuthorizationOut(
        client_name=client.name,
        redirect_host=redirect_host(redirect_uri),
        access="write" if "write" in scope.split() else "read",
    )


def _back(redirect_uri: str, params: dict[str, str]) -> str:
    parts = urlsplit(redirect_uri)
    query = "&".join(q for q in (parts.query, urlencode(params)) if q)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, ""))


@router.post("/oauth/authorization", operation_id="answerOAuthAuthorization")
async def answer_authorization(
    body: AuthorizationIn, request: Request, services: ServicesDep, user: SessionOnlyUser
) -> AnswerOut:
    """The person's answer: a code for the application, or a refusal."""
    if consent_limiter.attempt(f"user:{user.user.id}") is None:
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS, "too_many_requests", "Too many authorizations"
        )
    client = await _client(
        services,
        request,
        body.client_id,
        body.redirect_uri,
        body.response_type,
        body.code_challenge,
        body.code_challenge_method,
        body.resource,
    )
    params: dict[str, str] = {}
    if body.allow:
        if body.workspace_ids is not None:
            readable = {
                m.workspace_id
                for m in await services.access.memberships_of(user.user.id)
                if allows(m.role, "read")
            }
            if not body.workspace_ids or not set(body.workspace_ids) <= readable:
                raise ApiError(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "token_without_workspace",
                    "Choose at least one workspace, or all of them",
                )
        try:
            params["code"] = await services.oauth.issue_code(
                client,
                user.user.id,
                redirect_uri=body.redirect_uri,
                challenge=body.code_challenge,
                access=body.access,
                workspace_ids=body.workspace_ids,
                session=user.session,
            )
        except SessionEnded as exc:
            raise login_required() from exc
    else:
        params["error"] = "access_denied"
    if body.state is not None:
        params["state"] = body.state
    # _client above refused the request unless the public address is set (#686).
    params["iss"] = public_base(request) or ""
    return AnswerOut(redirect_to=_back(body.redirect_uri, params))


# Administration.


class OAuthClientOut(BaseModel):
    id: UUID
    name: str
    redirect_uris: list[str]
    hosts: list[str]
    approved: bool
    # Whether the current policy lets it be authorised.
    allowed: bool
    created_at: datetime
    last_used_at: datetime | None
    grants: int


class OAuthSettingsOut(BaseModel):
    policy: OAuthPolicy
    hosts: list[str]
    # Without TRAMEO_PUBLIC_URL, no application can connect, whatever the policy (#686).
    public_url_set: bool
    clients: list[OAuthClientOut]


class OAuthSettingsIn(BaseModel):
    policy: OAuthPolicy
    hosts: list[str] = Field(default_factory=list, max_length=MAX_OAUTH_HOSTS)


def _host(value: str) -> str:
    host = value.strip().lower()
    # A private-use scheme is written with its colon (`com.example.app:`), never a wildcard.
    bare = host.removesuffix(":") if not host.startswith("*.") else host.removeprefix("*.")
    if (
        not bare
        or len(host) > 253
        or not all(
            part and all(c.isalnum() or c in "-_+" for c in part) for part in bare.split(".")
        )
    ):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "oauth_invalid_host",
            "Invalid host: {host}",
            {"host": value},
        )
    return host


async def _admin_view(services: ServicesDep) -> OAuthSettingsOut:
    settings = await services.instance.get()
    return OAuthSettingsOut(
        policy=settings.oauth_policy,
        hosts=list(settings.oauth_hosts),
        public_url_set=bool(services.settings.public_url),
        clients=[
            OAuthClientOut(
                id=c.id,
                name=c.name,
                redirect_uris=list(c.redirect_uris),
                hosts=list(c.hosts),
                approved=c.approved,
                allowed=client_allowed(settings, c),
                created_at=c.created_at,
                last_used_at=c.last_used_at,
                grants=c.grants,
            )
            for c in await services.oauth.clients()
        ],
    )


@router.get("/admin/oauth", operation_id="getOAuthSettings", tags=["admin"])
async def get_oauth_settings(services: ServicesDep, admin: CurrentAdmin) -> OAuthSettingsOut:
    return await _admin_view(services)


@router.put("/admin/oauth", operation_id="setOAuthSettings", tags=["admin"])
async def set_oauth_settings(
    body: OAuthSettingsIn, services: ServicesDep, admin: CurrentAdmin
) -> OAuthSettingsOut:
    hosts = tuple(dict.fromkeys(_host(h) for h in body.hosts if h.strip()))
    await services.instance.set_oauth(body.policy, hosts, admin.user.id)
    # Applications no longer allowed lose their grants at once, so turning OAuth off (or
    # narrowing the hosts) does not leave live tokens, nor grants that come back when it is
    # turned on again (#687).
    settings = await services.instance.get()
    disallowed = [c.id for c in await services.oauth.clients() if not client_allowed(settings, c)]
    for digest in await services.oauth.revoke_grants(disallowed):
        services.revoke_session(digest)
    return await _admin_view(services)


@router.post(
    "/admin/oauth/clients/{client_id}/approve",
    operation_id="approveOAuthClient",
    tags=["admin"],
)
async def approve_client(
    client_id: UUID, services: ServicesDep, admin: CurrentAdmin
) -> OAuthSettingsOut:
    if not await services.oauth.approve(client_id):
        raise ApiError(status.HTTP_404_NOT_FOUND, "oauth_unknown_client", "Unknown application")
    return await _admin_view(services)


@router.delete(
    "/admin/oauth/clients/{client_id}",
    operation_id="deleteOAuthClient",
    tags=["admin"],
)
async def delete_client(
    client_id: UUID, services: ServicesDep, admin: CurrentAdmin
) -> OAuthSettingsOut:
    """Forgets an application and revokes the tokens given to it."""
    digests = await services.oauth.delete(client_id)
    if digests is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "oauth_unknown_client", "Unknown application")
    for digest in digests:
        services.revoke_session(digest)
    return await _admin_view(services)
