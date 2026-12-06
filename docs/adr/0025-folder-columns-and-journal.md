# ADR 0025 — Folder columns and journal

- **Status**: accepted
- **Date**: 2026-12-04
- Last slices of [amigne/trameo#4](https://github.com/amigne/trameo/issues/4). Builds on ADR 0014 / 0017 (properties), ADR 0020 (collections) and ADR 0024 (built-in page attributes).

## Context

A folder listed its items with fixed columns (type, tags, created). Workspace properties could be read on each page, filtered in collections, but not seen side by side in a folder. Issue #4 also asks for a journal: a page per day, as AFFiNE's journal or Obsidian's daily notes.

## Decision

### Folder list view

- The folder's root entry holds `listView`: `{ columns, sort?, filters }`, plain JSON replaced whole (like a collection's rules). The default view (type, tags, created; tree order; no filter) removes the key.
- A column is a workspace property id or a built-in column: `kind`, `tags`, `createdAt`. A deleted property is dropped from the columns, the sort and the filters when read.
- **Columns** popover: built-in columns then workspace properties, with checkboxes; a column comes back at its place. **Filter** popover: the collections' rule editor (title, tags, created, properties), all rules must match. **Sort**: clicking a header cycles ascending, descending, tree order.
- Filtering and sorting reuse the collections' functions (`matchesRule`, `sortPages`). Values are shown read-only with the cards' `ValueDisplay`; they are edited on each page.
- Readers see the view; only writers change it, since it is shared by everyone.

### Journal

- A page's root entry may hold `journal: "YYYY-MM-DD"`: it is that day's journal. A folder with `journalHome: true` receives new journal pages.
- **Journal du jour** in the sidebar opens today's page (local day). If there is none, it is created with the long date as title (« vendredi 4 décembre 2026 »), at the top of the journal folder, itself created at the end of the root the first time (« Journal », calendar icon). The folder can be renamed or moved: its key stays.
- A journal page shows its day under the title, buttons to the previous and next days that have a page, **Aujourd'hui**, and a button that takes the page out of the journal.
- Two devices creating the same day offline make two pages: the oldest is the day's page; the other stays an ordinary page with the same key.
- Markdown export writes `journal:` in the front matter; the Markdown / Obsidian import reads it.

## Consequences

- No migration: absent keys mean the default view and no journal.
- The folder view prefigures database table views but stays read-only per cell, which keeps the root document the only place for page properties.
- Journal templates (#70): a new journal page starts from the journal folder's `defaultTemplate`, like a page created in any other folder (attributes in the root document, content copied by the application); its title stays the day. Two devices creating the same day offline each fill their own page, so the kept (oldest) page has the template content.
- Not done: a calendar of journal days, and columns in tag and collection lists (they keep the default columns).
