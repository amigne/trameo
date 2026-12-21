# ADR 0006 — Accounts, sessions and per-workspace permissions

- **Status**: accepted
- **Date**: 2026-11-29

## Context

Up to step 5, anyone who reached the server could read and edit every page. Accounts are needed before exposing an instance. Four questions arise:

1. How is the first account created without leaving the instance to whoever comes first?
2. How does the browser authenticate, including on the sync connection?
3. Who can read or edit a Yjs document, given that a page can be created offline, before the server knows the tree that contains it?
4. What happens to the data created before accounts?

## Decision

**First account through a setup code.** As long as no account exists, the server issues a single-use 16-character code at each start and writes it to its log. The setup screen asks for it. `trameo setup-code` issues a new one. Only someone with access to the machine can therefore create the administrator.

**Cookie session.**

- The token of the `trameo_session` cookie is random (256 bits); the database only keeps its SHA-256 hash.
- The cookie is `HttpOnly`, `SameSite=Lax`, and `Secure` over HTTPS.
- A session expires after 30 days without activity, and each visit extends it.
- Passwords are hashed with Argon2id (parameters from RFC 9106).
- Failed logins are limited to 10 per quarter hour, per IP address and per account.
- Write requests and WebSocket connections from another origin (`Origin` header) are refused.

**Accounts by invitation.** An administrator creates a single-use invitation link, valid for 7 days, optionally tied to an address and to a shared workspace. Each account gets a personal workspace. The owner of a shared workspace adds existing accounts to it directly.

**Per-workspace permissions, with the generic ACL table.** A membership is an `acl_entries` entry (resource `workspace`, principal `user`, role). Roles are sets of actions:

| Role        | Read | Comment | Edit | Manage members |
| ----------- | :--: | :-----: | :--: | :------------: |
| `owner`     |  ✓   |    ✓    |  ✓   |       ✓        |
| `editor`    |  ✓   |    ✓    |  ✓   |                |
| `commenter` |  ✓   |    ✓    |      |                |
| `viewer`    |  ✓   |         |      |                |

**Checks on sync, document by document.**

- The root document `space-<id>` follows the role on the workspace.
- A page's document follows the role on the workspace that contains it. That workspace is found in the tree projection, or in the in-memory tree if the page was just created.
- A page that no accessible tree contains yet stays **pending**: it may have been created offline, and the tree that contains it arrives right after. The server re-evaluates these subscriptions after every update and every projection.
- A refusal does not close the connection, which carries other documents. The client receives an `AUTH` message (the one from `y-protocols`): `read` for an inaccessible document, `write` for a read-only document. A refused update is neither applied nor relayed.
- When an account's permissions change, or when its session ends, its sync connections are closed (code 4409): they reconnect and are authorized again. Without a valid session, the connection is closed with code 4401 and the client stops retrying.

**Taking over existing data.** Workspaces without members (created before accounts) go to the first administrator. The oldest becomes their personal workspace.

## Consequences

- An instance can be exposed on the Internet, behind Caddy's TLS.
- The role read from the database is kept in memory for 30 seconds, because sync checks the write permission on every keystroke. A permission change made on the same process applies at once; on another API instance, it may wait for this delay.
- The browser's local data is stored per account (`trameo:<account>:<document>`) and erased on logout.
- No password recovery by e-mail in V1: the machine's administrator uses `trameo reset-password <address>`.
- Groups (phase 2) and per-page restrictions (phase 3) are added as new entries of the same table, with no migration.

## Rejected options

- **First visitor becomes administrator**, without a code. It is simpler, but a freshly exposed instance would belong to whoever arrives first.
- **Bearer tokens (JWT) in local storage.** They can be read by any script on the page and cannot be revoked without a denylist. The `HttpOnly` cookie with a session in the database is simpler and safer for a web application. Personal tokens will come for the public API and native clients.
- **Closing the connection on every refusal.** A single refused document would cut sync for all the others, and the client would reconnect in a loop.
