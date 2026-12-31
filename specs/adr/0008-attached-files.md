# ADR 0008 — Attached files and media blocks

- **Status**: accepted
- **Date**: 2026-11-30

## Context

Pages must be able to hold images, files, PDFs, audio and video. This is also a prerequisite for import (step 8): Notion, AFFiNE, Obsidian, Joplin and Confluence all have attachments.

Constraints:

- offline editing must keep working, including when a file is added;
- a file must never be able to run a script with the application's rights;
- files that no page uses any more must disappear, without the risk of losing those that an undo or a page in the trash can bring back;
- the backup (next step) must be able to copy them simply.

## Decision

### Id created by the client, content stored by hash

- The client gives each attached file a **UUID**, before any upload. The block is written into the page at once, with this id (`fileId`), the name, the type and the size. The upload follows as soon as the network allows.
- The upload is a `PUT /api/v1/workspaces/{workspace}/files/{id}?name=…`, raw body, replayable: sending the same content again under the same id answers 200; different content, or an id already taken in another workspace, answers 409.
- The content is stored by **SHA-256 hash** (`blobs`), only once even if it is attached ten times. The `attachments` table links an id to its workspace, its name, its type, its size and its content.
- **Storage**: behind an interface (`FileStorage`). V1 writes to disk (`TRAMEO_FILES_DIR`, `files` volume): `sha256/ab/cd/<hash>`, written to a temporary file then renamed. S3 storage can be added without changing the rest.
- **Maximum size**: `TRAMEO_MAX_UPLOAD_MB` (100 MB by default), announced by `GET /api/v1/instance` so that the client refuses before uploading.

### Offline

- An added file is kept in the browser (IndexedDB) until the server has received it, and shown from this local copy.
- The upload queue resumes when the network comes back and when the page reloads. A permanent error (file too large, no more write permission) shows on the block.
- Another device sees the block before the file: it shows "not uploaded yet" and retries.

### Reading: permissions and security

- `GET /api/v1/files/{id}`: allowed if one can read the file's workspace, **or** a workspace with a page that holds this file with a granted citation (see the amendment below). A block copied from one workspace to another therefore stays readable, without copying the content.
- Responses: `X-Content-Type-Options: nosniff` and `Content-Security-Policy: sandbox` (an SVG or an HTML file cannot run any script). Only images, audio, video and PDF are shown inline; everything else is sent as a download (`Content-Disposition: attachment`). Range requests (`Range`) are accepted for video playback.
- **PDF**: browsers' PDF viewer does not open in a sandboxed context. The PDF is therefore served without `sandbox`, but with `frame-ancestors 'self'` so that it only shows within Trameo. The PDF viewers of Chrome and Firefox do not run a PDF's scripts with the site's rights.
- The content of an id never changes: response in a private cache for one year, `ETag` = hash.

### Blocks

Five blocks of the core module, with a common `fileId` attribute:

| Block   | Display                                      | Content | Markdown                       |
| ------- | -------------------------------------------- | ------- | ------------------------------ |
| `image` | image, adjustable width, alignment, alt text | caption | `![alt](fichiers/…)` + caption |
| `video` | browser player                               | caption | `[name](fichiers/…)` + caption |
| `audio` | browser player                               | caption | `[name](fichiers/…)` + caption |
| `pdf`   | embedded viewer, adjustable height           | —       | `[name](fichiers/…)`           |
| `file`  | card: icon, name, size, download             | —       | `[name](fichiers/…)`           |

- **Convention for all modules**: a node attribute named `fileId` designates an attached file. The server uses it for references and export, whatever the block. A third-party module that attaches files has nothing else to do.
- **Access to files from a block**: the editor receives a `FileHost` (upload, address, status), which blocks read from the editor's storage. The editor knows neither the API nor IndexedDB.
- **Pasting and dropping** a file into the editor creates the block suited to its type. The "/" menu offers the five blocks ("Media" section).
- **Path in the export**: `fichiers/<first 8 characters of the id>-<cleaned name>`, computed the same way on both sides (shared cases in `fixtures/blocks`).

### References and clean-up

- The server records the `fileId`s of each changed page (`attachment_refs` projection, like the tree projection, a few seconds after the last change).
- The worker cleans up every hour, in two steps:
  1. an attached file that no existing page holds (pages in the trash included) is **marked**; a file used again loses its mark;
  2. a file marked for more than **30 days** (`TRAMEO_FILES_GRACE_DAYS`) is deleted, then the content that no attached file uses any more.
- The delay covers undo, a page deleted by mistake then recreated, and an offline device whose page has not arrived yet.
- The content (`blobs`) and its file on disk are written and erased under the same PostgreSQL lock (`pg_advisory_xact_lock` on the hash): a simultaneous upload and clean-up of the same content cannot cross.

### Export

`GET /api/v1/pages/{id}/archive` returns a zip: the page in Markdown and its files in `fichiers/`. The Markdown-only export keeps the same relative links.

## Consequences

- The `files` volume is part of the backup, with the database: one does not go without the other.
- Version history (phase 2) will have to keep the files of the versions kept: the clean-up will take the retained snapshots into account.
- No thumbnails or per-workspace quotas yet. Thumbnails will be added in the worker without changing the block format.
- A file uploaded but whose page never arrives (lost device) is deleted after the delay.

## Rejected options

- **Files in the Yjs document**: they would be sent again on every sync and would weigh on the history forever.
- **Id given by the server**: impossible to write the block offline, or the document would have to be rewritten on upload.
- **Upload as `multipart/form-data`**: a raw body is read as a stream with no extra dependency, and the name goes in a parameter.
- **Separate domain for files** (like large services): safer still, but requires a second domain name and a second certificate for every installation. `sandbox` and `nosniff` are enough for a self-hosted instance.
- **Reference counting as changes happen**: fragile against undo, copy and paste, and offline devices. Periodic marking is always recomputed from the actual state.

## Amendment (2026-12-02): granted citations

The rule above trusted any citation: knowing a file id was enough to read the file, by writing it in a page of one's own workspace (or in a zip export). A former member of a workspace kept access to every file they had seen.

- A citation (`attachment_refs`) of a file from another workspace now gives read access only once **granted**: every account that wrote it could read the file when it was recorded. A citation is decided once, for those who made it: a later change of the page by someone else does not grant it. To grant it, remove the file from the page, then have someone who can read it cite it again. A file cited before its upload is decided after it. A granted citation stays granted (the copy keeps working, as before).
- The server writes for nobody but itself; an import writes for the account that started it, so an archive cannot cite a foreign file either.
- The zip export of a page leaves out a file of another workspace that the reader cannot read.
- Citations recorded before this change start ungranted.

## Amendment (2026-12-31): files moved inside a workspace

A block cut from one page and pasted into another is a new citation. The rule above refused it to a member who cannot read the other workspace, so a file that every member could see was lost for them (#1070).

- A file that a page of the workspace cites, or has cited, with a granted citation is granted in the other pages of this workspace too, whoever moves it. `attachment_history_refs.granted` remembers it, as long as the page that shared it exists.
- So removing a file from every page does not take it back from the members of the workspace, who could already read it: they may cite it again.
- A citation already refused in a page stays refused there, as before.
