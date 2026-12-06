# ADR 0030 — Links to a block

- **Status**: accepted
- **Date**: 2026-12-06
- Implements [amigne/trameo#61](https://github.com/amigne/trameo/issues/61), follow-up of [amigne/trameo#45](https://github.com/amigne/trameo/issues/45).

## Context

"Copy link" (#45) gives the address of a page. Headings already have anchors (`/p/<id>#<heading>`), derived from their text, but no other block can be targeted, and a renamed heading breaks its links. Blocks had no identifier.

## Decision

### An identifier given on demand

- Every block node (any node type that is neither inline nor `doc`/`text`) accepts a `blockId` attribute, `null` by default. It is a global attribute of the `BlockIds` extension (`packages/editor/src/block-ids.ts`), so blocks of third-party modules get it too.
- The identifier is only given when someone copies the link of the block: 8 random lowercase letters or digits. Most blocks never carry one, and the documents of existing pages do not change.
- Giving it is a change outside the undo history: undoing the previous change does not take it away, so a copied link does not break.
- It is stored as an attribute of the block's `XmlElement` in the page's Yjs document, like any other attribute: the server, backups and restores keep it without knowing it. In HTML (the editor's clipboard), it is `data-block-id`, so cut and paste moves a block with its links.

### Unique within the page

- The link names the page (`/p/<page>#<block>`), so the identifier only needs to be unique within its page. A duplicated page, a page created from a template or a block pasted into another page keeps the identifiers it had: they still point into their own page.
- Inside a page, a local change that leaves two blocks with the same identifier (copy and paste, a template inserted into the page, a block split with an identifier copied) takes it away from the new block. The block that carried it before the change keeps it (its position mapped through the change); otherwise the first in the page. The check only runs when a change inserts content carrying an identifier, so typing costs nothing.
- The new half of a split block (<kbd>Enter</kbd>) never takes the identifier (`keepOnSplit: false`).
- Changes received from collaborators are not checked: the collaborator who made the duplicate removes it on their side, and two devices never fight over the same block.

### Opening a link

- The anchor of an address is looked up first as a block identifier, then as the text of a heading. Existing heading links keep working; a heading's block link survives renaming.
- Arriving on the block scrolls to it and highlights it briefly, as for headings. When the page has neither (the block was deleted, or merged into the previous one), the page stays at the top and a toast says "The linked block is no longer in this page."

### Where the action is

- The click on the "⋮⋮" handle keeps selecting the block. The bar shown over a block selected with its handle (which already offers "Turn into synced block") gets a **Copy link to block** button. No menu is added to the handle.
- The action is offered on pages the member can edit, where the handle exists. Giving an identifier writes into the page.

## Consequences

- Markdown export (single page and workspace, [ADR 0029](0029-workspace-markdown-export.md)) keeps the anchor of a block link (`page.md#k3x9q2ab`); Markdown readers do not know that anchor and open the file at the top. Identifiers are not written into the exported Markdown.
- Imports (Notion, Obsidian, Markdown, AFFiNE) create blocks without identifiers. Links between Notion blocks (`…#<block>`) are not turned into block links.
- Blocks inside a synced block live in the synced content's own document: they cannot be targeted from a page (the synced block itself can).
- Two members copying the link of the same block at the same instant may each give it an identifier; the last write wins and the other link opens the page at the top.
- `editor.getJSON()` now lists `blockId: null` on block nodes; `null` attributes are not written into Yjs.
