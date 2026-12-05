# ADR 0029 — Markdown export of a whole workspace

- **Status**: accepted
- **Date**: 2026-12-05
- Implements [amigne/trameo#12](https://github.com/amigne/trameo/issues/12).

## Context

Until now only one page at a time could leave Trameo (`GET /api/v1/pages/{id}/markdown`, or `/archive` with its attached files). The roadmap promises, in phase 1, that a whole workspace can be taken out as open files: to leave Trameo, to read one's notes without it, or to move them to another instance. The archive must be readable by Obsidian and by Trameo's own import ([ADR 0010](0010-import.md)).

## Decision

### Layout of the archive

- One zip, everything inside a directory named after the workspace (unzipped, it is an Obsidian vault).
- **A folder is a directory. A page (or a database) is `Title.md`; when it has children, they go in a `Title/` directory beside the file** — the layout of Notion's export, which the import already understood for Notion. The import now reads it for the `markdown` and `obsidian` sources too (an Obsidian "folder note" kept outside its folder becomes the page of that folder's notes).
- File names are the titles made valid on Windows, macOS and Linux (`/\:*?"<>|` and control characters replaced, no leading dot, no reserved Windows name, 120 characters at most). Siblings whose names differ only by case get ` (2)`, ` (3)`… so nothing is overwritten on a case-insensitive disk.
- The trash, and everything under a trashed item, is left out. Templates are exported like other pages. A kind this version does not know is left out unless it has children (then it is a directory).
- **Attached files** go in a `fichiers/` directory beside the pages that cite them, under the name of the single-page export (`fichiers/<8 characters of the id>-<name>`). The links written by the blocks are therefore already relative and identical to the single-page export. A file cited from several directories is copied in each of them; `fichiers` is never used as a page or folder name. A file of another workspace goes in only if the person who asked may read it (same rule as the page archive, ADR 0008). A file not yet uploaded by its device is counted as missing in the report.

### Content of a file

- A **YAML front matter**: `title`, `icon`, `created`, `updated` (ISO 8601, UTC), then what the single-page export already writes: `tags`, `aliases`, `description`, `journal`, `cover`, and the properties (ADR 0014, 0017). The import reads `title`, `icon` (an emoji or `icon:<name>[:<color>]`; other tools' icon names are ignored), `created` and `updated` back.
- No `# Title` heading: the title is the file name and the front matter, as in Obsidian.
- The body is the page's Markdown, converted on the server by the block modules (same conversion as the single-page export; synced blocks are expanded at each place, ADR 0028).
- **Links between pages become relative links to the files** (`../Notes/Idées.md#une-idée`, spaces and parentheses percent-encoded). This is done by an optional `page_target` given to the server's Markdown serializer (`MarkdownContext.page_link_target`), used by the page links and database views, and by rewriting link marks to `/p/<id>`. A link to a page outside the export (trash, another workspace) keeps the application address.
- A **database** is a page whose body is a Markdown table of its rows (name linking to the row's file, then one column per property); its rows are files in its directory, with their column values in their front matter.

### Where it runs

- **In the worker**, as the issue asks: reading every page of a large workspace and writing a big zip should not hold the API. The worker reads the documents from the database (the hub writes every change there), so it does not need the hub. Code: layout and front matter in `trameo.documents.markdown_export` (pure, also meant for the open-files mirror), reading and zip writing in `trameo.jobs.exports`.
- `POST /api/v1/workspaces/{id}/exports` creates an `export_jobs` row and defers `trameo.export_workspace`. Asked again while waiting, it returns the same export. `GET /api/v1/exports/{id}` gives the progress; `GET /api/v1/exports/{id}/archive` downloads the zip.
- **Only the owners of a workspace may export it** (the `manage` action): the archive holds the whole workspace at once and leaves the instance without any access control, which is a decision for those who manage the workspace. Editors and readers still export a page at a time.
- **An export belongs to the owner who asked for it**: only they see it in `GET /api/v1/workspaces/{id}/exports` and download it, and only while they are still an owner.
- The archive is written to `TRAMEO_FILES_DIR/exports/<id>.zip` (through a temporary file) and **kept a day**. An hourly job marks older ones as expired and deletes them, marks exports still running after six hours as failed (stopped worker), and forgets the rows after a month. The backup does not copy this directory.

### Interface

"Export as Markdown…" in the workspace menu, shown to owners only: a short explanation, "Prepare the export", progress, then the report (pages, folders, files, missing files), the expiry time and "Download".

## Consequences

- The import's structure rule changes for Obsidian vaults: `Note.md` next to a `Note/` directory now makes the notes of that directory subpages of `Note` instead of a separate folder.
- `synced_loader` and `readable_file` move from `trameo.api.bootstrap` to `trameo.jobs.reading`, shared by the API and the worker (which may not import the API).
- The order of siblings is not kept: file systems sort by name, and so does the import.

## Options considered

- **Export in the API process**, like the import: simpler (no queue), but a large workspace would hold an API worker and the HTTP request; the import needs the hub, the export does not.
- **One `fichiers/` directory at the root** with `../` links: one copy of each file, but every link written by a block would have to be rewritten after the conversion. Copies beside the pages keep the conversion of the single-page export unchanged.
- **Obsidian's "folder note inside" layout (`Page/Page.md`)**: understood by fewer tools, and a page without children would change place as soon as it gets one.
- **Wikilinks (`[[Page]]`)**: Obsidian reads them, but other Markdown tools and renderers do not; relative Markdown links are read by Obsidian, by the import and by any viewer.
