# Databases

A database is a table of pages: each row is a page, with its own content, and the columns are its properties. A database can be shown as a table, a list, a kanban, a gallery, a calendar or one record at a time.

## Creating a database

- At the bottom of the tree, click **New database**.
- In the menu of a page or a folder in the tree, choose **Add a database**.
- In a page, insert a **Database** block (`/database`): the new database is shown in the page.

A database has a title, an icon, a cover and a description, like a page ([Pages](pages.md#title-icon-and-cover)). Its rows do not appear in the tree of the sidebar: they are shown in the database.

## Rows

- **New row**, under the table, adds a row; type its name in the **Name** column.
- **New row as page**, in **Database actions** (“⋯” at the top right), adds a row and opens it as a page.
- **Open** opens the row as a page. A row page is an ordinary page: it has content, and the columns of the database appear as its properties.
- **Move to the trash** deletes the row. A row with no name, no value and nothing in its page is deleted for good, with **Undo** for a few seconds; so is a database with no title, no row and no column or view added ([Empty items](pages.md#empty-items)).

These two buttons appear over the end of the name of a row when you point at the right edge of its cell, or when you reach them with <kbd>Tab</kbd>. On a touch screen, tap the “⋯” button at the end of the cell to show them.

Check the boxes on the left of several rows (or **Select all rows**) to act on them together: **Move…**, **Trash** or **Cancel the selection**.

### Bringing pages into a database

Move a page into a database, by dragging it in the tree or with **Move to…**: it becomes a row. Moved out, a row becomes an ordinary page again. Its values follow it:

- a property is matched with a column of the same name;
- for a value with no match, choose to **Create the column “…”** (or the workspace property) or to **Drop the value**;
- a required column with no value is listed before you confirm.

Only pages can become rows: folders and databases stay outside.

## Columns

Click **Add a column** (the “+” at the end of the header) to add a column: a property of the workspace, or a new one with its type ([Properties](organize/properties.md#types-of-properties)). Drag the edge of a header to change the width of its column. In a column narrower than its name, the name is cut: point at it to read it in full. Drag a header itself to move its column: the order is saved for the current view, and the **Name** column stays first.

Click the name of a column to open its menu:

- **Rename**;
- **Required**: a row without a value in this column is flagged (“Required value missing”);
- **One person only**, for a person column;
- **One page only**, **Links to**, **Filter the rows offered…** and **Show in the linked database**, for a relation column ([Pages of a relation](organize/properties.md#pages-of-a-relation), [Reverse relation columns](#reverse-relation-columns));
- **Format: Number** (or the current format), for a number column;
- **Hide in this view**;
- **Move left** and **Move right**, in the current view;
- **In row pages: always** (or the current setting): whether the column is shown in the properties of row pages, **Always show**, **Show when filled** or **Hide**. A row page can still show its hidden columns on demand;
- **Edit the formula…**, for a formula column, and **Edit the rollup…**, for a rollup column;
- **Delete the property…**.

![Adding a column](images/database-add-column.png)

### Formula columns

A **Formula** column computes its value from the other columns of each row. Choose the **Formula** type when you add the column, then **Edit the formula…** in its menu. The window lists the columns and the functions: click one to insert it. The formula is checked as you type, and **Save** is available once it can be read.

![The formula of a column](images/formula.png)

![A formula column in a table](images/database-formula.png)

A column is read with `prop("Name of the column")`. Formulas use numbers (`2.5`), texts in double quotes (`"text"`), `true` and `false`, and these operators:

- `+`, `-`, `*`, `/`, `%` (remainder), `^` (power); `+` with a text puts the values together as text;
- `==`, `!=`, `<`, `<=`, `>`, `>=`;
- `and`, `or`, `not`, and parentheses.

| Function                         | Gives                                                                  | Example                                     |
| -------------------------------- | ---------------------------------------------------------------------- | ------------------------------------------- |
| `if(condition, then, otherwise)` | `then` when the condition is true, `otherwise` if not                  | `if(prop("Done"), "✓", "")`                 |
| `empty(value)`                   | true when the value is empty                                           | `empty(prop("Due"))`                        |
| `abs`, `floor`, `ceil`, `sqrt`   | absolute value, rounded down, rounded up, square root                  | `ceil(prop("Hours"))`                       |
| `round(number, digits)`          | rounded, to `digits` decimals (0 if left out)                          | `round(prop("Cost") / 3, 2)`                |
| `min(…)`, `max(…)`               | smallest or largest number, empty values ignored                       | `max(prop("A"), prop("B"))`                 |
| `toNumber(value)`                | a text or true/false as a number (empty when the text is not a number) | `toNumber("3,5")`                           |
| `length(text)`                   | number of characters                                                   | `length(prop("Name"))`                      |
| `upper`, `lower`, `trim`         | text in capitals, in lowercase, without spaces around                  | `upper(prop("Code"))`                       |
| `contains(text, part)`           | true when the text contains the part                                   | `contains(prop("Tags"), "urgent")`          |
| `replace(text, search, by)`      | every `search` replaced by `by`                                        | `replace(prop("Ref"), "-", "")`             |
| `concat(…)`                      | the values put together as one text                                    | `concat(prop("First"), " ", prop("Last"))`  |
| `slice(text, start, end)`        | characters from `start` (0 is the first) to `end` excluded             | `slice(prop("Name"), 0, 3)`                 |
| `toText(value)`                  | a value as text                                                        | `toText(prop("Cost"))`                      |
| `title()`                        | the title of the page                                                  | `title() + " (" + prop("Status") + ")"`     |
| `today()`, `now()`               | today's date; the current date and time                                | `prop("Due") < today()`                     |
| `date(text)`                     | a date written `2027-05-11` (or `2027-05-11T09:30Z`)                   | `date("2027-01-01")`                        |
| `dateAdd(date, number, unit)`    | the date moved by a number of units                                    | `dateAdd(prop("Day"), 2, "weeks")`          |
| `dateBetween(date, other, unit)` | whole units from `other` to `date`                                     | `dateBetween(prop("Due"), today(), "days")` |
| `year`, `month`, `day`           | year, month (1 to 12), day of the month of a date                      | `year(prop("Day"))`                         |

Units of dates are `"minutes"`, `"hours"`, `"days"`, `"weeks"`, `"months"` and `"years"`. A select or person column gives its names as text, separated by commas, and a relation column the titles of its pages; a checkbox gives true or false.

An empty value stays empty in a calculation (`prop("Cost") * 2` is empty when there is no cost), counts as an empty text in a text and as false in a condition.

The values of a formula column cannot be typed: they change with the row. They can be sorted and filtered like a number, a text, a date or a checkbox, depending on what the formula gives. When a formula cannot give a value for a row (a text where a number is expected, a division by zero…), the cell shows **Error**: hover over it to read why.

Renaming a column updates the formulas that use it.

### Reverse relation columns

A relation column that links to the rows of another database can show its other side in that database: in the menu of the relation column, click **Show in the linked database**. A **Reverse relation** column appears in the other database: each row lists the rows that link to it. Click a row to open it. Click **Show in the linked database** again to remove the column.

![The menu of a relation column](images/relation-reverse-menu.png)

![A reverse relation column, in the linked database](images/database-reverse-relation.png)

The column is named after the database of the relation; when that database shows several of its relations, the name of the relation follows in brackets. It follows renames, and goes away when the relation is deleted or links to another database. Rows in the trash are not listed.

A reverse relation column can be filtered and sorted like a relation, and is exported with the titles of the rows. It cannot be edited: links are changed in the relation column.

### Rollup columns

A rollup column computes a value over the rows linked by a relation column: the total cost of the activities of a trip, or the date of the first one. Add a column of type **Rollup**, then choose:

- the **Relation**: a relation column that links to the rows of another database, or a reverse relation column;
- the **Column** of the linked database to read;
- the **Function**: **Count all**, **Count filled**, **Count empty**, **Count unique values**, **Percent checked** and **Percent unchecked** (a checkbox column), **Sum** and **Average** (a number column), **Minimum** and **Maximum** (a number or date column), **Earliest to latest** (a date column), or **List of values** (up to 10,000 characters).

**Edit the rollup…**, in the menu of the column, changes these choices. The result updates when the linked rows change. It sorts and filters as a number, a date or a text, depending on the function, and formulas can read it. When a rollup cannot be computed (its relation or column was deleted, the function does not apply to the column, or it reads another rollup), its cells show **Error**: hover it to see why.

![A rollup column](images/database-rollup.png)

## Views

The tabs above the rows are the views of the database. Each view has its own type, filters, sorts and shown columns. Click **Add a view** (“+”) and choose its type: **Table**, **List**, **Kanban**, **Gallery**, **Calendar**, **Record** or **Chart**.

Click the tab of the current view to **Rename the view**, **Duplicate the view** or **Delete the view**. The last view you opened is opened again next time on this device.

### Filters, sorts and columns of a view

- **Filter**: **Add a filter** to show only the rows that meet all the conditions ([Properties](organize/properties.md#filters)). A row you add stays visible until the filters change.
- **Sort**: **Add a sort** on a column, **Ascending** or **Descending**. A select column sorts by the name of its options, in alphabetical order. With several sorts, the first one decides first. Without a sort, rows keep the order of the database.
- **Columns**: check the **Shown columns**, and move a column up or down with the arrows next to its name. The order of the columns is also used by the list, the kanban, the gallery and the record of this view.

![The Columns list of a view, with the arrows that move a column](images/database-columns.png)

### Table

Rows and columns, with values edited in their cells.

![A database shown as a table](images/database-table.png)

### List

One line per row, with its shown columns.

![A database shown as a list](images/database-list.png)

### Kanban

Cards in lanes, one per option of a **Select** or **Person** column (chosen in **Group by**), plus a lane for rows without a value. Drag a card to another lane to change its value. **New card** adds a row in a lane.

![The same database shown as a kanban board, grouped by status](images/database-kanban.png)

### Gallery

A card per row, with the cover of its page, or else the first image of a **Files** column.

![A database shown as a gallery](images/database-gallery.png)

### Calendar

Rows placed on the days of a month, by a **Date** column (chosen in **Date**). **Previous month**, **Next month** and **Today** move in time. Drag a row to another day to change its date; the “+” of a day adds a row on that day. The rows without a date are counted under the calendar.

![A database shown on a calendar](images/database-calendar.png)

### Record

One row at a time, as a form: its name, then its shown columns, with values edited in place. <kbd>Tab</kbd> goes to the next field, <kbd>Shift</kbd> + <kbd>Tab</kbd> to the previous one.

- **First record**, **Previous record**, **Next record** and **Last record** move from row to row, in the order of the view; the position (“3 / 12”) is shown between them.
- Type a number in the position to go straight to that record.
- **Open as page** opens the row shown. When the page has content, a preview of it is shown under the record.
- **New row** adds a row and shows it, ready to be named.

![A database shown one record at a time](images/database-record.png)

### Chart

The rows of the view, filters applied, drawn as a chart that follows the data as it changes. Choose above it:

- **Chart**: **Bars**, **Lines**, **Pie** or **Key figure** (a single number, for dashboards);
- **Group by**: a **Select**, **Multi-select**, **Person**, **Checkbox** or **Date** column. A date column is grouped **By day**, **By week**, **By month** or **By year** (in **Period**), the periods without rows included. A row with several options or people counts in each; the rows without a value form their own group;
- **Split by** (bars and lines): a second column, whose values are stacked on the bars, or drawn as one line each;
- **Measure**: the **Number of rows**, or the **Sum**, **Average**, **Minimum** or **Maximum** of a **Number** column (in **Of**);
- **Horizontal** for bars, **Filled** for lines, **Ring** for a pie.

The colours are those of the options of the column, when it has some. Hover a bar, a point or a slice to read its value.

![A database shown as a chart](images/database-chart.png)

A dashboard is a page gathering several charts: add a **Chart** block to it for each.

## Templates of rows

Next to **New row**, the **Row templates** menu lists the templates of the database:

- choose one to add a row made from it;
- **New row template** creates one;
- **Template of new rows** chooses the template every new row starts from, or **None**;
- **Manage the templates** lists each template, to **Edit** it (it opens as a page), **Rename…** it, **Duplicate** it within the database, or **Delete** it.

A row template is edited like a page; it gives new rows its content and its values. See also [Templates](templates.md), where the row templates of every database are listed too.

A deleted template goes to the trash; rows already made from it keep their content and values. When it is the **Template of new rows** or the **Template content of rows**, Trameo asks first: the **Template of new rows** goes back to **None**, and the rows stop showing the **Template content** until the template is restored from the trash.

![Managing a row template](images/row-templates-manage.png)

![The row templates of a database](images/row-templates.png)

## Template content of rows

A row template can also be shown in every row, filled with the row's own values: a configuration, a sheet or a summary written once and kept up to date in each row.

1. Create a row template (**Row templates** › **New row template**) and write its content with variables:
   - `{{Name}}`: the name of the row;
   - `{{date}}`: the day the row was created;
   - `{{author}}`: who created the row;
   - `{{prop:Column}}`: the value of a column, for example `{{prop:IP Address}}`.
2. In the **Row templates** menu, under **Template content of rows**, choose the template.

Every new row then starts with a **Template content** block that shows the template filled with its values. For the rows already there, click **Add the block to all rows** in the same menu, or insert the block in a row with `/template-content`.

![A row showing the template content of its database](images/database-template-content.png)

The block is read-only and always up to date: a change of a value, of the name of the row or of the template shows at once, on every device. The rest of the page is edited as usual. The block can be moved or deleted like any other block.

- A column name is written as it is shown, with its spaces and accents; upper and lower case do not matter. Renaming a column renames its variables in the template.
- A variable naming a column that does not exist stays as written, and the block lists it under its content.
- Values are shown as text: the names of the options, people and pages, dates as `2026-12-13` (times in UTC), a checkbox as ✓ or ✗.
- The template content is part of the page everywhere: search, exports, PDF and the assistant.
- Outside a row of a database with a template content, for example once the page is moved out of the database, the block says so and shows nothing.

## A database inside a page

- **Database** (`/database`) creates a new database and shows it in the page.
- **View of a database** (`/linked-database`) shows an existing database of the workspace: search it, then choose it.
- **Chart** (`/chart`) shows an existing database as a [chart](#chart): choose the database, then the settings of the chart. The block has its own filters, like any view of the block (see below).

Right after you insert a **View of a database** or a **Chart**, the cursor is in the **Search a database** field: type a few letters, move through the results with the ↑ and ↓ keys, and press <kbd>Enter</kbd> to choose the highlighted one. <kbd>Escape</kbd> leaves the block without choosing. You can still pick a result with the mouse.

The database is shown with its views, or those of the block (see below), and can be edited there as on its own page. In a page you can only read, you can still switch views, without saving the choice.

![A view of a database inside a page](images/linked-database.png)

### Views of the block

A **View of a database** has views of its own: its tabs, layouts, filters, sorts, grouping, and hidden or ordered columns belong to the block. It starts with a copy of the first view of the database. Changing them leaves the views of the database and of the other blocks unchanged, and the reverse. Rows, values and columns stay those of the database. The views of the block are kept with the page: they follow it when it is duplicated. Anyone who can edit the page can change them, even when they can only read the database.

The **Views of the block** button, next to the title of the database, offers:

- **Views of this block** or **Views of the database**, the views shown. A block made with **Database** shows the views of the database at first. The views of the block are kept when it shows those of the database;
- **Copy a view of the database**, which adds a copy of one of its views to the block;
- **Save the view to the database**, which adds a copy of the view shown to the views of the database.

![The views of a database block](images/block-views.png)

## Width of a database

In **Database actions**, **Page width** sets how wide the database is shown on its own page, for all its views: **Narrow**, **Wide** (by default) or **Full width**. The choice is saved with the database, for everyone.

## Rows offered in links

When you link to a page with `[[`, or in a relation that links to **Any page**, the rows of the databases are offered with the other pages. To offer fewer of them, choose **Rows offered in links…** in **Database actions**:

- add filters, with the same conditions as those of a view: only the rows that meet them all are offered. The window says how many;
- or check **Offer no row**. The filters are kept for later.

![The rows of a database offered in links](images/rows-offered-in-links.png)

A row left out is never offered, even when you type its exact title. The database itself still is. The choice is saved with the database, for everyone who links to its rows.

It only changes what is offered: links and relations already made still show the row, search still finds it, and the views show it. A relation that links to this database follows its own filter instead ([Pages of a relation](organize/properties.md#pages-of-a-relation)).

## Duplicating a database

In **Database actions**, or in the menu of the database in the tree:

- **Duplicate without rows** copies the columns, the views and the templates of rows, with no rows;
- **Duplicate with rows** also copies the rows, with their values and their content.

The copy, titled “<name> (copy)”, goes right after the original and opens. When the database has no rows, the menu only offers **Duplicate**.

## Importing a CSV file

A CSV file, which every spreadsheet can save, becomes a database, or adds rows to one. Its first line names the columns, and each other line becomes a row.

1. For a new database, click the name of the workspace at the top of the sidebar, then **Import a CSV file…**. To add rows to a database, open it and choose **Import a CSV file…** in **Database actions**.
2. Click **Choose a file…**.
3. Check the window: the name of the database, and where each column of the file goes.
4. Click **Import**.

![Importing a CSV file into a new database](images/import-csv.png)

- **Separator** and **Encoding** are recognized. If the columns are cut in the wrong place, or if accents look wrong, choose others.
- Trameo proposes a type for each column: number, date, select, link… Choose another one, **Name of the row**, or **Do not import**.
- In an existing database, a column of the file goes by default to the column of the same name. You can choose another one, or create a new column.
- Values that do not fit the type of their column are counted under it before the import.

Numbers and dates are read the same way in a whole column: `03/04/2026` is April 3rd if another date of the column can only be read with the day first. When nothing decides, your [region and formats](getting-started.md#language-region-and-formats) do. Codes with leading zeros, such as postal codes, stay texts.

People are found by their name among the members of the workspace, and the pages of a relation by their title.

## Exporting a database

**Export as CSV**, in **Database actions**, downloads the database as a CSV file: the name of each row, then its columns, in the order of the database.

A text that starts with `=`, `+`, `-` or `@` gets an apostrophe in front of it, so that a spreadsheet shows it as text instead of running it as a formula. Numbers stay numbers.

## Limitations

- A CSV import takes 5,000 rows and 20 MB at most. It only adds rows: it never updates those of the database. The rows it adds do not take the default template of rows. It fills neither the columns of files nor those that Trameo computes.
- A kanban groups rows by a select or person column only; a row with several people goes in the lane of the first one. Dragging its card to another lane replaces that person and keeps the others; dragging it to the lane of the rows without a value removes everyone.
- The calendar needs a date column.
- In a record, the preview of the page is read only and does not show the databases it contains.
- The CSV export holds the values of the rows, not their content.
- A formula reads the columns of its own database only. In exports, `today()` and `now()` are the day and time of the server, in UTC.
- Formula results are not found by search.
- A formula cannot build a text longer than 100,000 characters: the cell then shows an error.
- The formulas of a view have a limit for all its rows together: past it, the cells of the remaining rows show the same error, these rows count as empty for a filter on these formulas (**is empty** and **is not** keep them), and a rollup shows **Error** in the rows linked to them. Only very long texts, or tens of thousands of rows with many formulas, reach it.
- A reverse relation column is read only, and is not shown until the database of its relation is available on the device.
- A relation that links to any page has no reverse column.
- A rollup cannot read another rollup, nor a formula that reads one. It is not shown until the linked database is available on the device.
