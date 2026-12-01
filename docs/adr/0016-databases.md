# ADR 0016 — Databases: documents and table

- **Status**: accepted (slices 1 and 2, the table and the Notion import: done; the other slices of [amigne/trameo#17](https://github.com/amigne/trameo/issues/17): to come)
- **Date**: 2026-12-01
- Implements the model of [ADR 0007](0007-dossiers-tags-et-bases.md) with the single-source rule of [#4](https://github.com/amigne/trameo/issues/4) and the property format of [ADR 0014](0014-page-properties.md).

## Context

ADR 0007 fixed the model of databases: an item of the tree, rows that are real pages, one Yjs document per database holding the schema, the views and the values. This ADR records how the first slice stores and shows them.

## Decision

### Storage

- A database is an entry of the root document with `kind: "database"` (a known kind from now on). Its **rows are its child pages** (`kind: "page"`), with their own content documents, icons, covers and tags.
- **The database document** (id = the database item id) uses the **same maps as the root document** for properties, so `packages/workspace/src/properties.ts` reads and writes both without a second implementation:

```
properties: Y.Map<propertyId, Y.Map>    columns: ADR 0014 definitions (name, type, options, order)
pages:      Y.Map<rowId, Y.Map>         row values: "prop:<propertyId>" → value
```

- A column created in a database has `display: "always"`: an empty cell still shows on the row page.
- The value entry of a row is created on its first write (`ensureRow`): a row created on another device, or before the database document arrived, has none yet.
- A row page reads its custom properties from the database document (its Properties panel edits them there); every other page from its root entry (#4). Values left in the database document by a row moved away or purged are ignored.

### Interface

- **Creation**: "Nouvelle base de données" in the sidebar, "Ajouter une base de données" in the menu of a page or folder.
- **Table**: a "Nom" column (the row title, edited in place; Enter adds the next row) and one column per property, with the editors of the Properties panel (text, number, checkbox, date panel, option picker). Column headers have the property menu (rename, delete). "Ajouter une colonne", "Nouvelle ligne", "Ouvrir" (the row as a page) and the trash button on each row.
- **Sidebar**: a database is not expandable; its rows are shown in its table only.
- Older clients see a database as an unsupported item (ADR 0007) and its rows as its sub-pages.

### Import (slice 2)

- A Notion database (API connection) becomes a Trameo database: its columns come from the schema of its data sources, in Notion's order, even when no row fills them (status and select → select with their options and colors, multi-select → multi-select, people, files, relations and phone → text, formulas and rollups → the type of their results, created by/at → built-in). Tag-like multi-selects (`Tags`, `Étiquettes`…) stay workspace tags.
- The importer writes one database document per database (`write_database`): columns, then the values of its rows, which are left out of the root entries (#4). Columns are created per database, so two databases with a "Statut" column have two columns.
- Notion's zip export (CSV) still gives a page with a table, the rows as sub-pages.

## Consequences

- No server change: documents are authorized by the tree whatever the kind, and the projections ignore the database document for now (search and CSV export come with slice 7).

## Rejected options

- **Separate maps for database columns** (`schema`, `rows`): a second implementation of definitions, options, validation and deletion, for the same data.
- **Columns referencing the workspace properties only**: a database could not have a column of its own; taking a workspace property as a column (same id) comes with the moves of slice 6.
