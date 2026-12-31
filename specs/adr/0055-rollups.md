# ADR 0055 — Rollup columns

- **Status**: accepted
- **Date**: 2026-12-17
- Implements [amigne/trameo#417](https://github.com/amigne/trameo/issues/417), part of [#95](https://github.com/amigne/trameo/issues/95). Builds on [ADR 0040](0040-formula-columns.md) (formulas, shared cases) and [ADR 0054](0054-reverse-relations.md) (reverse relations, loading of another database's document).

## Context

A rollup shows, for each row, a value computed over the rows it is linked to: the total of the Hours of the tasks of a project, the earliest date of the activities of a trip. The linked rows live in another database, whose values are in another Yjs document.

## Decision

1. **A computed column**, of type `rollup`, that stores no value. Its definition, in the database document:

   ```
   properties[<id>] = { name, type: "rollup", order, createdAt,
                        rollupRelation: <relation or reverse relation column of this database>,
                        rollupColumn:   <column of the linked database>,
                        rollupFunction: <function> }
   ```

   The relation must be limited to a database (`relationTo`), or be a reverse relation (its source database). The linked rows are the values of the relation (reverse: the rows linking to the row) that are rows of that database, out of the trash.
2. **Functions** and the type of their result:

   | Function                                            | Column         | Result                                          |
   | --------------------------------------------------- | -------------- | ----------------------------------------------- |
   | `count`, `countFilled`, `countEmpty`, `countUnique` | any            | number                                          |
   | `percentChecked`, `percentUnchecked`                | checkbox       | number (0 to 1, shown as a percentage)          |
   | `sum`, `average`                                    | number         | number                                          |
   | `min`, `max`                                        | number or date | number or date                                  |
   | `range`                                             | date           | date (earliest start to latest end)             |
   | `list`                                              | not a checkbox | text (the readable values, separated by commas) |

   Values of several items (multi-select, people, relations) count item by item for `countUnique` and `list`. Empty values (an unchecked checkbox included) are left out of every function except `count` and `countEmpty`. A function with nothing to compute (an average of no number) has no value.
3. **Errors are results**, as for formulas, but for the whole column: the relation or the column is missing, the relation is not limited to a database, the column's type does not fit the function, or a cycle: a rollup never reads a rollup, nor a formula that reads a rollup. One error concerns single rows: the formula of a linked row is past a limit (ADR 0040, #1059).
4. **Static type.** The result type depends on the function and on the type of the column read: the column sorts, filters and feeds formulas as a number, a date or a text. Formulas of the database read rollups; rollups read the values of the linked database, its formulas included.
5. **Loading.** As for reverse relations, the linked database's document is opened next to the database; the column is not shown until it is loaded. The server loads it for exports (CSV, Markdown table, front matter) and the rows API.
6. **Shared cases.** The computation over a list of values is a pure function on both sides, run against `packages/workspace/src/rollup-cases.json`.

## Consequences

- No stored value, no conflict; a rollup always reflects the linked database.
- A rollup of rollups is not possible.
- Showing a database costs the loading of each database its rollups and reverse relations read.
- Clients older than this version see a column of an unknown type, read-only.
