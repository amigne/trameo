/**
 * Comments of a page (ADR 0031): a Yjs document of their own, `comments-<page id>`.
 *
 * ```
 * threads: Y.Map<threadId, {createdAt, createdBy, anchor?, resolvedAt?, resolvedBy?}>
 * comments: Y.Map<commentId, {thread, author, createdAt, editedAt?, body}>
 * ```
 *
 * Values are plain objects, replaced whole. The server refuses an update that writes for
 * another account, changes someone else's comment or removes it (owners excepted): the
 * functions here never make one. Same reading rules as `trameo.comments.document`.
 */
import { uuidv4 } from "lib0/random";
import type * as Y from "yjs";

export const COMMENTS_PREFIX = "comments-";
export const MAX_QUOTE = 500;

/** Id of the comments document of a page. */
export function commentsDocId(pageId: string): string {
  return `${COMMENTS_PREFIX}${pageId}`;
}

export function isCommentsDocId(docId: string): boolean {
  return docId.startsWith(COMMENTS_PREFIX);
}

/** ProseMirror JSON of a comment: doc > paragraph > text, hardBreak, mention. */
export interface CommentBody {
  readonly type: "doc";
  readonly content?: readonly CommentNode[];
}

export interface CommentNode {
  readonly type: string;
  readonly text?: string;
  readonly attrs?: Readonly<Record<string, unknown>>;
  readonly marks?: readonly { readonly type: string; readonly attrs?: Record<string, unknown> }[];
  readonly content?: readonly CommentNode[];
}

/** A passage: Yjs relative positions (JSON) in the page's `content` fragment. */
export interface CommentAnchor {
  readonly start: unknown;
  readonly end: unknown;
  readonly quote: string;
}

export interface CommentRecord {
  readonly id: string;
  readonly thread: string;
  readonly author: string;
  readonly createdAt: number;
  readonly editedAt: number | null;
  readonly body: CommentBody;
}

export interface ThreadRecord {
  readonly id: string;
  readonly createdAt: number;
  readonly createdBy: string;
  /** Null: a comment on the whole page. */
  readonly anchor: CommentAnchor | null;
  readonly resolvedAt: number | null;
  readonly resolvedBy: string | null;
  /** Oldest first; never empty. */
  readonly comments: readonly CommentRecord[];
}

type Entries = Y.Map<unknown>;

export function threadsOf(doc: Y.Doc): Entries {
  return doc.getMap("threads");
}

export function commentsOf(doc: Y.Doc): Entries {
  return doc.getMap("comments");
}

function record(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

function text(value: unknown): string | null {
  return typeof value === "string" && value !== "" ? value : null;
}

function num(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function readAnchor(value: unknown): CommentAnchor | null {
  const raw = record(value);
  if (!raw) return null;
  return {
    start: raw.start ?? null,
    end: raw.end ?? null,
    quote: typeof raw.quote === "string" ? raw.quote.slice(0, MAX_QUOTE) : "",
  };
}

function readComment(id: string, value: unknown): CommentRecord | null {
  const raw = record(value);
  if (!raw) return null;
  const thread = text(raw.thread);
  const author = text(raw.author);
  const createdAt = num(raw.createdAt);
  const body = record(raw.body);
  if (!thread || !author || createdAt === null || !body) return null;
  return {
    id,
    thread,
    author,
    createdAt,
    editedAt: num(raw.editedAt),
    body: body as unknown as CommentBody,
  };
}

const byDate = <T extends { createdAt: number; id: string }>(a: T, b: T) =>
  a.createdAt - b.createdAt || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0);

/** The threads that still have comments, oldest first; malformed entries ignored. */
export function readThreads(doc: Y.Doc): ThreadRecord[] {
  const byThread = new Map<string, CommentRecord[]>();
  for (const [id, value] of commentsOf(doc).entries()) {
    const comment = readComment(id, value);
    if (!comment) continue;
    const list = byThread.get(comment.thread);
    if (list) list.push(comment);
    else byThread.set(comment.thread, [comment]);
  }
  const threads: ThreadRecord[] = [];
  for (const [id, value] of threadsOf(doc).entries()) {
    const comments = byThread.get(id);
    const raw = record(value);
    if (!comments || !raw) continue;
    const createdBy = text(raw.createdBy);
    const createdAt = num(raw.createdAt);
    if (!createdBy || createdAt === null) continue;
    const resolvedAt = num(raw.resolvedAt);
    threads.push({
      id,
      createdAt,
      createdBy,
      anchor: readAnchor(raw.anchor),
      resolvedAt,
      resolvedBy: resolvedAt === null ? null : text(raw.resolvedBy),
      comments: comments.sort(byDate),
    });
  }
  return threads.sort(byDate);
}

/** Accounts named by the mentions of a body. */
export function mentionedIn(body: CommentBody): string[] {
  const found = new Set<string>();
  const walk = (node: CommentNode) => {
    if (node.type === "mention") {
      const id = text(node.attrs?.userId);
      if (id) found.add(id);
    }
    for (const child of node.content ?? []) walk(child);
  };
  for (const node of body.content ?? []) walk(node);
  return [...found];
}

/** Plain text of a body, one line per paragraph; a mention gives `@name`. */
export function commentText(body: CommentBody): string {
  return (body.content ?? [])
    .map((block) =>
      (block.content ?? [])
        .map((node) =>
          node.type === "text"
            ? (node.text ?? "")
            : node.type === "hardBreak"
              ? "\n"
              : node.type === "mention"
                ? `@${text(node.attrs?.label) ?? "?"}`
                : "",
        )
        .join(""),
    )
    .join("\n")
    .trim();
}

/** True if the body says nothing (no text, no mention). */
export function isEmptyBody(body: CommentBody): boolean {
  return commentText(body) === "" && mentionedIn(body).length === 0;
}

/** Plain copy: Yjs keeps values as given, and a frozen or proxied object may not clone. */
function plain<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

/** Opens a thread with its first comment. Returns the thread id. */
export function addThread(
  doc: Y.Doc,
  author: string,
  body: CommentBody,
  anchor: CommentAnchor | null = null,
  now = Date.now(),
): string {
  const threadId = uuidv4();
  doc.transact(() => {
    threadsOf(doc).set(threadId, {
      createdAt: now,
      createdBy: author,
      ...(anchor ? { anchor: plain({ ...anchor, quote: anchor.quote.slice(0, MAX_QUOTE) }) } : {}),
    });
    commentsOf(doc).set(uuidv4(), {
      thread: threadId,
      author,
      createdAt: now,
      body: plain(body),
    });
  });
  return threadId;
}

/** Adds a reply to a thread. Returns the comment id. */
export function addReply(
  doc: Y.Doc,
  threadId: string,
  author: string,
  body: CommentBody,
  now = Date.now(),
): string {
  const id = uuidv4();
  commentsOf(doc).set(id, { thread: threadId, author, createdAt: now, body: plain(body) });
  return id;
}

/** Changes the body of one's own comment. */
export function editComment(
  doc: Y.Doc,
  comment: CommentRecord,
  body: CommentBody,
  now = Date.now(),
) {
  commentsOf(doc).set(comment.id, {
    thread: comment.thread,
    author: comment.author,
    createdAt: comment.createdAt,
    editedAt: now,
    body: plain(body),
  });
}

/** Removes a comment, and its thread when it was the last one. */
export function deleteComment(doc: Y.Doc, comment: CommentRecord): void {
  const others = readThreads(doc)
    .find((t) => t.id === comment.thread)
    ?.comments.some((c) => c.id !== comment.id);
  doc.transact(() => {
    commentsOf(doc).delete(comment.id);
    if (!others) threadsOf(doc).delete(comment.thread);
  });
}

/** Removes a thread and all its comments (owners only: the server checks it). */
export function deleteThread(doc: Y.Doc, thread: ThreadRecord): void {
  doc.transact(() => {
    for (const comment of thread.comments) commentsOf(doc).delete(comment.id);
    threadsOf(doc).delete(thread.id);
  });
}

/** Resolves (`by` given) or reopens a thread. */
export function setResolved(doc: Y.Doc, threadId: string, by: string | null, now = Date.now()) {
  const raw = record(threadsOf(doc).get(threadId));
  if (!raw) return;
  const { resolvedAt: _at, resolvedBy: _by, ...rest } = raw;
  threadsOf(doc).set(threadId, plain(by ? { ...rest, resolvedAt: now, resolvedBy: by } : rest));
}

/** A body of plain text: one paragraph per line (tests, imports). */
export function bodyFromText(value: string): CommentBody {
  return {
    type: "doc",
    content: value
      .trim()
      .split("\n")
      .map((line) =>
        line
          ? { type: "paragraph", content: [{ type: "text", text: line }] }
          : { type: "paragraph" },
      ),
  };
}
