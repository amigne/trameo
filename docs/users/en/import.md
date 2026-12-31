# Importing notes

Trameo imports notes from Obsidian, Notion, Joplin, AFFiNE, and any folder of Markdown files. To bring a whole workspace from another Trameo server, see [Moving a workspace to another Trameo server](export.md#moving-a-workspace-to-another-trameo-server). To turn a table into a database, see [Importing a CSV file](databases.md#importing-a-csv-file).

## Starting an import

1. Click the name of the workspace at the top of the sidebar, then **Import notes…**.
2. Under **From**, choose the application your notes come from. The window says how to export them from it.
3. Click **Choose the archive…**, pick the file, then click **Import**.

The pages arrive in a new folder of the workspace, named after the source and the day: nothing is replaced. The import goes on even if you close the window.

At the end, a report gives the number of pages, folders, databases, attached files and tags created, and lists the warnings (a link whose page was not in the archive, a file too large…). **Open the folder** opens the imported pages; **Import something else** starts another import.

![The window to import notes](images/import-notes.png)

### People of the archive

When the archive names people in person columns that Trameo does not recognize among the members of the workspace (an AFFiNE account, or a Notion person whose e-mail and name match no member), the import waits before writing anything. The window lists each person, with the number of values that name them and the columns they are in. For each, choose a member of the workspace, or **Do not keep**. For an AFFiNE backup that names a single account, you are proposed.

**Continue** goes on with the import: the values go to the members chosen, and the people not kept are listed in the report. **Cancel the import** drops it, and nothing is written. If you close the window or reload the page, **Import notes…** asks again. An import left without an answer for a day is dropped.

![The people of an archive, to choose a member for each](images/import-people.png)

## Obsidian

Compress the folder of the vault into a `.zip` (right-click on the folder, “Compress”), then import it.

Folders, links between notes (headings and blocks included), images and attachments, callouts, highlights, tags, task statuses and due dates, formulas, footnotes, the properties of the header, aliases and banners come across.

A note embedded in another one (`![[Note]]`, `![[Note#Heading]]`, `![[Note#^block]]`) becomes a link to that note, heading or block: its content is not copied.

## Notion

Two methods:

- **Notion connection** (recommended): in Notion's developer portal, create a connection with the “API token” method, give it access to the pages to import, and copy its token into Trameo. The window shows each step. Colors, columns, synced blocks, databases with their columns and values, and attached files come across. The token is only used for this import: you can delete the connection in Notion afterwards.
- **Export archive**: in Notion, Settings › Workspace › “Export all workspace content”, format “Markdown & CSV”, then import the `.zip` as it is.

With the Notion connection, a relation between two imported databases stays a relation, and a two-way relation also gets its [reverse relation column](databases.md#reverse-relation-columns) in the other database. A rollup becomes a [rollup column](databases.md#rollup-columns) when Trameo offers its function.

![The steps of the Notion connection](images/import-notion.png)

## Joplin

In Joplin, File › Export all › “JEX - Joplin Export File”, then import the `.jex` file. Notebooks become folders; notes, tags, attachments and links between notes come across.

## AFFiNE

In the AFFiNE desktop app, open the workspace settings › Storage and export › “Full backup”, then import the `.affine` file. Folders, documents, tags, attached files, properties, templates, collections and databases come across.

A single document exported as a snapshot (`.zip`) or as Markdown can also be imported.

## Markdown

Import a `.zip` of `.md` files from any other tool. Folders become folders, linked images and files are attached, and the YAML header gives the title, tags, icon and dates. An export of a Trameo workspace ([Exporting](export.md#exporting-a-whole-workspace)) imports this way too.

## Limitations

- Importing needs the role of owner or editor in the workspace.
- The size of an archive is limited by your server; the window shows the limit.
- You can run at most two imports at a time.
- An import runs for at most 12 hours: past that, it is stopped.
- The files of an import count in your storage quota, when your server sets one. Once it is used up, the remaining files are left out, and the import report lists them.
- A note larger than 20 MB is skipped, and listed in the report. A page of more than 5 MB of text is kept whole as Markdown, in an imported block.
- A property takes 200 choices, a page 50 values of one property (choices, people, linked pages or files), and a text in a property 2,000 characters. The import report says how many values are left out or cut.
- An archive holds at most 50,000 files. Once uncompressed, its content is at most 5 GB, and at most ten times the size of the archive.
- A YAML header larger than 64 KB, or one that uses anchors and aliases (`&name`, `*name`), is not read: it is kept in the page as an imported block. At most 100 tags are read from a header.
- Content Trameo cannot show yet is kept as an imported block, which can be copied, turned into a code block or deleted.
- Images hosted elsewhere than in the export are not downloaded. With the Notion connection, page icons are: an external image used as an icon becomes an image icon.
- Comments, and the formulas of Notion databases, are not imported (formulas keep their result).
- Mentions of people from Notion, in the text, keep their name but are linked to no Trameo account.
- A Notion relation to a database that is not imported keeps the titles of its pages, as text; a Notion rollup that Trameo cannot compute (an unsupported function, or one that reads the title, a formula or another rollup) keeps its result. With an export archive, relations and rollups keep their text.
- Confluence cannot be imported yet.
