# Trameo architecture

Trameo is a **local-first**, self-hosted notes and knowledge application, under the BSD 3-Clause license ([ADR 0004](../specs/adr/0004-bsd-3-clause-license.md)). It is built as a **modular monolith**: a Python server, a TypeScript web application that works offline, and a PostgreSQL database. These choices make phase 1 simple to ship, without closing the door on phases 2 and 3 (collaboration, native clients, AI, extensions).

| Layer          | Choice                                                                                              |
| -------------- | --------------------------------------------------------------------------------------------------- |
| Frontend       | TypeScript 7, React 19, Vite, TipTap/ProseMirror                                                    |
| Sync           | Yjs CRDT on the client, `pycrdt` on the server (compatible binary format)                           |
| Backend        | Python 3.15, FastAPI, SQLAlchemy 2 (async) + asyncpg, Alembic                                       |
| Python tooling | `uv` to install Python 3.15, the virtual environment and the packages (`uv.lock`)                   |
| Database       | PostgreSQL 19 + pgvector (data, full-text and semantic search, job queue)                           |
| Files          | Stored by SHA-256 digest behind an interface: local disk in V1, S3-compatible later                 |
| Deployment     | `docker-compose.yml` at the root: `caddy`, `api`, `worker`, `postgres`, `gotenberg` (`pdf` profile) |

The structural decisions are detailed in ADRs (full list in [specs/adr/](../specs/adr/)), in particular: [0001 Yjs as the reference format](../specs/adr/0001-yjs-reference-format.md), [0002 Modular monolith](../specs/adr/0002-modular-monolith.md), [0003 PostgreSQL without Redis](../specs/adr/0003-postgresql-without-redis.md), [0004 BSD 3-Clause license](../specs/adr/0004-bsd-3-clause-license.md), [0005 Block modules](../specs/adr/0005-block-modules.md), [0006 Accounts and permissions](../specs/adr/0006-accounts-and-permissions.md), [0007 Folders, tags and databases](../specs/adr/0007-folders-tags-and-databases.md), [0008 Attached files](../specs/adr/0008-attached-files.md), [0009 Rich text blocks](../specs/adr/0009-rich-text-blocks.md), [0010 Import](../specs/adr/0010-import.md).

## 1. Guiding principles

1. **Local-first.** The client works without a network. The server is the sync point, the authority on permissions and the reference storage; it is not what displays the pages.
2. **A single source of truth for content: the CRDT.** Text, blocks and the page tree are Yjs documents. Everything else (indexed text, links, Markdown mirror) is a _projection_ of them, computed on the server, and can be rebuilt.
3. **The modular monolith before microservices.** The server is a single Python package split into modules with strict boundaries, checked by `import-linter`. A module can become a separate service if needed, but not before.
4. **PostgreSQL first.** Data, full-text and semantic search, job queue: everything goes through Postgres as long as that is enough. No Redis or Elasticsearch at the start, so fewer parts to back up and to run.
5. **The core blocks are extensions.** Paragraph, heading, list, code, image: each block type is declared in a registry, through the API that third-party extensions will use later. This guarantees that the extension API is actually usable.
6. **The permission model is complete from V1.** Users, groups, workspaces and per-resource permissions are in the schema from the start, even if the V1 interface exposes only part of them.

## 2. Overview

```mermaid
flowchart LR
  subgraph Client["Client (browser, or Tauri for Windows and Android)"]
    UI["React interface"]
    ED["TipTap editor + block registry"]
    YC["Yjs docs"]
    IDB[("IndexedDB<br/>offline cache")]
    UI --> ED --> YC
    YC <--> IDB
  end

  subgraph Serveur["Python 3.15 server"]
    API["REST API<br/>FastAPI"]
    SYNC["Sync gateway<br/>WebSocket"]
    PROJ["Projections<br/>in the api process"]
    W["Worker<br/>background jobs"]
  end

  PG[("PostgreSQL 19<br/>+ pgvector")]
  FS[("File storage<br/>local disk")]

  UI -- "HTTPS / JSON" --> API
  YC -- "WebSocket<br/>Yjs protocol" --> SYNC
  API --> PG
  SYNC --> PG
  SYNC --> PROJ
  PROJ --> PG
  API --> FS
  PG -- "job queue<br/>procrastinate" --> W
  W --> PG
  W --> FS
```

Three processes run from the same Docker image:

- `api`: the REST API (accounts, workspaces, page tree, files, search, AI, administration) and the sync WebSocket gateway, served by Uvicorn. It also computes the projections (section 3.5), writes the Yjs snapshots and runs the imports.
- `worker`: the procrastinate jobs (section 4.2): semantic indexing, workspace exports, backups, cleanup of files, deleted workspaces, sessions, export archives and finished jobs (kept 7 days), end of the jobs left by a killed worker, retention of AI conversations.
- `caddy`: it serves the frontend's static files, handles TLS and forwards `/api`, `/sync` and the OAuth discovery documents (`/.well-known/oauth-*`, #498) to the `api` process.

The optional `gotenberg` service (Compose profile `pdf`) renders PDFs on the server (ADR 0038). The services are on three networks: `data` (PostgreSQL, API, worker), `render` (Gotenberg, API, worker, Caddy; no access to the outside) and the default one (API, worker, Caddy).

## 3. Content model and synchronization

### 3.1 Yjs documents

| Yjs document                 | Content                                                                                                                                                                            | Granularity          |
| ---------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------- |
| Root document of a workspace | Tree of pages and folders (fractional order), titles, icons and covers (ADR 0015), databases (ADR 0016), tags, page properties (ADR 0014, 0017), templates (ADR 0017, 0026), trash | 1 per workspace      |
| Page document                | Blocks of the page (ProseMirror via `y-prosemirror`)                                                                                                                               | 1 per page           |
| Database document            | Columns (`properties`) and row values (`pages`), in the property format (ADR 0016)                                                                                                 | 1 per database       |
| Synced content               | Blocks of a synced block, shown in several places (ADR 0028)                                                                                                                       | 1 per content        |
| Comments of a page           | Threads and comments of a page, anchored to the text by Yjs relative positions (ADR 0031); id `comments-<page>`                                                                    | 1 per commented page |

A page is loaded only when it is opened. The whole workspace is therefore never downloaded, and the root document stays small.

**Identifiers.** The root document of a workspace is named `space-<workspace uuid>`, and the document of a page carries the page's UUID. Page UUIDs are created by the client, even offline.

**Page tree and tags in the root document** (`packages/workspace/src/schema.ts`, `server/src/trameo/documents/tree.py`, ADR 0007):

```
pages: Y.Map<itemId, Y.Map>
  kind       string          page | folder | future type (absent = page)
  parent     string | null   parent item (null = root)
  order      string          fractional order key among siblings
  title      Y.Text          title, merged character by character
  icon       string | null   emoji, or native icon "icon:<name>[:<color>]" (ADR 0011)
  cover      object          cover { fileId, name, position } | { url, position } (ADR 0015)
  description string         short text under the title (ADR 0024)
  width      string          narrow | wide | full, given when the page is created (#1039); absent: narrow, or wide for a database
  locked     true            read-only until unlocked (absent = unlocked, ADR 0024)
  aliases    [string]        other names of the page: search and `[[` links (ADR 0024)
  listView   object          columns, sort and filters of a folder (ADR 0025)
  journal    string          YYYY-MM-DD: the page is the journal of that day (ADR 0025)
  journalHome true           the folder that receives the new journal pages
  scratchpad string          YYYY-MM-DD: scratchpad note, brought back from that day (ADR 0053)
  savedUrl   string          address of the web page: an item of the reading list (ADR 0060)
  savedAt    number          when it was saved (ms)
  readAt     number | null   when it was marked as read (ms; null = to read)
  template   true            a template (ADR 0017); under a database, a row template (ADR 0026)
  linkRows   "none"          database: its rows are not offered as links to any page (#1010)
  linkFilters JSON           database: filters of the rows offered there (as those of a view)
  templateParent string      the template it inherits from (ADR 0026)
  trashedAt  number | null   date it was moved to the trash (ms)
  createdAt  number          creation date (ms)
  createdBy  string          account that created it (ADR 0022)
  editedAt   number          last modification (ms; absent = never since creation)
  editedBy   string          account of that modification
  tag:<id>   true            the page has this tag (one key per tag)
tags: Y.Map<tagId, Y.Map>
  name       string          displayed name
  color      string          gray, red, orange, yellow, green, blue, purple, pink
  createdAt  number          creation date (ms)
meta: Y.Map { schema: 2 }
```

- **A flat map with a `parent` pointer**, not nested arrays. With arrays, moving a page means deleting it and inserting it again, and two concurrent moves duplicate it. Here, a move changes two fields, and the last write wins.
- **Fractional order** (`fractional-indexing`). An insertion changes only the inserted page. Two concurrent insertions at the same place can get the same key: ties are then broken by identifier.
- **To another workspace** ([ADR 0052](../specs/adr/0052-move-pages-to-another-workspace.md)): the server rewrites the pages (subpages, rows, synced contents, attached files) under new identifiers in the destination workspace; documents are copied as is, then their identifiers are rewritten in place. A move then deletes the pages from the source and rewrites the links to them there. Never offline.
- **Cycles.** Two crossed moves (A under B while B goes under A) form a cycle. Client and server break it the same way: the page of the cycle with the smallest identifier moves up to the root. A page whose parent no longer exists is attached to the root.
- **Folders and item types.** A folder is an item of the tree without a content document; pages and folders nest freely, and subpages are still possible. A `kind` unknown to the version (written by a newer version) is kept intact and shown as unsupported.
- **Tags.** One `tag:<id>` key per tag on the page, so that two offline additions both survive. Two tags with the same name created offline are merged on read, the same way on both sides: the smallest identifier wins.
- **Trash.** A page moved to the trash also hides its subpages. Restoring it brings them all back; if its parent is itself in the trash, it comes back to the root. Permanent deletion removes the branch from the tree.
- **Data from clients.** Both sides ignore malformed entries.
- **Workspace creation.** A personal workspace (one per account) gets a root document and a "Welcome" page written with pycrdt (`initial_workspace`), in the `y-prosemirror` format. A shared workspace starts empty.

### 3.2 Protocol

- The client opens **a single WebSocket connection** (`/sync`), over which it multiplexes several documents. The messages are those of `y-protocols` (sync steps 1 and 2, updates, _awareness_ for presence), prefixed by the document identifier: binary frame = `varString(docId)` + y-protocols message, with the lib0 encoding. The implementation is in `server/src/trameo/sync/protocol.py` and `packages/sync/src/frames.ts`, and tests check that both sides produce the same bytes.
- Subscribing to a document means sending step 1 (its state vector). The server answers with step 2 (what the client is missing), then with its own step 1, to which the client answers with what the server is missing. Changes made offline therefore go through on their own on reconnection.
- The connection carries the instance's **restore generation** (`/sync?generation=…`, [ADR 0019](../specs/adr/0019-restore-generation.md)). Another generation, or none, is refused before any frame (code 4410, current generation as the close reason): a device whose local copy predates a restore does not send it back; it compares its documents with the restored state without sending anything, offers to export what is missing, clears its copy and reloads.
- Any invalid frame closes the connection with code 1002, an unauthenticated connection with 4401, a change of permissions or session with 4409, and a client too slow to keep up with 4008 (`server/src/trameo/api/sync.py`). The client then reconnects and resyncs. A permission refusal on a document does not close the connection: the client receives an `AUTH` message for that document.
- On the server, `pycrdt` applies and merges the updates. This package is the Python binding of the Rust engine `yrs`, which uses the Yjs binary format.
- Before accepting an update, the server checks **permissions**: read to subscribe to a document, write to change it.
- **A single instance** of `api`: the sync rooms live in the memory of this process. Coordination between several instances (for example `LISTEN/NOTIFY` on the document's channel) is not implemented.

### 3.3 Persistence

```
doc_updates(id, doc_id, data bytea, created_at, author_id, touched) -- append-only (trigger)
doc_snapshots(id, doc_id, upto_update_id, state bytea, created_at) -- compacted state
```

- Every update received is **appended** to `doc_updates`, without overwriting what exists. A PostgreSQL trigger forbids any change to a row. Each update keeps its author (`author_id`) and the entries it changes (`touched`), for the history (ADR 0035).
- A **snapshot** is written every 200 updates of a document, by the sync hub of the `api` process (`SNAPSHOT_EVERY`, `trameo.sync.hub`). Loading starts from the last snapshot, then applies the later updates (`trameo.sync.store`).
- Each new snapshot prunes the older ones of its document (#577): the three latest stay, and the last of each day (UTC). A snapshot only shortens a rebuild: all updates are kept, with their author, so page history ([ADR 0035](../specs/adr/0035-page-history.md)) and **time travel** (`DocStore.state_at`) give the same states. To rebuild the state of a page at a date T, take the last snapshot before T and apply the later updates up to T.

### 3.4 Offline

- `y-indexeddb` keeps each opened document in the browser, along with the updates that have not been sent yet.
- **Attached files** (`apps/web/src/app/files.ts`, [ADR 0008](../specs/adr/0008-attached-files.md)): an added file gets its identifier on the device, the block is written at once, and the file is kept in IndexedDB (`trameo:<account>:fichiers`) until it is uploaded. The upload queue resumes when the network comes back and on reload; the upload can be replayed safely on the server.
- The other REST operations (creating a workspace, for example) still need the network.
- There is no conflict to resolve for content, since the CRDT merges the changes. Conflicts can only concern REST operations, and the server answers them with an explicit 409 error.

### 3.5 Projections

When a document changes, the sync hub of the `api` process notifies in-memory projectors, which recompute the following tables after a short delay (there is no event bus and no _outbox_ table):

| Projection          | Table or output                                                                          | Used for                                                                      |
| ------------------- | ---------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------- |
| Page tree           | `pages` (`documents` module): type, effective parent, title, trash                       | Permissions (walking up to the workspace), search, server jobs                |
| Tags                | `tags`, `page_tags` (`documents` module)                                                 | Tag list, filters, search, export                                             |
| Referenced files    | `attachment_refs` (`files` module): `fileId` found in each page                          | Read permission on a copied file, cleanup, zip export                         |
| Plain text + title  | `page_search` (`tsvector`, configuration `trameo_fr` = `french` + `unaccent`, `pg_trgm`) | Full-text search ([ADR 0021](../specs/adr/0021-search.md))                    |
| Links between pages | `page_links`, `page_link_origins` (`links` module): links from content and relations     | Linked pages, backlinks ([ADR 0056](../specs/adr/0056-page-links.md))         |
| Markdown / CSV      | `mirror/` volume — **not implemented yet**                                               | Mirror as open files                                                          |
| Vectors             | `page_embeddings`, `page_embedding_sources` (pgvector), filled by the `worker`           | Semantic search, assistant ([ADR 0033](../specs/adr/0033-semantic-search.md)) |

In place: the page tree and tags (`TreeProjector`, 300 ms after the last change to the root document, then at each startup), the referenced files (`ReferenceProjector`, 2 seconds after the last change to a page), the search text (indexer of `trameo.search`, which catches up at startup on pages never indexed), the links between pages (`LinkProjector` of `trameo.links`, 2 seconds after the last change to a page or to the root document, which catches up at startup on documents never read, ADR 0056) and the comment index (`CommentProjector`, ADR 0031). These five projections run in the `api` process. The vectors are computed by the `worker` (job `trameo.semantic_index`, every minute) from the text in `page_search`.

None of these tables is authoritative: they are recomputed from the Yjs documents. There is no command yet to rebuild them all on demand.

## 4. Backend

### 4.1 Modules

```
server/src/trameo/
  core/          config, logging, errors, event bus, dependency injection
  db/            SQLAlchemy engine, sessions, Alembic migrations
  identity/      users, sessions, passwords (Argon2id), invitations, personal tokens; groups and OIDC later
  workspaces/    personal and shared workspaces
  access/        roles, per-resource ACLs, memberships; `allows(role, action)` is the only permission test
  documents/     page metadata, page tree, trash
  blocks/        page content: Yjs reading, Markdown, plain text, block modules
  sync/          WebSocket gateway, Yjs persistence, compaction, snapshots
  search/        indexing and queries (full text, meaning)
  links/         `page_links` projection and linked-page queries (ADR 0056); reading the documents is in documents/page_links.py
  comments/      comments (ADR 0031): update checks, projection, notifications
  files/         attached files: upload, storage by digest, references, cleanup (thumbnails later)
  transfer/      import of archives (Obsidian, Notion, Joplin, AFFiNE, Markdown), of AFFiNE backups (affine_backup.py) and Notion connection (notion.py) into a page plan; written by api/importer.py
  backup/        backup, automatically tested restore, alerts
  ai/            AI providers, encrypted keys, settings, conversations, usage (ADR 0032)
  instance/      instance settings (PDF export, ADR 0038)
  pdf/           client of the PDF rendering service (Gotenberg)
  plugins/       server-side extension registry (planned: empty package)
  jobs/          job queue in Postgres (procrastinate), scheduling
  api/           FastAPI routers, Pydantic schemas, security; bootstrap.py assembles the modules
```

The dependency rules are checked in CI:

- `api` only accesses the public **services** of the modules.
- The domain modules are independent of each other and do not import `api` (`import-linter` contracts in `server/pyproject.toml`). Operations that touch several of them are assembled in `trameo/api/bootstrap.py` or in `jobs/`.
- `core`, `db` and `blocks` do not depend on any domain module. `blocks` has no state and no table: every module can use it.

### 4.2 Events and jobs

- **No event bus for now.** The projections are triggered in memory by the sync hub of the `api` process (section 3.5). An _outbox_ table with `NOTIFY` (ADR 0002, 0003) is still planned to move them to the worker without losing events; it does not exist yet.
- **The job queue is `procrastinate`** (`trameo/jobs/app.py`). It relies on the Postgres database, handles periodic jobs and adds no service. The API queues jobs on demand (manual backup, workspace export); the worker also runs the scheduled jobs (cleanups, semantic indexing, daily backup and its check, AI retention).

### 4.3 Permissions

```mermaid
erDiagram
  USER ||--o{ GROUP_MEMBER : "belongs to"
  GROUP ||--o{ GROUP_MEMBER : "contains"
  WORKSPACE ||--o{ PAGE : "contains"
  PAGE ||--o{ PAGE : "parent of"
  ACL_ENTRY }o--|| WORKSPACE : "or"
  ACL_ENTRY }o--|| PAGE : "or"
  ACL_ENTRY }o--|| USER : "principal"
  ACL_ENTRY }o--|| GROUP : "principal"
  ACL_ENTRY {
    uuid resource_id
    text resource_type
    uuid principal_id
    text principal_type
    text role "owner | editor | commenter | viewer"
    bool inherit
  }
```

- **Roles**: `owner`, `editor`, `commenter` and `viewer`, defined as sets of actions (`read`, `comment`, `write`, `manage`) in `trameo/access/policy.py`.
- **Resolution**: start from the page, walk up the parents to the workspace and keep the first ACL that matches, direct user or group.
- **V1**: only workspaces carry entries, and only users receive them. Each account has a personal workspace, which it does not share; a shared workspace has its members. Groups (phase 2) and per-page restrictions (phase 3) only need more interface and rules: no schema migration.
- **Sync**: each document is authorized separately, for read on subscription and for write on each update. A page that the server cannot yet attach to a workspace (created offline) stays pending instead of being refused. A page identifier belongs forever to the first workspace that contained it (`page_owners` table): after a permanent deletion, its content stays stored, and no other workspace can claim it by adding that identifier to its tree. At startup, stored content without a known workspace is reserved for no one. A refusal does not close the connection. Details and reasons: [ADR 0006](../specs/adr/0006-accounts-and-permissions.md).
- **Accounts**: the first account (administrator) is created with a code written to the server log; the next ones through an invitation link. `trameo reset-password <address>` resets a password. An administrator can also give a temporary password from the application (#39): valid for 7 days (`users.temporary_password_until`), it only allows choosing a new password (`password_change_required` on any other route, sync refused) (#127).

### 4.4 API contract

- The Pydantic schemas generate the OpenAPI specification. `openapi-typescript` derives from it the TypeScript types and client (`packages/api-client`), regenerated at each build. The contract therefore exists in only one place.
- The API is versioned under `/api/v1`.
- An error gives an English sentence (`detail`), a stable code (`code`) and its values (`params`); the client translates the code ([ADR 0027](../specs/adr/0027-internationalization.md)). The text the server writes for a person (CSV headers, "Untitled", import folder, alerts) goes through `tr()` in the language of the request or the account.
- Web authentication uses an `HttpOnly`, `SameSite=Lax` session cookie. Modifying requests and WebSocket connections from another origin are refused (`SameOriginMiddleware`), which protects against CSRF. Native clients and scripts use personal access tokens (`Authorization: Bearer trm_…`, [ADR 0037](../specs/adr/0037-personal-access-tokens.md), [ADR 0041](../specs/adr/0041-native-clients.md)), exempt from the origin check. A client that saves web pages holds a token that can do nothing else ([ADR 0060](../specs/adr/0060-reading-list.md)).

### 4.5 Python environment with uv

`uv` is the only tool used for Python, on the development machine, in CI and in the Docker image. Neither `pip`, `venv`, `pyenv` nor Poetry is used.

| Need                | Command or file                                                                                                                                                                                                                                                                   |
| ------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Python version      | `server/.python-version` contains `3.15`; `uv python install` installs it                                                                                                                                                                                                         |
| Virtual environment | `server/.venv`, created and updated by `uv sync` (not versioned)                                                                                                                                                                                                                  |
| Dependencies        | Declared in `server/pyproject.toml`, added with `uv add <package>` and `uv add --dev <package>`                                                                                                                                                                                   |
| Locking             | `server/uv.lock`, versioned; CI and the image use `uv sync --frozen`                                                                                                                                                                                                              |
| Running a command   | `uv run pytest`, `uv run alembic upgrade head`, `uv run trameo …`                                                                                                                                                                                                                 |
| Docker image        | The `uv` binary is copied from the official `ghcr.io/astral-sh/uv` image. `uv python install` then installs Python 3.15 and `uv sync --frozen --no-dev` installs the dependencies, each time in a cached build stage. The final image contains only Python, `.venv` and the code. |

Test of 2026-11-28 on the dev server, with **uv 0.13.10 and Python 3.15.2**: the main packages all install as prebuilt wheels and import correctly. They are FastAPI 0.165, Pydantic 2.14, SQLAlchemy 2.1, asyncpg 0.32, pycrdt 0.14, procrastinate 3.12, psycopg 3.3, argon2-cffi and Uvicorn.

**uv must be kept up to date** (`uv self update`). The list of Python versions it can download is built into the binary. An old uv therefore does not see new versions: 0.12.3 only offered 3.15.0rc1. For the same reason, the Docker image pins the uv version explicitly (`ghcr.io/astral-sh/uv:0.14.0`), and it is updated together with Python.

## 5. Frontend

### 5.1 Stack

| Need           | Choice                                                                | Why                                                     |
| -------------- | --------------------------------------------------------------------- | ------------------------------------------------------- |
| Language       | TypeScript 7 (native `tsc`, 7.0.2) for type checking                  | Very fast checking on a monorepo                        |
| Build          | Vite 8 (Rolldown)                                                     | Independent of the type checker                         |
| UI             | React 19                                                              | TipTap, Radix, Tauri ecosystem                          |
| Editor         | TipTap 3 (ProseMirror) + `y-prosemirror`                              | Proven block editor, custom nodes, native collaboration |
| Components     | Radix UI (accessible primitives) + in-house components                | Accessibility without imposing a style                  |
| Style          | Tailwind CSS 4 + design tokens as CSS variables                       | Light and dark themes, consistency                      |
| Icons          | Lucide                                                                | Thin, neutral stroke, like Notion and AFFiNE            |
| Routing        | In-house router on the History API (`apps/web/src/app/navigation.ts`) | Few routes, no dependency                               |
| Server data    | TanStack Query on the generated client                                | Cache, invalidation, offline replay                     |
| Local UI state | Small stores on `useSyncExternalStore` and `localStorage`             | Simple, no dependency                                   |
| Tests          | Vitest (happy-dom); Playwright scripts (`scripts/e2e/`) in CI         | Unit and integration tests, end-to-end scenarios        |
| Native clients | Tauri 2, which reuses `apps/web`                                      | Windows and Android done (ADR 0041), iOS later          |

### 5.2 Block registry (modules)

Blocks come from **modules**. A module exports a definition (`packages/editor/src/contract.ts`):

```ts
interface TrameoModule {
  id: string; // "core", "progress"…
  name: string;
  blocks?: BlockDefinition[];
  marks?: MarkDefinition[]; // bold, link… with their toolbar button
  extensions?: AnyExtension[]; // behaviors without a node (shortcuts)
  messages?: Catalogs; // translations of its texts, by language (ADR 0027)
}

interface BlockDefinition {
  type: string; // node name, stored in the documents
  version: number; // for future migrations
  extensions: AnyExtension[]; // TipTap node, React view, input rules
  slash?: SlashItem[]; // entries of the "/" menu
  toMarkdown?(node: BlockNode, ctx: MarkdownContext): string;
  plainText?(node: BlockNode, ctx: MarkdownContext): string;
}
```

- **The core blocks are a module like any other** (`packages/blocks-core`): paragraph, headings 1 to 6, bulleted, numbered and task lists (status, due date, person), quote, highlighted code (language, title, line numbers; Mermaid diagrams, with a wizard that writes their source), divider, callout (ten tones, emoji, title, collapsible), table, toggle block, block and inline formula (KaTeX), footnote, link to a page (with anchor), person mention, date (shown in each reader's format), columns, tabs, table of contents, image, video, audio, PDF and file; bold, italic, underline, strikethrough, highlight, text color, superscript, subscript, code and link marks ([ADR 0009](../specs/adr/0009-rich-text-blocks.md), [ADR 0011](../specs/adr/0011-columns-toc-mentions-icons.md), [ADR 0013](../specs/adr/0013-dates-and-tabs.md)).
- **Synced blocks** ([ADR 0028](../specs/adr/0028-synced-blocks.md)): a content, a separate Yjs document listed in the `synced` map of the root document, shown by `syncedBlock` nodes; the `SyncedHost` draws a `PageEditor` of that content inside the block. Same workspace only; search and export render it at each location.
- **Row template content** ([ADR 0051](../specs/adr/0051-row-template-content.md)): a database names one of its row templates (`contentTemplate`); the `templateContent` node of a row only stores its position. The client draws the template filled with the row's values in a read-only `PageEditor` (`RowTemplateHost`); the server renders it before each conversion (exports, PDF, search, assistant, API) with the same engine (`row-template.ts` / `row_template.py`, shared cases).
- **Links to a block** ([ADR 0030](../specs/adr/0030-block-links.md)): global `blockId` attribute, given on demand ("Copy link to block") and unique within the page; `/p/<page>#<block>` first looks for a block, then for a heading by its text.
- **Links between pages** ([ADR 0009](../specs/adr/0009-rich-text-blocks.md)): `[[` searches for a page of the workspace, `[[Page#heading` targets one of its headings. The application gives the `PageEditor` a `PageHost` (search, current title, headings of a page, opening), like the `FileHost` for files. Markdown export gives links the current title of pages in the same workspace.
- **Attached files in blocks** ([ADR 0008](../specs/adr/0008-attached-files.md)): a `fileId` attribute designates an attached file, whatever the module. The application gives the `PageEditor` a `FileHost` (upload, address, upload state), which blocks read with `useFile`. Pasting or dropping a file creates the block suited to its type. The sample module `extensions/progress` shows a complete third-party block.
- **Languages** ([ADR 0027](../specs/adr/0027-internationalization.md)): i18next, with the English text as the key; each package has its `locales/<language>.json` catalogs and its namespace, and CI checks that they cover the code. Dates, times and numbers go through `FormatSettings` (language, time zone, hour cycle, separators chosen by each person), sorting through `collator()`.
- **The registry** (`BlockRegistry`) gathers the modules, refuses two declarations of the same type, and gives the `PageEditor` the extensions, the "/" menu entries and the formatting toolbar buttons.
- **Installation from the interface**: an instance administrator installs a package (zip: manifest, client, wheels), checked then stored on the `/data/modules` volume. At startup, the server and the worker check its checksum, add its wheels to `sys.path` and discover it through its entry points; devices load its client, served by Trameo under `/api/v1/modules/files/`, before starting ([ADR 0050](../specs/adr/0050-module-installer.md)). The core blocks stay built into the image (`apps/web/src/modules.ts`, `modules` group), see [`modules.md`](modules.md).
- **Identical conversions on both sides.** Conversion to Markdown and plain text works on the ProseMirror JSON. The server redoes it in Python (`trameo.blocks`) from the Yjs fragment, for export (`GET /api/v1/pages/{id}/markdown`), then for search and the mirror. The cases in `fixtures/blocks/*.json` are checked by both sides, and an integration test has the server read back content written by `y-prosemirror`.
- **Blocks of a missing module.** By default, `y-prosemirror` deletes the nodes the schema does not know. `packages/editor/src/preserve.ts` therefore scans the fragment before creating the editor and declares, for each unknown node or mark, an opaque type with the same name that keeps them intact. If such a block arrives during editing, the editor switches to read-only, then is recreated with the completed schema.
- **Module API and migrations.** A module only imports the versioned API (`@trameo/module-api`, `trameo_module_api`, [ADR 0048](../specs/adr/0048-module-api.md)). A block keeps the version of its shape in `blockVersion`: the editor writes the migrations when the page opens, the server applies them without writing before export, search and the mirror, and a block newer than the module is kept as is ([ADR 0049](../specs/adr/0049-block-migrations.md)).

### 5.3 Interface

The structure follows the conventions of Notion, AFFiNE and Obsidian, with a plain and dense presentation, inspired by Linear:

```
┌───────────────┬───────────────────────────────────────────────┬─────────────┐
│ ▾ Workspace   │  Workspace / Project / Page        ⟲  ⋯  Share│             │
│ ⌕ Search      ├───────────────────────────────────────────────┤  Side panel │
│ ⌂ Home        │                                               │  (can be    │
│               │     📄 Page title                              │  collapsed) │
│ FAVORITES     │                                               │             │
│  • Page A     │     Text, blocks, "/" to insert…              │  Outline    │
│ PAGES         │                                               │  Backlinks  │
│  ▸ Project    │                                               │             │
│    • Page     │        (reading width ~720 px,                │  History    │
│  ▸ Notes      │         "full width" option)                  │             │
│               │                                               │             │
│ 🗑 Trash       │                                               │             │
│ ⚙ Settings    │                                               │             │
└───────────────┴───────────────────────────────────────────────┴─────────────┘
```

- **Left sidebar** (resizable, collapsible with `Ctrl+\`): workspace switcher, search, home, favorites, tree of pages and folders reorderable by drag and drop, workspace tags, trash.
- **Header**: breadcrumb, sync state (online, offline, in progress), history, sharing, page menu.
- **Tags**: chips under the title of a page, a picker that filters and creates from the keyboard; the view of a tag lists its pages, and lets you rename it, change its color or delete it.
- **Folder**: its content as a list (title, type, tags, date). This list is the first table view, which databases will reuse.
- **Editor**: comfortable reading width, `⋮⋮` handle on hover to move a block, "/" menu, floating formatting toolbar on a selection.
- **Right panel** (phase 2): table of contents, backlinks and outgoing links, comments, history.
- **Command palette** (`Ctrl+K`) for navigation and actions. Everything can also be done from the keyboard.
- **Visual identity**: neutral grays, a single accent color, Inter font for the interface and a mono font for code, spacing on a 4 px grid, light and dark themes through CSS tokens, short animations (150 ms at most) turned off if the user asks for it (`prefers-reduced-motion`).
- **Accessibility**: WCAG AA contrast, visible focus, keyboard navigation in the page tree (ARIA role `tree`).

## 6. Repository layout

```
trameo/
  apps/
    web/                  React application (Vite)
    desktop/              Tauri application (Windows, Android, ADR 0041)
  packages/
    ui/                   design tokens and components
    editor/               TipTap integration, block registry
    blocks-core/          core blocks module (text, lists, code, callout, media…)
    sync/                 multiplexed Yjs provider, IndexedDB, connection state
    workspace/            page tree (pages, folders) and tags on the root document
    module-api/           the only door of extension modules into the client (ADR 0048)
    api-client/           client and types generated from OpenAPI
    i18n/                 i18next instance, languages, date and number formats
  extensions/
    progress/             sample module: "progress bar" block (web + python/)
  server/
    src/trameo/           Python package (modules of section 4.1)
    tests/
    .python-version       3.15
    pyproject.toml        managed by uv
    uv.lock
    Dockerfile            single api/worker image, built with uv
  fixtures/               cases shared by client and server (blocks, Markdown)
  docker-compose.yml      full deployment: caddy, api, worker, postgres, volumes
  docker-compose.dev.yml  dev overrides: postgres and api ports on 127.0.0.1, TRAMEO_ENV=dev
  .env.example            TRAMEO_* variables to copy to .env
  deploy/
    Caddyfile
    web.Dockerfile        builds the frontend and puts it in the Caddy image
  scripts/                docs and catalog checks, e2e scenarios, screenshots, Android APK
  docs/
    architecture.md
    adr/                  numbered architecture decisions
    users/                user guide (English, French), published on the wiki by each release
  pnpm-workspace.yaml
  .github/workflows/      CI: lint, types, tests, import-linter, image builds
```

Tools:

- **TypeScript**: pnpm for workspaces, Biome for lint and formatting, `tsc --build` (TypeScript 7) for type checking.
- **Python**: uv for the Python version, the environment and the packages (section 4.5), Ruff for lint and formatting, mypy in strict mode, pytest with testcontainers to run a real PostgreSQL 19 during tests.

## 7. Operations

### 7.1 Container deployment

The `docker-compose.yml` file at the root describes everything needed to run Trameo, dependencies included. Nothing else needs to be installed, apart from Docker.

| Service     | Image                                                                    | Role                                                           | Volumes                                                                |
| ----------- | ------------------------------------------------------------------------ | -------------------------------------------------------------- | ---------------------------------------------------------------------- |
| `postgres`  | `pgvector/pgvector:1.0.0-pg19-trixie` (PostgreSQL 19 + pgvector)         | Database, search, job queue                                    | `pgdata`                                                               |
| `api`       | `trameo-server` (built from `server/Dockerfile`)                         | REST API and WebSocket sync; runs the migrations at startup    | `files`, `modules`, `backups` (read-only)                              |
| `worker`    | `trameo-server` (same image, other command)                              | Background jobs: semantic indexing, exports, backups, cleanups | `files`, `mirror` (reserved, unused), `backups`, `modules` (read-only) |
| `caddy`     | `trameo-web` (built from `deploy/web.Dockerfile`, on the `caddy:2` base) | Static frontend, TLS, proxy to `api`                           | `caddy_data`, `caddy_config`                                           |
| `gotenberg` | `gotenberg/gotenberg` (`pdf` profile, optional)                          | Server-side PDF rendering (ADR 0038)                           | —                                                                      |

- **Startup order**: `api` and `worker` wait for `postgres` to be ready (`depends_on` with `condition: service_healthy`, and `pg_isready` as the health check). `caddy` waits for `api` to answer on `/readyz`.
- **Networks**: only `caddy` publishes ports (80 and 443). Three networks, so that each service only reaches what it needs: `data` (`postgres`, `api`, `worker`), `render` (`gotenberg`, `api`, `worker`, `caddy`; internal, without access to the outside) and `default` (`api`, `worker`, `caddy`).
- **Behind another proxy** (Traefik, nginx, HAProxy…): `TRAMEO_SITE_ADDRESS=:80`, the proxy terminates TLS and forwards everything to `caddy:80`. `TRAMEO_TRUSTED_PROXIES` must then give the address or network of that proxy (addresses or CIDR ranges separated by spaces, or `private_ranges`): Caddy keeps its `X-Forwarded-For` and `X-Forwarded-Proto` headers. Without it, the API takes the proxy for the client: all users share the same login attempt limit, and the API believes the request arrived over plain HTTP (it logs this once, on the first call in `prod`). On the API side, Uvicorn only trusts these headers when they come from the loopback and from the network the container is attached to, where Caddy runs (`TRAMEO_FORWARDED_ALLOW_IPS` empty, #294); an attached public network is never trusted, and outside a container (`trameo serve` on a host) only the loopback is (#473). If the API is served by another proxy, without the Caddy of the compose file, `TRAMEO_FORWARDED_ALLOW_IPS` gives the address or network of that proxy, never a whole private range: any client in that range could choose its address. At startup in `prod`, the log reports any range wider than a /16 (/64 in IPv6).
- **Session duration**: a session expires after 30 days without activity (`SESSION_IDLE`, extended at each visit) and, at the latest, 90 days after login (`SESSION_LIFETIME`, #158), even if used every day. The cookie does not last longer than this absolute duration.
- **Session cookie**: `HttpOnly`, `SameSite=Lax`, and always `Secure` in `prod`, whatever scheme the API sees, so that a proxy configuration error cannot send it in clear text (#146). Outside `prod`, it is `Secure` only for a request that arrived over HTTPS. `TRAMEO_SECURE_COOKIES` forces one or the other; `false` is only for a `prod` instance deliberately served over plain HTTP, with no TLS anywhere, where browsers would refuse a `Secure` cookie.
- **Checking a deployment behind a proxy**: after filling in `TRAMEO_TRUSTED_PROXIES`, log in, then, in the browser's developer tools, check that the `trameo_session` cookie has `Secure`; the `api` logs must not contain "Request received over plain HTTP in prod".
- **Caddy container without privileges**: it runs as root in the container, but without any capability except opening ports 80 and 443 (`cap_drop: [ALL]`, `no-new-privileges`); its volumes stay usable as they are (#210). The other containers have no capability either, nor a way to gain any; `postgres` keeps the few it needs at startup to own its data directory and to leave root. `GET /api/v1/instance` gives the exact version only to logged-in accounts.
- **Security headers**: Caddy sets them itself, whatever proxy is in front of it. The application gets a strict CSP (scripts from the site only, no `eval`, no objects, no embedding in another site); all responses get `Strict-Transport-Security` (ignored over plain HTTP), `nosniff`, `X-Frame-Options`, `Referrer-Policy`, `Cross-Origin-Opener-Policy` and `Permissions-Policy`. Attached files keep their own CSP (`sandbox`). Images only come from Trameo (`img-src 'self' data: blob:`): a cover given by URL is relayed by the server (`GET /api/v1/covers/external`, #129), through the address guard (`trameo.core.network`, never the server's network), redirects followed one by one, raster images of 10 MiB at most. The readers' browser therefore never contacts the image host, which only sees the server.
- **Published images** (#153): a `vX.Y.Z` tag set on a commit of `master` (merged from `dev`) starts `.github/workflows/release.yml`. The workflow checks that the tag matches `VERSION`, the single source of truth that `scripts/bump-version.mjs` copies into the other files (a branch in development carries `X.Y.Z-dev`, which is never released), that the commit is on `master` and that its CI succeeded. It then builds `trameo-server` (API and worker) and `trameo-web` (application served by Caddy) for `linux/amd64`, publishes them on `ghcr.io/<owner>/`, tagged `X.Y.Z`, `X.Y` and `latest` (a pre-release only gets its own), and creates the GitHub release. `docker-compose.yml` points to these images (`TRAMEO_IMAGES`, `TRAMEO_VERSION`) while keeping their `build`, which lets you build them from source with `--build`. The actions of this workflow are pinned by SHA, since it can write packages.
- **Build identification** (#151, #236): the "About" window shows the server version, the commit or, for a published version, the build date, and the release notes (`RELEASES`, `server/src/trameo/build_info.py`). `/api/v1/instance` gives them only to logged-in accounts: nothing in the public bundle or in an anonymous response reveals the exact version, and the OpenAPI schema is not served in production (it is in `packages/api-client/openapi.json`). The `trameo-server` image is built without `.git`: it receives `TRAMEO_BUILD_COMMIT` and `TRAMEO_BUILD_RELEASE` as build arguments (`docker-compose.yml`) and writes them, with the date, to the file `TRAMEO_BUILD_FILE`. Outside Docker, the server asks git for them; a published version is a commit that carries a `v*` tag.
- **Named volumes**: the data survives updates. The `mirror` volume is reserved for the future Markdown mirror: nothing is written to it for now.
- **Redis and other services**: V1 does not need them, because PostgreSQL acts as the job queue and the event channel (section 4.2). If a service is added later (Redis for caching or to broadcast sync between several instances, an OCR engine, an Ollama server), it will be declared in this same file. Optional services will be put in Compose _profiles_, for example `docker compose --profile ai up`.
- **Development**: `docker-compose.dev.yml` publishes `postgres` and `api` on 127.0.0.1 and switches the API to `TRAMEO_ENV=dev`; it does not mount the source code. For hot reload, run `postgres` alone in a container, then the server with `uv run trameo serve --reload --migrate` and the frontend with `pnpm dev`. `docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build` builds the full stack from source.

### 7.2 Configuration and maintenance

- **Installation and update** ([guide](users/en/installation.md)): `cp .env.example .env`, then `docker compose pull && docker compose up -d`. `TRAMEO_VERSION` sets the deployed version; to update, change it and run these two commands again. The configuration, secrets included (`POSTGRES_PASSWORD`, `TRAMEO_SECRETS_KEY`, `TRAMEO_SMTP_PASSWORD`), goes through environment variables read from `.env`. At first startup, the setup code for the administrator account appears in `docker compose logs api`.
- **Migrations**: Alembic, run automatically when `api` starts, with a Postgres advisory lock so that only one instance migrates at a time. Before the first deployment, the revisions were merged into a single one, `0001_initial` (2026-12-02: first 0001 to 0008, then this 0001 and 0002). The revisions written between two versions are likewise merged before each release; a published revision never is. Since 0.3.5, a database at an unknown revision (from a pre-release, or from a newer version) is refused at startup, without changing anything, with the steps to follow: upgrade it first with Trameo 0.3.0, which still handled the merged revisions. From now on, each schema change is a new migration.
- **Attached files**: `files` volume (`TRAMEO_FILES_DIR`). `TRAMEO_MAX_UPLOAD_MB` sets the maximum size of an upload (100 MB), `TRAMEO_FILES_GRACE_DAYS` the delay before deleting a file that no page contains anymore (30 days, hourly cleanup by the worker). Other requests do not exceed 8 MiB: the API refuses beyond that (413) before reading the body, and the bundled Caddy applies the same limit (#539); file uploads, archive imports and module packages keep their own limits.
- **Deleted workspaces** (#42): deletion by an owner hides the workspace and immediately suspends its ACL entries; an administrator can restore it during `TRAMEO_WORKSPACES_GRACE_DAYS` (30 days). The worker's hourly cleanup then erases its Yjs documents, its file references, its ACL entries and its row (pages, tags, files and search entries follow by cascade). Its page identifiers stay reserved in `page_owners`.
- **Self-proving backup** ([ADR 0012](../specs/adr/0012-backups.md), [guide](users/en/backup.md)): `pg_dump` in a consistent snapshot and copy of the new attached files (shared between backups), scheduled by the worker. Each backup is at once restored into a throwaway database, then checked: schema, table-by-table counts, Yjs documents read back, files present and digests. On failure or delay, an alert goes out by webhook or email; `trameo backup restore` brings the instance back. Backups can be encrypted at rest with age, for post-quantum recipients ([ADR 0058](../specs/adr/0058-backups-sealed-with-age.md)); backups in the former format of [ADR 0047](../specs/adr/0047-backup-encryption.md) stay readable. With a signing key, an instance only proves and restores the backups it made ([ADR 0062](../specs/adr/0062-signed-backups.md)).
- **Observability**: structured JSON logs on standard output, `/healthz` and `/readyz`. No metrics are exported.

## 8. What V1 contains and what it prepares

| Phase 1 feature                  | Where in the architecture                                                                                         |
| -------------------------------- | ----------------------------------------------------------------------------------------------------------------- |
| Block editor, drag and drop, "/" | `packages/editor`, `blocks-core`                                                                                  |
| Nested pages, trash              | Yjs root document + `documents/`                                                                                  |
| Offline and sync                 | `packages/sync`, `sync/`, IndexedDB                                                                               |
| Docker server, accounts, backup  | `deploy/`, `identity/`, `backup/`                                                                                 |
| Several workspaces per user      | `workspaces/`, `access/`                                                                                          |
| Markdown import and export       | `transfer/` (import, ADR 0010), `jobs/exports.py` (workspace export, ADR 0029) + `markdown` of each block         |
| CSV import, in the browser       | `packages/workspace` (`csv.ts`, `csv-import.ts`), `CsvImportDialog.tsx`                                           |
| HTML export of pages             | `blocks/html.py`, `blocks/core_html.py`, `documents/html_export.py`, `jobs/exports.py` (ADR 0064)                 |
| Trameo archive of a workspace    | `transfer/workspace_archive.py`, `jobs/trameo_export.py`, `api/trameo_import.py` (ADR 0034)                       |
| Presence and cursors             | `sync/hub.py` (state per page, enforced account), `editor/src/presence.ts`, `web/src/app/presence.tsx` (ADR 0039) |
| Formula columns                  | `workspace/src/formula.ts`, `documents/formula.py`, shared cases `formula-cases.json` (ADR 0040)                  |
| Windows and Android clients      | `apps/desktop` (Tauri 2: embedded `apps/web`, `/api/` relay with token), sync tickets (ADR 0041)                  |
| Reading list                     | `api/v1/reading_list.py`, `workspace/src/reading.ts`, `web/src/app/reading-list.tsx` (ADR 0060)                   |
| Browser add-on                   | `apps/addon`: Firefox and Chromium, client of the reading list (ADR 0061)                                         |
| AI: assistant, writing, images   | `ai/`, `api/v1/ai.py`, `web/src/app/ai*.tsx` (ADR 0032, 0042)                                                     |
| Translation of a page            | `ai/translation.py`, `api/page_translation.py`, `blocks/translation.py`, `page-translation.tsx` (ADR 0063)        |
| Semantic search                  | `search/semantic.py`, `jobs/semantic.py`, pgvector (ADR 0033)                                                     |

| Prepared from V1             | How                                                                                 |
| ---------------------------- | ----------------------------------------------------------------------------------- |
| History and time travel      | Append-only updates + snapshots                                                     |
| Backlinks, graph             | `page_links` projection (`links` module, ADR 0056); graph not written yet           |
| Groups, per-page permissions | Generic ACL with inheritance                                                        |
| Mirror as open files         | Planned Markdown projection (`mirror` module and `mirror` volume, not written yet)  |
| Pluggable blocks, extensions | Block registry used by the core blocks themselves                                   |
| Native clients               | Tauri around `apps/web`: Windows and Android done (ADR 0041), iOS on the same relay |

## 9. Risks and open questions

- **Permissions re-read late on another instance.** The role is kept in memory for 30 seconds. With several API processes, a permission removal made on one only applies to the connections of the other after this delay. V1 has only one API process; broadcasting between instances (phase 2) will also have to carry these changes.
- **Attempt limit in memory.** It applies per process and starts from zero again on restart. This is enough for one instance, which has only one API process (sync already requires it); with several instances, it will have to be stored in Postgres (#148). An attempt is counted before the password check and given back if it succeeds: parallel requests do not exceed the limit (#205). Failures are limited per address, per account and network (/24 in IPv4, /48 in IPv6), and per account across all networks: beyond 50 in a quarter of an hour, the account's logins are slowed down, then refused beyond 100 (#469, #523). A network from which the account logged in less than 30 days ago is exempt from these last two limits: failures from elsewhere do not lock out its owner. This memory of known networks is also in memory.
- **Capped Argon2 computation.** Password checks run in a dedicated thread pool (as many threads as processors, 4 at most) with a short queue; beyond that, the API answers 503 with `Retry-After` (#205).
- **No password recovery by email.** The server only sends emails for backup alerts: the machine's administrator uses `trameo reset-password`, or gives a temporary password from the application.
- **Limited presence.** A presence (awareness) message larger than 64 KiB closes the connection; beyond 120 messages in a row, then 30 per second per connection, the next ones are ignored instead of being relayed (#206).
- **Pending subscriptions.** A page never attached to a tree (faulty client) stays pending until disconnection, within a limit of 256 per connection.
- **Attributes added by a newer version of a block.** A known block with an unknown attribute (newer module on another device) loses that attribute if that very block is edited. Unknown blocks, on the other hand, are kept entirely. The migrations planned through `version` will handle this case.
- **Trust in modules.** A module runs with Trameo's privileges, in the browser as on the server. Hot installation (phase 3) will need a trust model.
- **Bundle size.** The full editor brings the JavaScript to about 1 MB (320 KB gzip). Loading will have to be split (editor and modules on demand) before the native clients.
- **Documents of deleted pages.** Permanent deletion removes the page from the tree, but not the rows of its document in `doc_updates`. A worker job will have to purge the documents absent from the projection, after a grace period.
- **Demo pages from step 3.** The `bienvenue` and `notes` documents stay in the database, but no page of the tree points to them, and sync now refuses them.
- **Unsubscribing.** The protocol has no message yet to unsubscribe from a document: the server only frees a room on disconnection. A client that opens many pages therefore keeps its subscriptions until the end of its connection.

- **Python 3.15.** The tested dependencies work under 3.15.2 (section 4.5). Packages added later still need to be checked.
- **TypeScript 7.** The native compiler is only used for type checking. It no longer exposes the compiler's JavaScript API (`ts.factory`…), which breaks the tools that depend on it. This is the case of `openapi-typescript`: the `.pnpmfile.cjs` hook gives it TypeScript 5.9 as a direct dependency, while the project is still checked with TypeScript 7. Any new tool of this kind is added to the `NEEDS_TS5` list in that file.
- **Size of Yjs documents.** Compaction and snapshots need to be measured on pages of more than 10,000 blocks before phase 2.
- **Databases (phase 2).** The model is set by ADR 0007: one Yjs document per database (schema, views, values), the rows being pages. A very large database would make a large document: it will need to be measured, and split into slices of rows if needed.
- **Files served by the application's domain.** They are isolated by `Content-Security-Policy: sandbox` and `nosniff`, except PDF, which the browser's viewer cannot open isolated (ADR 0008). A separate domain for files would be safer, at the cost of a second domain name to configure.
- **Uploaded file whose page never arrives** (device lost before syncing the page): deleted after the grace period. Conversely, files referenced by a past version of a page stay as long as the page exists ([ADR 0035](../specs/adr/0035-page-history.md)).
- **Devices on schema 1.** A version older than step 7 sees a folder as a page; opening it would create an empty content document for it, with no other effect.
- **Sync without a server on the local network.** It stays compatible with this model (direct exchange of Yjs updates), but it is not planned before phase 3.
