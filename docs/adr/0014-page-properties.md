# ADR 0014 — Page properties

- **Status**: accepted (workspace properties, panel, imports and export: done; database moves: done in ADR 0016; built-in properties and folder view columns: later)
- Display rules amended by [ADR 0017](0017-properties-per-page.md): each page carries its properties.
- **Date**: 2026-12-01
- Completes [ADR 0007](0007-folders-tags-and-databases.md); decision recorded in [amigne/trameo#4](https://github.com/amigne/trameo/issues/4).

## Context

Pages need **properties** shown under the title (status, amount, due date…), like AFFiNE for any page and Notion for database rows. Imports were the main loss: Notion row properties and Obsidian/Markdown front matter were kept as raw YAML blocks (266 such blocks in the author's four Notion workspaces).

ADR 0007 puts the values of a **database** in the database document. Pages outside a database need another home, and the two must never be shown at the same time.

## Decision

### One source of values per page

The source of a page's custom properties depends on its **effective parent** in the tree:

- a page **under a database** (a row, phase 2) reads its values from the database document;
- **any other page** reads them from its **entry in the workspace root document**.

There is never a second source on display. Until databases exist, every page uses its root entry. Moving pages in and out of a database follows the rules of [the decision in #4](https://github.com/amigne/trameo/issues/4) (transfer by property id, matching by name and type, confirmation before any loss, write order destination → parent → source).

### Storage (root document)

```
properties: Y.Map<propertyId, Y.Map>     workspace property definitions
  name       string
  type       string    text | number | checkbox | date | select | multiSelect | url | email | person | files
  display    string    always | filled (default, not written) | hidden
  order      string    fractional order key
  createdAt  number
  options    Y.Map<optionId, Y.Map{ name, color, order }>     select types only
  numberFormat string  thousands | percent | currency code (number only, ADR 0016)
  required     boolean true on a required database column (ADR 0016, slice 6)
  single       boolean true on a person property limited to one person (#23)
pages[id]["prop:<propertyId>"] = value     one key per filled property
```

| Type                   | Value                                                 |
| ---------------------- | ----------------------------------------------------- |
| `text`, `url`, `email` | string (≤ 2,000 characters)                           |
| `number`               | finite number                                         |
| `checkbox`             | boolean                                               |
| `date`                 | `{ start, end? }`, values of the date node (ADR 0013) |
| `select`               | option id                                             |
| `multiSelect`          | option ids (≤ 50)                                     |
| `person`               | account ids (≤ 50), see below (#23)                   |
| `files`                | `{ fileId, name, type? }` or `{ url, name }` (≤ 50)   |

- **Person (#23)**: the value lists account ids, whatever the source; names come from the members of the workspace when shown, so a renamed member shows the new name. An account that is no longer a member keeps its id and shows as "Ancien membre". Views filter with `contains` / `notContains` (an account id) and `empty` / `notEmpty`, sort by the names shown, and a board can group by a person column (a row with several people goes in the lane of the first). Exports (CSV, front matter) write names, never e-mails. A type change to or from person goes through names (matched to members, accents and case ignored). Imports match people to members by e-mail, then by a name only one member has; the others are named in the report (Notion `people` and `last_edited_by`; AFFiNE `member`, which only has AFFiNE user ids: a lone one is the account running the import).
- **Files (#24)**: an ordered list of workspace files (ADR 0008: uploaded, pasted or dropped, offline first through the file queue; `type` is the media type, so images show as thumbnails without asking the server) or external links (Notion external files). The server counts these files as references, like covers: the values of the root document under the workspace key, those of a database document under its id; the clean-up keeps them while a page, trashed or not, names them. Views filter with `empty` / `notEmpty`; a gallery card without a page cover shows the first image of a files column. CSV exports write the names; the front matter writes the archive paths (`fichiers/…`) or the address, and the page archive holds the files. Type changes: files → text (names); nothing converts to files. Imports: AFFiNE `image` and `attachment` columns (the blobs are in the backup); Notion `files` properties (Notion-hosted files downloaded, external ones kept as links).
- **One key per property and page**, like tags (ADR 0007): two devices filling two properties offline keep both values. A value is replaced as a whole (last writer wins for the same property), which is enough for single values; multi-selects edited concurrently keep one side.
- **Definitions are workspace-wide**: the same property (id, name, type, options) is offered on every page, and will be the column a database "takes over" (same id, ADR 0007).
- **Options have ids**: renaming or recoloring an option changes every page at once; deleting it removes it from every page.
- **Validation on read**: a value that does not fit its type (written by a buggy or newer client) is ignored, never "repaired" on write. A property of an unknown type is kept and shown as unsupported.
- **Limits**: 200 properties per workspace, 200 options per property. Values are small; the root document grows with pages × filled properties, which stays far below the content documents.
- Client: `packages/workspace/src/properties.ts`; server mirror: `server/src/trameo/documents/properties.py`.

### Display

- The **Properties** panel sits under the title and the tags.
- `always`: shown on every page (empty, ready to fill) for editors; `filled` (default): shown when the page has a value; `hidden`: only after "N other properties".
- A property added from the panel stays visible while empty until another page opens.
- Editors per type: text field, decimal number (comma or point), checkbox, date panel (day, time, end, in the reader's format and time zone, ADR 0013), option picker with search, creation, color and deletion.
- The property menu renames, sets the display and deletes the property (with its values, after confirmation).

### Imports

- **Notion database rows**: each column becomes a property of the matching type. Status → select, people/files/relations/phone → text (names or titles), formulas and rollups by result type, option colors kept. Creation date and author stay built-in. Tag-like multi-selects (`Tags`, `Étiquettes`…) still become workspace tags.
- **Obsidian, Markdown, Joplin front matter**: booleans → checkbox, numbers → number, dates → date, `http(s)` links → url, addresses → email, lists of scalars → multi-select, other strings → text. Nested values stay in an imported YAML block.
- **Matching**: a property is reused when the workspace already has one with the same name and type; the same name with another type gives a new property named after its type label, e.g. `Catégorie (sélection multiple)`. Options are matched by name.

### Export

Markdown export starts with a YAML front matter: `tags`, then each filled property by name (option names, dates as ISO `start/end`). The Markdown import reads it back.

## Consequences

- A device on an older version ignores `properties` and `prop:` keys; they survive its edits (Yjs keeps unknown keys).
- Root document schema stays at version 2: the new keys are additive.
- Search and filters on properties come with the search projection; the folder view columns and built-in properties (aliases, description, lock, modified by…) are follow-ups of #4.

## Rejected options

- **Values in each page's content document**: folder views, filters and search would open every page.
- **One map of values per page** (`props: Y.Map`): two devices creating it offline would lose one map.
- **Properties per page without workspace definitions** (free key/value): no shared options, no database columns later, typos create near-duplicates.
- **Options stored by name in values**: renaming an option would rewrite every page.
