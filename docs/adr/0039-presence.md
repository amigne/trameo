# ADR 0039 — Presence and remote cursors

- **Status**: accepted
- **Date**: 2026-12-11
- Implements [amigne/trameo#88](https://github.com/amigne/trameo/issues/88).

## Context

Pages already merge concurrent edits (Yjs) and the `/sync` connection already carries Yjs awareness, relayed as is by the hub with a rate limit (#206). Nothing showed it: no avatars, no remote cursors. Relayed as is, awareness had three gaps:

- a member who opens a page saw the others only when their state was renewed (every 15 s);
- a member who closed the tab stayed shown until the 30 s awareness timeout;
- the name in a state was whatever the client wrote: a member could show up under another member's name.

## Decision

- **The hub keeps the last awareness state of each client of a page**, by connection (`Room.awareness`). A connection that joins gets the states of the others at once; when a connection goes, the others get a removal (`null` state, clock + 1) for each of its clients. A connection cannot write the client id of another connection, and keeps at most 8 clients per page.
- **The server says who is present.** In a state that has a `user` field, the hub replaces it with `{"id": <account>}` from the connection's session. Names come from the members of the workspace on the client: a renamed member shows with the new name, and nobody can show under another name.
- **A page announces itself.** The page view sets `user` in the awareness of its document; documents opened for another reason (reading the headings of a linked page, a move) do not show their reader as present.
- **Cursors** use `yCursorPlugin` of `@tiptap/y-tiptap` with Trameo builders: name from the members, one colour per account (hash of its id over a fixed palette), the same for the cursor and the avatar.
- **Avatars** of the other accounts on the page, once per account, show in the page header (4 at most, then `+N`). The reader's own other tabs are not shown.
- The client sends the removal of its own state before unsubscribing from the document's awareness (it was removed after, so never sent).

## Rejected

- Relaying awareness as is and relying on the timeouts: up to 15 s before seeing someone, 30 s before they go.
- Names and colours chosen by the client: spoofing, and two members could pick the same colour.
- A presence channel separate from the documents (per workspace): presence is per page, and the document's room already knows who follows it and with which rights.

## Consequences

- The hub parses awareness updates (JSON states of at most 64 KiB, at most 32 clients per update) instead of copying bytes: an invalid update closes the connection, like any other malformed frame.
- E2E test `scripts/e2e/presence.mjs` (two accounts, avatars, named cursor, departure), run in CI.
