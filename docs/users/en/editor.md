# The editor

The content of a page is made of blocks: paragraphs, headings, lists, images, tables… Changes are saved as you type, there is no button to save.

## Writing

Click in the page and type. <kbd>Enter</kbd> starts a new paragraph; <kbd>Shift</kbd> + <kbd>Enter</kbd> goes to the next line in the same block. <kbd>Ctrl</kbd> + <kbd>Z</kbd> undoes, <kbd>Ctrl</kbd> + <kbd>Shift</kbd> + <kbd>Z</kbd> redoes.

## The “/” menu

Type `/` at the start of a line, or after a space, to insert a block. Keep typing to filter the list: by the name of the block in the language of the interface, or by its command, which is the same in every language (shown on the right of each entry: `/todo`, `/table`, `/h2`…). Use the arrows and <kbd>Enter</kbd> to choose, or <kbd>Esc</kbd> to close the menu.

![The “/” menu open on an empty line](images/slash-menu.png)

The blocks are grouped by kind: text, lists, media, other blocks. Each block is described in [Blocks](blocks.md). Templates of the workspace are also offered: choosing one inserts its content.

## Moving and selecting blocks

Hover a block: two buttons appear on its left.

- “+” (**Insert a block below**) adds an empty block below and opens the “/” menu.
- “⋮⋮” (**Drag to move the block, click to select it**): drag it to move the block elsewhere in the page, or click it to select the whole block. A selected block can be copied (<kbd>Ctrl</kbd> + <kbd>C</kbd>), cut or deleted; the bar that appears over it offers **Turn into synced block** and **Copy link to block**.

Each item of a list has its own handle, so items can be reordered.

![The buttons on the left of a block](images/block-handle.png)

## Formatting text

Select text: the formatting bar appears.

![The formatting bar over a selected word](images/formatting-toolbar.png)

| Button                     | Shortcut                                          |
| -------------------------- | ------------------------------------------------- |
| **Bold**                   | <kbd>Ctrl</kbd> + <kbd>B</kbd>                    |
| **Italic**                 | <kbd>Ctrl</kbd> + <kbd>I</kbd>                    |
| **Underline**              | <kbd>Ctrl</kbd> + <kbd>U</kbd>                    |
| **Strikethrough**          | <kbd>Ctrl</kbd> + <kbd>Shift</kbd> + <kbd>S</kbd> |
| **Superscript**            | <kbd>Ctrl</kbd> + <kbd>.</kbd>                    |
| **Subscript**              | <kbd>Ctrl</kbd> + <kbd>,</kbd>                    |
| **Code**                   | <kbd>Ctrl</kbd> + <kbd>E</kbd>                    |
| **Link**                   |                                                   |
| **Color and highlight**    |                                                   |
| **Alignment**              |                                                   |
| **Turn into synced block** |                                                   |

- **Color and highlight** offers a **Text color** and a **Highlight** color: gray, brown, orange, yellow, green, blue, purple, pink or red. **Default** removes the color. Colors adapt to the light and dark themes.
- **Alignment** aligns paragraphs and headings: **Align left** (<kbd>Ctrl</kbd> + <kbd>Shift</kbd> + <kbd>L</kbd>), **Center** (<kbd>Ctrl</kbd> + <kbd>Shift</kbd> + <kbd>E</kbd>), **Align right** (<kbd>Ctrl</kbd> + <kbd>Shift</kbd> + <kbd>R</kbd>) or **Justify** (<kbd>Ctrl</kbd> + <kbd>Shift</kbd> + <kbd>J</kbd>).
- **Turn into synced block** puts the blocks the selection touches into a new synced block (see [Synced blocks](blocks.md#synced-blocks)).

On a Mac, use <kbd>⌘</kbd> instead of <kbd>Ctrl</kbd>.

## Links

- Select text, click **Link**, paste or type the address, then click **OK**.
- Pasting an address over selected text turns it into a link; an address typed in the text becomes a link by itself.
- A click on a link opens it in a new tab, except a link to a heading of the same page (`#heading`): it scrolls to that heading. Ctrl+click or a middle click opens any link in a new tab. Hovering a link for a second shows its address.
- A right click on a link shows its address, with **Edit the link** and **Remove the link**.

To link to another page of the workspace, type `[[`: see [Blocks](blocks.md#links-to-pages).

![The menu of a link](images/link-menu.png)

## Markdown shortcuts

Some blocks and formats can be typed directly, as in Markdown:

| Type                                        | To get                    |
| ------------------------------------------- | ------------------------- |
| `#`, `##` … `######` then a space           | A heading of level 1 to 6 |
| `-`, `*` or `+` then a space                | A bulleted list           |
| `1.` then a space                           | A numbered list           |
| `[ ]` then a space                          | A task                    |
| `>` then a space                            | A quote                   |
| ` ``` ` (optionally followed by a language) | A code block              |
| `---`                                       | A divider                 |
| `$$` then a space                           | A formula on its own line |
| `**text**`                                  | Bold                      |
| `*text*` or `_text_`                        | Italic                    |
| `~~text~~`                                  | Strikethrough             |
| `` `text` ``                                | Code                      |
| `==text==`                                  | Highlight                 |
| `$x^2$`                                     | A formula within the text |

In a list, <kbd>Tab</kbd> indents an item and <kbd>Shift</kbd> + <kbd>Tab</kbd> takes it back out.

## Pasting Markdown

Paste text written in Markdown, for example from a text editor or a `.md` file: it becomes the matching blocks and formats. Headings, bulleted, numbered and task lists, quotes, callouts (`> [!note]`), code blocks, dividers, tables, bold, italic, strikethrough, code and links are converted.

- <kbd>Ctrl</kbd> + <kbd>Shift</kbd> + <kbd>V</kbd> (<kbd>⌘</kbd> + <kbd>Shift</kbd> + <kbd>V</kbd> on a Mac) pastes the text as is.
- Undoing (<kbd>Ctrl</kbd> + <kbd>Z</kbd>) right after the paste gives back the text as it was pasted.
- Content copied with its formatting, for example from a web page or a word processor, keeps its usual paste. In a code block, text is always pasted as is.

## Pasting and dropping files

Paste or drop images and files in a page: each one becomes an image, video, audio, PDF or file block, depending on its kind. See [Blocks](blocks.md#media-and-files).

## Limitations

- In pasted Markdown, formulas, highlights, footnotes and HTML stay as text, and an online image becomes a link to it.
- On a phone or a tablet without a keyboard, pasted Markdown is always converted.
- A block added by a module that is not installed on your Trameo server is shown as “not supported here”: it is kept as it is, and can be moved or deleted as a whole.
- A block written by a newer version of its module than the one installed on your Trameo server is shown as such: it is kept as it is, cannot be edited, and can be moved or deleted as a whole. Blocks written by an older version of the module are updated when the page is opened.
- A page holding content that your version of Trameo cannot show stays read-only.
