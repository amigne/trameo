# Writing the user documentation

The user documentation explains what can be seen and done in the Trameo app. Deployment, operations and development are documented elsewhere (`README.md`, `docs/*.md`, ADRs).

## Languages stay aligned

- `docs/users/en/` is the reference; every other language directory (`fr/` today) mirrors it.
- **Same files, same paths.** File and image names are in English in every language.
- **Same headings**, at the same levels and in the same order, in each file.
- **Same relative links and images** in each file. Anchors may differ, since they come from translated headings.
- **One PR for all languages.** A change of visible behavior updates the page in every language in the same PR, along with the code.

`pnpm docs:check` verifies all of this, and runs in CI.

## Conventions

- **Bold is for UI labels only**, written exactly as the app shows them in the language of the page: **New page** in English, **Nouvelle page** in French. The check looks each one up in the message catalogs (`apps/*/locales`, `packages/*/locales`, `extensions/*/locales`); a label that was renamed or never existed fails. Placeholders match anything: **Move “Notes”** is accepted for `Move “{{name}}”`. For emphasis, use _italics_.
- A path through menus: **My account** › **Language and region**. Menus of other applications (Notion, Obsidian…) are not bold: write them plainly or in quotes.
- Keys: <kbd>Ctrl</kbd> + <kbd>K</kbd>. Slash commands and typed text: `/todo`, `[[`.
- Links to other pages are relative (`organize/tags.md#colors`) and inline (no reference-style links).
- Images go in `images/` next to the pages, with the same name in every language; each language has its own screenshot.
- **Features only.** Describe what the reader can do and how. Never how it is implemented, nor why it was designed that way. Limitations go in a final “Limitations” section, without their reasons.
- Address the reader directly, describe what they do and see, in the order they do it. One feature per section; the tutorial links to the reference rather than repeating it.
- Document only what is merged and visible in the app.

## Layout

```
docs/users/
  en/ fr/            one directory per language, same tree
    README.md        table of contents
    <topic>.md       reference, one file per area
    organize/        tree, folders, tags, properties, collections, journal
    tutorial/        progressive lessons
    images/
```

## Screenshots

The screenshots in `images/` are generated, in every language, by a script:

```bash
pnpm docs:screenshots
```

It needs Docker. It starts a disposable Trameo of its own (separate compose project, images and volumes, on port 18090 or `DOCS_SCREENSHOTS_PORT`), fills it with the trip of the tutorial, takes the screenshots with Playwright, then removes everything. `DOCS_LANGUAGES=fr` limits it to one language. The demo content is in `scripts/docs-screenshots/content.mjs`, the screenshots in `scripts/docs-screenshots/shoot.mjs`: a new screenshot is added there, for every language at once.

Run it again when the interface shown in a screenshot changes. A new language needs its demo content in `content.mjs`.
