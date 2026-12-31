/**
 * Scratchpad (#413): temporary notes of the personal workspace, reached from the sidebar
 * whichever workspace is open. Each note has a due date (reminder day), chosen in the note
 * (#474); past it, its owner is told every day until the note is deleted, moved (filed) or
 * given a later due date.
 */
import { DateInput } from "@trameo/editor";
import { Button, Popover, PopoverContent, PopoverTrigger } from "@trameo/ui";
import {
  addDays,
  createScratchpadNote,
  latestReminder,
  type PageRecord,
  type PageWidth,
  scratchpadDays,
  setNoteDue,
  today,
} from "@trameo/workspace";
import { CalendarClock, FolderInput, NotebookPen, Plus, Trash2 } from "lucide-react";
import {
  useCallback,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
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

/** The settings of a new note, chosen in the account. */
interface NoteSettings {
  days: number;
  /** None: the width of the workspace (#1039). */
  width: PageWidth | undefined;
}

function useNoteSettings(): NoteSettings {
  const { scratchpad_days, scratchpad_width } = useUser().preferences ?? {};
  return useMemo(
    () => ({ days: scratchpadDays(scratchpad_days), width: scratchpad_width ?? undefined }),
    [scratchpad_days, scratchpad_width],
  );
}

/** Creates a note in the personal workspace's root document and opens it. */
function createNoteAndOpen(doc: Y.Doc, { days, width }: NoteSettings): void {
  navigateToPage(createScratchpadNote(doc, days, today(), width));
}

/**
 * Opens the scratchpad (or a new note in it) in the personal workspace: at once when it is
 * the open one, otherwise after switching to it.
 */
export function useOpenScratchpad(): ((newNote?: boolean) => void) | null {
  const { info, workspaces, doc, select } = useWorkspace();
  const settings = useNoteSettings();
  const personal = personalWorkspace(workspaces);
  const open = useCallback(
    (newNote = false) => {
      if (!personal) return;
      if (info?.id === personal.id && doc) {
        if (newNote) createNoteAndOpen(doc, settings);
        else navigate(SCRATCHPAD_PATH);
        return;
      }
      if (newNote) setPendingNote(true);
      navigate(SCRATCHPAD_PATH);
      select(personal.id);
    },
    [personal, info, doc, select, settings],
  );
  return personal ? open : null;
}

/** The scratchpad's page: its notes, the most recent first, and a new note. */
export function ScratchpadView({ onExpand }: { onExpand?: (() => void) | undefined }) {
  const { info, workspaces, doc, tree, settled, canWrite, select } = useWorkspace();
  const personal = personalWorkspace(workspaces);
  const settings = useNoteSettings();
  const pending = useSyncExternalStore(
    (listener) => {
      pendingListeners.add(listener);
      return () => pendingListeners.delete(listener);
    },
    () => pendingNote,
  );
  const creating = useRef(false);
  const here = personal !== undefined && info?.id === personal.id;

  useDocumentTitle(t("Scratchpad"));
  // The scratchpad belongs to the personal workspace.
  useEffect(() => {
    if (personal && !here) select(personal.id);
  }, [personal, here, select]);
  useEffect(() => {
    if (!pending || !here || !doc || !settled || creating.current) return;
    creating.current = true;
    setPendingNote(false);
    if (canWrite) createNoteAndOpen(doc, settings);
    creating.current = false;
  }, [pending, here, doc, settled, canWrite, settings]);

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
              <Button
                size="sm"
                className="ml-auto"
                onClick={() => createNoteAndOpen(doc, settings)}
              >
                <Plus className="size-3.5" />
                {t("New note")}
              </Button>
            )}
          </div>
          <p className="mb-6 text-[13px] text-fg-muted">
            {t(
              "Notes to sort out later. Once a note reaches its due date, you are reminded every day until you delete it, move it or give it a later due date.",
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

/**
 * The due date of a note, between tomorrow and 31 days from today: earlier or later, at
 * any time. A date out of that range is not kept.
 */
function DueDateField({ root, note }: { root: Y.Doc; note: PageRecord }) {
  const day = today();
  const id = useId();
  const due = note.scratchpad ?? "";
  return (
    <span className="flex items-center gap-1.5">
      <label htmlFor={id} className="text-[12px] text-fg-muted">
        {t("Due date")}
      </label>
      <DateInput
        id={id}
        withTime={false}
        min={addDays(day, 1)}
        max={latestReminder(day)}
        value={due}
        onCommit={(value) => setNoteDue(root, note.id, value, day)}
        title={t("Between tomorrow and 31 days from today")}
        className={
          due !== "" && due <= day
            ? "h-7 w-40 rounded-md border border-danger bg-bg px-2 text-[13px] text-danger"
            : "h-7 w-40 rounded-md border border-border bg-bg px-2 text-[13px]"
        }
      />
    </span>
  );
}

/** Due date, Move…, Delete: on a note of the scratchpad, and above an open note. */
function NoteActions({
  root,
  note,
  compact = false,
}: {
  root: Y.Doc;
  note: PageRecord;
  compact?: boolean;
}) {
  const [moving, setMoving] = useState(false);
  const label = pageLabel(note.title);
  const buttons: { icon: typeof Trash2; text: string; onClick: () => void; danger?: boolean }[] = [
    { icon: FolderInput, text: t("Move to…"), onClick: () => setMoving(true) },
    { icon: Trash2, text: t("Delete"), onClick: () => deleteItems(root, [note.id]), danger: true },
  ];
  return (
    <span className="flex items-center gap-1">
      {compact ? (
        <Popover>
          <PopoverTrigger asChild>
            <Button
              variant="ghost"
              size="icon"
              className="size-7"
              aria-label={`${t("Due date")} ${label}`}
              title={t("Due date")}
            >
              <CalendarClock className="size-3.5" />
            </Button>
          </PopoverTrigger>
          <PopoverContent align="end" className="w-auto p-2">
            <DueDateField root={root} note={note} />
          </PopoverContent>
        </Popover>
      ) : (
        <DueDateField root={root} note={note} />
      )}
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
      <MoveToDialog root={root} pageIds={[note.id]} open={moving} onOpenChange={setMoving} filing />
    </span>
  );
}

/** Above an open note: where it is, its due date, and its actions. */
export function ScratchpadBanner({
  root,
  note,
  canWrite,
}: {
  root: Y.Doc;
  note: PageRecord;
  canWrite: boolean;
}) {
  const day = today();
  return (
    <div
      role="note"
      className="mb-4 flex flex-wrap items-center gap-2 print:hidden rounded-md border border-border bg-bg-subtle px-3 py-2 text-[13px]"
    >
      <NotebookPen className="size-4 shrink-0 text-fg-muted" />
      <span className="flex-1">
        {t("Scratchpad note")}
        {(!canWrite || (note.scratchpad !== null && note.scratchpad <= day)) && (
          <>
            {" · "}
            <ReminderLabel note={note} day={day} />
          </>
        )}
      </span>
      {canWrite && <NoteActions root={root} note={note} />}
    </div>
  );
}
