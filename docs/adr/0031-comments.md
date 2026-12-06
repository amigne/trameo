# ADR 0031 — Comments

- **Status**: accepted (first version: page and passage threads, replies, edit and delete, resolve and reopen, mentions, in-app notifications, comments panel, REST API)
- **Date**: 2026-12-06
- Implements [amigne/trameo#57](https://github.com/amigne/trameo/issues/57).

## Context

Members could not discuss a page without editing it. The `commenter` role (`read` + `comment`, ADR 0006) existed but had nothing to act on. Comments must work offline like the rest (ADR 0001), and a thread on a passage must keep pointing at it while the page is edited, by others too.

## Decision

### Storage: one comments document per page

- **The comments of a page are a Yjs document of their own**, id `comments-<page id>`, synced on the same connection as the page and kept in IndexedDB: comments written offline are sent on reconnecting, like any edit.
- Not in the page document: writing there needs the `write` right, and a commenter only has `comment`. A separate document is authorized on its own (below).
- Not a server table: it would need the network to comment, and a second sync mechanism.

```
threads: Y.Map<threadId, object>
  createdAt   number         creation date (ms)
  createdBy   string         account that opened the thread
  anchor      object         absent: a comment on the whole page
    start     object         Y.RelativePosition (JSON) in the page's `content` fragment
    end       object         idem, end of the passage
    quote     string         the commented text when the thread was opened (500 characters at most)
  resolvedAt  number         absent: open
  resolvedBy  string         account that resolved it
comments: Y.Map<commentId, object>
  thread      string         its thread
  author      string         account that wrote it
  createdAt   number
  editedAt    number         absent: never edited
  body        object         ProseMirror JSON: doc > paragraph > text (bold, italic, strike, code, link), hardBreak, mention
```

- **Flat maps of plain values**: a comment is replaced whole when its author edits it; nobody else writes it, so there is nothing to merge. A thread is replaced whole when it is resolved or reopened (last write wins).
- Ids are UUIDs made by the client. A thread is shown while it has comments; the first comment shown is the oldest one left.

### Anchors

- A passage thread keeps **two Yjs relative positions** into the page's `content` fragment (made with `absolutePositionToRelativePosition` of `y-tiptap`). They follow concurrent edits, made here or elsewhere, without writing to the page.
- A block is commented like a passage: the positions around the selected block (block handle).
- The editor draws the open threads as **decorations** (no mark is written in the page): a highlight on the text, an outline on a whole block. Clicking it opens the thread in the panel.
- A thread whose passage is deleted (both positions resolve to the same place, or nowhere) is **orphaned**: it stays in the panel, under its quote, and can still be answered and resolved.
- The `comment` marks kept by the import of other tools (`packages/editor/src/preserve.ts`) are not turned into threads: their text was not imported. They keep their place in the page.

### Rights

- The comments document is authorized from its page: `read` to subscribe, `comment` to write (owners, editors, commenters). A page still pending (created offline) leaves its comments pending too.
- **The server checks each update** before applying it: it applies it to a copy, compares the two maps before and after, and refuses the whole update if:
  - another top-level type is written;
  - a new thread or comment does not carry the writer as `createdBy` / `author`, or a comment names a thread that does not exist;
  - a comment's author, thread or creation date changes, or someone else than its author changes its body;
  - a thread's creator, creation date or anchor changes, or `resolvedBy` is not the writer;
  - a comment is removed by someone else than its author, unless the writer may `manage` the workspace (owners);
  - a thread is removed while it still has comments, unless the writer may `manage`.
- A refused update is not stored nor forwarded, and the connection is told that it may not write this document (the client offers to drop the changes refused on this device). The interface never makes such an update: it only happens to a device whose role changed while it was offline, or to a forged client.
- Viewers read the comments; nobody can comment a page they cannot read.

### Notifications

- **Server tables**, filled by a projection of the comments documents (`comments` module), two seconds after the last change of one:
  - `comment_index`: each comment (id, page, thread, author, mentioned accounts, plain text, creation date); the comparison with the document gives what is new.
  - `notifications`: (account, kind, page, thread, comment, author of the comment, date, read date), unique per account and comment.
- **Kinds**: `mention` (someone named you in a comment, also when an edit adds you) and `reply` (a new comment in a thread you opened or wrote in). Never for one's own comments, never for someone who cannot read the page, never for a comment created more than seven days before it is first projected (an index rebuilt from old documents notifies nobody).
- A removed comment removes its notifications. A notification of a page the account can no longer read is not listed.
- **Delivery**: an in-app list (bell in the sidebar, with the unread count), read with `GET /api/v1/notifications` and marked read with `POST /api/v1/notifications/read`. It needs the network. E-mail is left for later.

### API

- `GET /api/v1/pages/{id}/comments`: the threads of a page and their comments (`read`).
- `POST /api/v1/pages/{id}/comments`: a new page thread, or a reply with `thread_id` (`comment`). The body is plain `text` or ProseMirror JSON (`body`).
- `PATCH` / `DELETE /api/v1/pages/{id}/comments/{commentId}`: edit one's own comment; delete one's own (or any, for owners).
- `PATCH /api/v1/pages/{id}/comments/threads/{threadId}`: resolve or reopen (`comment`).
- Writes go through the sync hub, like the databases API (ADR 0023): open clients see them at once, and the projection notifies the same way. The API does not open passage threads: their anchors are positions of the editor.

### Search, export, backups

- Comments are not searched nor exported (Markdown, zip, mirror) in this version.
- The comments documents are documents like the others: saved, restored and checked with them (ADR 0012, 0019). The tables of the projection are not authoritative.

## Consequences

- One more document per commented page, opened with the page; a page never commented costs nothing on the server.
- Each update of a comments document costs the server a copy of that (small) document.
- The `commenter` role is offered again when adding or inviting a member.

## Rejected options

- **Comments inside the page document**: commenters would need the `write` right on the page, and the server would have to check that an update only touches the comments.
- **Comments as marks in the page** (like Notion's export): a mark splits on every edit and is lost when its text is retyped; and writing it needs the `write` right.
- **A REST store with an outbox on the client**: a second offline mechanism next to Yjs, with its own conflicts.
