# ADR 0040 — Formula columns

- **Status**: accepted
- **Date**: 2026-12-11
- Implements [amigne/trameo#94](https://github.com/amigne/trameo/issues/94).

## Context

A database column should compute its value from the other columns of the row (arithmetic, text, dates, conditions), as in Notion. Values are shown by the client (tables, views, filters, sorts, offline) and by the server (CSV and Markdown exports, rows API, front matter). Notion's formula language has hundreds of functions, lists, `let` and a `prop.method()` syntax: copying it would be large, and it changes.

## Decision

- **A property type `formula`**, computed (`COMPUTED_TYPES`, ADR 0022): its definition holds the expression (`formula` string), no page stores a value. An older client shows it as an unknown type, read-only.
- **A small expression language**, close to Notion's first syntax so that it reads familiar:
  - values: numbers, texts (`"…"`), `true`/`false`, dates (`2026-09-03` or `2026-09-03T12:30Z`, UTC), empty;
  - `prop("Column")` (column names compared without case), `title()`;
  - operators `+ - * / % ^`, `== != < <= > >=`, `and or not`, parentheses;
  - 27 functions (`FORMULA_FUNCTIONS`): `if`, `empty`, numbers (`abs round floor ceil sqrt min max toNumber`), texts (`length upper lower trim contains replace concat slice toText`), dates (`today now date dateAdd dateBetween year month day`).
- **Empty values**: empty in number and date operations, `""` in texts, false in conditions; `if`, `and`, `or` only evaluate what they need.
- **Errors** are results, not exceptions for the caller: `syntax`, `property`, `function`, `arguments`, `type`, `division`, `number` (not finite), `date`, `unit`, `cycle` (a formula that reads itself, directly or through another formula). The cell shows "Error" with the message; the formula window checks the syntax as you type.
- **Static result type** (`formulaType`): from the operators, the functions and the types of the columns read; `if` with two different types, or `+` of unknown operands, gives `any`. The column sorts and filters as a number, a checkbox, a date or a text accordingly (`columnValueType`).
- **Two implementations** of the same language: `packages/workspace/src/formula.ts` (screen, offline, sorts, filters) and `server/src/trameo/documents/formula.py` (exports, rows API). Numbers follow JavaScript on both sides (IEEE doubles, `%` with the dividend's sign, numbers written as `String(n)` writes them, `round` half up). Both run the same cases, `packages/workspace/src/formula-cases.json`, in their test suites.
- **Columns of the same database only**: `prop()` reads the properties of the document the formula belongs to.
- **Renaming a column rewrites the formulas that read it**, in the same transaction (`renameInFormula`): references are names, as the reader writes them.
- **Limits**: a text of 100,000 characters, a cost for the formulas of one page (`MAX_WORK`), and one for the pages computed together: a view, a list or the linked rows of rollups on screen (`MAX_VIEW_WORK`), an export on the server (`MAX_READER_WORK`). Past a limit, the remaining formulas give the error `length`. A view reads each row once (`PropertySnapshot.reader`). A view of 10,000 rows with a dozen ordinary formulas stays below its limit (#1050). A rollup reads only the rows it links to. When one of them is past a limit, the rollup gives the error `length` in the rows that link to it, and so do the formulas that read it: a partial result would be wrong. Exports and the API leave these cells empty, like those of any formula in error (#1059).
- `today()` is the reader's day on screen and the server's UTC day in exports; `now()` is the current minute, UTC.

## Rejected

- Notion's full language (lists, `let`, `map`, method calls): too large for a first version; the subset above covers arithmetic, text, dates and conditions.
- Storing computed values in the documents: every reader would write, readers without write access could not, and offline devices would conflict.
- Evaluating only on the client and leaving exports empty: a CSV export would lose the column.
- References by property id in the stored formula: unreadable for the person who edits it; renaming is handled by rewriting instead.
- A JavaScript sandbox (`eval`-like): unsafe, and impossible to mirror on the server.

## Consequences

- Formula results are not indexed by search (they may depend on `today()`).
- The Notion import still turns formulas into the type of their result (ADR 0016); translating Notion formulas to this language is left for later.
- Retyping a formula column, or into one, is not offered.
