# ADR 0029 — Whiteboards

- **Status**: accepted (first version: whiteboard item and block, Excalidraw canvas, sticky notes, page cards, images as attached files, PNG/SVG export, search, Markdown export, AFFiNE import; later: see "Not done yet")
- **Date**: 2026-12-05
- Implements [amigne/trameo#28](https://github.com/amigne/trameo/issues/28).

## Context

A whiteboard is an infinite canvas: shapes, connectors, sticky notes, free drawing, text and images placed freely, like AFFiNE's Edgeless mode. Until now an AFFiNE whiteboard came in as an imported block holding its JSON, followed by its texts (ADR 0018): nothing was drawn.

## Decision

### Building block: Excalidraw

- The canvas is **[Excalidraw](https://github.com/excalidraw/excalidraw) 0.18** (`@excalidraw/excalidraw`, MIT, compatible with BSD 3-Clause). It brings pan and zoom (mouse, trackpad, touch), grid, selection (click, box, Shift), move, resize, rotate, align and distribute, groups, z-order, copy and paste, undo and redo, keyboard shortcuts; rectangles, ellipses, diamonds, arrows bound to elements (straight, curved, elbow) with arrow heads and labels, lines, text, free drawing, eraser, images, frames, links; PNG, SVG and clipboard export of the board, of a selection or of a frame; a read-only mode; and a French translation.
- It is **loaded on demand** (`React.lazy`): the rest of the application does not grow.
- Its **fonts are served by Trameo** under `/excalidraw/fonts/` (a Vite plugin copies them; `window.EXCALIDRAW_ASSET_PATH`), never by a CDN: whiteboards work offline and behind the content security policy, which now allows `blob:` reads (images not uploaded yet). Excalidraw always adds a CDN address after the local one: it is removed from the fonts it registers (`asset-path.ts`), so no font is ever asked from a third party.
- Trameo adds two tools next to Excalidraw's toolbar: **sticky note** (a filled rounded rectangle, with its text inside) and **link to a page** (a card holding the page title, whose link `/p/<id>` opens the page in Trameo).

### Storage

- A whiteboard is an entry of the root document with `kind: "whiteboard"` (a known kind from now on). Its **own Yjs document** (id = the item id) holds:

```
elements: Y.Map<elementId, Y.Map<field, JSON value>>
```

- An element is the **JSON of an Excalidraw element**, one field per key (type, x, y, width, height, angle, colors, text, points, bindings, fileId…). Two devices changing different elements, or different fields of one element, merge without losing either change. The stacking order is the fractional `index` field of Excalidraw (same alphabet as Trameo's tree). Arrays (points of a stroke or an arrow) are replaced whole. A deleted element is removed from the map. Fields this version does not know are kept.
- **Binding** (`WhiteboardSync`, `packages/workspace/src/whiteboard.ts`, no dependency on Excalidraw): the scene is written a few times per second, only the elements whose `version` moved, and only their changed fields. Changes from other devices come back through `observeDeep` and enter the scene without entering the local undo history (`CaptureUpdateAction.NEVER`). Missing fields are filled on the device (`restoreElements`, which also measures texts and repairs bindings and frames).
- **Images are attached files** (ADR 0008): Excalidraw's `generateIdForFile` hands the image to the file queue of Trameo, and the file id becomes the image's `fileId`. Images are kept offline, uploaded in the background, and read back from the local copy or the server.
- **The server draws nothing.** It reads the texts (text elements, frame names) for search, and the `fileId` of images for the file references, from any document that has an `elements` map (`trameo.documents.whiteboard`).

### Places

- **Item of the tree**: "New whiteboard" in the sidebar, "Add a whiteboard" in the menu of a page or folder. The view shows the title, then the canvas on the whole height; its menu exports PNG and SVG, moves and trashes. A whiteboard is a leaf of the sidebar (nothing is created under it from there). Trash, move, icon, tags work like other items; the cover is kept but not drawn above the canvas.
- **Block in a page**: `whiteboardView` (core module), `{ whiteboardId, height }`. "/whiteboard" creates a whiteboard as a child of the page and shows it; "/linked-whiteboard" shows an existing one. The block draws the canvas at its height (dragged from its bottom edge, 200 to 2,000 px), with the title and "Open full screen". Events inside stay in the canvas (`stopEvent`). The editor receives a `WhiteboardHost`, like the database host.
- **Page and whiteboard stay separate items**, unlike AFFiNE's switch between two modes of one document: a page's content is ProseMirror, a board's is a map of elements, and the block shows a board inside any page. See "Rejected options".
- **Read-only**: a reader, or a whiteboard in the trash, gets Excalidraw's view mode (pan, zoom, export; no edit).

### Export and search

- **PNG and SVG**: from the whiteboard menu (the whole board), or from Excalidraw's export dialog (board, selection or frame, with or without background, dark mode).
- **Print / PDF**: "Export as PDF (print)" draws the board as SVG and prints it in place of the canvas, fitted to the page.
- **Markdown**: a whiteboard exports as its title and its texts as a list, bottom first; the zip carries its images. In a page, the block becomes a link to the whiteboard. The drawing has no Markdown form: it is exported as an image.
- **Search**: a whiteboard is found by its texts like a page by its content.

### Imports

- **AFFiNE** (backups and snapshots): a document with a canvas (elements, or blocks placed on the surface) gets a whiteboard under its page, shown by a `whiteboardView` block at the end of the page; notes shown in the page stay its content. On the board (`trameo.transfer.affine_surface`):
  - shapes (rectangle, ellipse, diamond; triangle as a closed line) with fill, stroke, style, rotation and text inside;
  - connectors (straight, orthogonal, curved) bound to the elements they join, with arrow heads and label;
  - texts, brush and highlighter strokes, groups (nested), mind maps (their nodes, with the lines between them);
  - frames (with the elements inside them), free texts, images (attached files), linked documents and bookmarks (cards with a link), notes shown on the canvas (cards with their text and background).
  - Colors of AFFiNE's palette become Excalidraw colors; stacking order follows AFFiNE's `index`, frames at the bottom. What is not converted is listed in the report.
- Without a canvas, a document imports as before. **Excalidraw files** (`.excalidraw`) can be opened from Excalidraw's menu ("Open"), which replaces the board.

## Consequences

- One more dependency, about 1 MB of JavaScript loaded only with a whiteboard, and 14 MB of fonts served on demand (Chinese, Japanese and Korean subsets included).
- Whiteboards created by this version show as unsupported items in older clients (ADR 0007).
- A whiteboard of thousands of elements syncs element by element; the scene is compared by version on each change, which stays cheap at that size.

## Not done yet

- Presence (cursors and selections of others).
- Page content blocks placed on the canvas (only page cards).
- Converting the imported blocks of earlier AFFiNE imports into whiteboards.
- Obsidian's Excalidraw plugin files (`.excalidraw.md`).
- Fonts embedded in SVG exports: Excalidraw cuts them to the glyphs used with code that needs `eval`, which the content security policy refuses; an exported SVG names its fonts and shows in the reader's fonts (PNG and print are not affected).
- An end-to-end test suite run by CI (the scenario is checked by hand in Chromium, Firefox and WebKit).

## Rejected options

- **Our own canvas** (SVG or Canvas 2D): selection, transforms, bound arrows, text editing, free drawing, export and touch gestures are months of work that Excalidraw already does well.
- **tldraw**: its licence requires a paid key to remove a watermark in production; not compatible with a freely redistributable BSD project.
- **BlockSuite / AFFiNE's Edgeless**: parts under MPL-2.0 and AGPL, and tied to BlockSuite's document model (blocks and surface in one Yjs document), which would be a second editor next to ProseMirror.
- **React Flow**: made for node diagrams, without free drawing, text or frames.
- **One Yjs value per element** (the whole element replaced): two devices recoloring and moving the same element would lose one change.
- **A page ↔ whiteboard switch on one document** (AFFiNE): every page would carry an empty board and every board an empty page, and the server would read two formats in each document; the block gives a board inside a page instead.
