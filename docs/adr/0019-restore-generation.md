# ADR 0019 — Restore generation: local copies after a backup restore

- **Status**: accepted
- **Date**: 2026-12-03
- Completes [ADR 0012](0012-sauvegarde.md) (backups); fixes [amigne/trameo#20](https://github.com/amigne/trameo/issues/20).

## Context

A restore replaces the whole database. Devices keep their documents in IndexedDB, and at the next connection the sync handshake sends the server every Yjs update it lacks. Yjs merges never lose anything: the state written after the backup comes back, and the restore is silently undone for every document such a device had. Nothing recorded that a restore happened, not even the instance id, which is part of the dump.

## Decision

### A generation that changes at each restore

- `instance.generation` (uuid, migration `0002`) identifies the current timeline of the instance. It is backed up with the rest, and replaced by `trameo backup restore` right after `pg_restore`. A backup taken before the column existed gets one when the migration runs at the next start, which also changes it.
- Restoring on another machine changes it too: the devices of the old machine are in an earlier timeline as well.
- `GET /api/v1/instance` gives it (no session needed, it reveals nothing).

### The server refuses another generation

- The client opens `/sync?generation=<id>`. When the parameter is missing or differs, the server closes the connection before reading any frame, with code **4410** and the current generation as close reason. Nothing from an outdated device (old tab, old app version, device offline during the restore) is applied.
- Old clients do not send the parameter: they keep reconnecting and being refused, without effect. The app shell is served without cache, so reloading the page brings the new code.
- A restore is done with the API stopped; at restart, every connection comes back through this check.

### The client starts over from the server

- The client stores the generation of its local copies (`trameo.generation.<account>` in `localStorage`). It reads the current one from `/api/v1/instance` before starting sync, and gets it in the close reason if it changes while connected (code 4410).
- On a mismatch (or no stored generation while local copies exist), it stops sync and **checks its local copies against the server** without sending anything: it connects with the new generation, sends the state vector of each local document, reads the server's own state vector from its reply and computes what the server lacks. It never answers with that update.
- If nothing is missing on the server, the local copies are deleted, the generation stored and the page reloaded: documents come back from the server.
- If something is missing, a window lists the pages concerned and offers to **download them as Markdown** (one file, local version of each page, titles taken from the local workspace documents), then to continue. No automatic merge: the restored state wins.
- All the per-account local data follows the same rule: documents, files waiting to be sent (listed by name in the window and in the export, then discarded), remembered views. The account itself stays signed in.

### What the window can and cannot tell

A client does not know which of its updates the server had acknowledged before the restore. It compares with the restored state, so the window shows everything written since the backup that this device holds, whether it had been synced or not. That is what would otherwise be lost. Only new items count: Yjs always sends the whole delete set, known deletions included, so a deletion made after the backup is not reported (the deleted text simply comes back with the restore; nothing is lost).

## Slices

1. Server: migration, generation replaced by the restore, `/api/v1/instance`, refusal on `/sync`, tests.
2. Client: generation stored and checked, local copies deleted and reloaded, reaction to code 4410.
3. Check of local changes, Markdown export, e2e scenario (restore while a browser holds newer local state) in Chromium, Firefox and WebKit.

## Consequences

- After a restore, every device shows the restored state at its next connection, without clearing site data by hand.
- The first start of a client with this mechanism, on an instance that already has data, checks its local copies once and reloads (nothing is missing on the server in normal use).
- Changes made offline on a device that misses a restore are not merged; they are offered for download.
- Database documents changed since the backup are named in the export but not converted (their rows are pages, exported when their content changed).

## Rejected options

- **Generation in a file next to the database**: lost or kept wrongly when the database is moved or restored by hand; the database is the authority.
- **Detecting the restore from the state vectors alone** (server behind the client): also true of a device that simply has offline changes; it cannot tell a restore from normal use.
- **Merging local changes into the restored state**: would undo the restore for exactly the content it was meant to remove.
- **Server-side refusal per document** (compare each update with the server history): heavy, and the client would still keep a copy of the wrong timeline.
