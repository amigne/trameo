# Exporting

## Exporting a page

In **Page actions** (“⋯” at the top right of a page):

- **Export as Markdown** opens the page as a Markdown file;
- **Export with the files (.zip)** downloads the page and its attached files in a `.zip`;
- **Export as PDF (print)** opens the print window of your browser: choose “Save as PDF” as the printer. Footnotes are printed at the end of the page, and every pane of tabs is printed.

## Exporting a database

**Export as CSV**, in **Database actions**, downloads the rows of the database and their values ([Databases](databases.md#exporting-a-database)).

## Exporting a whole workspace

Click the name of the workspace at the top of the sidebar, then **Export as Markdown…**, then **Prepare the export**. The export goes on even if you close the window. When it is ready, click **Download**.

The archive is a `.zip` of the whole workspace:

- folders and pages as Markdown files (a page with subpages also gets a folder);
- attached files beside them;
- links between pages kept;
- title, tags, icon, dates and properties in the header of each file.

Obsidian opens it as a vault, and Trameo can import it again ([Importing notes](import.md#markdown)).

The archive can be downloaded for a limited time (“Available until …”); **Export again** prepares a new one.

## Limitations

- Only an owner of the workspace can export it whole.
- Databases are exported as pages with a table, their rows as subpages.
