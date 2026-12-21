# ADR 0052 — Moving and copying pages to another workspace

- **Status**: accepted
- **Date**: 2026-12-17
- Implements [amigne/trameo#414](https://github.com/amigne/trameo/issues/414). Builds on [ADR 0006](0006-accounts-and-permissions.md) (an id belongs to one workspace), [ADR 0008](0008-attached-files.md) (attached files), [ADR 0028](0028-synced-blocks.md) (synced blocks), [ADR 0031](0031-comments.md) (comments), [ADR 0034](0034-trameo-workspace-archive.md) (workspace archive).

## Context

A page can only move within its workspace. Moving it to another one cannot reuse its ids: a page id belongs for good to the first workspace that held it (`page_owners`), attached files belong to a workspace (`files.workspace_id`), and synced contents are registered in one root document. Both workspaces must be reachable and the rights checked in both.

## Decision

1. **On the server, in one request** (`POST /api/v1/workspaces/{id}/transfers`, `trameo.api.page_transfer`), never offline. A move needs the right to write (and so to delete) in the source, a copy the right to read; both need the right to write in the destination. The destination is the root, a page or a folder; not a database.
2. **New ids for everything global**: the items (with their subpages, and the rows and row templates of a database), the synced contents shown in them, the attached files they cite. Files get a new record in the destination; their content is stored once (by digest), so nothing is copied on disk.
3. **Documents copied as they are**, then every id rewritten in place (`remap_in_place`): values and keys of maps, attributes, formatting and embedded elements of texts. Keeping the items keeps comment anchors (relative positions into the page) valid. This is unlike the archive import, which writes documents anew.
4. **Root entries written anew**, without what belongs to the source: dates, authors, journal day. The creation date is the date of the transfer, the creator the person who made it. Tags and workspace properties are matched by name (and type) in the destination, select options by name; missing ones are created, with their id when it is free. A row taken without its database brings its values as workspace properties, matched the same way.
5. **What follows a move**: comments, the lock and the review date. **What does not**: page history (the copies start from the current state), watchers, automations bound to the pages. A copy, like a duplicate (#44), takes neither comments, lock nor review date. Synced blocks are copied: in the destination they are no longer synced with the pages left in the source.
6. **A move deletes the pages for good** from the source (not to its trash: restoring them would duplicate the pages), then rewrites what pointed to them there: links in pages, relation values, templates. The documents to rewrite are found by searching their stored updates for the moved ids (Yjs writes strings as UTF-8), then read and checked.
7. **Order of writes**, as in the imports: files, documents, the destination's root document, then the source side. A failure halfway leaves at worst a copy in the destination and the original in place.

## Consequences

- Moving into a database of another workspace is not offered: the pages would need the values question of in-workspace moves (#4).
- Links rewritten in the source point to pages that only members of the destination can open.
- The transfer runs while the request waits; it is bounded to 2000 items.
- Older clients see the copies as ordinary new pages: nothing in the documents' schema changes.
