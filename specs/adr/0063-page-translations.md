# ADR 0063 — Translations of a page

- **Status**: accepted
- **Date**: 2026-12-31
- Completes [ADR 0032](0032-ai-assistant.md).

## Context

A reader who does not know the language of a page should be able to read it in theirs without changing it (#1017). Nothing of the page may be lost, nothing kept from AI may be sent, and a second reader should not pay again for the same translation.

## Decision

1. **Only words are sent.** The server takes the texts out of the content as numbered segments. Formatting and links become tags (`<g1>…</g1>`), and what must not be translated (code, formulas, mentions, dates, addresses) a placeholder (`<x2/>`). The answers are put back into the original structure: a model can change words, never a link, a file or a block. An answer whose tags do not match is refused and asked again, in smaller requests, then one run of text at a time. Asking for the translated page as Markdown was set aside: it loses what Markdown cannot say, and lets the content of a page add links to its translation.
2. **Whole or nothing.** If a segment cannot be translated, nothing is stored and the reader is told.
3. **Stored apart from the page**, in `page_translations`: one row per page and language. It is a cache on the server, not a Yjs document: it is not edited, not synced and not in the history or the exports.
4. **Valid for one state of the page.** A row holds a digest of the title, the description and the content shown, synced blocks and row templates included. Another digest means that the translation has expired; there is no event to miss. A daily task removes the expired ones, and deleting a page for good removes its own.
5. **Same rules as the rest of the assistant**: AI on for the instance, the workspace and the page, the access of the page to models, the keys and their quotas. A page showing content that AI may not read is refused as a whole. A translation already made is shown to every reader of the page, even without a key, unless AI has been turned off there since.
6. **Not shared when its author could have forged it.** A personal key at a custom address is answered by a server that its owner chose. Such a translation is kept for that person only.
7. **Read-only view.** The translation is shown in place of the page, under a banner that says so. When the page changes meanwhile, the banner offers to translate again: it does not do so by itself, since that costs a request.

## Consequences

- A block with texts in its attributes declares them (`texts` of its converter), or they stay in the original language. This is version 1.1 of the module API.
- Any change expires the whole translation, even a typo fixed in a long page.
- The content of databases, the names of linked pages and the lists of pages are drawn live, in their own language.
- The model chosen for editing text also translates.
