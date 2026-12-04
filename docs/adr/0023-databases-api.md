# ADR 0023 — Databases API

- **Status**: accepted
- **Date**: 2026-12-04
- Third slice of [amigne/trameo#17](https://github.com/amigne/trameo/issues/17) (server side of databases). Builds on ADR 0007 (databases), ADR 0014 / 0017 (properties) and ADR 0022 (stamps).

## Context

A database lives in two Yjs documents: the root document holds its rows (child pages with their titles, icons and stamps), and the database document holds its columns and the row values. Clients read and write them through sync. Scripts and integrations need a plain HTTP way to read a table and to add or change rows, like Notion's API, without speaking the Yjs protocol.

## Decision

### Endpoints (`/api/v1/databases`)

| Method and path             | Role  | Does                                                                                           |
| --------------------------- | ----- | ---------------------------------------------------------------------------------------------- |
| `GET /{id}`                 | read  | Title, columns (with options, `required`, `computed`…) and rows in their order, trash left out |
| `POST /{id}/rows`           | write | A new row at the end: `{ title, values }`                                                      |
| `PATCH /{id}/rows/{rowId}`  | write | Changes the title and/or the given values; other cells are kept                                |
| `DELETE /{id}/rows/{rowId}` | write | Puts the row in the trash (restored like any page)                                             |

An element that is not a database, or that the account cannot read, gives 404.

### Values

- Read values are the stored ones (`properties.ts`): option ids, account ids, `{ start, end? }` dates, `[{ fileId | url, name }]` files. Computed columns (ADR 0022) are included. Empty cells are absent.
- Written values name the column by **id or name** (case ignored). A select takes an option **id or name**, and a new name adds the option, as Notion's API does. People must be members of the workspace. Files take external links only: workspace files are sent by their device (ADR 0008).
- `null` empties a cell. Computed columns cannot be written. A required column must be filled when a row is added and cannot be emptied afterwards. Every refusal is a 422 with a message, and nothing is written.

### Writes

The server changes a fresh copy of both documents (`trameo/documents/rows.py`). The resulting Yjs updates go through the sync hub with the account as principal, values first. So open clients see them at once, the projections and the search index follow, and concurrent edits merge as with any device. Rows are stamped `createdBy`, or `editedAt` / `editedBy`, on the server (ADR 0022).

### Authentication

For now, the API uses the session cookie (`POST /api/v1/auth/login`). Personal tokens for scripts come with the public API (phase 3).

## Consequences

- Rows are not filtered or sorted by a view: clients that want a view apply its filters and sorts themselves (`views.ts`). A server-side view evaluation can come later, along with paging for large databases.
- Columns are not created or changed through the API yet.
- A row written by the API takes its time from the server's clock, not the device's.
