# ADR 0057 — Views of a database block

- **Status**: accepted, revised by #451 (storage of the views, see [Revision](#revision-451-views-kept-in-the-page))
- **Date**: 2026-12-19
- Implements [amigne/trameo#439](https://github.com/amigne/trameo/issues/439). Builds on #17 (database views and the `databaseView` block).

## Context

A `databaseView` block shows a database inside a page with the database's own views: changing a filter, a sort or the columns in the page changes them for everyone using the database. A page often needs its own way of showing a database.

## Decision

1. **One mode per block**: the block shows either views of its own or the database's views, never both in the same tabs. A block attribute `ownViews` (boolean) chooses; the views of the block are kept when it shows the database's.
2. **Stored in the block**: the block's views are a JSON attribute `views` of the node, in the same shape as the `views` map of a database document (`exportViews`). They follow the page wherever its content goes (duplication, copy to another workspace, backups, history) with no other document to copy. Who can edit the page can change them, even with read-only access to the database; rows, values and columns are still written to the database with its own rights.
3. **Same code for both**: the application loads the JSON into a Yjs document of its own (`useBlockViews`) and gives it to the view bar, the table and the other views in place of the database document; a change there is written back to the attribute, a change of the attribute (another device) is loaded again. The view functions of `views.ts` stay as they are.
4. **Defaults**: `/linked-database` makes a block with views of its own, starting with a copy of the first view of the database; `/database` and existing blocks show the database's views.
5. **Copies both ways**: a view of the database can be copied into the block, and the view shown in the block saved among the database's views (`copyView`).

## Consequences

- ~~The attribute is written as a whole: two people changing the block's views at the same moment keep the last change, unlike the database's views, which merge key by key.~~ Fixed by the revision below.
- A block copied or duplicated within a page carries a copy of its views, independent from the original.
- The server needs no change: it does not read the views of a block.

## Revision (#451): views kept in the page

Decision 2 lost changes: two people changing the block's views at the same moment kept only the last write of the whole attribute.

- **Reference in the page document**: a top-level map `blockViews` of the page (`blockViewsOf`) holds, under the block's `blockId`, the same structure as the `views` map of a database document: view id → a map with one key per setting, column widths in a map of their own. Concurrent changes to different views, or to different settings of one view, are all kept; only changes to the same setting override each other.
- **Written setting by setting**: `useBlockViews` still gives a Yjs document of its own to the view functions. A change there is written to the page with `writeBlockViews`, which only writes the views, settings and widths that differ, and a change in the page (another device) is loaded again.
- **The attribute stays, as a copy**: each change is also copied into the `views` attribute, so that the views follow the block when it is copied or pasted elsewhere, or used in a row template. A block whose views are not in its page yet (made before #451, pasted from another page, created from a template) starts from that copy, written into the page by the first editor who opens it.
- **The block gets an id**: a block with views of its own is given a `blockId` (ADR 0030) when an editor shows it, the key of its views in the page.
- **Server**: `blockViews` is listed among the roots of a page document (`ROOT_TYPES`), so that Trameo archives and copies to another workspace keep it, with its ids rewritten like the database's views.
- Views of a block deleted from the page stay in `blockViews`; they are small, and come back with the block if it is restored.
