# ADR 0011 — Columns, table of contents, people mentions and native icons

- **Status**: accepted
- **Date**: 2026-12-01

## Context

Importing real Notion workspaces showed four elements that Trameo could not represent. Each was lost or flattened:

- **columns**, stacked one under the other;
- the **table of contents**, removed;
- **people mentions**, reduced to "@Name" text;
- Notion's **native icons** (`currency-coin` in light gray…), lost: Trameo only knew emoji.

These four elements are also useful without import. They therefore go into the base module, and the Notion connector maps to them.

## Decision

### Columns

| Block   | Node      | Content              | Attributes                                          | Markdown                                |
| ------- | --------- | -------------------- | --------------------------------------------------- | --------------------------------------- |
| Columns | `columns` | `column{2,10}`       | —                                                   | content of the columns, one after other |
| Column  | `column`  | `block+` (isolating) | `width`: relative share, 1 by default (not written) | its content                             |

- **Width as a relative share** (`flex-grow`), not as a percentage. Adding or removing a column does not require recomputing the others. A missing value counts as 1.
- **Resizing**: a handle between two columns moves width from one to the other, and only writes at the end of the gesture. Each column keeps at least 20% of the average width.
- **"Columns" toolbar** (`contextToolbar`):
  - add a column to the left or to the right;
  - make the widths equal again;
  - remove the columns while keeping their content;
  - delete the column under the cursor. Below two columns, the remaining content leaves the columns.
- **From 2 to 10 columns.** The "/" menu offers 2, 3 or 4. Ten covers the real layouts encountered, such as a week in seven columns.
- **No columns inside columns**: the "/" menu does not offer them, as in Notion.
- **Narrow screen** (≤ 640 px): columns stack.
- **Markdown**: this format has no columns; the content is written in order.

### Table of contents

- **`tableOfContents` node**: an atom without attributes. The list of headings is recomputed on display as on export, and is never stored: it cannot get out of sync.
- Headings are read the same way as for anchors (`headingsOf`, `headings_of`): only the text counts, and the anchor follows GitHub's rule. A click goes to the heading.
- **Markdown**: a list of links `- [Title](#anchor)`, indented from the highest level.
- For this, the conversion context gains `root`: the document being converted, on the client as on the server. Otherwise the block only has its own node.

### People mentions

- **Inline `mention` node**, with three attributes:
  - `userId`: the mentioned Trameo account, or nothing;
  - `label`: the name at insertion time;
  - `origin`: the system an imported mention comes from.
- **Input**: `@` searches the members of the workspace. The display follows the account's current name, and a person who left the workspace is grayed out. The editor receives a `PeopleHost` (search, name, subscription), like the `PageHost` for links. The application feeds it with the members API, under its own cache key.
- **"Flat" imported mention**: a Notion person has no known Trameo account. The mention keeps its name and its origin, without `userId`. It is highlighted (dotted border, "Notion" label), and a tooltip explains that it is not linked to any member. It is the same node as a native mention: it can be linked later, for example by matching email addresses.
- **Markdown** and plain text: `@Name`.

### Native icons

- A page, folder or callout icon remains a string. It is either an emoji, or `icon:<name>` or `icon:<name>:<color>`. It always fits in the 32 characters of the `icon` column, and no migration is needed.
- **Icon set**: about 180 icons from Lucide (ISC), already used by the interface. The list is kept in `NATIVE_ICONS` (`packages/editor/src/icons.tsx`). **A name is never renamed or removed**. An unknown name (from a newer version) is shown with a neutral icon, and the value is kept.
- **Colors**: Trameo's named colors, plus `lightgray` as in Notion. The default gray is not written.
- **Display**: a single `IconGlyph` component, used by the tree, the lists, the header of pages and folders, page links and callouts.
- **Notion import**: the Notion name is matched to a Trameo icon, first through a table, then through the words of the name (`user-circle` → `circle-user`, `currency-coin` → `coins`). Without an equivalent, the icon becomes a circle of the same color, and its name is reported in the report so the table can be completed.

### Incompatible marks on write

TipTap's `code` mark excludes all others. A document that combines code and a color is rejected by ProseMirror, and the page becomes read-only. Imports do produce this case: Notion often colors code.

`write_fragment` therefore makes marks compatible, for every server write. Code stays alone, unless it carries a link, which is then kept instead of the code.

## Consequences

- A device still on an older version shows these new blocks as "not supported here", without losing them (ADR 0005). It shows a native icon as text.
- Notion button blocks are not carried over: the API does not give their actions. They are reported in the report, until automations exist ([amigne/trameo#9](https://github.com/amigne/trameo/issues/9)).
- Date mentions, tabs and synced blocks stay flattened on import: [amigne/trameo#6](https://github.com/amigne/trameo/issues/6), [amigne/trameo#7](https://github.com/amigne/trameo/issues/7) and [amigne/trameo#8](https://github.com/amigne/trameo/issues/8). Dates and tabs are carried over since [ADR 0013](0013-dates-and-tabs.md).

## Rejected options

- **Widths as percentages**: every column added or removed rewrites all the others, and two people resizing at the same time leave a wrong total.
- **Table of contents stored in the page**: the list gets out of sync with the headings as soon as another device changes them.
- **Imported mention as plain text**: the origin is lost, and it becomes impossible to link it to an account later.
- **Reusing Notion's icon drawings**: they belong to Notion.
- **Loading all Lucide icons**: more than 1,500 icons, i.e. several hundred KB more in the first load, for a picker that does not exist yet.
