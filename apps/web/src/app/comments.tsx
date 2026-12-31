/**
 * Comments of a page (ADR 0031): the comments document, the host given to the editor
 * (highlighted passages, "Comment" on a selection) and the panel that lists the threads.
 */
import {
  anchorRange,
  CommentComposer,
  type CommentHost,
  type Editor,
  type JSONContent,
  type PassageAnchor,
  type PeopleHost,
  safeLinkHref,
} from "@trameo/editor";
import { currentFormats, dateTimeFormat, relativeTimeFormat, useFormats } from "@trameo/i18n";
import { deleteLocalDocuments } from "@trameo/sync/indexeddb";
import { cn, Menu, MenuContent, MenuItem, MenuTrigger } from "@trameo/ui";
import {
  addReply,
  addThread,
  type CommentBody,
  type CommentNode,
  type CommentRecord,
  commentsDocId,
  deleteComment,
  deleteThread,
  editComment,
  readThreads,
  setResolved,
  type ThreadRecord,
} from "@trameo/workspace";
import {
  Check,
  MessageSquare,
  MoreHorizontal,
  Pencil,
  RotateCcw,
  Trash2,
  TriangleAlert,
  X,
} from "lucide-react";
import {
  type ReactNode,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import type * as Y from "yjs";
import { RowBoundary } from "./boundaries.tsx";
import { t } from "./i18n.ts";
import { type Members, useMembers } from "./people.ts";
import { useUser } from "./session.tsx";
import { type DocumentState, useDocument } from "./sync.ts";

const NO_THREADS: readonly ThreadRecord[] = [];

/** Threads of a comments document, read again on every change. */
function useThreads(doc: Y.Doc | null): readonly ThreadRecord[] {
  const store = useMemo(() => {
    let snapshot = doc ? readThreads(doc) : NO_THREADS;
    return {
      subscribe(onChange: () => void) {
        if (!doc) return () => {};
        const refresh = () => {
          snapshot = readThreads(doc);
          onChange();
        };
        doc.on("update", refresh);
        refresh();
        return () => doc.off("update", refresh);
      },
      get: () => snapshot,
    };
  }, [doc]);
  return useSyncExternalStore(store.subscribe, store.get);
}

/**
 * What is typed in the comments and not sent yet (#1221), kept while the app is open: a
 * composer goes away when another thread is opened, or with the panel.
 */
const unsent = new Map<string, JSONContent>();

/** The props of a composer whose text is found again under `key`. */
function keptAs(...key: string[]) {
  const name = key.join(":");
  return {
    unsent: unsent.get(name) ?? null,
    onUnsent(body: JSONContent | null) {
      if (body) unsent.set(name, body);
      else unsent.delete(name);
    },
  };
}

interface PageComments {
  pageId: string | null;
  state: DocumentState;
  doc: Y.Doc | null;
  threads: readonly ThreadRecord[];
  /** Drops this device's copy, after the server refused changes made here. */
  discard(): Promise<void>;
}

/** The comments document of a page, open while the component is mounted. */
export function usePageComments(pageId: string | null): PageComments {
  const user = useUser();
  const [resetting, setResetting] = useState(false);
  const docId = pageId && !resetting ? commentsDocId(pageId) : null;
  const state = useDocument(docId);
  const doc = state.document && state.loaded ? state.document.doc : null;
  const threads = useThreads(doc);
  const discard = useCallback(async () => {
    if (!pageId) return;
    setResetting(true);
    // Let the document close before its local copy is erased.
    await new Promise((resolve) => window.setTimeout(resolve, 50));
    await deleteLocalDocuments(user.id, [commentsDocId(pageId)]);
    setResetting(false);
  }, [pageId, user.id]);
  return { pageId, state, doc, threads, discard };
}

export interface CommentUi {
  /** Thread shown in the panel, highlighted in the page. */
  active: string | null;
  /** Passage of a thread being written. */
  draft: PassageAnchor | null;
}

/**
 * The host given to the editor. It stays the same object for a page (a new host would
 * create the editor again); what it reads is kept in refs.
 */
export function useCommentHost(
  threads: readonly ThreadRecord[],
  ui: CommentUi,
  canComment: boolean,
  actions: { start(anchor: PassageAnchor): void; open(threadId: string): void },
): CommentHost {
  const latest = useRef({ threads, ui, canComment, actions });
  latest.current = { threads, ui, canComment, actions };
  const listeners = useRef(new Set<() => void>());
  // biome-ignore lint/correctness/useExhaustiveDependencies: the editor draws again on each change.
  useEffect(() => {
    for (const listener of listeners.current) listener();
  }, [threads, ui.active, ui.draft, canComment]);
  return useMemo<CommentHost>(
    () => ({
      threads: () =>
        latest.current.threads
          .filter((thread) => thread.anchor && thread.resolvedAt === null)
          .map((thread) => ({
            id: thread.id,
            start: thread.anchor?.start,
            end: thread.anchor?.end,
          })),
      active: () => latest.current.ui.active,
      draft: () => latest.current.ui.draft,
      canComment: () => latest.current.canComment,
      subscribe(listener) {
        listeners.current.add(listener);
        return () => listeners.current.delete(listener);
      },
      start: (anchor) => latest.current.actions.start(anchor),
      open: (threadId) => latest.current.actions.open(threadId),
    }),
    [],
  );
}

/** Number of open threads, for the header button. */
export function openThreadCount(threads: readonly ThreadRecord[]): number {
  return threads.filter((thread) => thread.resolvedAt === null).length;
}

/** Scrolls the page to a thread's passage, if it still exists. */
export function revealThread(editor: Editor | null, thread: ThreadRecord | undefined): void {
  if (!editor || editor.isDestroyed || !thread?.anchor) return;
  const range = anchorRange(editor.state, thread.anchor);
  if (!range) return;
  const { node } = editor.view.domAtPos(range.from);
  const element = node instanceof Element ? node : node.parentElement;
  element?.scrollIntoView({ block: "center", behavior: "smooth" });
}

// --- Display ------------------------------------------------------------------

/** "just now", "5 minutes ago", "2 hours ago", then the date and time. */
export function formatWhen(ms: number, now: number): string {
  const formats = currentFormats();
  const minutes = Math.round((now - ms) / 60_000);
  if (minutes < 1) return t("just now");
  if (minutes < 60) return relativeTimeFormat(formats).format(-minutes, "minute");
  if (minutes < 24 * 60)
    return relativeTimeFormat(formats).format(-Math.round(minutes / 60), "hour");
  return dateTimeFormat(formats, { dateStyle: "medium", timeStyle: "short" }).format(ms);
}

function Inline({ node, members }: { node: CommentNode; members: Members }): ReactNode {
  if (node.type === "hardBreak") return <br />;
  if (node.type === "mention") {
    const id = typeof node.attrs?.userId === "string" ? node.attrs.userId : "";
    const label = typeof node.attrs?.label === "string" ? node.attrs.label : "";
    const name = members.people.find((p) => p.id === id)?.name ?? label;
    return <span className="font-medium text-accent">@{name}</span>;
  }
  if (node.type !== "text" || !node.text) return null;
  let out: ReactNode = node.text;
  for (const mark of node.marks ?? []) {
    if (mark.type === "bold") out = <strong>{out}</strong>;
    else if (mark.type === "italic") out = <em>{out}</em>;
    else if (mark.type === "strike") out = <s>{out}</s>;
    else if (mark.type === "code") out = <code className="font-mono text-[12px]">{out}</code>;
    else if (mark.type === "link" && typeof mark.attrs?.href === "string") {
      // Web, mail and phone addresses only, as in pages (#210).
      const href = safeLinkHref(mark.attrs.href);
      out = href ? (
        <a href={href} target="_blank" rel="noopener noreferrer" className="text-accent underline">
          {out}
        </a>
      ) : (
        out
      );
    }
  }
  return out;
}

function CommentBodyView({ body, members }: { body: CommentBody; members: Members }) {
  return (
    <div className="flex flex-col gap-1 text-[13px] leading-relaxed break-words whitespace-pre-wrap">
      {(body.content ?? []).map((block, i) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: paragraphs have no id.
        <p key={i} className="min-h-[1em]">
          {(block.content ?? []).map((node, j) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: inline nodes have no id.
            <Inline key={j} node={node} members={members} />
          ))}
        </p>
      ))}
    </div>
  );
}

// --- Panel --------------------------------------------------------------------

type ThreadFilter = "open" | "resolved";

interface CommentsPanelProps {
  comments: PageComments;
  editor: Editor | null;
  people: PeopleHost | null;
  canComment: boolean;
  canManage: boolean;
  ui: CommentUi;
  onActive(threadId: string | null): void;
  onDraft(anchor: PassageAnchor | null): void;
  onClose(): void;
}

/** Re-renders when the page changes: a passage may be deleted, or move. */
function useEditorVersion(editor: Editor | null): number {
  const [version, setVersion] = useState(0);
  useEffect(() => {
    if (!editor) return;
    let frame = 0;
    const bump = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => setVersion((v) => v + 1));
    };
    editor.on("update", bump);
    return () => {
      cancelAnimationFrame(frame);
      editor.off("update", bump);
    };
  }, [editor]);
  return version;
}

interface Placed {
  thread: ThreadRecord;
  /** Position in the page; null for a page comment. */
  position: number | null;
  orphaned: boolean;
}

export function CommentsPanel({
  comments,
  editor,
  people,
  canComment,
  canManage,
  ui,
  onActive,
  onDraft,
  onClose,
}: CommentsPanelProps) {
  const user = useUser();
  const members = useMembers();
  useFormats();
  const [filter, setFilter] = useState<ThreadFilter>("open");
  const version = useEditorVersion(editor);
  const { doc, threads, state } = comments;
  const page = comments.pageId ?? "";

  // biome-ignore lint/correctness/useExhaustiveDependencies: `version` follows the page's changes.
  const placed = useMemo<Placed[]>(() => {
    const out = threads.map((thread) => {
      if (!thread.anchor) return { thread, position: null, orphaned: false };
      const range = editor && !editor.isDestroyed ? anchorRange(editor.state, thread.anchor) : null;
      return { thread, position: range?.from ?? null, orphaned: editor !== null && range === null };
    });
    const rank = (p: Placed) => (p.thread.anchor === null ? 0 : p.orphaned ? 2 : 1);
    return out.sort(
      (a, b) =>
        rank(a) - rank(b) ||
        (a.position ?? 0) - (b.position ?? 0) ||
        a.thread.createdAt - b.thread.createdAt,
    );
  }, [threads, editor, version]);

  // A thread opened from the page or a notification shows under its tab (once: resolving
  // the open thread does not switch tabs).
  const activeThread = threads.find((thread) => thread.id === ui.active);
  const shownActive = useRef<string | null>(null);
  useEffect(() => {
    if (!activeThread || shownActive.current === activeThread.id) return;
    shownActive.current = activeThread.id;
    setFilter(activeThread.resolvedAt === null ? "open" : "resolved");
  }, [activeThread]);

  const shown = placed.filter((p) =>
    filter === "open" ? p.thread.resolvedAt === null : p.thread.resolvedAt !== null,
  );
  const resolvedCount = threads.length - openThreadCount(threads);
  const refused = state.denied === "write" && canComment;
  const writable = canComment && doc !== null && !refused;

  const submitDraft = (body: JSONContent) => {
    if (!doc || !ui.draft) return;
    const id = addThread(doc, user.id, body as CommentBody, ui.draft);
    onDraft(null);
    onActive(id);
  };

  return (
    <aside
      aria-label={t("Comments")}
      className="flex w-80 shrink-0 flex-col border-l border-border bg-bg-subtle print:hidden"
    >
      <div className="flex h-11 shrink-0 items-center gap-2 border-b border-border px-3">
        <MessageSquare className="size-4 text-fg-muted" aria-hidden />
        <h2 className="text-[13px] font-medium">{t("Comments")}</h2>
        <div
          role="radiogroup"
          aria-label={t("Show")}
          className="ml-auto flex rounded-md bg-bg-hover p-0.5 text-[12px]"
        >
          {(["open", "resolved"] as const).map((value) => (
            // biome-ignore lint/a11y/useSemanticElements: a two-state toggle styled as tabs.
            <button
              key={value}
              type="button"
              role="radio"
              aria-checked={filter === value}
              onClick={() => setFilter(value)}
              className={cn(
                "rounded px-2 py-0.5",
                filter === value ? "bg-bg font-medium text-fg shadow-sm" : "text-fg-muted",
              )}
            >
              {value === "open"
                ? t("Open", { context: "threads" })
                : resolvedCount
                  ? t("Resolved ({{count}})", { count: resolvedCount })
                  : t("Resolved")}
            </button>
          ))}
        </div>
        <button
          type="button"
          aria-label={t("Close the comments")}
          title={t("Close the comments")}
          onClick={onClose}
          className="rounded p-1 text-fg-muted hover:bg-bg-hover hover:text-fg"
        >
          <X className="size-4" />
        </button>
      </div>
      <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto p-3">
        {refused && (
          <div
            role="alert"
            className="flex flex-col gap-2 rounded-md border border-warning/40 bg-bg p-2 text-[12px] text-fg-muted"
          >
            <p className="flex gap-1.5">
              <TriangleAlert className="size-4 shrink-0 text-warning" aria-hidden />
              {t("Comment changes made on this device were refused, because your role changed.")}
            </p>
            <button
              type="button"
              className="self-end rounded-md px-2 py-1 font-medium text-accent hover:bg-bg-hover"
              onClick={() => void comments.discard()}
            >
              {t("Discard them")}
            </button>
          </div>
        )}
        {state.denied === "read" && (
          <p className="text-[13px] text-fg-muted">
            {t("You do not have access to the comments of this page.")}
          </p>
        )}
        {writable && ui.draft && (
          <div className="flex flex-col gap-2 rounded-lg border border-accent/50 bg-bg p-2">
            <Quote text={ui.draft.quote} />
            <CommentComposer
              {...keptAs(user.id, page, "passage")}
              people={people}
              autofocus
              placeholder={t("Comment on this passage…")}
              submitLabel={t("Comment")}
              onSubmit={submitDraft}
              onCancel={() => onDraft(null)}
            />
          </div>
        )}
        {writable && filter === "open" && !ui.draft && (
          <CommentComposer
            {...keptAs(user.id, page, "page")}
            people={people}
            placeholder={t("Comment on the page…")}
            submitLabel={t("Comment")}
            onSubmit={(body) => {
              if (doc) onActive(addThread(doc, user.id, body as CommentBody));
            }}
          />
        )}
        {state.document && !state.loaded ? (
          <p className="text-[13px] text-fg-faint">{t("Loading…")}</p>
        ) : shown.length === 0 && !ui.draft ? (
          <p className="px-1 text-[13px] text-fg-faint">
            {filter === "open"
              ? canComment
                ? t("No comments yet. Select some text to comment on it.")
                : t("No comments yet.")
              : t("No resolved comments.")}
          </p>
        ) : (
          shown.map(({ thread, orphaned }) => (
            <RowBoundary key={thread.id} resetKey={thread}>
              <ThreadCard
                thread={thread}
                orphaned={orphaned}
                active={thread.id === ui.active}
                doc={writable ? doc : null}
                userId={user.id}
                canManage={canManage}
                members={members}
                people={people}
                onSelect={() => {
                  onActive(thread.id);
                  revealThread(editor, thread);
                }}
              />
            </RowBoundary>
          ))
        )}
      </div>
    </aside>
  );
}

function Quote({ text, orphaned = false }: { text: string; orphaned?: boolean }) {
  return (
    <div className="flex flex-col gap-0.5">
      {orphaned && (
        <span className="text-[11px] font-medium text-warning">
          {t("The commented passage was deleted")}
        </span>
      )}
      <blockquote
        className={cn(
          "line-clamp-3 border-l-2 pl-2 text-[12px] text-fg-muted italic",
          orphaned ? "border-fg-faint line-through decoration-fg-faint/60" : "border-[#cb912f]",
        )}
      >
        {text || t("Passage")}
      </blockquote>
    </div>
  );
}

function ThreadCard({
  thread,
  orphaned,
  active,
  doc,
  userId,
  canManage,
  members,
  people,
  onSelect,
}: {
  thread: ThreadRecord;
  orphaned: boolean;
  active: boolean;
  /** The comments document when the reader may comment, else null. */
  doc: Y.Doc | null;
  userId: string;
  canManage: boolean;
  members: Members;
  people: PeopleHost | null;
  onSelect(): void;
}) {
  const [editing, setEditing] = useState<string | null>(null);
  const resolved = thread.resolvedAt !== null;
  const card = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (active) card.current?.scrollIntoView({ block: "nearest" });
  }, [active]);
  return (
    // biome-ignore lint/a11y/useKeyWithClickEvents lint/a11y/noStaticElementInteractions: the card's buttons are reachable with the keyboard; a click anywhere also selects it.
    <div
      ref={card}
      data-thread={thread.id}
      onClick={() => !active && onSelect()}
      className={cn(
        "flex flex-col gap-2 rounded-lg border bg-bg p-2.5 transition-colors",
        active
          ? "border-accent/60 shadow-sm"
          : "cursor-pointer border-border hover:border-border-strong",
      )}
    >
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          {thread.anchor ? (
            <Quote text={thread.anchor.quote} orphaned={orphaned} />
          ) : (
            <span className="text-[11px] font-medium text-fg-faint uppercase">
              {t("On the page")}
            </span>
          )}
        </div>
        {doc && (
          <button
            type="button"
            className="rounded p-1 text-fg-muted hover:bg-bg-hover hover:text-fg"
            aria-label={resolved ? t("Reopen") : t("Resolve")}
            title={resolved ? t("Reopen") : t("Resolve")}
            onClick={(event) => {
              event.stopPropagation();
              setResolved(doc, thread.id, resolved ? null : userId);
            }}
          >
            {resolved ? <RotateCcw className="size-4" /> : <Check className="size-4" />}
          </button>
        )}
        {doc && canManage && (
          <Menu>
            <MenuTrigger asChild>
              <button
                type="button"
                className="rounded p-1 text-fg-muted hover:bg-bg-hover hover:text-fg"
                aria-label={t("Thread actions")}
                onClick={(event) => event.stopPropagation()}
              >
                <MoreHorizontal className="size-4" />
              </button>
            </MenuTrigger>
            <MenuContent align="end">
              <MenuItem icon={Trash2} danger onSelect={() => deleteThread(doc, thread)}>
                {t("Delete the thread")}
              </MenuItem>
            </MenuContent>
          </Menu>
        )}
      </div>
      {resolved && (
        <p className="text-[11px] text-fg-faint">
          {t("Resolved by {{name}}", { name: members.name(thread.resolvedBy ?? "") })}
        </p>
      )}
      {thread.comments.map((comment) =>
        editing === comment.id && doc ? (
          <CommentComposer
            key={comment.id}
            {...keptAs(userId, "edit", comment.id)}
            people={people}
            autofocus
            initial={comment.body as JSONContent}
            placeholder={t("Edit the comment…")}
            submitLabel={t("Save")}
            onSubmit={(body) => {
              editComment(doc, comment, body as CommentBody);
              setEditing(null);
            }}
            onCancel={() => setEditing(null)}
          />
        ) : (
          <RowBoundary key={comment.id} resetKey={comment}>
            <CommentItem
              comment={comment}
              members={members}
              mayEdit={doc !== null && comment.author === userId}
              mayDelete={doc !== null && (comment.author === userId || canManage)}
              onEdit={() => setEditing(comment.id)}
              onDelete={() => doc && deleteComment(doc, comment)}
            />
          </RowBoundary>
        ),
      )}
      {active && doc && !resolved && (
        <CommentComposer
          {...keptAs(userId, "reply", thread.id)}
          people={people}
          placeholder={t("Reply…")}
          submitLabel={t("Reply")}
          onSubmit={(body) => addReply(doc, thread.id, userId, body as CommentBody)}
        />
      )}
    </div>
  );
}

function CommentItem({
  comment,
  members,
  mayEdit,
  mayDelete,
  onEdit,
  onDelete,
}: {
  comment: CommentRecord;
  members: Members;
  mayEdit: boolean;
  mayDelete: boolean;
  onEdit(): void;
  onDelete(): void;
}) {
  const now = Date.now();
  return (
    <div className="group flex flex-col gap-0.5">
      <div className="flex items-center gap-1.5 text-[12px]">
        <span className="truncate font-medium">{members.name(comment.author)}</span>
        <span
          className="shrink-0 text-fg-faint"
          title={dateTimeFormat(currentFormats(), { dateStyle: "full", timeStyle: "short" }).format(
            comment.createdAt,
          )}
        >
          {formatWhen(comment.createdAt, now)}
        </span>
        {comment.editedAt !== null && (
          <span className="shrink-0 text-fg-faint">{t("(edited)")}</span>
        )}
        {(mayEdit || mayDelete) && (
          <Menu>
            <MenuTrigger asChild>
              <button
                type="button"
                className="ml-auto rounded p-0.5 text-fg-faint opacity-0 group-hover:opacity-100 hover:bg-bg-hover hover:text-fg focus-visible:opacity-100 data-[state=open]:opacity-100"
                aria-label={t("Comment actions")}
                onClick={(event) => event.stopPropagation()}
              >
                <MoreHorizontal className="size-3.5" />
              </button>
            </MenuTrigger>
            <MenuContent align="end">
              {mayEdit && (
                <MenuItem icon={Pencil} onSelect={onEdit}>
                  {t("Edit")}
                </MenuItem>
              )}
              {mayDelete && (
                <MenuItem icon={Trash2} danger onSelect={onDelete}>
                  {t("Delete")}
                </MenuItem>
              )}
            </MenuContent>
          </Menu>
        )}
      </div>
      <CommentBodyView body={comment.body} members={members} />
    </div>
  );
}
