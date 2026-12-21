# ADR 0009 — Rich text blocks

- **Status**: accepted
- **Date**: 2026-11-30

## Context

Import (step 8) must not lose anything important. Notion, AFFiNE, Obsidian, Joplin and Confluence have tables, links between pages, collapsible blocks, math, headings down to level 6, colors, footnotes, callouts richer than ours, tasks with a status and a due date, and highlighted code. These blocks are needed before writing the importers (8c).

A block's type and attributes are stored in each page (ADR 0005). The choices below therefore fix a durable format, compatible with simultaneous editing and offline use.

## Decision

All these blocks belong to the base module, with their Markdown conversion on both sides (shared cases in `fixtures/blocks`).

### Common principles

- **Nothing local is written to the document.** A folded block, a collapsible section open or closed: this state stays in the browser. Otherwise a reader could not fold a block, and every click would be a shared change.
- **Colors by name**, not by value: `gray`, `brown`, `orange`, `yellow`, `green`, `blue`, `purple`, `pink`, `red`. The light theme and the dark theme pick the shade. An unknown name is kept and shown without color.
- **Heavy, so loaded on demand**: KaTeX and the code highlighting grammars are only downloaded for the first page that contains them.
- **Markdown**: the most widespread syntax (GitHub, then Obsidian), and simple HTML where Markdown has nothing (`<mark>`, `<sup>`, `<details>`), like `<u>` for underline.

### Blocks and marks

| Element                | Type                                             | Attributes                                     | Markdown                       |
| ---------------------- | ------------------------------------------------ | ---------------------------------------------- | ------------------------------ |
| Headings 4 to 6        | `heading`                                        | `level` 1 to 6                                 | `####` to `######`             |
| Table                  | `table`, `tableRow`, `tableHeader`, `tableCell`  | `colspan`, `rowspan`, `colwidth`, `background` | GitHub table                   |
| Collapsible            | `details`, `detailsSummary`, `detailsContent`    | —                                              | `<details><summary>`           |
| Block math             | `mathBlock`                                      | `latex`                                        | `$$ … $$`                      |
| Inline math            | `mathInline`                                     | `latex`                                        | `$…$`                          |
| Footnote               | `footnote` (inline)                              | `note`                                         | `[^1]`, definitions at the end |
| Link to a page         | `pageLink` (inline)                              | `pageId`, `anchor`, `label`, `title`           | `[title](/p/<id>#anchor)`      |
| Highlight              | mark `highlight`                                 | `color` (default `yellow`)                     | `<mark>…</mark>`               |
| Text color             | mark `textColor`                                 | `color`                                        | not exported (text only)       |
| Superscript, subscript | marks `superscript`, `subscript`                 | —                                              | `<sup>`, `<sub>`               |
| Alignment              | `textAlign` attribute of paragraphs and headings | `center`, `right`, `justify` (absent: left)    | not exported (text only)       |

- **Table**: cells contain blocks, as in Notion and Confluence. Markdown only accepts one line per cell: the blocks of a cell are joined with `<br>`, and a merged cell leaves empty cells to keep the number of columns. Without a header row, the export adds an empty one, as GitHub requires.
- **Footnote**: an inline node that carries its note as plain text, numbered on display in page order. A separate list at the end of the page (as in Obsidian) would force two places to stay in agreement during simultaneous editing; a single node cannot get out of sync. For export, the conversion context gains `footnote(text)`, which returns `[^n]` and appends the definition at the end of the document.
- **Link to a page**: `pageId` is the reference; `title` keeps the title at insertion time, for export and for a device that does not know the page; `label` is a chosen label (Obsidian alias). The display follows the current title. The editor receives a `PageHost` (search, title, opening), like the `FileHost` for files: it knows neither the tree nor the routing.
- **Anchors**: `anchor` targets a heading of the target page by its slug (`installer-trameo`), as GitHub and Obsidian do. The link survives Markdown export. Renaming the heading breaks the anchor: the link then opens the top of the page. Targeting any block would require an identifier on every block; this is to be done with Obsidian block references (`^id`), in the importer.

### Existing blocks extended

- **Callout** (`callout`, version 2):
  - six more tones: `important`, `success`, `question`, `bug`, `example`, `quote`;
  - `icon`: chosen emoji, otherwise the tone's icon;
  - `title`: free title, otherwise none;
  - `fold`: `null` (not collapsible), `open` or `closed`, the initial state.
  - Markdown in Obsidian format, compatible with GitHub alerts: `> [!WARNING]- Title`.
- **Task** (`taskItem`, version 2):
  - `status`: `null`, `doing` or `cancelled`, or the original character of an Obsidian status unknown here;
  - `due`: due date `YYYY-MM-DD`;
  - `assignee`: the person's name, as text. Confluence people are not Trameo accounts;
  - `checked` remains the reference for "done".
  - Markdown: `- [/]`, `- [-]`, `📅 2026-12-01` (Obsidian Tasks plugin format), `@Name`.
- **Code** (`codeBlock`, version 2):
  - highlighting by lowlight (highlight.js), languages loaded on demand; Bash has an extended grammar (commands, options, operators and redirections, paths, assignments, addresses, [#21](https://github.com/amigne/trameo/issues/21));
  - JetBrains Mono font, shipped with the application, for all code (block and inline);
  - `lineNumbers`: line numbers, shown outside the text (so never copied), on a darker column; enabled for blocks created in the editor, the attribute keeping `false` by default for imported or older blocks; with numbers, lines scroll instead of wrapping;
  - `title`: block title, as in Confluence, in a tab above the block on the left; the tab stays visible when the title exists (the block then makes room for it);
  - settings (language, numbers, "Copy") in a tab above the block on the right, shown while the mouse is over the block or a tab, or while the cursor is in it.
  - Markdown: ` ```python title="example.py" `.

### Module contract

- `ToolbarItem.panel`: a formatting toolbar button can open a panel (choosing a color) instead of acting immediately.
- `BlockDefinition.contextToolbar`: a toolbar shown when the cursor is in the block (rows and columns of a table). A third-party module can use it the same way.
- `MarkdownContext.footnote(text)` and `MarkdownContext.pageTitle(id)` (`page_title` in Python). The server provides the current title of pages in the same workspace during export; the client can do the same with the tree (`registry.toMarkdown(doc, { pageTitle })`).

## Consequences

- The schema grows: a device still on an older version shows the new blocks as "not supported here", without losing them (ADR 0005).
- Text color and a callout's free icon do not survive Markdown export, which has nothing for them.
- Links between pages will enable backlinks: the server will be able to collect `pageId`s as it collects `fileId`s.

## Rejected options

- **Colors as CSS values** (`#e03e3e`): unreadable in the other theme, and impossible to evolve.
- **TipTap `Mathematics` extension**: it imports KaTeX up front (≈ 250 KB more in the first load).
- **Shiki for highlighting**: more faithful, but much heavier and asynchronous on every render; lowlight is enough for an editor.
- **Identifier on every block** (`UniqueID`): useful to target a paragraph, but the extension creates duplicates on copy-paste and rewrites the documents of every device on opening. To be reconsidered with block references.
