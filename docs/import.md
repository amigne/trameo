# Importing notes into Trameo

Trameo imports notes from Obsidian, Notion, Joplin, AFFiNE, and any folder of Markdown files. The technical choices are explained in [ADR 0010](adr/0010-import.md).

There are three ways to do it, from the simplest to the most automated:

| Method                                                                         | For whom                  | Available                 |
| ------------------------------------------------------------------------------ | ------------------------- | ------------------------- |
| [Export, then import from the interface](#1-export-then-import)                | everyone                  | yes                       |
| [Send the archive through the Trameo API](#2-import-by-script)                 | scripts, repeated imports | yes                       |
| [Read the source system's API directly](#3-import-from-the-source-systems-api) | Notion                    | yes (Confluence: to come) |

## What to know before you start

- **Nothing is replaced.** Each import creates a **new folder**, for example "Obsidian import — Mon coffre — Nov 30, 2026", at the root of the current workspace. To start over, delete this folder, then import again.
- **You need the right to edit the workspace** (owner or editor).
- **Maximum size of an archive:** 500 MB by default (`TRAMEO_MAX_IMPORT_MB`). An attachment larger than the attached file limit (`TRAMEO_MAX_UPLOAD_MB`, 100 MB by default) is skipped, and reported in the report. So is a note (Markdown, canvas, Joplin item, AFFiNE snapshot) over 20 MB. A page with more than 5 MB of text is kept whole as raw Markdown, in an imported block.
- **Unpacked content:** at most 50,000 entries, and at most 5 GB in all, without exceeding ten times the size of the archive.
- **Storage quota:** the attached files of an import count towards the quota of the person who imports (`TRAMEO_STORAGE_QUOTA_MB`). Once the quota is reached, the following files are skipped and listed in the report; the pages are imported all the same.
- **Nothing is lost.** What Trameo cannot display yet (HTML, nested header values, canvases, unknown syntax) becomes an **imported block**, which keeps the original source. You can copy it, turn it into a code block or delete it.
- **The report** at the end of the import lists the pages, folders, files and tags created, as well as the warnings (link not found, file too large…).
- The import runs on the server. You can close the window while it runs: it goes on.

## 1. Export, then import

In Trameo: workspace menu (at the top of the sidebar) › **Import notes…**, choose the source system, then the archive.

### Obsidian

1. Close Obsidian, or wait for the sync to finish.
2. Compress **the vault folder** into a `.zip`:
   - Windows: right-click the folder › _Send to_ › _Compressed (zipped) folder_;
   - macOS: right-click › _Compress_;
   - Linux: `zip -r coffre.zip "Mon coffre"`.
3. In Trameo, choose **Obsidian**, then the archive.

The `.obsidian/` folder (settings, plugins) and the `.trash/` trash are ignored.

| In Obsidian                                             | In Trameo                                                                                                                                                  |
| ------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Folders                                                 | folders                                                                                                                                                    |
| `[[Note]]`, `[[Note\|alias]]`, `[[dossier/Note]]`       | page links                                                                                                                                                 |
| `[[Note#Titre]]`                                        | link to this heading of the page                                                                                                                           |
| `[[Note#^bloc]]`                                        | link to this block of the page (#37)                                                                                                                       |
| `texte ^bloc`, `^bloc` alone after a block              | block identifier (target of `#^bloc` links)                                                                                                                |
| `![[image.png]]`, `![[document.pdf]]`                   | image, PDF, video, audio or attached file                                                                                                                  |
| `![[Autre note]]`, `![[Note#Titre]]`, `![[Note#^bloc]]` | link to the note, the heading or the block; the content is not copied (#37)                                                                                |
| `> [!warning]- Titre`                                   | callout (tone, title, collapsible)                                                                                                                         |
| `==surligné==`                                          | highlight                                                                                                                                                  |
| `#tag` in the text, `tags:` in the header               | tags of the page                                                                                                                                           |
| `- [/]`, `- [-]`, `- [>]`…                              | task in progress, cancelled, or status kept                                                                                                                |
| `📅 2026-12-01`                                         | due date of the task                                                                                                                                       |
| `$x^2$`, `$$…$$`                                        | formulas                                                                                                                                                   |
| `[^1]`                                                  | footnotes                                                                                                                                                  |
| YAML header (`aliases`, `status`…)                      | page properties (number, date, checkbox, link, list…); an empty value keeps the property on the page, empty (ADR 0017); nested values in an imported block |
| `banner` / `cover` (Banners, Pixel Banner)              | page cover (image from the vault or `https` address), with its position (`banner_y`, `banner-y`)                                                           |
| `.canvas` files                                         | page with the canvas kept as JSON                                                                                                                          |

A single line break stays a line break, as in Obsidian.

### Notion

For Notion, prefer the **Notion connection** ([section 3](#3-import-from-the-source-systems-api)): it brings over the colors, the columns, the database properties and the files, with no export to download. The archive is still possible:

1. **Settings** › **Workspace** › **General** › **Export all workspace content** (or, for a single page: the page's `•••` menu › **Export**).
2. Format: **Markdown & CSV**. Check **Include subpages** and **Create folders for subpages**.
3. Notion sends a download link by email. Import the `.zip` as it is, without unpacking it, even if it holds several parts (`Part-1.zip`…).

| In Notion                      | In Trameo                                                    |
| ------------------------------ | ------------------------------------------------------------ |
| Pages and subpages             | pages and subpages (the identifiers are removed from titles) |
| Links between pages            | page links                                                   |
| Callouts (`<aside>`)           | callouts, with their emoji                                   |
| Databases                      | page with a table; its rows are the subpages                 |
| Images and files of the export | attached files                                               |
| Images hosted elsewhere        | imported block (Trameo does not download external images)    |

The views and formulas of the databases are not brought over: databases will come in phase 2.

### Joplin

1. **File** › **Export all** › **JEX - Joplin Export File**.
2. In Trameo, choose **Joplin**, then the `.jex` file.

| In Joplin                   | In Trameo                       |
| --------------------------- | ------------------------------- |
| Notebooks and sub-notebooks | folders                         |
| Notes                       | pages, with their creation date |
| Tags                        | tags                            |
| Resources (`:/identifiant`) | attached files                  |
| Links to other notes        | page links                      |

The **MD - Markdown + Front Matter** export (a folder) works too: compress it into a `.zip` and choose **Joplin**. JEX is still better, as it keeps the tags and the links between notes reliably.

### AFFiNE

Two options: the **full backup** of a workspace (recommended), or the export document by document.

**Full backup of a workspace (recommended)**

1. In the AFFiNE **desktop app**, open the workspace (local, or synced with an AFFiNE server). Workspace settings › **Storage and export** › **Full Backup**. For a synced workspace, AFFiNE first offers to download everything: accept, then start the backup. You get a `<workspace name>_<identifier>.affine` file.
2. In Trameo, choose **AFFiNE**, then this `.affine` file.

The whole workspace lands in the import folder, named after the workspace ("AFFiNE import — IT — Dec 2, 2026"):

- the **folders** of the AFFiNE sidebar become folders, in the same order, with their documents;
- a document filed in no folder, but cited by a filed document (link or embedded document), becomes its **subpage**, as AFFiNE shows it under that document in the sidebar. If several documents cite it, it goes under the first one, in sidebar order, and the other citations stay links;
- the other documents land at the root of the import folder;
- **tags** keep their name and color (a tag that already exists in the workspace keeps its own); the **creation date** is kept;
- all **attached files** (images, PDFs…) are brought over;
- the **custom properties** of documents (text, number, checkbox, date) become page properties; the date of a **journal** page becomes the "Journal" property;
- **full width** is kept, and AFFiNE **templates** become page templates;
- documents in the AFFiNE **trash** are not imported (the report counts them);
- **collections** become Trameo collections, with their list of pages added by hand. Their rules on tags, creation date, title and custom properties (text, number, checkbox, date) are brought over; the others (favorites, journal, modification date, "Last 7 days"…) are listed in the report, and the collection then shows more pages, never fewer;
- shortcuts to collections or tags filed in the sidebar folders are not brought over.

The content of the documents is converted as for the snapshot (table below). On a whiteboard, the free texts, images and blocks placed on the canvas follow too, before the imported block that keeps the drawing.

**Snapshot of a document**

1. Open the document, `⋯` menu at the top right › **Export** › **Snapshot**. AFFiNE downloads a `.zip`.
2. Import this `.zip` as it is, choosing **AFFiNE**. For several documents, gather their `.snapshot.json` files and the content of their `assets/` folders in a single `.zip`: the links between these documents then become page links.

| In AFFiNE                                                    | In Trameo                                                                       |
| ------------------------------------------------------------ | ------------------------------------------------------------------------------- |
| Headings, text, bold, italic, underline, strikethrough, code | the same                                                                        |
| Text color, highlight                                        | text color, highlight                                                           |
| Bulleted, numbered, nested lists, tasks                      | the same                                                                        |
| Code (language), quote, divider, formulas                    | the same                                                                        |
| Callout (emoji, color)                                       | callout with its emoji, tone based on the color                                 |
| Images (size, caption), attachments (PDF…)                   | attached files                                                                  |
| Table                                                        | table                                                                           |
| Link to a document, embedded document                        | page link if it is part of the import, otherwise text and a warning             |
| Database                                                     | database (see below), shown in the page                                         |
| Whiteboard (Edgeless mode), mind map                         | imported block (JSON) at the end of the page, followed by the list of its texts |
| Alignment (centered, right, justified)                       | the same                                                                        |
| AFFiNE AI chat                                               | "AI chat" callout, each message under its author                                |

An AFFiNE **database** becomes a Trameo database, under the page that shows it, and the page shows it in the same place. Each row becomes a page of the database, with its content; a row that names a document starts with the link to that document. Columns: text, number, checkbox, date, link (URL), select and multi-select (with their colors), progress (number as a percentage), creation date. A "Member" column becomes a "Person" column. AFFiNE keeps only its own account identifiers there, with no name or email: if the backup holds only one (personal workspace), it is assigned to the account that imports, and the report says so; if there are several, the column stays empty and the report lists them ([amigne/trameo#26](https://github.com/amigne/trameo/issues/26) will allow matching them to members). The "Image" and "Attachment" columns become "Files" columns, with their files. Table, kanban (grouped by the same column) and calendar views are brought over, with the hidden columns, their width, the sorts and the filters. In Trameo, all the filters of a view must be true: an "or" filter of several conditions, "starts with", "ends with" or "is one of" with several values are not brought over, and the report says so; the view then shows more rows than in AFFiNE, never fewer.

The snapshot gives neither the names of the tags nor how the documents are filed in the sidebar folders: prefer the full backup for a whole workspace.

**Markdown**

`⋯` menu › **Export** › **Markdown**: a `.zip` with `index.md` and the images. It can also be imported with **AFFiNE** (the title comes from the first heading of the page), but AFFiNE **drops the attachments** (PDFs…), the colors, the callouts and the databases from it.

### Another tool: a folder of Markdown files

Choose **Markdown** and send a `.zip` of `.md` files:

- folders become folders; a `Page.md` file next to a `Page/` folder becomes a page whose subpages are the notes of the folder;
- images and attachments cited by relative links (`![](images/a.png)`) become attached files;
- a YAML header gives the title (`title:`), the tags (`tags:`), the icon (`icon:`), the creation date (`created:`) and the modification date (`updated:`).

This suits most tools that export to Markdown (Bear, Logseq, Typora, iA Writer, Standard Notes, or a Git repository of documentation).

### Trameo

The export of a workspace by one of its owners (workspace menu › **Export as Markdown…**, [ADR 0029](adr/0029-workspace-markdown-export.md)) can be imported again with **Markdown** or **Obsidian**: tree, subpages, links between pages, attached files, tags, icons, dates and properties come back. Databases come back as pages with a table, their rows as subpages.

### Confluence

Importing the HTML export of a Confluence space and importing through the Confluence API are planned ([amigne/trameo#5](https://github.com/amigne/trameo/issues/5)). A space converted to Markdown by another tool can already be imported as **Markdown**.

## 2. Import by script

The interface uses a public API. So a script can start the same import, for example for a repeated migration or to import several vaults.

**Sign in** (a session lasts 30 days):

```bash
curl -c trameo.cookies -H "Content-Type: application/json" \
  -d '{"email": "vous@example.org", "password": "…"}' \
  https://notes.example.org/api/v1/auth/login
```

**Find the workspace identifier**:

```bash
curl -b trameo.cookies https://notes.example.org/api/v1/workspaces
```

**Send the archive** (raw body). `source` is `obsidian`, `notion`, `joplin`, `affine` or `markdown` (with `affine`, the body can also be an `.affine` backup); `parent_id`, optional, places the import folder under an existing item:

```bash
curl -b trameo.cookies -X POST \
  -H "Content-Type: application/zip" --data-binary @coffre.zip \
  "https://notes.example.org/api/v1/workspaces/<espace>/imports?source=obsidian&name=coffre.zip"
```

The response (`202`) gives the identifier of the import.

**Follow the import** until `"status": "done"` (or `failed`):

```bash
curl -b trameo.cookies https://notes.example.org/api/v1/imports/<import>
```

The `report` field holds the number of pages, folders and files created, and the list of warnings. The `folder_id` field gives the folder created, to open at `https://notes.example.org/p/<folder_id>`.

The latest imports of a workspace are listed with `GET /api/v1/workspaces/<espace>/imports`. The full description of the API is served at `/api/v1/openapi.json`.

## 3. Import from the source system's API

### Notion

Trameo reads the pages directly in Notion, with the token of an **internal connection** that you create. The token serves only the current import: it is stored nowhere (neither in the database nor in the log), and you can delete the connection in Notion once the import is done.

1. Open the [Notion developer portal](https://app.notion.com/developers/connections) (you must be an owner of the Notion workspace; switch workspaces in the sidebar if needed). **Developer connections** tab › **New connection**: give a name, choose the **API token** method, then **Create connection**.
2. **Configuration** tab: copy the **API token** ("ntn_…"). The default capabilities are enough; **Read content** is required (**Read user information** keeps the names of the people mentioned).
3. **Give access to the pages**: **Content access** tab › **Edit access**, check the top-level pages to import. Their subpages and their databases follow. You can also do it from a page: `•••` › **Connections** › **+ Add connection**.
4. In Trameo: workspace menu › **Import notes…** › **Notion** › **Notion connection**, paste the token, then **Import**.

The token is checked at once; the import then goes on on the server. It respects Notion's rate limits (3 requests per second on average for most plans): allow a few minutes for a few hundred pages.

| In Notion                                            | In Trameo                                                                                                                                                   |
| ---------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Pages, subpages, icons, creation date                | pages and subpages, in their place in the content; emojis and native icons (color included); image icon (uploaded, custom emoji, external image) downloaded |
| Cover                                                | page cover: image hosted by Notion or from its gallery downloaded, other image kept by its address                                                          |
| Headings, lists, tasks, quotes, dividers             | equivalent blocks                                                                                                                                           |
| Bold, italic, underline, strikethrough, code, colors | equivalent marks, text colors and highlight; code keeps only its mark                                                                                       |
| Links and mentions of pages                          | page links                                                                                                                                                  |
| Mentions of people                                   | highlighted "@Name" mentions, not linked to an account (see below)                                                                                          |
| Mentions of dates (reminders included)               | dates, shown in each reader's format; time converted to UTC                                                                                                 |
| Toggle blocks and toggle headings                    | collapsible blocks                                                                                                                                          |
| Tabs                                                 | tabs, with their title and icon                                                                                                                             |
| Callouts                                             | callouts, with their emoji or icon; the tone follows the color                                                                                              |
| Code, formulas (block and inline), tables            | equivalent blocks                                                                                                                                           |
| Columns (2 to 10)                                    | columns, with their width                                                                                                                                   |
| Synced blocks                                        | synced blocks: the original and its copies share the same content ([ADR 0028](adr/0028-synced-blocks.md))                                                   |
| Images, files, PDFs, videos, audio hosted by Notion  | attached files                                                                                                                                              |
| Files hosted elsewhere, bookmarks, embeds            | links (Trameo does not download external addresses)                                                                                                         |
| Databases                                            | Trameo databases: typed columns (options and colors included), rows as pages, values in the database; a database embedded in a page stays shown there       |
| Properties of a row                                  | page properties, of the matching type (options and colors brought over); a "Tags" property becomes tags                                                     |
| Files and media ("Files & media" property)           | "Files" property: files hosted by Notion downloaded, external files kept as links                                                                           |
| People ("Person", "Last edited by" property)         | "Person" property: each person is linked to the workspace member with the same email, otherwise the same name; the others are listed in the report          |
| AI meeting notes (notes only)                        | "Meeting notes" callout that holds the notes                                                                                                                |
| AI meeting notes with a summary, transcript or event | imported block, reported ([amigne/trameo#10](https://github.com/amigne/trameo/issues/10))                                                                   |
| Table of contents                                    | table of contents                                                                                                                                           |
| Breadcrumb                                           | not brought over: Trameo already shows the path (reported)                                                                                                  |
| Buttons                                              | not brought over: the API does not give their actions (reported, [amigne/trameo#9](https://github.com/amigne/trameo/issues/9))                              |
| Blocks the API does not read (forms…)                | imported block, reported in the report                                                                                                                      |

**Mentions of people.** A Notion person has no known Trameo account: their mention keeps their name, but is linked to no one. It shows with a dotted border and the "Notion" label, and its tooltip explains why. Mentions typed in Trameo (`@`), on the other hand, point to a member of the workspace.

**Native icons.** The icons of the Notion picker ("Icons") are matched to a Trameo icon with the same meaning, with their color. An icon with no equivalent becomes a circle of the same color, and its name appears in the report.

Not brought over: the views, filters and descriptions of databases (views come with [amigne/trameo#17](https://github.com/amigne/trameo/issues/17)), formulas and rollups (kept as their result), comments, pages in the Notion trash, and the **linked views** of a database (only the original database is read).

By script, the same import starts with the token:

```bash
curl -b trameo.cookies -X POST -H "Content-Type: application/json" \
  -d '{"token": "ntn_…"}' \
  https://notes.example.org/api/v1/workspaces/<espace>/imports/notion
```

### Other systems

A script can fetch the export of the source system, then send it to Trameo as above:

- **Joplin**: `joplin export --format jex export.jex` (command-line app), then send `export.jex` with `source=joplin`.
- **Obsidian**: compress the vault (`zip -r coffre.zip "Mon coffre"`), then send it with `source=obsidian`.

## Troubleshooting

- **"Unreadable archive"**: the file is neither a zip nor a tar. A `.rar` or `.7z` archive must be compressed again as a `.zip`.
- **"Archive too large"**: raise `TRAMEO_MAX_IMPORT_MB` (and the proxy timeout if needed), or split the export into several archives (one vault folder at a time).
- **"interrupted"**: the server restarted during the import. Delete the incomplete folder if there is one, then send the archive again (or start the Notion connection again).
- **"Notion refused the token"**: the token was copied wrong, or the connection was deleted. Copy it again from the connection's page.
- **"The Notion connection can access no page"**: share the pages with the connection (`•••` › **Connections**), then start again.
- **A page is missing**: it is not shared with the connection. Sharing a top-level page is enough for its subpages.
- **Links not found** in the report: the target page was not in the archive (partial export), or its name changed. The text of the link is kept.
