/**
 * Journal (#4, ADR 0025): today's page from the sidebar, days linked from each page.
 *
 * The journal lives in the personal workspace (#174): today's page opens there whichever
 * workspace is open. Under a day's page in it, the activity of that day: the pages the
 * person created, edited or deleted, in all their workspaces.
 */
import { useQuery } from "@tanstack/react-query";
import type { components } from "@trameo/api-client";
import { currentFormats, dateTimeFormat, useFormats } from "@trameo/i18n";
import { cn } from "@trameo/ui";
import {
  adjacentJournalDay,
  journalPage,
  localDay,
  openJournal,
  type PageWidth,
  setJournal,
  type TreeSnapshot,
} from "@trameo/workspace";
import { CalendarDays, ChevronLeft, ChevronRight, Trash2, X } from "lucide-react";
import { Fragment, useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import type * as Y from "yjs";
import { api } from "./api.ts";
import { JournalGreeting } from "./flourish.tsx";
import { requestChanges } from "./history.tsx";
import { ItemIcon } from "./ItemList.tsx";
import { t } from "./i18n.ts";
import { dayPeriod, monthWeeks, weekStart } from "./journal-day.ts";
import { pageLabel } from "./labels.ts";
import { navigate, navigateToPage, TRASH_PATH } from "./navigation.ts";
import { errorMessage, useUser } from "./session.tsx";
import { fillFromTemplate } from "./templates.tsx";
import { useWorkspace, type WorkspaceInfo } from "./workspace.tsx";

type ActivityItem = components["schemas"]["ActivityItemOut"];
type Erased = components["schemas"]["ErasedOut"];

const longDate = {
  format: (date: Date | number) =>
    dateTimeFormat(currentFormats(), { dateStyle: "full", timeZone: "UTC" }).format(date),
};

/** "Friday, December 4, 2026" for `2026-12-04`. */
export function journalTitle(day: string): string {
  return longDate.format(new Date(`${day}T00:00:00Z`));
}

/**
 * Opens the journal page of a day (today by default), created if missing, from the
 * journal folder's template when it has one (#70).
 */
async function openJournalDay(
  doc: Y.Doc,
  width: PageWidth | null | undefined,
  day = localDay(),
): Promise<void> {
  const { id, template } = openJournal(doc, day, journalTitle(day), width ?? undefined);
  if (template) await fillFromTemplate(doc, template, id);
  navigateToPage(id);
}

/** The width chosen in the account for new journal pages (#1039); none: the workspace's. */
function useJournalWidth(): PageWidth | null | undefined {
  return useUser().preferences?.journal_width;
}

/** The account's own personal workspace (listed first). */
export function personalWorkspace(workspaces: WorkspaceInfo[]): WorkspaceInfo | undefined {
  const first = workspaces[0];
  return first?.personal ? first : undefined;
}

// A day to open once the personal workspace is loaded (asked from another workspace).
let pendingDay: string | null = null;
const pendingListeners = new Set<() => void>();
function setPendingDay(day: string | null): void {
  pendingDay = day;
  for (const listener of pendingListeners) listener();
}
function subscribePending(listener: () => void): () => void {
  pendingListeners.add(listener);
  return () => pendingListeners.delete(listener);
}

/**
 * Opens the journal page of a day (today by default) in the personal workspace: at once
 * when it is the open one, otherwise after switching to it (`JournalOpener`).
 */
export function useOpenJournal(): ((day?: string) => void) | null {
  const { info, workspaces, doc, select } = useWorkspace();
  const width = useJournalWidth();
  const personal = personalWorkspace(workspaces);
  const open = useCallback(
    (day = localDay()) => {
      if (!personal) return;
      if (info?.id === personal.id && doc) {
        void openJournalDay(doc, width, day);
        return;
      }
      setPendingDay(day);
      // Away from the page open in the other workspace first: it would switch back to it.
      navigate("/");
      select(personal.id);
    },
    [personal, info, doc, select, width],
  );
  return personal ? open : null;
}

/** The day waiting for the personal workspace: home does not open its first page then. */
export function useJournalPending(): string | null {
  return useSyncExternalStore(subscribePending, () => pendingDay);
}

/** Opens the day asked from another workspace once the personal workspace is there. */
export function JournalOpener() {
  const { info, workspaces, doc, settled, canWrite } = useWorkspace();
  const width = useJournalWidth();
  const day = useJournalPending();
  const personal = personalWorkspace(workspaces);
  const opening = useRef(false);
  useEffect(() => {
    if (!day || !personal || info?.id !== personal.id || !doc || !settled) return;
    if (opening.current) return;
    opening.current = true;
    void (async () => {
      try {
        if (canWrite) await openJournalDay(doc, width, day);
      } finally {
        opening.current = false;
        setPendingDay(null);
      }
    })();
  }, [day, personal, info, doc, settled, canWrite, width]);
  return null;
}

function DayButton({
  tree,
  day,
  direction,
}: {
  tree: TreeSnapshot;
  day: string;
  direction: -1 | 1;
}) {
  const target = adjacentJournalDay(tree, day, direction);
  const page = target ? journalPage(tree, target) : undefined;
  const Icon = direction < 0 ? ChevronLeft : ChevronRight;
  const label = direction < 0 ? t("Previous day") : t("Next day");
  return (
    <button
      type="button"
      aria-label={target ? `${label} : ${journalTitle(target)}` : label}
      title={target ? journalTitle(target) : undefined}
      disabled={!page}
      onClick={() => page && navigateToPage(page.id)}
      className="grid size-6 place-items-center rounded text-fg-faint hover:bg-bg-hover hover:text-fg disabled:opacity-30 disabled:hover:bg-transparent"
    >
      <Icon className="size-3.5" />
    </button>
  );
}

/** Under the title of a journal page: its day, the days around it, today. */
export function JournalBar({
  doc,
  tree,
  pageId,
  day,
  editable,
}: {
  doc: Y.Doc;
  tree: TreeSnapshot;
  pageId: string;
  day: string;
  editable: boolean;
}) {
  const today = localDay();
  const openDay = useOpenJournal();
  return (
    <>
      <section
        aria-label={t("Journal")}
        className="mb-3 flex flex-wrap items-center gap-1 text-[12px] text-fg-muted print:hidden"
      >
        <CalendarDays className="size-3.5" aria-hidden />
        <span>{t("Journal of {{day}}", { day: journalTitle(day) })}</span>
        <DayButton tree={tree} day={day} direction={-1} />
        <DayButton tree={tree} day={day} direction={1} />
        {day !== today && editable && openDay && (
          <button
            type="button"
            className="rounded-md px-1.5 py-0.5 font-medium text-accent hover:bg-bg-hover"
            onClick={() => openDay(today)}
          >
            {t("Today")}
          </button>
        )}
        {editable && (
          <button
            type="button"
            aria-label={t("Remove the page from the journal")}
            title={t("Remove the page from the journal")}
            className="ml-1 grid size-6 place-items-center rounded text-fg-faint hover:bg-bg-hover hover:text-fg"
            onClick={() => setJournal(doc, pageId, null)}
          >
            <X className="size-3" />
          </button>
        )}
      </section>
      <JournalGreeting day={day} today={today} />
    </>
  );
}

// --- Activity of the day (#174) -------------------------------------------------------

function actions(item: ActivityItem): string {
  const done = [
    item.created && t("created"),
    item.edited && t("edited"),
    item.deleted && t("deleted"),
  ].filter(Boolean);
  return done.join(" · ");
}

/** The pages deleted for good from the trash that day, however many. */
function ErasedLine({ erased }: { erased: Erased }) {
  const detail = [t("{{count}} item", { count: erased.count }), ...erased.workspace_names].join(
    " · ",
  );
  return (
    <li className="flex items-center gap-2 px-2 py-1.5 text-fg-muted">
      <Trash2 aria-hidden className="size-4 shrink-0" />
      <span className="min-w-0 truncate text-[14px] text-fg">
        {t("Items deleted from the trash")}
      </span>
      <span className="shrink-0 text-[12px] text-fg-faint">{detail}</span>
    </li>
  );
}

/**
 * Under a day's page of the journal: what the person did in Trameo that day, in all their
 * workspaces. Generated, not part of the page.
 */
export function JournalActivity({ pageId, day }: { pageId: string; day: string }) {
  const user = useUser();
  const { info, select } = useWorkspace();
  const period = dayPeriod(day);
  const query = useQuery({
    queryKey: ["activity", day],
    staleTime: 0,
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/me/activity", { params: { query: period } });
      if (error || !data) throw new Error(errorMessage(error));
      return data;
    },
  });
  const items = (query.data?.items ?? []).filter((item) => item.page_id !== pageId);
  // Pages deleted for good: one line, in its place in time (the most recent first).
  const erased = query.data?.erased ?? null;
  const later = erased ? items.findIndex((item) => item.last_at < erased.last_at) : -1;
  const erasedAt = later === -1 ? items.length : later;

  const open = (item: ActivityItem) => {
    if (item.workspace_id !== info?.id) select(item.workspace_id);
    if (item.trashed) {
      navigate(TRASH_PATH);
      return;
    }
    requestChanges(item.page_id, {
      kind: "changes",
      author: user.id,
      name: user.name || user.email,
      day,
      ...period,
    });
    navigateToPage(item.page_id);
  };

  return (
    <section
      aria-labelledby={`activity-${pageId}`}
      className="mt-10 border-t border-border pt-4 print:hidden"
    >
      <h2 id={`activity-${pageId}`} className="mb-2 text-[13px] font-semibold text-fg-muted">
        {t("Activity of the day")}
      </h2>
      {query.isPending ? (
        <p className="text-[13px] text-fg-faint">{t("Loading…")}</p>
      ) : query.isError ? (
        <p className="text-[13px] text-fg-muted">{t("The activity could not be loaded.")}</p>
      ) : items.length === 0 && !erased ? (
        <p className="text-[13px] text-fg-faint">{t("Nothing done in Trameo that day.")}</p>
      ) : (
        <ul className="flex flex-col">
          {items.map((item, index) => {
            const detail = [
              actions(item),
              item.workspace_id !== info?.id ? item.workspace_name : null,
              item.trashed ? t("In the trash") : null,
              item.purged ? t("purged") : null,
            ]
              .filter(Boolean)
              .join(" · ");
            const body = (
              <>
                <ItemIcon item={{ kind: item.kind, icon: item.icon ?? null }} />
                <span
                  className={cn(
                    "min-w-0 truncate text-[14px]",
                    item.purged ? "text-fg-muted line-through" : "text-fg",
                  )}
                >
                  {pageLabel(item.title)}
                </span>
                <span className="shrink-0 text-[12px] text-fg-faint">{detail}</span>
              </>
            );
            return (
              <Fragment key={item.page_id}>
                {index === erasedAt && erased && <ErasedLine erased={erased} />}
                <li>
                  {item.purged ? (
                    // Deleted for good since: nothing to open.
                    <div
                      data-page-id={item.page_id}
                      className="flex items-center gap-2 px-2 py-1.5 text-fg-muted"
                    >
                      {body}
                    </div>
                  ) : (
                    <button
                      type="button"
                      data-page-id={item.page_id}
                      onClick={() => open(item)}
                      className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-fg-muted hover:bg-bg-hover"
                    >
                      {body}
                    </button>
                  )}
                </li>
              </Fragment>
            );
          })}
          {erasedAt === items.length && erased && <ErasedLine erased={erased} />}
        </ul>
      )}
    </section>
  );
}

// --- Calendar --------------------------------------------------------------------------

/**
 * The journal as a calendar (in place of the list of its pages): a month, each day opens
 * its page, created if missing from the journal's template.
 */
export function JournalCalendar({
  doc,
  tree,
  editable,
}: {
  doc: Y.Doc;
  tree: TreeSnapshot;
  editable: boolean;
}) {
  const formats = useFormats();
  const width = useJournalWidth();
  const today = localDay();
  const [shown, setShown] = useState(() => {
    const now = new Date();
    return { year: now.getFullYear(), month: now.getMonth() };
  });
  const firstDay = weekStart(formats.locale);
  const weeks = monthWeeks(shown.year, shown.month, firstDay);
  const monthLabel = dateTimeFormat(formats, {
    month: "long",
    year: "numeric",
    timeZone: "UTC",
  }).format(Date.UTC(shown.year, shown.month, 1));
  const weekday = dateTimeFormat(formats, { weekday: "short", timeZone: "UTC" });
  const longWeekday = dateTimeFormat(formats, { weekday: "long", timeZone: "UTC" });
  // 2023-01-01 is a Sunday.
  const names = Array.from({ length: 7 }, (_, i) => {
    const date = Date.UTC(2023, 0, 1 + ((firstDay + i) % 7));
    return { short: weekday.format(date), long: longWeekday.format(date) };
  });
  const move = (delta: number) =>
    setShown(({ year, month }) => {
      const next = new Date(year, month + delta, 1);
      return { year: next.getFullYear(), month: next.getMonth() };
    });
  const current = new Date();
  const onCurrentMonth = shown.year === current.getFullYear() && shown.month === current.getMonth();

  return (
    <section aria-labelledby="journal-calendar" className="mb-8">
      <div className="mb-3 flex items-center gap-1">
        <h2 id="journal-calendar" className="mr-auto text-[15px] font-semibold text-fg capitalize">
          {monthLabel}
        </h2>
        {!onCurrentMonth && (
          <button
            type="button"
            className="rounded-md px-2 py-1 text-[13px] font-medium text-accent hover:bg-bg-hover"
            onClick={() => setShown({ year: current.getFullYear(), month: current.getMonth() })}
          >
            {t("Today")}
          </button>
        )}
        <button
          type="button"
          aria-label={t("Previous month")}
          title={t("Previous month")}
          onClick={() => move(-1)}
          className="grid size-7 place-items-center rounded-md text-fg-muted hover:bg-bg-hover hover:text-fg"
        >
          <ChevronLeft className="size-4" />
        </button>
        <button
          type="button"
          aria-label={t("Next month")}
          title={t("Next month")}
          onClick={() => move(1)}
          className="grid size-7 place-items-center rounded-md text-fg-muted hover:bg-bg-hover hover:text-fg"
        >
          <ChevronRight className="size-4" />
        </button>
      </div>
      <table className="w-full table-fixed border-collapse text-center">
        <thead>
          <tr>
            {names.map((name) => (
              <th
                key={name.long}
                scope="col"
                abbr={name.long}
                className="pb-1 text-[12px] font-medium text-fg-faint"
              >
                {name.short}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {weeks.map((week) => (
            <tr key={week.find(Boolean) ?? ""}>
              {week.map((day, index) => {
                // An empty cell: keyed by its weekday, unique in the row.
                if (!day) return <td key={names[index]?.long} />;
                const page = journalPage(tree, day);
                const isToday = day === today;
                const label = page
                  ? journalTitle(day)
                  : t("{{day}}, no page yet", { day: journalTitle(day) });
                return (
                  <td key={day} className="p-0.5">
                    <button
                      type="button"
                      aria-label={label}
                      title={label}
                      aria-current={isToday ? "date" : undefined}
                      disabled={!page && !editable}
                      onClick={() =>
                        page ? navigateToPage(page.id) : void openJournalDay(doc, width, day)
                      }
                      className={cn(
                        "flex h-14 w-full flex-col items-center justify-center gap-1 rounded-md text-[14px] hover:bg-bg-hover disabled:hover:bg-transparent",
                        page ? "font-semibold text-fg" : "text-fg-muted",
                        isToday && "ring-1 ring-accent",
                      )}
                    >
                      <span>{Number(day.slice(8))}</span>
                      <span
                        aria-hidden
                        className={cn(
                          "size-1.5 rounded-full",
                          page ? "bg-accent" : "bg-transparent",
                        )}
                      />
                    </button>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
