# ADR 0022 — Created and edited: times and authors

- **Status**: accepted
- **Date**: 2026-12-04
- Second slice of [amigne/trameo#17](https://github.com/amigne/trameo/issues/17) (built-in columns). Builds on ADR 0014 / 0017 (properties) and ADR 0020 (collections).

## Context

Databases need Notion's built-in columns: when a row was created and last edited, and by whom. Notion exports them as `created_time`, `last_edited_time`, `created_by` and `last_edited_by`; the import kept the last edit as a frozen date and dropped the others. Every item already has `createdAt` in its root entry. Nothing recorded the author or the last edit.

## Decision

### Stamps on the root entry

Each item's root entry gains three optional keys:

- `createdBy`: the account that created the item;
- `editedAt` (ms) and `editedBy`: the last change.

Absent `editedAt` means "not changed since its creation": the edited time and author fall back to the created ones.

The **device making the change** writes them (`packages/workspace/src/stamp.ts`), from the `afterTransaction` of each open document, local transactions only. Updates received from the server or loaded from the local copy are applied with `local = false`, so they never count.

- An entry added locally gets `createdBy`.
- An edit counts when it changes an entry (title, icon, cover, properties, tags…), the content document of a page, or a row's values or the columns of a database document. Moves (`order`, `parent`) and the trash do not count.
- **Synced contents** (ADR 0028, #36): a change inside a synced block stamps the content's own entry in the root `synced` map (`editedAt`, `editedBy`; `createdBy` is set when it is created). The pages that show it are not stamped: their own content did not change, and one edit would otherwise mark every place edited, moving them all in "recently changed" lists, sorts and the edited columns.
- An item is re-stamped at most once a minute per account. Typing writes the root document about once a minute, not on every key.

Why the client and not the server: the server only sees whole documents after the fact, so it would have to compare them to find which entries changed. It would also date offline edits at the time they reach the server. A client-written stamp gets the true time and needs no extra round trip. It is not a security boundary: any member who can write could already rewrite the root document.

Server-side writers stamp too: an import sets `createdBy` to the account that started it. Notion's `created_time` and `last_edited_time` become `createdAt` and `editedAt`.

### Computed property types

There are four new property types: `createdTime`, `editedTime`, `createdBy` and `editedBy`. Like any column or workspace property, each has a name, an order and a visibility, but it stores **no value**. Its value is read from the item's entry (`computedValue`, `PropertySnapshot.values(raw, page)`, and `computed_value` in Python):

- the times are date values with minutes, in UTC (`2026-12-04T15:30Z`);
- the authors are person values (`[accountId]`).

So filters, sorts, display, CSV export and Markdown front matter reuse the date and person code (`valueType`). Date filters compare the local day, as shown.

These types are read-only. They are never retyped, cannot be required, and never feed boards or calendars, since moving a card there would have to write a value. Values written under their key are ignored. Search does not index them.

### Notion import

Columns of type `created_time` and `last_edited_time` become `createdTime` and `editedTime`, and the rows keep their Notion times. `created_by` stays dropped and `last_edited_by` stays a frozen person column: the import does not know which member a Notion author is.

## Consequences

- The times and authors are correct for everything created or changed from now on. Older items show their creation time, no author, and their creation as their last edit.
- A change made by a device whose clock is wrong is dated by that clock.
- A page opened in an editor that adjusts an empty document on load (an empty paragraph) can count as edited.
