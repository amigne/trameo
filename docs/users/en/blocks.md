# Blocks

Every block can be inserted from the “/” menu ([The editor](editor.md#the--menu)). The command to type is given for each one; some blocks can also be typed as in Markdown.

Some blocks show a toolbar while the cursor is inside them (tables, columns, tabs, code, callouts).

## Text and headings

| Block                          | Command       | What it is                                          |
| ------------------------------ | ------------- | --------------------------------------------------- |
| **Text**                       | `/text`       | A plain paragraph.                                  |
| **Heading 1** to **Heading 6** | `/h1` … `/h6` | Section headings, from the largest to the smallest. |
| **Quote**                      | `/quote`      | A quotation, set apart from the text.               |
| **Divider**                    | `/divider`    | A horizontal line between two parts of the page.    |

## Lists

| Block             | Command     |
| ----------------- | ----------- |
| **Bulleted list** | `/bullet`   |
| **Numbered list** | `/numbered` |
| **Task list**     | `/todo`     |

Lists can be nested: <kbd>Tab</kbd> indents an item, <kbd>Shift</kbd> + <kbd>Tab</kbd> takes it back out.

### Tasks

Click the box of a task to check it. Hover a task and click its “⋯” button (**Task settings**) to set:

- its status: **To do**, **In progress**, **Done** or **Cancelled**;
- a **Due date**, shown at the end of the task;
- a **Person** in charge, by name.

## Callouts

A **Callout** (`/callout`) highlights a piece of information in a colored box. While the cursor is inside it, **Callout settings** lets you choose:

- the tone: **Information**, **Tip**, **Important**, **Warning**, **Danger**, **Success**, **Question**, **Bug**, **Example** or **Quote**;
- an icon (an emoji) in place of the icon of the tone;
- a **Title**;
- **Collapsible**: the content folds under the title, and **Collapsed when the page opens** keeps it folded until someone opens it.

![A callout, and its settings](images/block-callout.png)

## Toggle blocks

A **Toggle block** (`/toggle`) has a title that stays visible and a content that folds. Click the arrow to open or close it. Folding a toggle block only changes what you see: others still see it as they left it.

![A toggle block](images/block-toggle.png)

## Code blocks

A **Code** block (`/code`, or ` ``` ` at the start of a line) shows code with syntax highlighting. Very long code is shown without colors. While the cursor is inside it, its toolbar offers:

- the language (search it by name), or **Plain text**;
- a title (**Title (optional)**);
- **Show line numbers** or **Hide line numbers**;
- **Copy the code**.

![A code block and its toolbar](images/block-code.png)

### Mermaid diagrams

A **Mermaid diagram** (`/mermaid`) is a code block in the Mermaid language: Trameo draws the diagram described by its source (flowcharts, sequence diagrams, Gantt charts, pie charts and the other Mermaid diagram types). A code block whose language is changed to Mermaid becomes a diagram too, and so does a Mermaid code block imported from Markdown or Notion.

Its toolbar chooses what the block shows: **Code**, **Diagram**, or **Both** (the diagram above its source). The diagram is drawn again as the source is written, and follows the light or dark theme. When the source holds a mistake, the message gives its line, and the last diagram drawn stays shown.

Links and scripts written in the source are not kept in the diagram.

![A Mermaid diagram above its source](images/block-mermaid.png)

#### The diagram wizard

A new diagram opens the **Diagram wizard**, which writes the source for you. Choose a kind of diagram: **Flowchart**, **Sequence diagram**, **Gantt chart**, **Mind map**, **Timeline** or **Pie chart**. **Start from an empty source** and **Start from an example** leave the wizard to write the source by hand.

Fill in the form: the diagram is drawn as you type, and the lines not filled in yet are left out. In a text, <kbd>Enter</kbd> adds a line below. The buttons beside a line move or remove it; in a mind map, two more change its level. A step added at the end of a flowchart is linked to the one before. **Insert the diagram** puts the result in the block.

To change a diagram later, use **Diagram wizard** in the toolbar of the block: the form shows what the source holds. When the source holds something the wizard does not know, such as another kind of diagram or a comment, it says so, and the source is edited in the block.

![The diagram wizard, with the preview of a flowchart](images/diagram-wizard.png)

## Formulas

Formulas are written in LaTeX.

- **Formula** (`/math`, or `$$` then a space): an equation on its own line. A formula of more than 5,000 characters is shown as its source.
- **Inline formula** (`/math-inline`, or `$x^2$` in the text): an equation within a sentence.

Click a formula to edit it. In a formula on its own line, <kbd>Ctrl</kbd> + <kbd>Enter</kbd> confirms and <kbd>Esc</kbd> cancels; in an inline formula, <kbd>Enter</kbd> confirms.

![A formula on its own line](images/block-formula.png)

## Tables

A **Table** (`/table`) holds rows and columns; each cell can hold several blocks. While the cursor is in a table, its toolbar offers:

- **Insert a row above**, **Insert a row below**, **Insert a column on the left**, **Insert a column on the right**;
- **Delete the row**, **Delete the column**, **Delete the table**;
- **Header row**: the first row becomes a header;
- **Merge or split the cells** of a selection;
- **Cell color**: a background color for the selected cells.

Drag the edge of a column to change its width. Drag the handle of a row or a column to move it, or click it to select it.

![A table and its toolbar](images/block-table.png)

## Columns

**2 columns**, **3 columns** or **4 columns** (`/columns2`, `/columns3`, `/columns4`) place blocks side by side. While the cursor is in a column, its toolbar offers:

- **Add a column on the left**, **Add a column on the right** (up to ten columns);
- **Delete the column and its content**;
- **Equal widths**;
- **Remove the columns (keep the content)**: the blocks are put back one under the other.

Drag the space between two columns to change their widths. On a narrow screen, columns are shown one under the other.

![Two columns and their toolbar](images/block-columns.png)

## Tabs

**Tabs** (`/tabs`) hold several panes, only one of which is visible at a time. Click a tab to show its pane. Double-click a tab, or press <kbd>F2</kbd>, to rename it. While the cursor is in a pane, its toolbar offers:

- **Add a tab after this one**;
- **Move the tab to the left**, **Move the tab to the right**;
- **Delete the tab and its content**;
- **Remove the tabs (keep the content)**.

The tab you open only changes what you see: each reader starts on the first tab. When printing, every pane is shown with its title.

![Tabs and their toolbar](images/block-tabs.png)

## Table of contents

A **Table of contents** (`/toc`) lists the headings of the page, and stays up to date as you write. Click an entry to scroll to its heading, in the same page.

![A table of contents](images/block-toc.png)

The table of contents stands in a box headed **Contents**. When the page has many headings, the box shows about eleven of them and scrolls; **Show all** shows the whole list, and **Show less** brings back the shorter box. This choice is only for you, while you read: the page always opens with the shorter box. Lower-level headings are listed tighter. As you scroll the page, the heading you are reading is highlighted in the list.

![A long table of contents](images/block-toc-long.png)

Exports and printing contain the whole table of contents.

## Lists of pages

These blocks show a list that stays up to date as the workspace changes:

- **Child pages** (`/subpages`): the pages under this page, in the order of the sidebar;
- **Pages by tag or property** (`/tagged`): the pages with a tag, or with a value of a **Select**, **Multi-select**, **Person** or **Checkbox** property, in the order of the sidebar;
- **Recent changes** (`/recent`): the pages changed last, the most recent first;
- **Open tasks** (`/open-tasks`): the tasks neither checked nor cancelled, of the pages changed last first, with their due date and the page that holds them.

Click a page to open it. Pages in the trash and templates are not listed.

The gear of the list opens its settings: the kind of list, then **Pages under** (**This page**, or another page or folder found by its title) for child pages; **With** (**The tag**, or a property) and the **Tag** or **Value** for pages by tag or property; **Number shown** for recent changes and open tasks; and **Pages** (**The whole workspace**, or **This page and the pages under it**) for open tasks.

![A list of child pages and a list of open tasks](images/block-page-lists.png)

Exports, PDF and printing contain the list as it is at that moment, with links to the pages.

## Buttons

A **Button** (`/button`) runs an automation when clicked. See [Buttons](automations.md#buttons).

![A button](images/automation-button.png)

## Footnotes

A **Footnote** (`/footnote`) adds a numbered call in the text. Click it to write the text of the note. Notes are numbered in the order of the page; when printing and exporting, they are gathered at the end of the page.

## Dates

A **Date** (`/date`) is shown in each reader's own date format. You can also type `@` followed by a date: **Today**, **Tomorrow**, **Yesterday**, **Now**, or a date such as `3 sept`, `3/9` or `2026-09-03`.

Click a date to change it, add a **Time**, or an **End date** to make a range. **Delete** removes it. Choose the date in the calendar, or type it: a typed date is kept when you press Enter or leave the field.

![Changing a date](images/block-date.png)

## Mentions of people

**Mention a person** (`/mention`), or type `@` in the text, then choose a member of the workspace. The mention shows their current name.

![Mentioning a member](images/block-mention.png)

## Links to pages

**Link to a page** (`/page-link`), or type `[[` anywhere in the text, even right after a word or a parenthesis, then search the page or the database by its title or one of its aliases. Type `#` after the name of a page to link to one of its headings.

Under each suggestion, the menu shows where the page is: its parent folders and pages, or “Top level of the workspace”. A long path is shortened from the start; point at it to read it in full. This tells apart pages that share a title. Among equally good matches, the pages closest to the one you are editing come first: its subpages, its parent and the pages next to it, then the pages further away in the tree. Headings offered after `#` show the page and its place in the same way. A database can offer only some of its rows, or none ([Rows offered in links](databases.md#rows-offered-in-links)).

![The [[ menu, with the place of each page under its title](images/page-link-menu.png)

The link always shows the current title of the page or database. Click it to open it. A link to a page in the trash, or to a page you have no access to, says so.

A right click on the link opens a menu: **Open**, **Open in a new tab** (a tab of Trameo) and **Copy link**. With the keyboard, select the link with the arrow keys, then press the <kbd>Menu</kbd> key or <kbd>Shift</kbd> + <kbd>F10</kbd>. <kbd>Shift</kbd> and a right click shows the menu of the browser instead. A link to a page that no longer exists only offers **Copy link**.

## Media and files

| Block     | Command  | What it shows                                       |
| --------- | -------- | --------------------------------------------------- |
| **Image** | `/image` | The image, with a caption.                          |
| **Video** | `/video` | A video player, with a caption.                     |
| **Audio** | `/audio` | An audio player, with a caption.                    |
| PDF       | `/pdf`   | The PDF document, readable in the page.             |
| **File**  | `/file`  | Any file, with its name, its size and **Download**. |

Choosing one of these blocks opens the file picker of your device. You can also paste or drop files in the page: each file becomes the block that suits it.

For an image:

- drag its side handles to change its width;
- choose **Align left**, **Center** or **Align right**;
- add an **Alternative text** that describes the image for those who cannot see it.

While a file is being sent, the block shows its progress. A file added without network waits on your device (“Waiting for the network · kept on this device”) and is sent when the connection is back. **Open in a new tab** shows a file in a tab of its own; the applications for Windows and Android save it instead.

## Synced blocks

A **Synced block** (`/synced`) shows the same content in several places, in one page or in several. Editing it in any place changes it everywhere.

- To show it in another place, click **Copy and sync** in its toolbar, then paste where you want it.
- **Show the other places** lists where the block is shown; click one to open the page.
- **Detach this copy** turns this copy into ordinary blocks; the other places stay synced.

To turn blocks that already exist into a synced block, select them (from text in the first one to text in the last one, or one block with its “⋮⋮” handle), then click **Turn into synced block** in the bar that appears. The blocks move into a new synced block, in the same place. <kbd>Ctrl</kbd> + <kbd>Z</kbd> puts them back as they were.

![“Turn into synced block” in the bar over a heading and its list](images/turn-into-synced.png)

![The synced block made from them, with its toolbar](images/synced-block.png)

## Views of a database

**Database** (`/database`) creates a new database inside the page; **View of a database** (`/linked-database`) shows an existing database of the workspace. Both are described in [Databases](databases.md#a-database-inside-a-page).

![A view of a database inside a page](images/linked-database.png)

## Template content

In a row of a database, **Template content** (`/template-content`) shows the template of the database filled with the values of the row; see [Databases](databases.md#template-content-of-rows).

## Limitations

- Columns cannot be placed inside columns.
- A synced block cannot be shown inside itself, nor in another workspace.
- The other places of a synced block cannot be listed offline.
- When you hover over the block or select it, a line under it shows who changed it last and when (the full date on hover). This line does not appear in read-only pages or when printing. Editing it does not change the last edited time of the pages that show it.
- The content of a synced block that no page has shown for 30 days (trash included) is removed. A copy brought back later, by an old version of a page for example, says that its content was removed.
- Open tasks are shown only when the server can be reached; the other lists also work offline.
- Images that browsers cannot show (TIFF, HEIC…) are added as files.
- Your server may set a storage quota for the files each account adds: beyond it, a new file is refused until you remove some.
