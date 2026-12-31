# Properties

Properties are fields you fill on a page: a status, a due date, an amount, a person… They are shown under the title, in the **Properties** section. A property belongs to the workspace: once created, it can be added to any page, and its values can be shown as columns, filtered and sorted.

![A page with its tags and four properties](../images/properties.png)

## Adding a property to a page

Click **Add a property** under the title. Then:

- choose a property that already exists in the workspace (the most used come first);
- or type a new name (**Property name…**), choose its **Type**, and click **Create**.

## Showing and hiding the properties

At first, the properties of a page are hidden: a button under the title says how many the page has, for example **4 properties**. Click it to show them; **Hide properties** hides them again.

![The properties of a page, hidden behind their button](../images/properties-hidden.png)

Your choice applies to every page, and is kept in your account on all your devices.

Each page shows only the properties it carries, even when they are empty. **Hide empty properties** hides the empty ones on that page.

## Filling properties with the keyboard

<kbd>Tab</kbd> moves to the next property and <kbd>Shift</kbd> + <kbd>Tab</kbd> to the previous one, also from an open list of options, people or dates: the list closes and the next property gets the focus. In an open list, <kbd>↓</kbd> and <kbd>↑</kbd> move between its choices, <kbd>Enter</kbd> or <kbd>Space</kbd> picks one, and <kbd>Esc</kbd> closes the list.

## Types of properties

| Type                              | Value                                                                                                                  |
| --------------------------------- | ---------------------------------------------------------------------------------------------------------------------- |
| **Text**                          | Any text.                                                                                                              |
| **Number**                        | A number, shown in the format you choose (see below).                                                                  |
| **Checkbox**                      | Checked or not.                                                                                                        |
| **Date**                          | A day, with a **Time** and an **End date** if needed. **Today** fills in the current day, **Clear** empties it.        |
| **Select**                        | One option of a list.                                                                                                  |
| **Multi-select**                  | Several options of a list.                                                                                             |
| **Link (URL)**                    | A web address; **Open the link** opens it. Only web, email and phone addresses open; any other value stays plain text. |
| **Email**                         | An email address.                                                                                                      |
| **Person**                        | One or several members of the workspace.                                                                               |
| **Relation**                      | One or several pages of the workspace, or rows of a database.                                                          |
| **Files**                         | Attached files.                                                                                                        |
| **Created time**, **Edited time** | When the page was created and last changed.                                                                            |
| **Created by**, **Edited by**     | Who created the page and who changed it last.                                                                          |
| **Formula**                       | Computed from the other properties of the page ([Formula columns](../databases.md#formula-columns)).                   |

A date can be chosen in the calendar or typed: a typed date is kept when you press Enter or leave the field.

The last four types are **Filled in automatically**: they cannot be edited.

### Options of a select

![The options of a select, with the pages that use them, one open to rename it](../images/select-options.png)

Click the value, then type to search the options. Click an option, or press <kbd>Enter</kbd> for the first one, to add or remove it. **Create “…”** adds a new option. The search field then empties, so you can type the next option straight away. Options are listed in alphabetical order, each with the number of pages that use it. The arrow next to an option opens its editor:

- **Name of the option**: type the new name, then press <kbd>Enter</kbd> or leave the field; <kbd>Esc</kbd> cancels. The new name shows on every page and in every view. Two options of a property cannot have the same name.
- The color of the option.
- The bin deletes the option on every page.

### Pages of a relation

![A relation property linking a page to another one](../images/relation-property.png)

Click the value, then type to search the pages; click a page to add or remove it. A linked page is shown by its title: click it to open the page. A page deleted since is no longer shown.

In the menu of the property, **Links to** chooses which pages it offers: **Any page** of the workspace, or the rows of one database. **One page only** keeps a single page. A database can offer only some of its rows to the relations that link to **Any page** ([Rows offered in links](../databases.md#rows-offered-in-links)).

When the property links to a database, **Filter the rows offered…**, in its menu, limits the choice to the rows that meet conditions on the columns of that database: the active clients only, for example. The number of filters is shown next to it.

![The filter of the rows offered by a relation](../images/relation-filter.png)

The filter is saved with the property, for everyone. It only limits what can be chosen: a page already chosen stays, even when it no longer meets the filter, and can be removed. The list says that a filter limits the rows offered. Choosing another database in **Links to** removes the filter.

### Format of a number

In the menu of a number property, **Format: Number** (it shows the current format) offers: **Number**, **Number with thousands separator**, **Percent**, or a currency (**Euro (€)**, **US dollar ($)**, **Pound sterling (£)**, **Swiss franc (CHF)**, **Yen (¥)** and others). Numbers are typed and shown with your own decimal separator.

## The menu of a property

Click the name of a property on a page:

- **Rename** it (on every page);
- **One person only**, for a person property;
- **One page only**, **Links to** and **Filter the rows offered…**, for a relation property (see below);
- **Format: Number** (or the current format), for a number property;
- **Move up** and **Move down** change its place in this page (see below);
- **Remove from this page**: the property stays in the workspace;
- **Delete the property…**, then **Delete from all pages**: the property and all its values are erased.

## The order of the properties in a page

A page shows its properties in the order of the workspace, or, for a row of a database, in the order of the columns. To give a page its own order, drag a property by the handle that appears left of its name, with the mouse or a finger, or choose **Move up** or **Move down** in its menu. Only this page changes, for every member.

- A property added afterwards goes at the end.
- A page made from a template takes the order of the template ([Templates](../templates.md)).
- **Use the workspace order**, in the menu of a property (**Use the order of the columns** in a row), goes back to the common order.

![A property dragged to another place in its page](../images/properties-page-order.png)

## All the properties of the workspace

Click **Properties** at the bottom of the sidebar to see every **Workspace properties**, with how many pages use each one. They are listed in **page order**, the order in which pages show their properties; **Sort by** can also order them by **name** or by **use**. Click a property to see the pages that carry it. Its “⋯” menu offers:

- **Rename**;
- **Merge into “…”** another property: its values move to the other one; a page that already has a value keeps it;
- **Delete**, with all its values.

In **page order**, an editor changes the order of the properties on every page that does not have [its own](#the-order-of-the-properties-in-a-page): drag a property by its handle, left of its name, with the mouse or a finger (held near the top or bottom of the page, it scrolls the list), or choose **Move up** or **Move down** in its “⋯” menu. The new order shows at once, for every member.

![The workspace properties in page order, one being moved](../images/properties-order.png)

## Filters

Folders, collections and views of databases can show only the items that meet conditions. Each condition tests a property, the title, the tags or the creation date:

| Type                       | Conditions                                                                             |
| -------------------------- | -------------------------------------------------------------------------------------- |
| Text, link, email          | **contains**, **does not contain**, **is**, **is not**, **is empty**, **is not empty** |
| Number                     | **is**, **is not**, >, <, ≥, ≤, **is empty**, **is not empty**                         |
| Date                       | **is**, **before**, **after**, **is empty**, **is not empty**                          |
| Select                     | **is**, **is not**, **is empty**, **is not empty**                                     |
| Multi-select, person, tags | **contains**, **does not contain**, **is empty**, **is not empty**                     |
| Checkbox                   | **is checked**, **is not checked**                                                     |
| Files                      | **is empty**, **is not empty**                                                         |

## Limitations

- Two properties cannot have the same name.
- The type of a property is chosen when it is created.
