# ADR 0034 — Trameo archive of a whole workspace

- **Status**: accepted
- **Date**: 2026-12-08
- Implements [amigne/trameo#11](https://github.com/amigne/trameo/issues/11).

## Context

A workspace can leave Trameo as Markdown files ([ADR 0029](0029-workspace-markdown-export.md)), readable everywhere but with losses: colors, columns, mentions, native icons, database views, collections, comments, synced blocks… The backup ([ADR 0012](0012-backups.md)) is lossless but takes the whole instance, accounts included, and goes back to the same instance. Nothing moves **one workspace, without loss, to another Trameo instance** (or copies it on the same one).

## Decision

### What the archive holds

A zip with the `.trameo` extension:

```
manifest.json          format "trameo-workspace", version 1, Trameo version, date,
                       workspace (id, name), documents (id, kind), files (id, name,
                       media type, size), people (id, name, email)
documents/root.json    the root document of the workspace
documents/<id>.json    every other document: pages, databases, synced contents
comments/<page id>.json  the comments of a page (#1237), listed in `comments` of the manifest
states/<page id>       the Yjs state of a page that has comments on its passages (#1237)
files/<id>             the attached files the documents cite
```

- **Every Yjs document of the workspace, written as the shared types it holds, with their type** (`trameo.transfer.workspace_archive.encode_doc`): `{"map": {…}}`, `{"array": […]}`, `{"text": [[chunk, attributes], …]}`, `{"xml": […]}`, `{"element": tag, "attrs": {…}, "children": […]}`, `{"xmltext": […]}`, `{"value": v}`. A Yjs document does not say the type of its top-level names: the names Trameo uses are listed in `ROOT_TYPES` (root document: `pages`, `tags`, `properties`, `collections`, `synced`, `meta`; page: `content`, `threads`, `comments`, `blockViews` (#451); database: `pages`, `properties`, `views`, `meta`). A name missing from this list is reported by the export (`unknown` in the report) instead of being silently dropped; a new top-level name in the schema must be added there.
- This is lossless for everything the documents store: blocks and attributes unknown to this version, marks with their exact name (overlapping comments `comment--<id>` stay apart), the trash, templates, collections, comments, tag colors, property definitions, database views. It is readable JSON, not the binary Yjs state: the importer has to rewrite ids inside it anyway (below), and a person can read or repair it.
- **Comments** (#1237) are a document of their own for each page (ADR 0031), and are listed apart in the manifest: a version that does not know them reads the archive all the same. The place of a comment on a passage is a position in the Yjs document of the page, made of the ids of its items, which a rebuilt document does not have. Such a page therefore comes in both forms: the import takes the Yjs state when it holds exactly what the JSON says and depends on nothing missing, and rewrites its ids in place (links and attributes: an id in the visible text stays as it is); otherwise it rebuilds the page from the JSON, and the comments show their passage as deleted.
- The edit history of the documents (Yjs updates, authors of each change) is not kept: the archive holds the current state.
- **Files**: every id written anywhere in the documents is looked up among the attached files; those of the workspace, and those of another workspace the person exporting may read (same rule as the page archive, ADR 0008), are added as they are.
- **People**: the members of the workspace, with their name and **email address**, so that the import finds them again. The Markdown export never gives an email; here the archive is made by an owner, who already sees the members' addresses, to move the workspace, which the addresses are needed for.

### Export

The Markdown export's mechanism, with a new `export_jobs.format` (`markdown` or `trameo`, migration `0005_history_and_activity`): `POST /api/v1/workspaces/{id}/exports?format=trameo`, run by the worker (`trameo.jobs.trameo_export`), kept a day, owners only, an export belonging to the owner who asked for it. The download is named `<workspace> <day>.trameo`.

### Import

- **Always into a new shared workspace**, named as in the archive and owned by the person importing it: `POST /api/v1/workspace-imports` (raw body, like the other imports). Any signed-in person may, as they may create a shared workspace. Merging an archive into an existing workspace would have to reconcile its properties, tags and collections with those already there: a new workspace keeps everything as it was.
- The manifest is checked during the request (format, version, structure): an archive that is not a Trameo archive, damaged, or from a newer format version is refused with a 400 before anything is created. The rest runs in the import runner ([ADR 0010](0010-import.md)), in the API process where the hub is, with the same progress and report.
- **New ids** for everything whose id is global: the items of the tree and the synced contents (keys of `pages` and `synced` in the root document), the documents, the files, and the workspace itself. Every mention of an old id is rewritten, in values and in keys, wherever it is (`remap`: links `/p/<id>`, `fileId`, row keys of a database, collection lists, `templateParent`…). The same archive can therefore be imported several times, on the same instance too. Ids scoped to their document (tags, properties, options, views, blocks) are kept. Comments and their threads get new ids too, since the comment index knows each by its id alone; only those a device could have written are kept, and they notify nobody.
- **People** are matched to the accounts of the instance by email address, and their ids rewritten. Those not found keep their old id, so they show as former members, and are listed in the report; a mention keeps its label. Rights are not carried over: the new workspace has only its owner, who invites the others again.
- Writing follows the order of the other imports: files, documents, then the root document, so that no link points to something missing. Search, semantic and comment indexes follow from the hub as for any change.
- An archive is untrusted data: read through `Archive` (paths, number and size of entries), with an uncompressed budget of 50 times its size (documents compress far better than Markdown archives) within the overall bound, the manifest and each document bounded on their own, and every value checked while the documents are rebuilt.
- A failure after the workspace was created leaves it, with what was already written; the report says why. It can be deleted like any workspace.

### Interface

In the workspace menu: **Export as a Trameo archive…** (owners) opens the export window in the `trameo` format; **Import a Trameo workspace…** (everyone) asks for a `.trameo` file, shows the progress and the report (pages, folders, databases, files, people without an account), then **Open the workspace**.

## Consequences

- A new top-level shared type in the documents' schema must be added to `ROOT_TYPES`, and a change of the meaning of stored values needs a new archive version with its conversion; the importer refuses versions it does not know.
- The workspace's assistant settings, the assistant conversations (personal), notifications and the members are not in the archive.

## Options considered

- **The binary Yjs state of each document**: compact and exact, but ids are inside it, and rewriting them means rebuilding the document anyway; not readable. Its history would also carry the authors' account ids of the old instance.
- **The import plan (`Plan`, ADR 0010) as interchange format**, imported like Notion or AFFiNE: reuses the import writer, but the plan only carries what imports from other tools know (no locked pages, folder list views, template inheritance, collection sorts, comments…): lossy for Trameo's own data.
- **Import into a folder of an existing workspace**: properties and tags with the same names would have to be merged, collections and workspace-level settings have no place inside a folder.
- **Matching people by name as well**, like other imports: an archive moves between instances whose accounts are unrelated; a name alone is too weak to give someone's mentions and assignments to another account.
