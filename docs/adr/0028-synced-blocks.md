# ADR 0028 — Synced blocks

- **Status**: accepted (first version: creation, copies, editing in place, other places, detaching, search, Markdown export, Notion import; turning blocks into a synced block, #34)
- **Date**: 2026-12-05
- Implements [amigne/trameo#8](https://github.com/amigne/trameo/issues/8).

## Context

A synced block shows the same content in several places (in one page or in several), editable from any of them, every place staying identical. Until now, the Notion import flattened Notion's synced blocks: each copy became independent content.

## Decision

### Storage

- **The content is a Yjs document of its own**, like a page without a place in the tree: id = the synced id (a UUID made by the client), blocks in its `content` fragment, the format of a page document. The editor edits it with the same `PageEditor`.
- **It is registered in the root document** of its workspace, so that the server authorizes it like the pages:

```
synced: Y.Map<syncId, Y.Map>
  createdAt  number   creation date (ms)
  createdBy  string   account that created it
```

- It is **not an item of the tree**: no title, no place, no trash, no icon. The client tree ignores the map; older clients do not see it.
- **Each place is a `syncedBlock` node** (core module): `{ syncId }`, an atom whose node view draws an editor of the content. Copying the block and pasting it elsewhere (the block keeps its attribute) adds a place.
- **All places are equal**: there is no "original". Removing a synced block from a page removes that place only; the content stays for the others, and for undo. A content no page shows any more is removed after a grace period (see _Clean-up_).

### Editing

- The editor receives a `SyncedHost` (like the hosts of files, pages and databases). Its `Embed` draws a `PageEditor` of the content with the hosts of the page around it: links, files, mentions, dates, databases and the templates of the slash menu work inside a synced block. Events inside the block stay in it (`stopEvent`), and the undo history is the content's own.
- **A synced block inside a synced block** works; one shown inside itself (directly or not) is not drawn again: the host carries the contents around it (`ancestors`).
- **Interface**: "/synced" creates an empty synced block. A border shows on hover; the bar above has "Copy and sync" (copies the block to the clipboard), "Other places" (the pages that show it) and "Detach this copy" (replaces this place with ordinary blocks holding the current content; the other places stay synced).
- **Turn into synced block** ([#34](https://github.com/amigne/trameo/issues/34)): a button of the selection bar, also shown over a block selected with its handle (`ToolbarItem.blocks`). It takes the whole blocks the selection touches, widened until their parent accepts a synced block in their place (list items give their list, cells their table), writes them into a new content (`SyncedHost.createFrom`), then replaces them with one `syncedBlock` in one transaction: one step of the page's undo history, which puts the blocks back. A synced block alone is not offered. If the blocks changed while the content was written, the page is left as it is.
- A read-only page shows a read-only content. A change inside a synced content is stamped on its own entry (ADR 0022, #36), not on the pages that show it.

### Rights

- **Same workspace only.** The content belongs to the workspace whose root document registers it, and is read and written with the rights on that workspace (the server projects it with the tree as an entry of kind `synced`, `page_owners` included).
- A synced block pasted into a page of another workspace is not drawn ("belongs to another workspace"); the server never expands it either (search, export), so a page cannot reveal what its readers may not read.

### Search, export and other places

- **The text of a page includes the synced blocks it shows** (expanded before conversion, `expand_synced`), and the content itself is never a search result. When a content changes, the pages that show it are indexed again.
- **Markdown export** (and the zip) renders the content at every place. The converters of `syncedBlock` render its children: the expanded content, nothing otherwise (`fixtures/blocks/blocs-synchronises.json`).
- **Other places**: `page_search.synced_ids` (migration `0003_search_and_admin`) holds the synced contents each page shows; `GET /api/v1/pages/{syncId}/synced-locations` gives the pages that show one, directly or inside another synced block. It needs the network, and a page changed in the last seconds may be missing for a moment.

### Imports

- **Notion**: a `synced_block` and its copies (`synced_from`) show one Trameo synced content, written once by the import. A copy whose original was not shared with the connection still gets its content (read through the original's id), shared with the other copies of the same original.
- **Obsidian transclusions** (`![[Page]]`, `![[Page#Heading]]`, `![[Page#^block]]`) are not synced blocks: they show all or part of another page. Decided in #37 (0.1.2): the import turns them into a **link** to the page, its heading or its block, where the transclusion was. Obsidian block ids (`text ^id`, or `^id` alone after a list, a table, a quote) become the `blockId` of the block (ADR 0030), so `[[Page#^id]]` and `![[Page#^id]]` reach it. Rejected: a copy of the content at import time (it would drift from the original unnoticed, and be found twice by search); an embedded live block showing part of another page (a feature of its own: rights when the reader cannot read the other page, search, export), left for a later issue.

### Backups and restore

- The content documents are documents like the others: saved, restored and checked with them (ADR 0012, 0019).

### Clean-up (#35, 0.1.2)

- **Orphans**: a content of a workspace is an orphan when no page of that workspace shows it, trash included, directly or through other contents of the workspace. A synced id pasted into another workspace does not keep a content alive. The table `synced_orphans` (`content_id`, `workspace_id`, `orphaned_at`, migration `0006_tokens_and_settings`) lists them: the search indexer, which already keeps `page_search.synced_ids`, updates it when the contents a page shows change and when a root document changes (a page deleted for good, a content registered). Nothing is decided while a page of the workspace was never read by the indexer.
- **Removal**: a content orphaned for longer than `TRAMEO_SYNCED_GRACE_DAYS` (30 days by default, long enough for undo, version history and restores) is removed: its entry in the root document gets `removedAt` (the date), it leaves the tree projection, and its document is erased from the store. The entry stays so that a place brought back later (an old version of a page, a paste) shows "the content was removed" instead of "another workspace". Its id stays reserved to the workspace, like the id of a page deleted for good (#192).
- The removal runs in the API process, once an hour: the sync hub holds the documents being edited, so it alone writes the root document. No Yjs update is written before a content is actually removed.

## Consequences

- One more document per synced block; the root document holds one small entry each.
- The server reads the synced contents a page shows when indexing or exporting it (one read per content, cycles cut, eight levels at most).

## Rejected options

- **The content inside the original page**, the copies pointing to a block of that page: `y-prosemirror` binds an editor to a whole fragment, not to part of one; and the original page would carry the rights and the lifetime of every copy.
- **The content as an item of the tree** (`kind: "synced"`): every list of the tree (sidebar, folders, collections, search, moves) would have to hide it, and older clients would show it as an unsupported item.
- **A table of places of its own**: the search projection already reads every page's content when it changes; keeping the synced ids next to the indexed text avoids a second reader.
