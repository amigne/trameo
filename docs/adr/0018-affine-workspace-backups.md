# ADR 0018 — Importing AFFiNE workspace backups

- **Status**: accepted
- **Date**: 2026-12-02
- Extends [ADR 0010](0010-import.md) (import); replaces the plan of [amigne/trameo#3](https://github.com/amigne/trameo/issues/3) (restore a PostgreSQL dump of an AFFiNE server) for single workspaces.

## Context

Until now, AFFiNE content came in through per-document exports: the snapshot (`.snapshot.json`, BlockSuite blocks) or Markdown. Neither carries a whole workspace: tag names, sidebar folders and the links between documents that were exported separately are lost.

Several ways out of AFFiNE were reviewed (AFFiNE 0.27.5, `canary` source):

1. the desktop app's **Full Backup** (workspace settings › Storage and export), a `.affine` file;
2. the desktop app's local data folder, which holds the same database;
3. the AFFiNE server's HTTP API with a signed-in session (`/api/workspaces/:id/docs/:id` returns Yjs, `/blobs/v1/:name` the files);
4. a PostgreSQL dump of the AFFiNE server plus its storage folder (issue #3);
5. the real-time sync protocol (socket.io), same data as 3;
6. AFFiNE's MCP server, which only returns Markdown and cannot list documents;
7. the other per-document exports (HTML, PDF, PNG).

Only 1 to 5 carry a whole workspace with full fidelity. 1 is the only one that any user can produce, needs no network access to AFFiNE and no admin rights, and fits the existing "export, then import" flow.

## Decision

### Input

- The `affine` import source accepts a `.affine` file as well as a `.zip`. The importer tells them apart by content: a file starting with the SQLite header is a backup; anything else goes through the archive path as before.
- A backup is an nbstore SQLite database: `meta` (workspace id), `snapshots` and pending `updates` (one Yjs document per row), `blobs` (files by content hash, with their media type). Other tables (sync clocks, search index) are ignored.

### Reading untrusted SQLite

- The file is opened read-only and immutable (`mode=ro&immutable=1`), with `trusted_schema` off and `query_only` on. Only the three known tables are read, by name, after checking that they are tables.
- Each Yjs document is decoded on its own: a broken document becomes an empty page and a warning, not a failed import. Block nesting and folder nesting are bounded, and cycles are ignored.
- Files are read lazily from the database when the writer sends them; the size limit for attached files applies as for archives.

### Mapping

- **Documents**: the workspace root document (`meta.pages`) gives ids, titles, creation dates, tag ids and the trash flag. Trashed documents are skipped and counted in the report.
- **Content**: each page's flat `blocks` map (`sys:flavour`, `sys:children`, `prop:*`) is rebuilt into the JSON shape of a snapshot, flat keys (`prop:cells.r:c.text`) nested back, Yjs texts turned into deltas. The snapshot converter (`transfer/affine.py`) then does the block conversion, so both formats share one converter and one set of rules.
- **Tags**: tag options of the root document give the names and colors (`var(--affine-tag-<color>)`, or the chip and palette variables of newer versions; white and grey → gray, teal → green, magenta → pink). A tag that already exists in the Trameo workspace keeps its color.
- **Folders**: `db$folders` holds the sidebar tree (`folder` and `doc` nodes, a `parentId` and a fractional `index`). Folders become Trameo folders in AFFiNE's order, with their documents. Collections and tag shortcuts in the sidebar are not carried over (a warning says so).
- **Sub-pages**: AFFiNE shows, under each document in the sidebar, the documents it links to. A document in no folder becomes a sub-page of the first filed document that links to it or embeds it, walking the sidebar in order; its other citations stay page links. Documents reached that way from nothing stay at the root of the import folder, sorted by title.
- The import folder is named after the workspace (`Import AFFiNE — <name> — <date>`).

### Databases

- An AFFiNE database becomes a Trameo database (ADR 0016) under the page that shows it, and a `databaseView` block takes its place in the page. This holds for snapshots too: both paths give the converter a `database` callback that plans the database and its rows.
- Rows become pages of the database: title from the row text (a reference to a document gives its title, and the row page starts with the link), content from the row's children, creation date from `meta:createdAt`.
- Columns: `rich-text` → text, `number` → number, `progress` → number shown as a percentage (value / 100), `checkbox`, `date` and `created-time` → date, `link` → url, `select` and `multi-select` with their options and colors (`--affine-v2-chip-label-<color>` mapped to Trameo colors). `member` → person (#23): the backup has only AFFiNE user ids, with no name or e-mail. When the whole backup names a single account (a personal workspace), it is the account running the import (said in the report); with several, the column comes in empty and the report lists the ids (mapping them by hand: #26). `image` (one blob key) and `attachment` (blob keys with name, media type and order) → files (#24), the blobs coming with the import. Unknown types are skipped with a warning.
- AFFiNE stores a date as local midnight, in ms. Rounded to the nearest UTC midnight, it gives the chosen day in any time zone from UTC-12 to UTC+14.
- Views: `table` → table, `kanban` → board grouped by the same column, `calendar` → calendar on its start date column, other modes → table (warned). Hidden columns and widths are kept, and so are sorts and filters (`PlannedView.sorts` and `.filters`, written with option ids). An AFFiNE filter is a tree of `and` / `or` groups; Trameo's filters must all match. Conditions of `and` groups (nested ones included) are translated one by one: text `contains`, `doesNoContains`, `is`, `isNot`; number comparisons (progress divided by 100); date `before` / `after`; checkbox; `isEmpty` / `isNotEmpty`; select `isNotOneOf`, multi-select `doesNotContainOneOf` and `containsAll` give one filter per option; `isOneOf`, `containsOneOf` and `doesNotContainAll` only with a single option. What cannot be said this way (`startsWith`, `endsWith`, several options of an "any of", an `or` group of several conditions, a column not imported) is left out with a warning: the view then shows more rows than in AFFiNE, never fewer. A manual row order is not kept (warned). `write_database` now writes views (`PlannedView`), matching columns by name.

### Document properties

- `db$docProperties` holds, per document: `pageWidth` (`fullWidth` → page `width: "full"`), `isTemplate` (→ page `template: true`, ADR 0017), `journal` (a day → a "Journal" date property) and custom values under `custom:<id>`.
- Custom properties are defined in `db$docCustomPropertyInfo` (name, type, `isDeleted`). AFFiNE keeps every value as a string: `text` → text (an empty value stays on the page, empty), `number` → number, `checkbox` (`"true"`) → checkbox, `date` (`YYYY-MM-DD`) → date. Other types are skipped with a warning.

### AI chats

- An `affine:embed-ai-chat` block keeps the conversation as JSON in `messages`. It becomes an info callout "Discussion IA": each message under its author and time, its Markdown converted like an imported note.

### Whiteboards

- The canvas keeps BlockSuite's wrapper (`{"type": "$blocksuite:internal:native$", "value": …}`); the converter unwraps it for both formats.
- Blocks placed on the canvas (free text, images, embeds) are converted like page blocks; frame titles join the list of whiteboard texts. The drawing itself stays an imported block (ADR 0010).

## Consequences

- A whole AFFiNE workspace comes in with one file: folders, sub-pages, tags, creation dates, files and links between documents.
- The import needs AFFiNE's desktop app. A server-only setup can still use the per-document exports, or later the HTTP API (option 3).
- nbstore's schema is not documented. The importer reads only three tables and refuses a file without them with a clear message; a schema change in AFFiNE shows up as that message, not as corrupted pages.
- Real backups contain personal data: tests build their `.affine` files in code, and `*.affine` is ignored by Git.
- Collections become Trameo collections (ADR 0020), rules translated where Trameo can say them.
- Still open: member values of workspaces with several AFFiNE accounts (#26), shortcuts to collections or tags placed in sidebar folders (no equivalent: a Trameo folder holds pages). A self-hosted AFFiNE server database has the users, for an importer of its own (#27).
