# ADR 0010 — Import from other systems

- **Status**: accepted
- **Date**: 2026-11-30

## Context

To adopt Trameo, existing notes must come in without losing anything. The targeted systems are Obsidian, Notion, Joplin, AFFiNE and Confluence. They offer three ways to get data out:

1. **an export archive**: an Obsidian vault (folder of Markdown), Notion's "Markdown & CSV" or "HTML" export, Joplin's JEX or Markdown export, AFFiNE's "Snapshot" or Markdown export, the HTML export of a Confluence space;
2. **an API**: Notion, Confluence Cloud;
3. **nothing but the displayed page**: to copy and paste, which the editor already handles.

Constraints:

- import must never overwrite anything: it adds;
- what Trameo cannot display yet must be kept;
- connected clients must see the pages arrive, without reconnecting;
- an archive is untrusted data: crafted paths, decompression bombs, huge files.

## Decision

### What happens on import

- Import runs **on the server**, from an archive sent by the interface or by the API (`POST /api/v1/workspaces/{espace}/imports?source=…`, raw body). Write access to the workspace is required.
- Everything lands in **a new folder** "Import Obsidian — 30 nov. 2026", at the root of the workspace or under the chosen item. Importing again creates a second folder: nothing is merged or replaced.
- **Structure**: a folder of the archive becomes a Trameo folder. A page that has subpages (Notion, nested Joplin notebooks) becomes a page with its children.
- **Content**: Markdown is converted to Trameo blocks (ADR 0005, 0009), then written to each page's Yjs document. Internal links (`[[Note]]`, `[[Note#Titre]]`, Notion relative links, Joplin `:/id`) become page links. Attachments and images (`![[image.png]]`, `![](fichier.pdf)`) are uploaded as attached files (ADR 0008).
- **Metadata**:
  - the title comes from the file name, or from the YAML front matter (`title:`);
  - tags from the front matter and from notebooks become workspace tags (ADR 0007);
  - the creation date from the front matter is kept;
  - the rest of the front matter is kept at the top of the page, in an imported block.
- **The imported block** (`importedBlock`) keeps the **raw source** of everything Trameo cannot convert: HTML, YAML front matter, database as CSV, unknown syntax. It shows this source, its format and its origin, and it can be converted to text, copied or deleted. On export, it gives back its source as is. When Trameo can display this content, a new import will handle it; pages already imported keep the block.
- **Report**: at the end, the import gives the number of pages, folders and files created, of imported blocks, and the list of warnings (link not found, file too large, unrecognized syntax). The report remains available.

### Where and how it runs

- In the **API process**, as a background task, one import at a time per instance (the next ones wait). Reading and conversion happen in a thread; writing goes through the sync hub.
- Pages are written in an order that never leaves an orphan link:
  1. attached files;
  2. page content (new documents, written directly to the database);
  3. **a single** update of the tree and tags.
     This last one goes through the hub (`SyncHub.apply_server_update`): connected clients receive it, and the projections (tree, permissions, file references) are updated as for a change coming from a client.
- **Tracking**: table `import_jobs` (state, progress, report, warnings). `GET /api/v1/imports/{id}` gives the state. An import interrupted by a restart is marked "interrupted" at the next startup: it is restarted by sending the archive again.
- The archive is kept for the duration of the import in `TRAMEO_FILES_DIR/imports/`, then deleted.

### Archive security

- Nothing is ever extracted to disk: each entry is read in memory, by its normalized name (`..`, absolute paths and Windows drives rejected). The only exception: the parts of a Notion export split into several `.zip` files are copied, chunk by chunk and within their declared size, into an anonymous temporary file in the imports folder, never in memory.
- Limits: archive size (`TRAMEO_MAX_IMPORT_MB`, 500 MB by default), total uncompressed size (ten times the archive, 5 GB at most), number of entries (50,000), size of a page (5 MB of text). The maximum size of an attached file (`TRAMEO_MAX_UPLOAD_MB`) applies to each attachment; an attachment that is too large is skipped and reported.
- Imported HTML is never interpreted by the interface: it is shown as text in the imported block.

### Sources

| Source   | Archive                                                                                                                                         | What is recognized beyond Markdown                                                                                                                          |
| -------- | ----------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Markdown | zip of `.md` files                                                                                                                              | YAML front matter, relative links, images                                                                                                                   |
| Obsidian | zip of the vault                                                                                                                                | `[[links]]`, `![[embeds]]`, `> [!type]` callouts, `==highlight==`, `#tag` tags, task statuses, `📅`                                                         |
| Notion   | "Markdown & CSV" export (zip, including nested zips)                                                                                            | identifiers in names, subpages, `<aside>` (callouts), databases as CSV (table)                                                                              |
| Joplin   | JEX export, or "Markdown + Front Matter"                                                                                                        | notebooks, tags, `:/id` resources                                                                                                                           |
| AFFiNE   | full workspace backup (`.affine`, [ADR 0018](0018-affine-workspace-backups.md)), snapshots (`.snapshot.json` and `assets/`), or Markdown export | BlockSuite blocks (text, lists, code, callouts, images, attachments, tables, links between documents); database as a table; whiteboard as an imported block |

### Notion connector (8c-3)

Notion can also be imported **through its API**, which is more faithful than its Markdown export: colors, columns, database properties, files and links between pages arrive as they are.

- **Token**: that of an internal connection created by the user and shared with the pages to import (`POST /api/v1/workspaces/{espace}/imports/notion`, body `{"token": …}`). It is checked before the import is created (`GET /users/me`), then lives only in memory, in the import queue, until the import ends. It is written neither to the database, nor to the log, nor to the report. A restart loses it: the import is then "interrupted", and the user restarts it.
- **Reading**: search for everything the connection sees (pages and data sources), the content of each page block by block, databases and their rows. The API version is pinned (`2026-03-11`). 429 and 529 responses are retried after `Retry-After`.
- **Tree**: a subpage is placed where it appears in its parent's content, including in a column or a collapsible block. A page whose parent is not shared lands at the root of the import folder.
- **Databases**: a page with a table of its rows (one column per property), the rows as subpages. A row's properties are kept at the top of its page, in a YAML imported block, until page properties exist (amigne/trameo#4).
- **Files**: those hosted by Notion have a signed URL valid for one hour; they are downloaded as soon as their block is read, into a folder specific to the import (`TRAMEO_FILES_DIR/imports/<import>/`), deleted at the end. The token is not sent to the file host. Files hosted elsewhere stay links: the server does not fetch a URL chosen by the imported content.

The writing engine is the same as for an archive: only reading the source changes.

Next comes the **Confluence** import (HTML export of a space, then API), tracked in amigne/trameo#5. The Notion HTML export is no longer planned: the connection replaces it.

## Consequences

- Markdown-to-blocks conversion now exists on the server side (`trameo.transfer`). It must follow the base blocks: a new block that has a known Markdown syntax must be added to the converter, and checked by a round-trip case.
- A large import occupies the API process (conversion in a thread): one import at a time.
- A client's undo history does not contain the import: it is undone by deleting the folder.

## Rejected options

- **Notion connection through OAuth** (public integration): every Trameo server would have to be registered with Notion, with a public redirect URL. The internal connection works for any server, even without access from the Internet.
- **Keeping the Notion token for later imports**: it gives access to everything the connection sees. Asking for it again at each import is safer, and an import is not a synchronization.

- **Import in the browser**: it would work offline, but a vault of several gigabytes does not fit in a tab, and attached files would cross the network twice.
- **Import in the worker**: the worker does not have the sync hub, and connected clients would only see the tree change after reconnecting. To be revisited if imports become heavy enough to slow down the API; a channel (`LISTEN/NOTIFY`) to the hub will then be needed.
- **Merging with existing pages**: there is no reliable way to know that an imported note "is" an existing page. One folder per import is simple to understand, and simple to undo.
- **Dropping what is not recognized**: contrary to the goal. The imported block costs little, and nothing is lost.
