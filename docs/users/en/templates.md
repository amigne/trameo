# Templates

A template is a page from which other pages start. A page made from a template receives a copy of its content, properties (in the same order), tags, icon and cover; changing the template afterwards does not change the pages already made.

## Creating a template

- Click **Templates** at the bottom of the sidebar, then **New template**.
- Or, from an existing page, choose **Save as template** in **Page actions**: a template is made from the page, which stays as it is.

A template is edited like any page. A banner at its top says “Template: pages made from it receive a copy.”

![A template and its banner](images/template-page.png)

## Making a page from a template

- On the template, click **New page from this template** (in the banner or in **Page actions**).
- On an empty page, under the content, **Start from a template:** offers the first templates; **All templates…** shows them all.
- In a folder whose **Template of new pages** is set, every new page starts from it ([Folders](organize/folders.md#template-of-new-pages)). On the **Journal** folder, this gives each new day its layout ([Journal](organize/journal.md#a-template-for-each-day)).

### Width of the pages

On a template, **Page width** in **Page actions** also gives the width of the pages made from it. With **Default width**, the template leaves it to the settings of the workspace and of your account ([Page width](pages.md#page-width)).

## Applying a template to a page

In **Page actions** of a page, choose **Apply a template…**, then the template. The properties of the template that the page lacks are added; those of the page keep their value and their place. If the page already has content, choose what happens to it:

- **Add the template content at the end**;
- **Replace the page content**;
- **Keep the page content (properties only)**.

![Applying a template to a page](images/apply-template.png)

## Inserting a template in a page

In the “/” menu, the templates of the workspace are offered after the blocks: choosing one inserts its content where the cursor is.

## Variables

These variables are replaced when a page is made from the template, in its content and in its title:

| Variable     | Replaced by               |
| ------------ | ------------------------- |
| `{{date}}`   | The day                   |
| `{{time}}`   | The time                  |
| `{{title}}`  | The title of the new page |
| `{{author}}` | Your name                 |

A template titled “Meeting of {{date}}” makes pages titled with the day. Variables keep their English names whatever the language of the interface.

## A template built on another one

On a template, **Inherits from the template** chooses a parent template. The template then takes the properties of its parent. To take its content too, write `{{PARENT}}` alone on a line: it is replaced by the content of the parent when a page is made.

A row template of a database can inherit too, from a workspace template or from another row template of the same database. A new row then takes the content of the parent in place of `{{PARENT}}`, its icon, cover and tags, and the values of its properties named like a column of the same type. The row template's own values win. A change to the parent shows in the next new row, and in the [Template content of rows](databases.md#template-content-of-rows), whose `{{prop:Column}}` variables are filled in the parent's content too.

![A row template inheriting from a workspace template](images/row-template-parent.png)

## Templates of database rows

A database can have its own templates for new rows; see [Databases](databases.md#templates-of-rows). Under **Templates**, the **Row templates** section lists them by database, with buttons to edit, rename, duplicate or delete each one.

![The row templates on the Templates page](images/templates-row-templates.png) One of them can be shown in every row, filled with its values: see [Template content of rows](databases.md#template-content-of-rows).

## Limitations

- A page made from a template does not follow later changes of the template.
- Templates do not appear in the tree of pages: they are listed under **Templates**.
