# ADR 0015 — Page icons and covers

- **Status**: accepted
- **Date**: 2026-12-01
- Completes [ADR 0011](0011-colonnes-sommaire-mentions-icones.md) (icon values) and [ADR 0008](0008-fichiers-joints.md) (files); decisions recorded in [amigne/trameo#16](https://github.com/amigne/trameo/issues/16) and [amigne/trameo#15](https://github.com/amigne/trameo/issues/15).

## Context

Pages and folders showed an icon only when an import gave one: nothing in the interface could add, change or remove it. Pages also need a **cover**, an image across the top, like Notion pages (the author's sandbox "Home" page) and Obsidian notes with the Banners or Pixel Banner plugins.

## Decision

### Icons (#16)

- The value does not change: the `icon` key of the page entry in the root document, an emoji or `icon:<name>[:<color>]` (ADR 0011), `null` when removed.
- **Picker** (`apps/web/src/app/IconPicker.tsx`), one component for the page header, the folder header and the sidebar menu ("Ajouter une icône…" / "Changer l'icône…"):
  - **Emojis**: categories, search in the interface language (label and keywords, without case or accents; the name is ranked before keywords), recently used first.
  - **Icons**: the native set with its colors; search by the English name for now (#13).
  - Arrow keys move in the grid, Enter in the search field takes the first result.
- **Emoji list**: built from `emojibase-data` (MIT) by `apps/web/scripts/emoji-data.mjs` into `src/app/emoji/<locale>.json` (176 KB, 50 KB compressed), fetched on first opening only. Emojis newer than Emoji 15.1 are left out: most systems cannot draw them yet. Every value fits the icon column (checked by a test).
- **Skin tone**: an account preference (`emoji_skin_tone`, 0 to 5, next to the date format), so it follows the person on every device. **Recent icons** are kept on the device (`localStorage`): a convenience, not data.
- **Image icons (#22, 0.1.2)**: an uploaded image is stored as `file:<uuid>` in the same `icon` value, and `pages.icon` is widened from 32 to 64 characters (migration `0006_tokens_and_settings`): one value, one column, no second key to keep in step. The picker's **Image** tab crops the image to a square PNG of at most 256 pixels in the browser, then sends it through the file queue of ADR 0008, like covers; it also offers the images other pages of the workspace have as icon. Icons are drawn by `IconGlyph`, which takes the files of the workspace from `IconFilesProvider` (a neutral image glyph without it). The server counts icon files as references with the covers (`cover_file_ids`), so the file clean-up keeps them while used. The workspace Markdown export writes the image beside the page (`icon: fichiers/<id>-icon.png`), which the import reads back; the Notion import downloads custom icons (uploaded files, custom emojis, external images) as PNG, JPEG, GIF or WebP files.

### Covers (#15)

```
pages[id]["cover"] = { fileId, name, position } | { url, position }
```

- **One key**, replaced as a whole (repositioning rewrites it, last writer wins). Older clients ignore it.
- `fileId` follows the file convention of ADR 0008 (uploaded, pasted or dropped; offline first, sent by the file queue). `url` is an external `https` image, shown with `referrerPolicy="no-referrer"`. Anything else reads as no cover.
- `position` is the vertical part shown, 0 (top) to 100 (bottom), default 50: the image is drawn with `object-fit: cover`, so the position survives page widths and screen sizes.
- **Display**: full width above the page column, 30 % of the window height between 140 and 280 px. With an icon, the icon straddles the lower edge. "Changer la couverture", "Repositionner" (drag the image, or the ↑ ↓ buttons from the keyboard, then "Enregistrer la position") and "Retirer" appear on hover; on touch screens they are always shown. Read-only pages show the cover without them.
- **References**: the server reads the covers of a root document like the files of a page, under one reference key per workspace (`cover_ref_key`, a UUID v5 of the workspace id); the file clean-up counts these keys as live. A cover of a page in the trash stays referenced until the page is purged.

### Imports and export

- **Notion**: Notion-hosted covers and covers of Notion's own gallery (`app.notion.com/images/…`, public, fetched without the token) are downloaded as files; other external covers (Unsplash…) stay as their address. The API does not give the cover position: the middle is used.
- **Obsidian / Markdown**: `cover` (Trameo export) or `banner` (Banners, Pixel Banner), as a path, a wiki link (`![[image.png]]`) or an `https` address; position from `cover_position` (%), `banner_y` (0 to 1) or `banner-y` (%). An image not found is reported and its value kept as a property.
- **Markdown export**: `cover:` (file path in the archive, or the address) and `cover_position` when not the middle; the archive contains the cover file.

## Consequences

- No migration: both keys live in the root document; the skin tone is a new field of `users.preferences` with a default.
- A built-in gallery of covers and "images already in the workspace" can be added to the cover chooser without changing the stored value.

## Rejected options

- **Cover as the first block of the page content**: it would scroll with the text, could be deleted by a select-all, and folder lists could not show it without opening the page.
- **Emoji data from the operating system** (no list shipped): no search, no names, and no way to know which emojis exist.
- **Skin tone on the device only**: a person would choose it again on each device.
