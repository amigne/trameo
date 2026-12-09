# ADR 0035 — Page history

- **Status**: accepted
- **Date**: 2026-12-08
- Implements [amigne/trameo#87](https://github.com/amigne/trameo/issues/87).

## Context

The Yjs updates of every document are stored append-only from the start ([ADR 0001](0001-yjs-format-de-reference.md)), with a snapshot every 200 updates to load documents quickly. Nothing in the app showed how a page looked earlier, who changed it, nor gave an earlier version back. Three things were missing to build that:

- **who** sent an update: `doc_updates` had only the document, the data and the date;
- **what** an update of a document shared by many pages changed: the title, icon, properties and tags of a page live in the root document of its workspace, and the values of a database row in the database's document ([ADR 0017](0017-properties-per-page.md));
- the **files** of past versions: cleanup ([ADR 0008](0008-fichiers-joints.md)) deletes a file once no page cites it any more.

The journal (#174) also needs "the changes one person made to a page on a given day".

## Decision

### Retention: everything is kept

Every update stays, as before; nothing is compacted away. The history is therefore complete, down to each update, and needs no new storage beyond two columns. The planned policy (every version for a while, then one an hour, a day, a week) is left for later: it will be worth it once the volume of `doc_updates` justifies it, and will then have to merge old updates while keeping their authors and the entries they touched.

### Recorded with each update (migration `0005_history_and_activity`)

- `author_id`: the account whose connection sent the update, or for which the server wrote it (an import). Null for the server itself and for every update stored before this revision: "unknown author". No foreign key: the table is append-only, and an account deleted later stays an id without a name ("former member").
- `touched` (JSONB, GIN index): for a document whose `pages` map holds entries (a root document, a database), the entries the update changed and their fields: `{"<item id>": ["title", "prop:<id>"]}`, `*` for an entry created, removed or replaced. The hub collects it while applying the update, by observing the `pages` map deeply (`trameo.sync.touched`); the migration fills it for the updates already stored by replaying each document once.

An update that changes nothing (a device sending again what the server already has, as when it reconnects) is still stored, with `touched` set to `{}`: it belongs to nobody's history. Without it, reopening a page would make its reader the author of a new version. The stamps written with a change (`createdBy`, `editedAt`, `editedBy`, [ADR 0022](0022-created-and-edited-columns.md)) are not a change of their own either.

The history of an item is then one query: the updates of its own document, and those whose `touched` holds its id (`DocStore.changes_of`).

### Versions are editing sessions

A version gathers the changes one person made to the page without a pause of more than **10 minutes** (`trameo.sync.history.sessions_of`). Each author keeps their own sessions: two people writing at the same time get one session each. A version is known by the id of its last update; its state is every document of the page (its own, the root document, its database) taken up to that update, rebuilt from the latest snapshot before it (`DocStore.state_at`).

Dates are those at which the server received the updates: changes made offline are dated when the device synced them.

### What changed

- **Entry**: the fields recorded in `touched`, shown as "title changed", "properties: Budget, Dates", "tags changed", "appearance changed"…
- **Content**: blocks carry no stable id ([ADR 0030](0030-block-links.md) gives one only to a block whose link was copied), so two states are compared as sequences of top-level blocks (`difflib`, `trameo.documents.history.block_diff`): equal blocks match; between two matches, removed and added blocks pair up as edited ones, the rest are added or removed. The page's document is replayed once, and each run of consecutive updates of one session is compared before and after.
- **Marks**: a version's preview marks the blocks _as that version left them_ (by their content). A block changed again later by someone else is no longer marked. Character-level differences are not shown.

### API

- `GET /api/v1/pages/{id}/history`: the versions, most recent first (1000 at most): author, start, end, fields, block counts.
- `GET /api/v1/pages/{id}/history/versions/{version}`: the page after that version: its content (a Yjs update, base64), its entries in the root document and in its database, and the marked blocks.
- `GET /api/v1/pages/{id}/history/changes?author=&start=&end=`: the same for one person's sessions during a period (a day of the journal, #174): the page after the last of them, with the blocks they left marked.

Reading the history needs read access to the page, like the page itself.

### Restoring

Done by the client, as an ordinary change, so that a restore is itself a version: the content of the preview replaces the editor's content, and the restored fields of the entries are written back (`restoreEntry`: title, icon, cover, description, width, other titles, tags, property values). The place of the page in the tree, the trash, its lock and its stamps stay as they are now. Restoring needs write access; the content of the preview can also be copied.

### Files of past versions

`attachment_history_refs` records every file a page has cited at some point (filled from `attachment_refs` by the migration, then on each projection). Cleanup keeps a file as long as a page that cited it exists; once the page is erased for good, the usual delay applies. These references grant no access: reading a file still follows ADR 0008.

## Consequences

- Files removed from a page stay on disk as long as the page exists.
- The history list and a preview replay the page's document from its start: fine for pages of ordinary size; a cache or snapshots of the history can come later.
- A synced block, an embedded database or a linked page shows its current state in a preview, not its state at that time.
- Comments are not part of the history (their own document).
- The whole-workspace time travel stays a separate topic (#111).
