# ADR 0054 — Reverse relation columns

- **Status**: accepted
- **Date**: 2026-12-17
- Implements [amigne/trameo#416](https://github.com/amigne/trameo/issues/416), part of [#95](https://github.com/amigne/trameo/issues/95). Builds on [ADR 0007](0007-folders-tags-and-databases.md) (one document per database), [ADR 0014](0014-page-properties.md) (property definitions), [ADR 0022](0022-created-and-edited-columns.md) (computed columns).

## Context

A relation column of database A can be limited to the rows of database B (`relationTo`, #318). The link is one-way: B knows nothing about it. Each database has its own Yjs document, so the rows of A that link to a row of B can only be found by reading A's document.

Two designs were weighed:

1. a **computed** reverse column, read-only, derived from A's values;
2. a **stored mirror** column, editable on both sides, where every change writes two documents without atomicity, and offline edits, deletions, retyping and merges have to reconcile both sides.

## Decision

1. **Computed, read-only.** The reverse column is a column definition in B's document, of type `reverseRelation`, that stores no value:

   ```
   properties[<id>] = { name, type: "reverseRelation", order, createdAt,
                        source: <database A>, sourceProperty: <relation column of A> }
   ```

   For each row of B, its value is the list of the rows of A (tree order, trash excluded) whose `sourceProperty` value contains the row. Links are edited on A's side only.
2. **Shown on request.** The settings of a relation limited to a database offer **Show in the other database**: switching it on writes the definition into B's document, switching it off deletes it. The definition can also be deleted from B. One reverse column at most per relation.
3. **Name.** The column is named after A, the source database (its current title), and after the relation too when A has several relations shown in B: “Activities (Trip)”. It follows renames without any write. The stored `name` is only a fallback, kept for readers that do not compute it.
4. **Follows its relation at read time.** A reverse column whose source database is gone or in the trash, whose `sourceProperty` no longer exists, is no longer a relation, or no longer targets B, is not shown, nor exported. Deleting a relation or changing its target also deletes the definition from B when B can be opened; otherwise it stays hidden until it is shown again or deleted.
5. **Loading.** The client opens A's document next to B's, like any document (offline: its local copy). Until A is loaded, the reverse column is not shown, so it never shows partial values. The server loads A's document when it reads B for an export (CSV, Markdown table, front matter), the rows API and the AI database tools, and writes the reverse column as the titles of the rows, like a relation.
6. **Filters, sorts, formulas.** The column compares, filters, sorts and feeds formulas as a relation.

## Consequences

- No conflicts and no reconciliation: the reverse side is always what A holds.
- Showing B costs the loading of A's document as well, once per source database.
- A relation that is not limited to a database (any page) has no reverse column: its targets are not the rows of one database.
- Clients older than this version see a column of an unknown type, read-only, with the stored name (before 1.0, clients and server share a version, [#353](https://github.com/amigne/trameo/issues/353)).
- Editing from B, as in a two-way relation, is left for later; it would write A's values, not a mirror.
