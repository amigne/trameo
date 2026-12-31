# ADR 0037 — Personal access tokens

- **Status**: accepted
- **Date**: 2026-12-10
- Implements [amigne/trameo#212](https://github.com/amigne/trameo/issues/212). Needed by the native clients ([#91](https://github.com/amigne/trameo/issues/91), [#92](https://github.com/amigne/trameo/issues/92)), the public API ([#213](https://github.com/amigne/trameo/issues/213)) and the MCP server ([#216](https://github.com/amigne/trameo/issues/216)).

## Context

The API only accepted the `trameo_session` cookie of a signed-in browser. Scripts, MCP clients and the native clients need a credential of their own, that a person can limit and revoke without touching their browser sessions.

## Decision

### A token

A token is a random secret of 256 bits, prefixed with `trm_` so that secret scanners recognise it: `trm_<43 base64url characters>`. It is shown **once**, when created; the database keeps only its SHA-256 digest (like sessions) and its last four characters, to tell tokens apart in a list.

Each token has:

- a **name** (1 to 100 characters), chosen by its owner;
- an **access**: `read` (read-only) or `write` (read-write);
- an optional **list of workspaces**: without one, the token reaches every workspace of its owner, now and later;
- an optional **expiry date**: without one, the token lasts until it is revoked;
- the date and address of its **last use**, written at most once a minute.

Table `api_tokens` (migration `0006_tokens_and_settings`): `id`, `user_id` (cascade), `name`, `token_hash` (unique), `last_chars`, `access`, `workspace_ids` (`uuid[]`, null for all), `created_at`, `expires_at`, `last_used_at`, `last_used_ip`.

### Using a token

A request sends it as `Authorization: Bearer trm_…`. A request carrying both a bearer token and a session cookie is refused (`ambiguous_credentials`): one request, one identity.

A token is refused (401 `token_invalid`, with `WWW-Authenticate: Bearer`) when it is unknown, revoked, expired, or when its owner is disabled or must change a temporary password.

### Never more than the owner's rights

The rights of a token are those of its owner, **capped** for the length of the request:

- outside its list of workspaces, the token sees no role at all: the workspace does not exist for it;
- a `read` token holds at most the `viewer` role, and every request that changes something (`POST`, `PUT`, `PATCH`, `DELETE`) is refused (403 `token_read_only`).

The cap is applied where roles are read (`AccessService.workspace_role`, `AccessService.memberships_of`, and after the role cache of the sync authorizer), from a context variable set when the token is resolved. The sync authorizer is the exception: it caps a connection's role with that connection's own token (`principal.token`), because a pending subscription is decided again from another connection's task, whose context holds another token (#287). Every rights check already goes through these: no route has to know about tokens. A member who loses a workspace loses it through their tokens at once.

### A new password revokes the tokens

Changing one's password, a temporary password issued by an administrator and `trameo reset-password` revoke every token of the account, those of the native clients included (#286): a token made with a password that was lost does not outlive it. Scripts then need a new token.

### What a token can never do

Some actions stay with a browser session, whatever the token's access (403 `session_required`):

- the administration of the instance (`CurrentAdmin`);
- the instance's global AI keys (listing, adding, changing, deleting them, their usage: #285), checked in the AI routes themselves;
- managing tokens (a token cannot create or list tokens);
- the password, the sessions (devices), deleting the account.

The sync WebSocket does not accept tokens: a browser cannot put an `Authorization` header on a WebSocket. A native client exchanges its token for a short-lived, single-use ticket (`POST /api/v1/sync/ticket`) that `/sync` accepts ([ADR 0041](0041-native-clients.md)).

### Origin and CSRF

The same-origin check (`SameOriginMiddleware`) protects cookies: a browser sends them to any site that asks. A bearer token is never sent by the browser on its own, so a request that carries one and no cookie is exempt from the check. Cross-origin access (CORS) for the native clients comes with #91.

### Limits

Each token may make 600 requests a minute (sliding window in memory, like the sign-in limits); beyond, 429 with `Retry-After`. A person may hold 50 tokens at most.

### Managing tokens

- **My account → API tokens**: create (name, scope, workspaces, expiry: 30 days by default, 7, 90 or 365 days, or none), list with last use, revoke.
- **Administration → API tokens**: every token of the instance with its owner; an administrator can revoke any of them.
- Disabling an account deletes its tokens: once enabled again, the person creates new ones. Deleting it deletes them too.

## Consequences

- One more table, in the v0.1.2 migration.
- Rights stay decided in one place; the cap only narrows them.
- A leaked token is limited by its scope, its workspaces and its expiry, and can be revoked without signing the person out of their browsers.
- The native clients still need the sync ticket and CORS (#91).
