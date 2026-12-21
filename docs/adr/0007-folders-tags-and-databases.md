# ADR 0007 — Folders, tags and the database model

- **Status**: accepted (folders and tags: done; databases: table done, see [ADR 0016](0016-databases.md); the rest in phase 2)
- **Date**: 2026-11-30

## Context

Pages already nest as subpages, as in Notion and AFFiNE. We also need:

1. **folders**, to organize without writing content;
2. **tags** specific to each workspace, assignable to pages;
3. a model for **Notion-style databases** (phase 2). Databases touch the same place as folders and tags (the tree and what is attached to a page): their model is set now, so that folders and tags do not have to be reworked.

All this data must work offline and merge without conflict, like the rest of the root document.

## Decision

### Folders: a type of tree item

Each entry of `pages` (root document) gets a `kind` field: `page` or `folder`. An entry without this field (schema 1) is a page: nothing needs migrating. The schema moves to version 2.

- A folder has a title, an icon, a place in the tree and a trash, like a page, but no content document.
- Subpages remain possible. Pages and folders nest freely: a CRDT cannot guarantee a nesting constraint against two simultaneous moves, and the flexibility suits the use.
- Opening a folder shows its content as a list (title, type, tags, creation date).

**Unknown types.** A `kind` that a version does not know (`database`, later others) is kept intact. The item appears in the tree as "not supported"; it can be moved, renamed or put in the trash, and these operations only touch the common fields. This is what will allow databases to be added without breaking devices still on an earlier version.

### Tags: defined in the root document, one key per tag on the page

```
tags: Y.Map<tagId, Y.Map>   { name, color, createdAt }
pages[id]["tag:<tagId>"] = true
```

- **One key per tag**, not a list or a submap. Two devices that tag the same page offline write two different keys: both additions survive. A list would duplicate, and a submap created on the fly by two devices would lose one of the two.
- **Homonyms merged on read.** Two offline devices can each create a "Reading" tag. Client and server then read a single tag: the one with the smallest id, to which the pages of the other are attached. The comparison ignores case and extra spaces.
- **Deletion.** Deleting a tag removes its definition and its keys on every page, in one transaction. A key that arrives afterwards from an offline device designates a missing tag: it is ignored.
- **Colors**: a name among eight (`gray`, `red`, `orange`, `yellow`, `green`, `blue`, `purple`, `pink`). The interface derives the shades of both themes from it.
- Simple tags, not hierarchical. A hierarchy (`project/trameo`) can be added later by a naming convention without changing the format.
- The server projects tags into `tags` and `page_tags` (search, export, API): `GET /api/v1/workspaces/{id}/tags`.

### Databases (phase 2): the chosen model

- **A database is a tree item** (`kind: "database"`). Its rows are child pages of the database, each hidden in the sidebar. Each row is a real page, with its content document.
- **One Yjs document per database** holds:
  - the **schema**: the properties, with type, options, order and version;
  - the **views**: type (table, board, calendar, gallery, list), filters, sorts, grouping, visible columns and widths;
  - the **values**, row by row and cell by cell (`Y.Map<row, Y.Map<property, value>>`).
- **Why the values are in the database and not in each page**:
  - a view is shown by opening a single document, instead of one per row;
  - filters and sorts work offline, on the device;
  - two people editing two cells do not get in each other's way, because Yjs merges cell by cell.
- **"Database view" block.** A registry block shows a view of a database in the middle of a page ("inline" database, linked views).
- **Property types.** In phase 2: text, number, select, multi-select, date or date range, checkbox, URL, e-mail, person, created time, edited time, created by. In phase 3: relation, rollup, formula. Changing a property's type goes through a declared conversion.
- **Workspace tags.** A property of type "Workspace tags" reads and writes the pages' `tag:<id>` keys: a single kind of tag, whether the page is a database row or not.
- **Projection.** The server projects the values into PostgreSQL for search, CSV export (and therefore the mirror in open files) and the API. The client remains the source of truth.
- **Permissions.** Those of the workspace. Per-row permissions will come with per-page restrictions (phase 3).

## Consequences

- A device still on schema 1 sees folders as pages. Opening a folder on such a device would create an empty content document for it: this is harmless, and tolerance of unknown types avoids this case for future types.
- The list a folder shows (`ItemList`) is the first table view; the database table will reuse its form.
- A very large database (tens of thousands of rows) would make a large document. It can be split (by ranges of rows) without changing the row-page model.
- The root document now carries the tags: it grows with their number, which stays small (a few hundred tags at most).

## Rejected options

- **Folders outside the tree** (separate collections, like AFFiNE's "Organize"). Two trees to keep up to date and synchronize, for a use the tree already covers.
- **Leaf pages only** (Obsidian, Joplin): existing subpages would have had to be converted, and both Notion and AFFiNE keep this mechanism.
- **Tags as a list** (`tags: string[]`): simultaneous additions duplicated or lost.
- **Tags by name, without an id**: renaming a tag would require rewriting every page that carries it, and a rename concurrent with an addition would make it reappear under the old name.
- **Property values in each row's document**: a table of a hundred rows would need a hundred documents to show, and filters would not work without them.
