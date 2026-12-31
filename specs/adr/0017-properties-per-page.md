# ADR 0017 — Properties carried by each page

- **Status**: accepted (slices 1 to 4; templates done with #19)
- **Date**: 2026-12-02
- Amends the display rules of [ADR 0014](0014-page-properties.md); relies on templates ([amigne/trameo#19](https://github.com/amigne/trameo/issues/19)) and keeps the database rules of [ADR 0016](0016-databases.md).

## Context

ADR 0014 made property **definitions** workspace-wide and stored one key per **filled** property on each page. Which properties a page shows is then decided by the definition, not by the page:

- `always` shows the property, empty, on **every** page of the workspace;
- `filled` (the default) shows it only once the page has a value: an empty property added to a page is gone after a reload;
- "N other properties" counts every property of the workspace.

After a few imports and a few uses, every page offers dozens of properties that have nothing to do with it. The author asked for the Obsidian model instead.

**How Obsidian does it** (help pages _Properties_, _Properties view_, _Templates_, _Bases_):

- Each note stores its own properties in its front matter: a note has exactly the properties written in it, empty ones included, and no other.
- The **type** of a property name is shared by the whole vault: once a name has a type, every note uses it with that type.
- Inserting a **template** adds the template's properties to the note, merged with those it already has.
- The _All properties_ view lists every name with its type and number of uses, and renames a name everywhere.
- _Bases_ select notes by filters; the values stay in the notes.

## Decision

### Definitions stay shared, membership becomes per page

- The workspace keeps one **vocabulary** of definitions (`properties`: id, name, type, options, number format), as in ADR 0014. Like Obsidian's vault-wide types, it keeps filters, folder views, search and database columns consistent, and avoids near-duplicates.
- A page **carries** the properties it has. The key `pages[id]["prop:<propertyId>"]` now means "this page has this property":
  - a valid value: the property is filled;
  - `null`: the property is on the page, still empty;
  - no key: the page does not have the property, whatever the definition says.
- A value that does not fit the type stays ignored on read (ADR 0014); the property is then shown empty, and the next edit replaces the value.
- The panel shows **exactly** the properties the page carries, in the order of the vocabulary. "N other properties" disappears.
- **Clearing** a value writes `null` (the property stays); **removing** the property from the page deletes the key, value included, with no confirmation (one key, undo restores it).
- "Add a property" searches the vocabulary, most used first, and creates a definition when the name is new (same name with another type: refused, as now).

### Display settings

- `always` and `filled` no longer apply to ordinary pages: membership replaces them. Existing `always` definitions stop showing on pages that do not carry them; no value is lost, since only filled properties had keys.
- `display` stays meaningful for **database columns** only (ADR 0016): a database is the template of its rows, every row carries every column, and `always` / `filled` / `hidden` decide how the row page shows them.

### Templates give the starting set

- A template (#19) is a page: the properties it carries, with their values or `null`, are copied to a page created from it.
- **Applying** a template to an existing page merges like Obsidian: missing properties are added with the template's value or `null`; properties already on the page keep their value.
- A **folder** can have a default template (`defaultTemplate: <pageId>` on the folder entry): a page created in that folder starts from it. A database keeps its columns as the template of its rows, plus the row templates of #19.
- Copies, not links: changing a template later does not change the pages made from it.

**Storage and interface (slice 3).** A template is a page entry with `template: true`: edited like any page, kept out of the tree (sidebar, folder views, tags, link search), listed on the "Modèles" page (`/modeles`). Its content is copied block by block into the new page, which must still be empty: applying a template to a page with content only merges the attributes. The page menu offers "Appliquer un modèle…" and "Enregistrer comme modèle"; a template shows a banner with "Nouvelle page depuis ce modèle"; the folder menu sets the template of its new pages. The server sees templates as pages (rights, exports). Database row templates, inserting a template with the slash menu, variables, template inheritance and the import of Notion templates came later: see [ADR 0026](0026-template-inheritance-and-variables.md).

### Managing the vocabulary

A **"Workspace properties"** page lists every definition with its type and number of uses (pages and templates carrying it, counted from the root document), and offers:

- rename (everywhere at once, as now);
- **merge** two properties of the same type (values moved, choices matched by name, the other definition deleted);
- delete: at once when unused, after confirmation when pages still carry it;
- later, change the type of a property with conversion of its values, after confirmation.

The page is reached from the sidebar ("Propriétés", `/proprietes`). A merge keeps the value already on a page that had both properties and reports how many were kept; deleting an unused property needs no confirmation. Uses count every page entry, trash included.

**Type change (slice 4).** The "Type" sub-menu of a property (page panel, database column, workspace properties page) converts every value: text ↔ number (decimal comma), checkbox (oui/non, true/false…), date (`2026-12-24` or `24/12/2026`), url and email when they match, choices by name (created when missing, a comma-separated text giving several), one choice ↔ several (only the first kept), number ↔ checkbox. A value that cannot convert is emptied and the page keeps the property. With no loss the change is immediate; otherwise a window gives the counts and asks. The number format and the options are removed when the new type has none. A database column copied from a workspace property is a separate definition: changing one does not change the other.

Unused definitions are not deleted automatically: a device offline, a template or a database may still need them.

### Moves, import and export

- Moves into and out of databases (ADR 0016, slice 6) carry the **values**. A property carried empty (`null`) without equivalent in the destination is dropped without question: no value is lost. On the way out, the row page carries the transferred values only.
- **Imports**: front matter keys with an empty value become `null` (the property stays on the page, as in Obsidian); Notion page properties keep their values. Database rows are unchanged (ADR 0016).
- **Export**: the front matter lists every property the page carries; an empty one is written `name:` (null), so Obsidian reads the same set back.

### Compatibility

- The change is additive: `null` values are new, and the root document schema stays at version 2.
- An older client ignores `null` (invalid value): it does not show empty properties, and its edits keep the keys it does not know about.
- Server mirror (`documents/properties.py`): reads `null` as "present, empty" for export and projections.

## Slices

1. `null` membership in `properties.ts` and its server mirror; panel showing carried properties; clear vs remove; front matter import and export.
2. "Workspace properties" page: uses, rename, merge, delete.
3. Templates (#19) with property sets, applying with merge, folder default templates.
4. Type change with value conversion.

Each slice: unit tests on the document helpers, an e2e scenario in Chromium, Firefox and WebKit, docs updated.

## Consequences

- Pages show what concerns them; the vocabulary is managed in one place instead of being pushed onto every page.
- The root document grows by one key per carried empty property, small next to the content documents.
- Folder views and filters can tell "no value" (`null`) from "not relevant" (no key), e.g. a column shown only for the pages that carry the property.

## Rejected options

- **Free properties per page** (name, type and options on each page): no shared choices, types that drift apart, no database columns taken from the workspace. Obsidian itself shares types across the vault.
- **Keep `always`, change the default**: still a workspace-wide decision for every page.
- **Per-page order of properties**: one more value per page for little use; the vocabulary order is shared, as in a database. _Changed by the amendment below._
- **Live templates** (pages linked to their template): a change to the template would rewrite pages silently; Obsidian and Notion copy too.
- **A list of property ids per page** (`props: [..]`): one value for the whole list, so two devices adding properties offline would lose one side; one key per property keeps both (ADR 0014).

## Amendment (2026-12-31): order of the properties in a page

Some pages and templates need their own order: what matters most on an invoice is not what matters most on a contact ([amigne/trameo#396](https://github.com/amigne/trameo/issues/396)). A page may now have **its own order**, `pages[id]["propOrder"]`: a list of property ids in the root document. Without it, the page follows the order of the workspace, as before.

- The properties the list names come first, in its order; the others follow in the order of the workspace. So a property added later goes at the end, and a property removed, deleted or unknown is ignored. When the list names none of the page's properties, the page has no order of its own.
- The list is **one atomic value**, unlike the properties themselves: when two devices reorder a page at the same time, the last order is kept. No property can be lost, only a place.
- **Rows** too, on the entry of their page (never in the database document): the order is that of the page, whatever the views of the database show. Without it, a row follows the order of the columns.
- A **template** gives its order to the pages made from it; with a parent template, the child's own order wins. **Applying** a template to a page never moves the properties the page has: it gives its order only to a page that had no property. A row template gives its order to its rows; the order of a workspace template it inherits from, which names other properties, does not reach them.
- The order comes back with a past version, follows a property merged into another, and goes along to another workspace. Exports keep the order of the workspace.
- An older client ignores the key and keeps it.
