# ADR 0020 — Collections: saved, rule-based page lists

- **Status**: accepted
- **Date**: 2026-12-03
- Fixes [amigne/trameo#25](https://github.com/amigne/trameo/issues/25). Builds on ADR 0014 / 0017 (page properties) and ADR 0016 (database views).

## Context

Folders store pages, tags are carried by pages. People also want lists that gather pages from anywhere, kept up to date by themselves ("everything tagged _projet_ created this year") and completed by hand, like AFFiNE's collections. AFFiNE backups carry them (`setting.collections`), and the import had to drop them.

## Decision

### What a collection is

- A **name**, **rules** and a **manual list**. Its pages are the pages matching the rules, plus the pages of the manual list, minus trashed pages and templates. Folders and databases are not listed; database rows are (title, tags and creation date only: their properties live in the database document).
- A collection without rules shows its manual list only. A page can be in several collections. Deleting a collection never touches pages.
- Recomputed live from the root document, offline included: nothing is stored per page.

### Rules

- A rule is a view filter (`{ property, op, value? }`, `views.ts`), so collections and database views share one evaluation and one editor. `property` is a property id, or a built-in column: `title`, `tags` (value: a tag id; `contains`, `notContains`, `empty`, `notEmpty`; merged homonyms resolved) or `createdAt` (a day; `is`, `before`, `after`).
- `match`: `all` (default, not written) or `any`. AFFiNE combines its filters with "and" but has "any of" filters on tags: a collection made of one such filter becomes `any`.

### Storage (root document)

```
collections: Y.Map<collectionId, Y.Map>
  name     string
  order    string     fractional order key in the sidebar
  rules    JSON       [{ property, op, value? }]   (replaced as a whole)
  match    string     "any" (absent: all)
  sort     JSON       { property, direction } or absent (tree order)
  pages    Y.Map<pageId, true>    manual list: one key per page, so two devices adding
                                  pages offline keep both
```

- A rule naming a deleted property or tag is ignored (it never hides pages).
- The server does not read collections yet: there is no API or search over them. The import writes them (`add_items`).

### Interface

- Sidebar section "Collections": the list, "Nouvelle collection"; a collection opens at `/collections/<id>`.
- The collection page: name, rules (same filter rows as database views, plus the built-in columns), "all / any", sort, then the pages (with their location). A page of the manual list can be removed from it there.
- Page menu: "Ajouter à une collection" (sub-menu of collections, checked when the page is in the manual list).

### AFFiNE import

`setting.collections` of the root document: `{ id, name, rules: { filters: [{ type, key, method, value }] }, allowList }`. Translated filters: tags (`include-all` → one `contains` per tag; `include-any-of` → `contains`, `any` when it is the only filter; `not-include-any-of` → one `notContains` per tag; `is-empty` / `is-not-empty`), created date (`after`, `before`, `is-empty`…), title (`match` → `contains`), and custom properties of the text, number, checkbox and date types. Others (favorite, journal, updated date, "last 7 days"…) are left out with a warning: the collection then shows more pages, never fewer. The allow list becomes the manual list.

## Consequences

- Collections stay in step with the pages without any background work; their cost is one pass over the tree per open collection.
- Rules cannot read database row properties; a future server projection (search, #17) could lift that.

## Rejected options

- **A collection as a folder of links**: it would not follow changes of tags or properties.
- **Rules in a language of their own**: a second filter engine and editor next to database views.
