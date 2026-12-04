# ADR 0026 — Template inheritance, variables and row templates

- **Status**: accepted
- **Date**: 2026-12-04
- Completes [amigne/trameo#19](https://github.com/amigne/trameo/issues/19) and [amigne/trameo#32](https://github.com/amigne/trameo/issues/32). Builds on the templates of [ADR 0017](0017-properties-per-page.md) and on databases ([ADR 0016](0016-databases.md)).

## Context

ADR 0017 made a template a page with `template: true`, copied into a new page. Still missing: starting an empty page from a template, inserting a template in the middle of a page, variables (date, title…), a template built on another one (#32), templates for database rows, and the templates of a Notion import.

## Decision

### Inheritance

- A template entry may hold `templateParent: <templateId>`. Setting it refuses a cycle (`setTemplateParent`); a parent in the trash, or not a template, ends the chain (`templateChain`).
- **Attributes** (properties, tags, icon…) are taken along the chain: a new page copies them from the top template down, so the child wins; applying a template to a page merges from the template up, and what the page already has wins (ADR 0017).
- **Content**: a paragraph holding only `{{PARENT}}` is replaced by the parent template's content, itself expanded the same way (`expandTemplate`, with a cycle guard). A child without the macro does not take its parent's content.
- Changing a parent shows in every child at once, since the chain is read when a page is made. A page made from a template never changes afterwards: re-applying the template is how one updates it.

### Variables

`{{date}}`, `{{time}}`, `{{title}}` and `{{author}}` are replaced in the content and in the title when the template is used (`fillVariables`). A template whose title holds a variable gives its title to the new page (« Réunion du {{date}} »). The author is the current account's name, never its e-mail. Unknown `{{…}}` stay as written. Macro names are English only, like `{{PARENT}}`: a template reads the same whatever the language of the interface (I18N); only the values follow the locale (the date).

### Using a template

- An empty, editable page shows « Partir d'un modèle » with the list of templates.
- The slash menu has a « Modèles » group: the chosen template's rendered content is inserted at the cursor.
- « Appliquer un modèle… » asks what to do with the content: replace it, add the template after it, or keep it (attributes only).

### Row templates

- A template whose parent in the tree is a database is a **row template**. It stays out of the workspace templates (`tree.rowTemplates(dbId)`), and out of the database rows (client views, CSV export, the API's `database_rows`).
- Next to « Nouvelle ligne », a menu lists the row templates, creates one, and sets the default (`defaultTemplate` on the database entry, as for folders). A row made from it copies the template's root attributes, its column values in the database document and its content.

### Notion import

A Notion « template » button becomes a template page (its children are its content), and the page holding the button gets a paragraph « Modèle : » with a link to it. The import report counts it as a page.

## Consequences

- No new document: everything sits on root entries already synced and exported.
- Templates stay copies (ADR 0017): inheritance is resolved when a page is made, never live in a page.
- Variables are read at insertion time on the device that inserts: date and time are local.

## Rejected

- **Live pages linked to their template**: rejected again (ADR 0017); the user re-applies a template instead.
- **Inherited content without a macro** (parent always prepended): the child could not place it, nor leave it out.
- **Notion's template button as a block**: Notion has deprecated it; a template page is what Trameo already has.
