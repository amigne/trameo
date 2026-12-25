# ADR 0059 — OAuth for MCP connectors

- **Status**: accepted
- **Date**: 2026-12-21
- Implements [amigne/trameo#498](https://github.com/amigne/trameo/issues/498). Extends [ADR 0046](0046-mcp.md) (MCP server) and [ADR 0037](0037-personal-access-tokens.md) (personal access tokens).

## Context

The MCP endpoint takes a personal access token in an `Authorization` header. Assistants that add a remote MCP server as a "connector" (Claude, ChatGPT…) cannot be given a header: they follow the MCP authorization specification, OAuth 2.1 with PKCE, dynamic client registration and discovery documents.

## Decision

1. **Trameo is its own authorization server**, issuer = the public address of the instance (`TRAMEO_PUBLIC_URL`). Since 0.4.1, OAuth is not served when it is empty (#686): 0.4.0 fell back to the address the request reached, which the client of a request can choose. Discovery: `/.well-known/oauth-protected-resource` (also with the `/api/mcp` suffix, RFC 9728) and `/.well-known/oauth-authorization-server` (RFC 8414), forwarded to the API by Caddy. The 401 of `/api/mcp` names the first in `WWW-Authenticate` (`resource_metadata`).
2. **Public clients only**: no client secret, `token_endpoint_auth_method` `none`, PKCE with S256 required, the authorization code and refresh token grants only. `resource` (RFC 8707), when given, must be the MCP endpoint.
3. **Dynamic registration** (RFC 7591, `POST /api/oauth/register`). Redirect addresses: https; http on the loopback interface (any port at authorization, RFC 8252); a private-use scheme in reverse-domain form (native applications); never a fragment. At most 10 per client and 1,000 clients; a client that got no token within 7 days is forgotten.
4. **The administrator's policy** (instance settings, Administration › Connected applications): `off` (default: discovery answers 404, nothing is registered nor renewed), `open`, `allowlist` (every redirect host on the administrator's list, `*.example.org` for subdomains) or `approval` (registered, then usable once an administrator approved it). The policy is checked again at each authorization and each token request: a change applies to clients registered before. Forgetting a client revokes every token given to it.
5. **Consent in the web application**, at `/oauth/authorize` (the authorization endpoint): once signed in (a browser session; a token never gives a token), the person sees the client's name with the host it redirects to, chooses the access (read only, read and write; the `scope` asked only preselects it) and the workspaces, as when creating a token, then allows or refuses. Errors about the client or its redirect address are shown in the page, never sent to an unchecked address; the answer carries `state` and `iss` (RFC 9207).
6. **The token is a personal access token** of the person (`api_tokens`), named after the client, with its access and workspaces: the MCP tools and the public API treat it as any token. It lasts **1 hour**, and comes with a **refresh token** (`trr_…`, digest only) valid 30 days from its last use. Each refresh replaces both (rotation); any refresh token of the grant used a second time, however old, revokes it, since one of its holders stole it. The grant is one row: listed under My account › API tokens as a connected application, revocable there, by the administrator, or by the client (RFC 7009, `POST /api/oauth/revoke`).
7. **Codes**: `trc_…`, 5 minutes, single use, kept as digests with the client, redirect address, PKCE challenge, access and workspaces consented to. A wrong verifier uses the code up.
8. **Limits**: registration 10 per hour per address, token and revocation endpoints 60 per minute per address, consent 30 per 10 minutes per account; in memory, per API process, as the other limits.

## Consequences

- Personal access tokens in a header keep working unchanged.
- Turning OAuth off stops new connections at once and the existing ones within the hour (their access tokens expire, their refresh is refused).
- An application left unused for 30 days must be authorised again.
- The protocol endpoints answer in the OAuth format (`error`, `error_description`) and are outside the API reference.
- A browser-based client calling the token endpoint from another origin is refused (no CORS, the same-origin rule of the API); connectors call it from their servers.
