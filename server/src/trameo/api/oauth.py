"""OAuth 2.1 endpoints for MCP connectors (#498, ADR 0059): the discovery documents, the
registration of applications (RFC 7591), the token endpoint and revocation (RFC 7009).

The authorization endpoint is a page of the web application (`/oauth/authorize`): the
person signs in and consents there, through `/api/v1/oauth/authorization`. Everything is
refused while the administrator leaves OAuth off; who may register is their policy.

These endpoints answer in the OAuth format (`error`, `error_description`), not the API's.
"""

from __future__ import annotations

import ipaddress
from urllib.parse import parse_qs

from fastapi import APIRouter, Request, Response, status
from fastapi.responses import JSONResponse

from trameo.api.bootstrap import Services
from trameo.api.security import RateLimiter, client_ip, known_ip, services_of
from trameo.core.received_json import received_json
from trameo.identity.oauth import (
    ACCESS_LIFETIME,
    ClientInfo,
    Grant,
    OAuthError,
    host_allowed,
)
from trameo.instance import InstanceSettings

router = APIRouter(include_in_schema=False)

register_limiter = RateLimiter(limit=10, window=60 * 60)
# Registrations per network (a coarser bucket than the per-host limiter) and per instance,
# to blunt a flood from many addresses (#674).
register_network_limiter = RateLimiter(limit=20, window=60 * 60)
register_all_limiter = RateLimiter(limit=60, window=60 * 60)
token_limiter = RateLimiter(limit=60, window=60)
MAX_FORM = 16_000
SCOPES = ["read", "write"]


def _network(request: Request) -> str:
    """The client's network, as a rate-limit key coarser than its address (#674): a /24 for
    IPv4, a /48 for IPv6 (the per-host limiter already groups an IPv6 host by its /64)."""
    host = request.client.host if request.client else ""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host or "unknown"
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    prefix = 24 if isinstance(address, ipaddress.IPv4Address) else 48
    return str(ipaddress.ip_network(f"{address}/{prefix}", strict=False))


def public_base(request: Request) -> str | None:
    """The configured public address of the instance (`TRAMEO_PUBLIC_URL`), or None when it
    is not set. OAuth needs a stable public address (#686): without it the discovery
    documents, the issuer and the resource would be built from the request, whose host the
    client controls, so OAuth is not served at all until it is configured."""
    configured = services_of(request).settings.public_url
    return configured.rstrip("/") if configured else None


def mcp_resource(base: str) -> str:
    return f"{base}/api/mcp"


def resource_metadata_url(base: str) -> str:
    return f"{base}/.well-known/oauth-protected-resource/api/mcp"


def client_allowed(settings: InstanceSettings, client: ClientInfo) -> bool:
    """Whether the policy lets this application be authorised now: a change of policy, or
    of the list of hosts, applies to applications registered before."""
    match settings.oauth_policy:
        case "open":
            return True
        case "approval":
            return client.approved
        case "allowlist":
            return all(host_allowed(h, settings.oauth_hosts) for h in client.hosts)
        case _:
            return False


def _oauth_error(error: str, description: str, code: int = 400) -> JSONResponse:
    return JSONResponse(
        {"error": error, "error_description": description},
        status_code=code,
        headers={"Cache-Control": "no-store", "Pragma": "no-cache"},
    )


def _misconfigured() -> JSONResponse:
    """OAuth is turned on but TRAMEO_PUBLIC_URL is not set, so it cannot be served (#686)."""
    return _oauth_error("server_error", "OAuth needs TRAMEO_PUBLIC_URL on this instance", 503)


async def _settings(request: Request) -> InstanceSettings:
    return await services_of(request).instance.get()


@router.get("/.well-known/oauth-protected-resource")
@router.get("/.well-known/oauth-protected-resource/api/mcp")
async def protected_resource(request: Request) -> Response:
    if (await _settings(request)).oauth_policy == "off":
        return Response(status_code=status.HTTP_404_NOT_FOUND)
    base = public_base(request)
    if base is None:
        return Response(status_code=status.HTTP_404_NOT_FOUND)
    return JSONResponse(
        {
            "resource": mcp_resource(base),
            "authorization_servers": [base],
            "scopes_supported": SCOPES,
            "bearer_methods_supported": ["header"],
            "resource_name": "Trameo",
        }
    )


@router.get("/.well-known/oauth-authorization-server")
async def authorization_server(request: Request) -> Response:
    if (await _settings(request)).oauth_policy == "off":
        return Response(status_code=status.HTTP_404_NOT_FOUND)
    base = public_base(request)
    if base is None:
        return Response(status_code=status.HTTP_404_NOT_FOUND)
    return JSONResponse(
        {
            "issuer": base,
            "authorization_endpoint": f"{base}/oauth/authorize",
            "token_endpoint": f"{base}/api/oauth/token",
            "registration_endpoint": f"{base}/api/oauth/register",
            "revocation_endpoint": f"{base}/api/oauth/revoke",
            "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code", "refresh_token"],
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": ["none"],
            "revocation_endpoint_auth_methods_supported": ["none"],
            "scopes_supported": SCOPES,
            "authorization_response_iss_parameter_supported": True,
        }
    )


@router.post("/api/oauth/register")
async def register(request: Request) -> Response:
    settings = await _settings(request)
    if settings.oauth_policy == "off":
        return _oauth_error("access_denied", "OAuth is turned off on this instance", 403)
    if public_base(request) is None:
        return _misconfigured()
    if (
        register_limiter.attempt(f"ip:{client_ip(request)}") is None
        or register_network_limiter.attempt(f"net:{_network(request)}") is None
        or register_all_limiter.attempt("all") is None
    ):
        return _oauth_error("slow_down", "Too many registrations, try again later", 429)
    raw = await request.body()
    if len(raw) > MAX_FORM:
        return _oauth_error("invalid_client_metadata", "Too large")
    try:
        body = received_json(raw)
    except ValueError:
        return _oauth_error("invalid_client_metadata", "A JSON object is expected")
    if not isinstance(body, dict):
        return _oauth_error("invalid_client_metadata", "A JSON object is expected")
    method = body.get("token_endpoint_auth_method", "none")
    if method != "none":
        return _oauth_error(
            "invalid_client_metadata", "Only public clients (token_endpoint_auth_method none)"
        )
    grants = body.get("grant_types", ["authorization_code"])
    responses = body.get("response_types", ["code"])
    if (
        not isinstance(grants, list)
        or any(g not in ("authorization_code", "refresh_token") for g in grants)
        or not isinstance(responses, list)
        or any(r != "code" for r in responses)
    ):
        return _oauth_error(
            "invalid_client_metadata", "Only the authorization code and refresh token grants"
        )
    services: Services = services_of(request)
    try:
        client = await services.oauth.register(
            body.get("client_name"),
            body.get("redirect_uris"),
            approved=settings.oauth_policy != "approval",
            ip=known_ip(request),
        )
    except OAuthError as exc:
        return _oauth_error(exc.code, exc.message)
    if settings.oauth_policy == "allowlist" and not client_allowed(settings, client):
        await services.oauth.delete(client.id)
        return _oauth_error(
            "invalid_redirect_uri", "This redirect address is not allowed on this instance"
        )
    return JSONResponse(
        {
            "client_id": str(client.id),
            "client_id_issued_at": int(client.created_at.timestamp()),
            "client_name": client.name,
            "redirect_uris": list(client.redirect_uris),
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
        },
        status_code=status.HTTP_201_CREATED,
        headers={"Cache-Control": "no-store"},
    )


async def _form(request: Request) -> dict[str, str] | None:
    raw = await request.body()
    if len(raw) > MAX_FORM:
        return None
    try:
        parsed = parse_qs(raw.decode(), keep_blank_values=True, strict_parsing=False)
    except UnicodeDecodeError:
        return None
    # A parameter given twice is refused (RFC 6749, 3.1).
    if any(len(values) != 1 for values in parsed.values()):
        return None
    return {key: values[0] for key, values in parsed.items()}


def _grant(grant: Grant) -> JSONResponse:
    return JSONResponse(
        {
            "access_token": grant.access_token,
            "token_type": "Bearer",
            "expires_in": int(ACCESS_LIFETIME.total_seconds()),
            "refresh_token": grant.refresh_token,
            "scope": grant.token.access,
        },
        headers={"Cache-Control": "no-store", "Pragma": "no-cache"},
    )


@router.post("/api/oauth/token")
async def token(request: Request) -> Response:
    if token_limiter.attempt(f"ip:{client_ip(request)}") is None:
        return _oauth_error("slow_down", "Too many requests, try again later", 429)
    form = await _form(request)
    if form is None:
        return _oauth_error("invalid_request", "Invalid form")
    services: Services = services_of(request)
    settings = await _settings(request)
    client = await services.oauth.client(form.get("client_id"))
    if client is None:
        return _oauth_error("invalid_client", "Unknown client", 401)
    if not client_allowed(settings, client):
        return _oauth_error("unauthorized_client", "This application is not allowed")
    base = public_base(request)
    if base is None:
        return _misconfigured()
    resource = form.get("resource")
    if resource and resource.rstrip("/") != mcp_resource(base):
        return _oauth_error("invalid_target", "Unknown resource")
    try:
        match form.get("grant_type"):
            case "authorization_code":
                grant, replaced_grants = await services.oauth.exchange(
                    client,
                    form.get("code", ""),
                    redirect_uri=form.get("redirect_uri", ""),
                    verifier=form.get("code_verifier", ""),
                )
                # A new consent replaces a previous grant of the same application (#675);
                # its sync connections, if any, close with it.
                for digest in replaced_grants:
                    services.revoke_session(digest)
            case "refresh_token":
                grant, replaced = await services.oauth.refresh(
                    client, form.get("refresh_token", "")
                )
                # Its sync connections, if any, close with it.
                services.revoke_session(replaced)
            case _:
                return _oauth_error("unsupported_grant_type", "Unsupported grant type")
    except OAuthError as exc:
        return _oauth_error(exc.code, exc.message)
    return _grant(grant)


@router.post("/api/oauth/revoke")
async def revoke(request: Request) -> Response:
    if token_limiter.attempt(f"ip:{client_ip(request)}") is None:
        return _oauth_error("slow_down", "Too many requests, try again later", 429)
    form = await _form(request)
    if form is None or not form.get("token"):
        return _oauth_error("invalid_request", "token is required")
    services: Services = services_of(request)
    client = await services.oauth.client(form.get("client_id"))
    if client is None:
        return _oauth_error("invalid_client", "Unknown client", 401)
    digest = await services.oauth.revoke(client, form["token"])
    if digest is not None:
        services.revoke_session(digest)
    # Answered the same whether the token existed or not (RFC 7009, 2.2).
    return Response(status_code=status.HTTP_200_OK, headers={"Cache-Control": "no-store"})


def challenge_header(base: str | None) -> str:
    """The `WWW-Authenticate` of the MCP endpoint: with OAuth on, where to find how to get a
    token (RFC 9728)."""
    if base is None:
        return 'Bearer realm="trameo"'
    return f'Bearer realm="trameo", resource_metadata="{resource_metadata_url(base)}"'
