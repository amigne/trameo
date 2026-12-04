# ADR 0024 — Page lock, description and aliases

- **Status**: accepted
- **Date**: 2026-12-04
- Slice of [amigne/trameo#4](https://github.com/amigne/trameo/issues/4) (built-in page properties). Builds on ADR 0010 (imports), ADR 0014 / 0017 (properties), ADR 0021 (search).

## Context

Notion and Obsidian give a page a few built-in attributes that are not user properties: a lock against accidental edits, a short description under the title, and other names (Obsidian's `aliases`) used to find the page and to link to it. Imports from Obsidian carried `aliases` and `description` as ordinary properties, so they were neither searched as names nor offered by `[[` links.

## Decision

### Storage (root document, `schema.ts` / `tree.py`)

| Key           | Value      | Meaning                                                |
| ------------- | ---------- | ------------------------------------------------------ |
| `locked`      | `true`     | Read-only until unlocked; absent = unlocked            |
| `description` | string     | Short text under the title (already used by databases) |
| `aliases`     | `[string]` | Other names; plain JSON array, replaced as a whole     |

Aliases are cleaned the same way on both sides (`cleanAliases` / `clean_aliases`): NFC, spaces folded, trimmed, empty ones and repeats (case ignored) dropped, at most 20 of at most 200 characters. An empty list deletes the key. The whole list is replaced on change: two devices editing aliases at once keep the last list, which is acceptable for a short list edited rarely.

### Lock

- A locked page shows a banner with **Unlock**; the page menu toggles it. Title, description, aliases, icon, cover, tags, properties and content are read-only. Node views read whether the editor is editable through `useEditable` (`@trameo/editor`): `setEditable` does not draw them again, so the editor sends an empty transaction when it changes, or checkboxes and buttons drawn before the lock would stay usable.
- The lock guards against mistakes, not against people: anyone who can write can unlock. The server does not enforce it, like Notion.
- Moving, trashing, changing the width and adding sub-pages stay possible: they do not change the page's own content. Applying a template is hidden while locked.

### Description and aliases

- The description is edited under the title (placeholder on hover only), like a database's.
- Aliases show under the description when there are some; the page menu's **Add an alias** reveals the field otherwise. Enter or a comma adds one, Backspace in the empty field removes the last.
- **Search**: the Ctrl K palette's local matches also match aliases, ranked just after the same kind of title match. The server index adds aliases and the description to the page's property text (ADR 0021).
- **`[[` links**: a page found by an alias is offered under that alias ("Alias of « Title »") and, right after, under its title, so the author chooses the name the link shows. Choosing the alias stores it in the link's `alias` attribute (not `label`). A link always targets the page by its id: it never changes target when an alias moves. It shows its alias only **while the page still has it** (case ignored); once the alias is removed, it shows the page's current title again, so a reader is not misled into thinking it leads to another page now carrying that name (`linkText` on the client, `_page_link` on the server for the Markdown export). Its tooltip names the page it opens.
- **Export**: the Markdown front matter writes `aliases:` and `description:`. **Import** (Obsidian / Markdown): `aliases` (or `alias`) and `description` fill these attributes instead of creating properties.

## Consequences

- No migration: absent keys mean unlocked, no description, no alias.
- `clean_aliases` lives in `trameo.core.attributes`, shared by the documents and the imports without breaking module independence.
- Locking databases and folders is left for later; their views have their own headers.
