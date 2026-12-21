# ADR 0016 — Databases: documents and table

- **Status**: accepted (slices 1 to 6: table, Notion import, number formats and descriptions, view settings, other views, database block, moves in and out: done; CSV export done; the other slices of [amigne/trameo#17](https://github.com/amigne/trameo/issues/17): to come)
- **Date**: 2026-12-01
- Implements the model of [ADR 0007](0007-folders-tags-and-databases.md) with the single-source rule of [#4](https://github.com/amigne/trameo/issues/4) and the property format of [ADR 0014](0014-page-properties.md).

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

- A Notion database (API connection) becomes a Trameo database: its columns come from the schema of its data sources, in Notion's order, even when no row fills them (status and select → select with their options and colors, multi-select → multi-select, people, files, relations to databases not imported and phone → text, formulas and rollups not kept → the type of their results (see below for relations and rollups between imported databases), created by/at → built-in). Tag-like multi-selects (`Tags`, `Étiquettes`…) stay workspace tags.
- The importer writes one database document per database (`write_database`): columns, then the values of its rows, which are left out of the root entries (#4). Columns are created per database, so two databases with a "Statut" column have two columns.
- Notion's zip export (CSV) still gives a page with a table, the rows as sub-pages.

#### Relations and rollups between imported databases (2026-12-17, [#418](https://github.com/amigne/trameo/issues/418))

Since relation columns ([ADR 0014](0014-page-properties.md), #318), reverse relation columns ([ADR 0054](0054-reverse-relations.md)) and rollup columns ([ADR 0055](0055-rollups.md)) exist, the import keeps the links between the databases it imports:

- **Second pass.** Once every database and row of the import is known (after discovery, before the conversion of the pages), the reader decides which relations and rollups it keeps. The columns they name get their property ids in the plan (`PlannedColumn.property_id`), so that a column of one database document can name a column of another before either is written.
- **Relations.** A Notion relation whose target database (by `database_id`, else `data_source_id`) is imported becomes a relation column with `relationTo` = the imported database. Its values are the imported rows of that database; a page that is not imported is left out of the value.
- **Two-way relations** (`relation.type: "dual_property"`): the first side met is the stored relation; its synced property (`dual_property.synced_property_id`, else `synced_property_name`) on the other database becomes a reverse relation column (`source`, `sourceProperty` = that relation), with no value. A link is never stored twice.
- **Rollups.** A Notion rollup becomes a rollup column (`rollupRelation`, `rollupColumn`, `rollupFunction`, no value) when its relation is kept (as a relation or a reverse relation column), its function has an equivalent, and that function applies to the column it reads (`rollup_type` over its value type). The title, a formula or another rollup cannot be read.

  | Notion                 | Trameo             |
  | ---------------------- | ------------------ |
  | `count`                | `count`            |
  | `not_empty`            | `countFilled`      |
  | `empty`                | `countEmpty`       |
  | `unique`               | `countUnique`      |
  | `percent_checked`      | `percentChecked`   |
  | `percent_not_checked`  | `percentUnchecked` |
  | `sum`                  | `sum`              |
  | `average`              | `average`          |
  | `min`, `earliest_date` | `min`              |
  | `max`, `latest_date`   | `max`              |
  | `date_range`           | `range`            |
  | `show_original`        | `list`             |

- **Fallbacks, unchanged.** A relation to a database that is not imported stays text (the titles of the linked pages that are imported). A rollup with another function (`median`, `range` of numbers, `percent_empty`, `count_values`, `show_unique`, `checked`, per-group counts…), over a relation that is not kept, or whose function does not apply, keeps the type of its results, with the values Notion computed.
- Only the import writes these definitions (`PropertyWriter.linked_column`, for a database document it has just created); any other write path still refuses to create reverse relation and rollup columns.

### Number formats and descriptions (slice 2bis)

- A number property may have a `numberFormat` in its definition: `thousands`, `percent` (0.5 shows 50 %), or an ISO 4217 currency code (`EUR`, `CHF`, `USD`…); `plain` is the default and is not written. The value stays a plain number; only its display changes, in the interface locale (`450,00 €`). The field shows the formatted value and the plain number while it is edited. "Format" in the property menu chooses it, for database columns and page properties alike. Notion formats are imported (`euro` → `EUR`, `number_with_commas` → `thousands`…).
- A page entry may have a `description` (plain text, at most 2,000 characters), a built-in attribute of the page as decided in #4. The database view shows it under the title, editable in place; the Notion database description is imported into it.

### Views (slice 3)

```
views: Y.Map<viewId, Y.Map>
  name, type (table | list | board | gallery | calendar), order
  sorts    JSON [{ property, direction }]        replaced as a whole
  filters  JSON [{ property, op, value? }]       all must match
  hidden   JSON [propertyId]
  widths   Y.Map<propertyId | "title", px>       one key per column
  group    propertyId (board), date propertyId (calendar)
```

- A database without views shows a default table view; its settings are written under the fixed id `default`, so two devices changing it offline write the same entry.
- Filters by type: text (contains, is, empty…), number (=, ≠, <, >, ≤, ≥), date (on, before, after a day), select (is, is not), multi-select (contains), checkbox (checked or not); an incomplete filter is ignored. Sorts compare numbers, days, the option order of selects and titles (natural order); empty values come last in both directions. Filtering and sorting run on the device (`applyView`), offline included.
- Rows added in a view stay shown until its filters change, so that a new row does not vanish while it is filled in.
- The last view opened is remembered per device.

### Other views (slice 4)

- **List**: one line per row, its shown values on the right.
- **Board**: lanes by a select column (the view's `group`, else the first select column), in option order, then "Sans …" for rows without a value. Dragging a card to a lane sets the value; "Nouvelle carte" creates a row with the lane value and opens it.
- **Gallery**: cards with the cover of the row page (else its icon), its title and shown values.
- **Calendar**: a month from Monday, rows on the days of a date column (the view's `date`, else the first date column), periods on each of their days (62 at most). Dragging a card to a day moves the date, keeping its time and the length of a period; "+" on a day creates a row on that day. Rows without a date are listed under the month.
- Filters, sorts and hidden columns apply to every view type. Card drags use the browser's drag and drop; the table stays the way to edit every cell from the keyboard.

### Database block (slice 5)

- Block `databaseView` (core module): `{ databaseId, viewId }`. "/database" creates a database as a child of the page (so it is also in the sidebar, under the page) and shows it; "/linked-database" shows an existing one, chosen from a search list. Several blocks may show the same database, each with its own view.
- The editor receives a `DatabaseHost` (like the hosts of files, pages and people): it searches the databases and draws a view (`Embed`). The block only stores the ids; the view is the same component as the database page (tabs, settings, table and other views). In a read-only page another view can be looked at without being saved.
- Events inside the block are left to the view (`stopEvent`), and the table tools of the editor ignore its table.
- Markdown: a link to the database page. Notion "child database" blocks become this block when the database is imported.

### Moves in and out (slice 6)

- A move that changes where the custom values of a page live (into a database, out of one, from one database to another) carries them (`transfer.ts`): same id and type, transferred without question; same name and type, suggested as a match; no equivalent, created in the destination with the same id (default) or dropped; a required column without value, asked. With no question, the page moves at once.
- Writes follow #4: values in the destination, then the parent, then the source cleared. Choices are matched by id, then by name; missing ones are added to the destination property.
- A workspace property can be taken as a column ("Ajouter une colonne" lists them): its definition is copied with the same id, options included, so its values follow moves silently. A column kept on the way out becomes a workspace property the same way.
- Columns can be **required** (`required: true` in the definition). The interface asks the value before a page enters; a missing value (offline device, import, API) is flagged in the table, never assumed impossible.
- Only pages become rows: a folder or a database dropped on a database is refused. "Déplacer vers…" in the page menu is the way out, since the sidebar does not list rows.
- **Several pages at once** (#17):
  - **Selecting.** In the sidebar, Ctrl/⌘-click adds or removes an item (the open page joins the selection) and Shift-click selects a range; Escape clears. In a table, rows have checkboxes, with "select all" in the header. A bar offers "Déplacer…" and "Corbeille".
  - **Moving.** Dragging a selected item moves the whole selection. A page whose parent is selected goes with it. Pages land one after the other, in tree order (`movePages`).
  - **One question for all.** The plans of the pages are merged by property (`mergePlans`), and each line says how many pages it concerns. The answers apply to every page: a value asked for a required column only fills the pages that lack it (`decisionsFor`). Folders and databases in a selection moved into a database stay where they are.
- Not done yet: an API move strategy. Restoring from the trash keeps the parent, so the source does not change.

### CSV export (slice 7, first part)

- `GET /api/v1/pages/{database}/csv`: "Nom" then the columns in order, one line per row in the order of the database (trash excluded); option names, dates as ISO `start/end`, checkboxes "Oui"/"Non", empty cells for missing values. UTF-8 with a BOM, so that spreadsheets read the accents. "Exporter en CSV" in the database menu, for readers too.
- Search over database values waits for the search projection (not built yet).

## Consequences

- No server change: documents are authorized by the tree whatever the kind, and the projections ignore the database document for now (search and CSV export come with slice 7).

## Rejected options

- **Separate maps for database columns** (`schema`, `rows`): a second implementation of definitions, options, validation and deletion, for the same data.
- **Columns referencing the workspace properties only**: a database could not have a column of its own; a workspace property can be taken as a column instead (same id, slice 6).
