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
- **All places are equal**: there is no "original". Removing a synced block from a page removes that place only; the content stays for the others, and for undo. A content no page shows any more is kept for now (a later clean-up may remove it).

### Editing

- The editor receives a `SyncedHost` (like the hosts of files, pages and databases). Its `Embed` draws a `PageEditor` of the content with the hosts of the page around it: links, files, mentions, dates, databases and the templates of the slash menu work inside a synced block. Events inside the block stay in it (`stopEvent`), and the undo history is the content's own.
- **A synced block inside a synced block** works; one shown inside itself (directly or not) is not drawn again: the host carries the contents around it (`ancestors`).
- **Interface**: "/synced" creates an empty synced block. A border shows on hover; the bar above has "Copy and sync" (copies the block to the clipboard), "Other places" (the pages that show it) and "Detach this copy" (replaces this place with ordinary blocks holding the current content; the other places stay synced).
- **Turn into synced block** ([#34](https://github.com/amigne/trameo/issues/34)): a button of the selection bar, also shown over a block selected with its handle (`ToolbarItem.blocks`). It takes the whole blocks the selection touches, widened until their parent accepts a synced block in their place (list items give their list, cells their table), writes them into a new content (`SyncedHost.createFrom`), then replaces them with one `syncedBlock` in one transaction: one step of the page's undo history, which puts the blocks back. A synced block alone is not offered. If the blocks changed while the content was written, the page is left as it is.
- A read-only page shows a read-only content. The edit stamps of ADR 0022 are not recorded for a synced content yet.

### Rights

- **Same workspace only.** The content belongs to the workspace whose root document registers it, and is read and written with the rights on that workspace (the server projects it with the tree as an entry of kind `synced`, `page_owners` included).
- A synced block pasted into a page of another workspace is not drawn ("belongs to another workspace"); the server never expands it either (search, export), so a page cannot reveal what its readers may not read.

### Search, export and other places

- **The text of a page includes the synced blocks it shows** (expanded before conversion, `expand_synced`), and the content itself is never a search result. When a content changes, the pages that show it are indexed again.
- **Markdown export** (and the zip) renders the content at every place. The converters of `syncedBlock` render its children: the expanded content, nothing otherwise (`fixtures/blocks/blocs-synchronises.json`).
- **Other places**: `page_search.synced_ids` (migration `0003_search_and_admin`) holds the synced contents each page shows; `GET /api/v1/pages/{syncId}/synced-locations` gives the pages that show one, directly or inside another synced block. It needs the network, and a page changed in the last seconds may be missing for a moment.

### Imports

- **Notion**: a `synced_block` and its copies (`synced_from`) show one Trameo synced content, written once by the import. A copy whose original was not shared with the connection still gets its content (read through the original's id), shared with the other copies of the same original.
- **Obsidian transclusions** (`![[Page#Heading]]`) are not synced blocks: they show part of another page. Left for later.

### Backups and restore

- The content documents are documents like the others: saved, restored and checked with them (ADR 0012, 0019).

## Consequences

- One more document per synced block; the root document holds one small entry each.
- The server reads the synced contents a page shows when indexing or exporting it (one read per content, cycles cut, eight levels at most).

## Rejected options

- **The content inside the original page**, the copies pointing to a block of that page: `y-prosemirror` binds an editor to a whole fragment, not to part of one; and the original page would carry the rights and the lifetime of every copy.
- **The content as an item of the tree** (`kind: "synced"`): every list of the tree (sidebar, folders, collections, search, moves) would have to hide it, and older clients would show it as an unsupported item.
- **A table of places of its own**: the search projection already reads every page's content when it changes; keeping the synced ids next to the indexed text avoids a second reader.
