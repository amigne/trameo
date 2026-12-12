# ADR 0042 — Databases created by the assistant

- **Status**: accepted
- **Date**: 2026-12-12
- Implements [amigne/trameo#278](https://github.com/amigne/trameo/issues/278). Builds on [ADR 0032](0032-ai-providers.md) (proposals), [ADR 0016](0016-databases.md) (databases) and [ADR 0014](0014-page-properties.md) (property definitions).

## Context

Asked to "create a database", the assistant answered with an SQL `CREATE TABLE`: no prompt said what a database is in Trameo, and page writing could only produce page content as Markdown. A Trameo database is an item of the tree with its own document (columns, values, views) and rows that are pages, so it cannot come out of the Markdown converter.

## Decision

### What the model writes

- The chat and page-writing prompts describe Trameo databases (`DATABASE_FORMAT` in `trameo/ai/prompts.py`): "database" means a Trameo database, never SQL unless the person asks for it.
- A proposed database is **one fenced block in the language `trameo-database` holding JSON**: name, columns (name, type, options with colors for selects, number format), sample rows (title and values by column name, options by name) and the first view (type, and the select column of a board or the date column of a calendar). In page writing the block is the whole answer; in the chat a sentence comes before it.
- A fenced block, rather than a separate endpoint or a provider's structured output, keeps one request whatever the person asked for (the model decides whether the request is a database), works with every provider of ADR 0032, and survives in stored chat conversations.

### Checking it

- `trameo/ai/database.py` finds the block and cleans it: unknown columns and types, duplicate names, a column repeating the title and formulas are left out (formulas need the expression language of ADR 0040); values are checked against the column type (dates as in ADR 0014, URLs, e-mails, finite numbers); an option used by a row but not listed is added; a board without a select column or a calendar without a date column falls back to a table. Limits: 30 columns, 50 options per column, 50 rows.
- Unreadable JSON, or no column left, is an error (`bad_database` in the stream, `ai_bad_database` from `/ai/answer-blocks`): a proposal is never half-made.
- `trameo.ai` may not import `trameo.documents` (independent business modules): the module keeps its own copy of the types, colors and number formats, like the mirrors between `properties.ts` and `properties.py`.

### Proposal and creation

- `POST /ai/write` ends with `done` carrying `database` (and no blocks); `/ai/answer-blocks` returns `database` for a chat answer holding such a block. Refining works as for pages: the earlier versions (the JSON blocks) and the remarks are sent again.
- The proposal shows a preview of the table (columns with their type icons, sample rows, view). While it streams, and in the chat, the block is summed up instead of shown as JSON.
- **Creation is done by the person's application on accepting**, like the insertion of blocks: a database item is created **as a child page of the current page** (`createDatabase`), filled with `fillDatabase` (`packages/workspace/src/database-draft.ts`: columns shown on row pages, options, formats, rows as pages with their values through `normalizeValue`, a view of the proposed type), and a `databaseView` block pointing to it is inserted where the proposal was: in place of an empty page, or after the paragraph of the caret for a chat answer. One placement, always the same, so the person is never asked where it goes.
- Everything is a normal local change: it works offline once the proposal is there, syncs like any database, and the block can be undone like any edit (the database itself then stays as a subpage, like a database made with `/database`).

## Consequences

- `/assistant` (editing selected text or the page) does not create databases: it rewrites text.
- The assistant does not change an existing database, nor fill people or files; both may come later.
- The MCP server (#216) can reuse `trameo/ai/database.py` when external tools create databases.
