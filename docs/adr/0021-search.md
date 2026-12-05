# ADR 0021 — Full-text search

- **Status**: accepted
- **Date**: 2026-12-04
- First slice of [amigne/trameo#17](https://github.com/amigne/trameo/issues/17). Builds on ADR 0009 (plain text of the blocks), ADR 0014 / 0017 (properties) and ADR 0020 (collections).

## Context

The sidebar had a muted "Rechercher" entry. People need to find a page by its title, its content, its properties, its tags, or the values of a database row, across a workspace, in French, without caring about accents. The architecture keeps PostgreSQL as the only search engine (no Elasticsearch).

## Decision

### Index (`page_search`, migration `0003_search_and_admin`)

- One row per page: `body` (plain text of the content, first 200,000 characters), `props` (values of its properties and names of its tags, from the root document), `row_props` (values of a database row, from the database document), `template`, `body_indexed_at`.
- A generated `tsv`: `props` and `row_props` at weight B, `body` at weight C, with the text search configuration `trameo_fr` (copy of `french` whose word mappings go through `unaccent` first). GIN index.
- Titles are not copied: they are read from `pages`, matched with `to_tsvector('trameo_fr', title)`, a `LIKE` on `trameo_fold(title)` (immutable `lower(unaccent(...))`) and a trigram similarity (`pg_trgm`, index on `trameo_fold(title)`) for typos.
- The row is deleted with its page (`ON DELETE CASCADE`).

### Indexing

- The sync hub reports every change. A page document gives the body and, for a database, its row values; the root document gives properties, tags and templates. Changes are grouped per document (2 s) before reading it again, so typing does not rewrite the index on each keystroke.
- A catch-up indexes the pages with no `page_search` row: at startup, and after each projection of the tree (pages created, imported, restored). It also re-reads their databases and the root documents, since row values may arrive before their pages reach the tree.
- Everything is derived: dropping `page_search` and restarting rebuilds it.

### Query (`GET /api/v1/search?q=&workspace_id=&limit=`)

- Limited to the workspaces the account can read; an optional workspace narrows it. Trash and templates are left out.
- Words are `\w+` of the query (at most 8). Every word is required, the last one as a prefix (`réunion & bud:*`), so results come while typing. No user text reaches the `tsquery` syntax.
- Ranking: exact title, then title prefix, then title words and trigram similarity, then `ts_rank` of the content and properties. A snippet (`ts_headline`) surrounds the matched words with `\u0002` and `\u0003`, given by the response (`mark_start`, `mark_end`), so the client highlights them without parsing HTML.

### Client

- `Ctrl K` / `⌘ K` or the sidebar entry opens a palette. Titles of the open workspace are matched locally at once (and offline), the server hits replace and complete them as they arrive (debounced 180 ms). Server hits use the local title and path when the tree knows the page (fresher). Arrow keys, `Enter` opens, `Escape` closes.

## Consequences

- Search reflects edits within a few seconds, not instantly; titles are always current since they are read from `pages`.
- Only the server searches content: offline, the palette finds titles only and says so.
- Language is French for every workspace. Per-workspace language (I18N) will need a configuration per language and a column choosing it.
- Built-in columns (created, modified, by whom), the databases API and multi-page moves are the next slices of #17.
