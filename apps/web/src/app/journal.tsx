/** Journal (#4, ADR 0025): today's page from the sidebar, days linked from each page. */
import { currentFormats, dateTimeFormat } from "@trameo/i18n";
import {
  adjacentJournalDay,
  journalPage,
  localDay,
  openJournal,
  setJournal,
  type TreeSnapshot,
} from "@trameo/workspace";
import { CalendarDays, ChevronLeft, ChevronRight, X } from "lucide-react";
import type * as Y from "yjs";
import { t } from "./i18n.ts";
import { navigateToPage } from "./navigation.ts";
import { fillFromTemplate } from "./templates.tsx";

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
export async function openJournalDay(doc: Y.Doc, day = localDay()): Promise<void> {
  const { id, template } = openJournal(doc, day, journalTitle(day));
  if (template) await fillFromTemplate(doc, template, id);
  navigateToPage(id);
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
  return (
    <section
      aria-label={t("Journal")}
      className="mb-3 flex flex-wrap items-center gap-1 text-[12px] text-fg-muted print:hidden"
    >
      <CalendarDays className="size-3.5" aria-hidden />
      <span>{t("Journal of {{day}}", { day: journalTitle(day) })}</span>
      <DayButton tree={tree} day={day} direction={-1} />
      <DayButton tree={tree} day={day} direction={1} />
      {day !== today && editable && (
        <button
          type="button"
          className="rounded-md px-1.5 py-0.5 font-medium text-accent hover:bg-bg-hover"
          onClick={() => void openJournalDay(doc, today)}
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
  );
}
