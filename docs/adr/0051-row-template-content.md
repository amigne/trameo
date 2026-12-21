# ADR 0051 — Template content of database rows, rendered when read

- **Status**: accepted
- **Date**: 2026-12-13
- Implements [amigne/trameo#347](https://github.com/amigne/trameo/issues/347). Builds on [ADR 0007](0007-folders-tags-and-databases.md) (databases), [ADR 0017](0017-properties-per-page.md) and [ADR 0026](0026-template-inheritance-and-variables.md) (templates), [ADR 0028](0028-synced-blocks.md) (synced blocks).

## Context

A database of similar items (routers, contracts, people) often needs the same text in every row, written once and filled with each row's values: a configuration, a sheet, a summary. The first idea was an automation writing the page on every change of a row. It would store a copy in each page, and every copy brings a conflict: a page that already has content, an automation deleted or paused, bursts of runs while typing, edits that bypass a lock (offline, API, assistant), comments and block links lost when the copy is rewritten, several automations on one database.

## Decision

1. **A database names one of its row templates** (`contentTemplate` on its root entry). The template is an ordinary template page, written with variables: `{{Name}}`, `{{date}}` and `{{author}}` (the row's name, creation day and creator), `{{prop:<column>}}` (a column by name, case-insensitive).
2. **A "Template content" block** in a row page marks where the template shows. It stores nothing else. It is inserted at the top of new rows, by hand with `/template-content`, or in every row at once from the database's menu.
3. **Rendered when read, never stored.** The editor draws the rendered template in a read-only editor inside the block, again on every change of a value, of the row's name or of the template, offline included. Every other read renders it on the server, before converting the page: Markdown and archive exports, PDF, search, assistant, MCP and API (`jobs/reading.page_expander`, next to the synced blocks' expansion). Search reads a row again when its values, its name or the template change.
4. **One engine, twice.** `packages/workspace/src/row-template.ts` and `server/src/trameo/documents/row_template.py` follow the same rules, checked by shared cases (`row-template-cases.json`). Values replace text inside the template's blocks, formatting kept, never through Markdown: a value cannot change the structure. Values read the same everywhere: names of options, people and pages, ISO dates (times in UTC), ✓ / ✗.
5. **A simplified template**: synced blocks, database views, template content blocks and `{{PARENT}}` are left out of the rendering.
6. **Renaming a column** rewrites `{{prop:…}}` in the template; an unknown column stays as written and is listed under the block.

## Consequences

- None of the automation's conflicts exist: nothing is written in the rows, so nothing is overwritten, locked or left behind; removing the template empties the blocks; a change of the template shows in every row at once.
- The rendering costs a read of the database and template documents each time a row is read on the server; search narrows its work to the rows whose values or name changed.
- Dates are not shown in the reader's language: the same text everywhere (exports, search, devices) was preferred.
- A row moved out of its database keeps its block, which shows nothing until it is back in a database with a template.
