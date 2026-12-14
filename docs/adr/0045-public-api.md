# ADR 0045 — Public API

- **Status**: accepted (first version: public operations, page writes in Markdown, public OpenAPI document published with each release, user documentation)
- **Date**: 2026-12-13
- Implements [amigne/trameo#213](https://github.com/amigne/trameo/issues/213). Relies on the personal access tokens of [ADR 0037](0037-personal-access-tokens.md).

## Context

`/api/v1` serves the web and native clients; its OpenAPI document generates their client (`packages/api-client`). Since ADR 0037, a personal access token reaches the same routes, so scripts already could use it, but nothing in it was promised stable, and writing a page meant producing Yjs updates.

## Decision

1. **A public subset of `/api/v1`, not a second API.** `trameo.api.public.PUBLIC_OPERATIONS` names the operations promised stable: the session (who the token belongs to), workspaces, the tree, tags, a page, its Markdown, databases and rows, CSV, files, search. A test checks that each exists.
2. **Writes in Markdown.** `POST /workspaces/{id}/pages` (title, parent, template, Markdown, properties), `POST /pages/{id}/content` (append or replace) and `PATCH /pages/{id}/properties` (by property name or id, rows of a database included). The server converts the Markdown with the importer's converter (`[[Title]]` links to the workspace's pages) and applies the result as an update of the page's documents, with the account behind the token as author: the change shows in the page history (ADR 0035) and is undone there like any other. They reuse the operations of the automations (`documents.automation_ops`), so a template behaves the same in both.
3. **A public OpenAPI document.** `trameo openapi --public` keeps the public operations and the schemas they reference, with a bearer security scheme and the conventions in its description. It is committed in `docs/api/openapi.json`, checked by CI like the generated client, and attached to each GitHub release as `trameo-openapi.json`.
4. **Conventions.** Errors keep the shape of ADR 0027 (`detail`, `code`, `params`). Lists return all their items; searches take a `limit`. Within `/api/v1`, a public operation keeps its path, parameters and fields; new optional parameters and fields may appear. An operation that must change is marked `deprecated` first and kept for at least two minor versions; a breaking change goes to `/api/v2`.

## Consequences

- Changing a public operation's shape now fails nothing by itself, but shows in the diff of `docs/api/openapi.json`: a reviewer sees it.
- Creating folders, comments, automations and members stay out of the public subset until a need is clear; adding one is adding its operation id.
- Pagination may come later for the tree of very large workspaces: as an optional parameter, without breaking the existing callers.
