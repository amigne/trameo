# Exporting

## Exporting a page

In **Page actions** (“⋯” at the top right of a page):

- **Export as Markdown** opens the page as a Markdown file;
- **Export as HTML…** prepares pages that any browser opens (see [below](#exporting-as-html));
- **Export with the files (.zip)** downloads the page and its attached files in a `.zip`;
- **Export as PDF** downloads a PDF of the page, made by the server, when the administrator has chosen so (see [Administration](administration.md#pdf-export));
- otherwise, **Export as PDF (print)** opens the print window of your browser: choose “Save as PDF” as the printer.

Either way, footnotes are printed at the end of the page, and every pane of tabs is printed.

![The exports of a page, in the page actions](images/export-page.png)

## Exporting as HTML

An HTML export is a `.zip` of pages that open in any browser, without Trameo and without a network: to hand notes to someone, keep a readable copy, or put them on a web site. Anyone who may read a page may export it.

1. In **Page actions**, **Folder actions** or **Database actions**, choose **Export as HTML…**. For a whole workspace, as its owner, click its name at the top of the sidebar, then **Export as HTML…**.
2. For a page that has subpages, untick **With its subpages** to export it alone.
3. Click **Prepare the export**, then **Download**.

![Exporting a page as HTML](images/export-html.png)

Unzip the file, then open the page. For a workspace, start from `index.html`, which lists every page.

- Links between exported pages, attached files, footnotes, formulas, tags and properties are kept. A link to a page left out opens it in Trameo, for those who have access to it.
- A folder has a page that lists what it holds, and a database a page with the table of its rows.
- Your next export of a page replaces this one: download it first.

## Exporting a database

**Export as CSV**, in **Database actions**, downloads the rows of the database and their values ([Databases](databases.md#exporting-a-database)).

## Exporting a whole workspace

Click the name of the workspace at the top of the sidebar, then **Export as Markdown…**, then **Prepare the export**. The export goes on even if you close the window. When it is ready, click **Download**.

The archive is a `.zip` of the whole workspace:

- folders and pages as Markdown files (a page with subpages also gets a folder);
- attached files beside them, and covers chosen in the gallery;
- links between pages kept;
- title, tags, icon, dates and properties in the header of each file.

Obsidian opens it as a vault, and Trameo can import it again ([Importing notes](import.md#markdown)).

The archive can be downloaded for a limited time (“Available until …”); **Export again** prepares a new one.

![Exporting a whole workspace](images/export-workspace.png)

## Moving a workspace to another Trameo server

A Trameo archive holds everything in a workspace: pages, folders, databases and their views, tags, properties, collections, templates, comments, the trash and the attached files. Another Trameo server, or the same one, imports it as a new workspace, without losing anything.

### Exporting a Trameo archive

Click the name of the workspace at the top of the sidebar, then **Export as a Trameo archive…**, then **Prepare the export**. The export goes on even if you close the window. When it is ready, click **Download**: you get a `.trameo` file.

![Exporting a workspace as a Trameo archive](images/export-trameo.png)

### Importing a Trameo archive

On the other server, click the name of the workspace at the top of the sidebar, then **Import a Trameo workspace…**. Click **Choose a .trameo file**, pick the file, then click **Import**. The import goes on even if you close the window.

The archive becomes a new shared workspace, with the name it had, and you are its owner. **Open the workspace** opens it.

![Importing a Trameo archive as a new workspace](images/import-trameo.png)

People named in the pages (mentions, person properties, comments) are found again by their email address. Those without an account on this server are listed in the report, and appear as former members.

## Limitations

- Only an owner of the workspace can export it whole.
- In an HTML export, a database shown in a page becomes a link to it, code is not coloured, diagrams are shown as their source, and the icons that are not emojis or images are left out. Trameo cannot import an HTML export again.
- In a Markdown export, databases are exported as pages with a table, their rows as subpages.
- A Trameo archive does not carry the members of the workspace and their roles: invite them again. Nor does it carry the assistant settings of the workspace and the conversations with the assistant.
- An archive made by a newer version of Trameo may be refused by an older server: update it first.
