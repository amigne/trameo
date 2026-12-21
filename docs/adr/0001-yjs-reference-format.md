# ADR 0001 — Yjs as the reference format for content

- **Status**: accepted
- **Date**: 2026-11-28

## Context

Trameo must work offline, synchronize several devices and, later, allow real-time collaboration (phase 2). Page storage must also make version history, time travel and a Markdown mirror on disk possible.

## Decision

Page content and the tree of each workspace are **Yjs** documents (CRDT):

- client side: Yjs, `y-prosemirror` for the TipTap editor, `y-indexeddb` for the offline cache;
- server side: `pycrdt`, the Python binding of `yrs`, which reads and writes the same binary format as Yjs;
- persistence: Yjs updates are stored append-only in PostgreSQL, and regularly compacted into snapshots.

Data derived from the content are **projections** recomputed from the Yjs documents. They are never authoritative and can be rebuilt: indexed text, links between pages, mirror Markdown, vectors for AI.

## Consequences

- Changes made offline merge with no conflict to resolve. Real-time collaboration reuses the same mechanism.
- History and time travel follow directly from append-only storage.
- Search, links and export must go through a recomputation on the server, since the content is binary.
- The server must check permissions on every update, because Yjs has no notion of permission.
- Documents must be compacted to limit their growth.
- We depend on compatibility between `pycrdt` and Yjs. To be validated in the first functional slice.

## Rejected options

- **Operational transformation (OT)**: it needs a central server to order operations, which does not fit offline use or serverless sync.
- **Automerge**: a solid CRDT, but less well integrated with ProseMirror, and without an equally mature Python implementation.
- **JSON storage of blocks with locking or "last save wins"**: changes made offline would be lost.
