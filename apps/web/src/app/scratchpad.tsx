/**
 * Scratchpad (#413): temporary notes of the personal workspace, reached from the sidebar
 * whichever workspace is open. Each note has a reminder day; past it, its owner is told
 * every day until the note is deleted, moved (filed) or postponed.
 */
import { Button, Dialog } from "@trameo/ui";
import {
  addDays,
  createScratchpadNote,
  latestReminder,
  MAX_SCRATCHPAD_DAYS,
  type PageRecord,
  postponeNote,
  scratchpadDays,
  today,
} from "@trameo/workspace";
import { CalendarClock, FolderInput, NotebookPen, Plus, Trash2 } from "lucide-react";
import { useCallback, useEffect, useId, useRef, useState, useSyncExternalStore } from "react";
import type * as Y from "yjs";
import { deleteItems } from "./delete-items.ts";
import { useDocumentTitle } from "./document-title.ts";
import { Header } from "./Header.tsx";
import { t } from "./i18n.ts";
import { personalWorkspace } from "./journal.tsx";
import { pageLabel } from "./labels.ts";
import { MoveToDialog } from "./moves.tsx";
import { navigate, navigateToPage } from "./navigation.ts";
import { dayLabel } from "./reviews.tsx";
import { useUser } from "./session.tsx";
import { useWorkspace } from "./workspace.tsx";

export const SCRATCHPAD_PATH = "/scratchpad";

// A note to create once the personal workspace is open (asked from another workspace).
let pendingNote = false;
const pendingListeners = new Set<() => void>();
function setPendingNote(value: boolean): void {
  pendingNote = value;
  for (const listener of pendingListeners) listener();
}

/** The lifetime of a new note chosen in the account's settings. */
export function useScratchpadDays(): number {
  return scratchpadDays(useUser().preferences?.scratchpad_days);
}

/** Creates a note in the personal workspace's root document and opens it. */
export function createNoteAndOpen(doc: Y.Doc, days: number): void {
  navigateToPage(createScratchpadNote(doc, days));
}

/**
 * Opens the scratchpad (or a new note in it) in the personal workspace: at once when it is
 * the open one, otherwise after switching to it.
 */
export function useOpenScratchpad(): ((newNote?: boolean) => void) | null {
  const { info, workspaces, doc, select } = useWorkspace();
  const days = useScratchpadDays();
  const personal = personalWorkspace(workspaces);
  const open = useCallback(
    (newNote = false) => {
      if (!personal) return;
      if (info?.id === personal.id && doc) {
        if (newNote) createNoteAndOpen(doc, days);
        else navigate(SCRATCHPAD_PATH);
        return;
      }
      if (newNote) setPendingNote(true);
      navigate(SCRATCHPAD_PATH);
      select(personal.id);
    },
    [personal, info, doc, select, days],
  );
  return personal ? open : null;
}

/** The scratchpad's page: its notes, the most recent first, and a new note. */
export function ScratchpadView({ onExpand }: { onExpand?: (() => void) | undefined }) {
  const { info, workspaces, doc, tree, settled, canWrite, select } = useWorkspace();
  const personal = personalWorkspace(workspaces);
  const defaultDays = useScratchpadDays();
  const [days, setDays] = useState(defaultDays);
  const pending = useSyncExternalStore(
    (listener) => {
      pendingListeners.add(listener);
      return () => pendingListeners.delete(listener);
    },
    () => pendingNote,
  );
  const creating = useRef(false);
  const here = personal !== undefined && info?.id === personal.id;
  const daysId = useId();

  useDocumentTitle(t("Scratchpad"));
  // The scratchpad belongs to the personal workspace.
  useEffect(() => {
    if (personal && !here) select(personal.id);
  }, [personal, here, select]);
  useEffect(() => {
    if (!pending || !here || !doc || !settled || creating.current) return;
    creating.current = true;
    setPendingNote(false);
    if (canWrite) createNoteAndOpen(doc, defaultDays);
    creating.current = false;
  }, [pending, here, doc, settled, canWrite, defaultDays]);

  const notes = here ? tree.scratchpad : [];
  const day = today();
  return (
    <>
      <Header
        onExpand={onExpand}
        crumbs={[{ id: "scratchpad", label: t("Scratchpad") }]}
        synced={settled}
      />
      <main data-tab-scroll className="flex-1 overflow-y-auto">
        <div className="mx-auto max-w-[760px] px-6 pt-16 pb-32 sm:px-12">
          <div className="mb-2 flex flex-wrap items-center gap-3">
            <h1 className="text-[32px] leading-tight font-semibold tracking-tight">
              {t("Scratchpad")}
            </h1>
            {here && doc && canWrite && (
              <div className="ml-auto flex items-center gap-2">
                <label htmlFor={daysId} className="text-[13px] text-fg-muted">
                  {t("Lifetime")}
                </label>
                <select
                  id={daysId}
                  value={days}
                  onChange={(event) => setDays(Number(event.target.value))}
                  className="h-8 rounded-md border border-border bg-bg px-2 text-[13px]"
                >
                  {Array.from({ length: MAX_SCRATCHPAD_DAYS }, (_, i) => i + 1).map((n) => (
                    <option key={n} value={n}>
                      {t("{{count}} days", { count: n })}
                    </option>
                  ))}
                </select>
                <Button size="sm" onClick={() => createNoteAndOpen(doc, days)}>
                  <Plus className="size-3.5" />
                  {t("New note")}
                </Button>
              </div>
            )}
          </div>
          <p className="mb-6 text-[13px] text-fg-muted">
            {t(
              "Notes to sort out later. Once a note outlives its lifetime, you are reminded every day until you delete it, move it or postpone it.",
            )}
          </p>
          {notes.length === 0 ? (
            <p className="text-[13px] text-fg-faint">{t("No note in the scratchpad.")}</p>
          ) : (
            // biome-ignore lint/a11y/noRedundantRoles: Safari drops the list role of unstyled lists
            <ul role="list" aria-label={t("Scratchpad notes")} className="flex flex-col">
              {notes.map((note) => (
                <li
                  key={note.id}
                  className="group flex items-center gap-2 rounded-md px-2 py-1.5 hover:bg-bg-hover"
                >
                  <NotebookPen className="size-4 shrink-0 text-fg-faint" />
                  <button
                    type="button"
                    className="min-w-0 flex-1 truncate text-left text-[14px]"
                    onClick={() => navigateToPage(note.id)}
                  >
                    {pageLabel(note.title)}
                  </button>
                  <ReminderLabel note={note} day={day} />
                  {doc && canWrite && <NoteActions root={doc} note={note} compact />}
                </li>
              ))}
            </ul>
          )}
        </div>
      </main>
    </>
  );
}

function ReminderLabel({ note, day }: { note: PageRecord; day: string }) {
  if (!note.scratchpad) return null;
  const overdue = note.scratchpad <= day;
  return (
    <span
      className={
        overdue
          ? "whitespace-nowrap text-[12px] text-danger"
          : "whitespace-nowrap text-[12px] text-fg-faint"
      }
    >
      {overdue
        ? t("Reminder since {{date}}", { date: dayLabel(note.scratchpad) })
        : t("Reminder on {{date}}", { date: dayLabel(note.scratchpad) })}
    </span>
  );
}

/** Postpone, Move…, Delete: on a note of the scratchpad, and above an open note. */
export function NoteActions({
  root,
  note,
  compact = false,
}: {
  root: Y.Doc;
  note: PageRecord;
  compact?: boolean;
}) {
  const [postponing, setPostponing] = useState(false);
  const [moving, setMoving] = useState(false);
  const label = pageLabel(note.title);
  const buttons: { icon: typeof Trash2; text: string; onClick: () => void; danger?: boolean }[] = [
    { icon: CalendarClock, text: t("Postpone…"), onClick: () => setPostponing(true) },
    { icon: FolderInput, text: t("Move to…"), onClick: () => setMoving(true) },
    { icon: Trash2, text: t("Delete"), onClick: () => deleteItems(root, [note.id]), danger: true },
  ];
  return (
    <span className="flex items-center gap-1">
      {buttons.map(({ icon: Icon, text, onClick, danger }) =>
        compact ? (
          <Button
            key={text}
            variant="ghost"
            size="icon"
            className="size-7"
            aria-label={`${text} ${label}`}
            title={text}
            onClick={onClick}
          >
            <Icon className={danger ? "size-3.5 text-danger" : "size-3.5"} />
          </Button>
        ) : (
          <Button key={text} size="sm" onClick={onClick}>
            <Icon className={danger ? "size-3.5 text-danger" : "size-3.5"} />
            {text}
          </Button>
        ),
      )}
      {postponing && (
        <PostponeDialog root={root} note={note} onClose={() => setPostponing(false)} />
      )}
      <MoveToDialog root={root} pageIds={[note.id]} open={moving} onOpenChange={setMoving} filing />
    </span>
  );
}

function PostponeDialog({
  root,
  note,
  onClose,
}: {
  root: Y.Doc;
  note: PageRecord;
  onClose: () => void;
}) {
  const day = today();
  const latest = latestReminder(day);
  const [until, setUntil] = useState(() => {
    const next = addDays(day, 7);
    return note.scratchpad && note.scratchpad > day ? note.scratchpad : next;
  });
  const id = useId();
  const valid = until > day && until <= latest;
  return (
    <Dialog
      open
      onOpenChange={(open) => !open && onClose()}
      title={t("Postpone “{{name}}”", { name: pageLabel(note.title) })}
      description={t("A new reminder day, at most 31 days from today.")}
    >
      <form
        className="flex flex-col gap-3"
        onSubmit={(event) => {
          event.preventDefault();
          if (valid && postponeNote(root, note.id, until, day)) onClose();
        }}
      >
        <label htmlFor={id} className="flex flex-col gap-1">
          <span className="text-[12px] text-fg-muted">{t("Remind me on")}</span>
          <input
            id={id}
            type="date"
            required
            min={addDays(day, 1)}
            max={latest}
            value={until}
            onChange={(event) => setUntil(event.target.value)}
            className="h-8 rounded-md border border-border bg-bg px-2"
          />
        </label>
        <div className="flex justify-end gap-2 pt-1">
          <Button type="button" variant="ghost" onClick={onClose}>
            {t("Cancel")}
          </Button>
          <Button type="submit" disabled={!valid}>
            {t("Postpone")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

/** Above an open note: where it is, its reminder, and its actions. */
export function ScratchpadBanner({
  root,
  note,
  canWrite,
}: {
  root: Y.Doc;
  note: PageRecord;
  canWrite: boolean;
}) {
  return (
    <div
      role="note"
      className="mb-4 flex flex-wrap items-center gap-2 rounded-md border border-border bg-bg-subtle px-3 py-2 text-[13px]"
    >
      <NotebookPen className="size-4 shrink-0 text-fg-muted" />
      <span className="flex-1">
        {t("Scratchpad note")} · <ReminderLabel note={note} day={today()} />
      </span>
      {canWrite && <NoteActions root={root} note={note} />}
    </div>
  );
}
