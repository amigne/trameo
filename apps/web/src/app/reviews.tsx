/**
 * Review dates of pages (#113): set from the page menu, a banner on a page whose review
 * is due with "Mark as reviewed", and the list of the workspace's pages to review.
 */
import { DateInput } from "@trameo/editor";
import { currentFormats, dateTimeFormat } from "@trameo/i18n";
import { Button, Dialog } from "@trameo/ui";
import {
  addDays,
  clearReview,
  isReviewDue,
  markReviewed,
  type PageRecord,
  setReview,
  today,
} from "@trameo/workspace";
import { CalendarClock } from "lucide-react";
import { useId, useState } from "react";
import type * as Y from "yjs";
import { t } from "./i18n.ts";
import { pageLabel } from "./labels.ts";
import { navigateToPage } from "./navigation.ts";
import { useMembers } from "./people.ts";
import { useUser } from "./session.tsx";
import { useWorkspace } from "./workspace.tsx";

const INTERVALS: readonly { days: number; label: () => string }[] = [
  { days: 0, label: () => t("Once") },
  { days: 7, label: () => t("Every week") },
  { days: 30, label: () => t("Every month") },
  { days: 91, label: () => t("Every 3 months") },
  { days: 182, label: () => t("Every 6 months") },
  { days: 365, label: () => t("Every year") },
];

/** A day `YYYY-MM-DD` as people read it. */
export function dayLabel(day: string): string {
  return dateTimeFormat(currentFormats(), { dateStyle: "long", timeZone: "UTC" }).format(
    new Date(`${day}T00:00:00Z`),
  );
}

export function ReviewDialog({
  root,
  pageId,
  record,
  open,
  onOpenChange,
}: {
  root: Y.Doc;
  pageId: string;
  record: PageRecord;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const user = useUser();
  const members = useMembers();
  const current = record.review;
  const [at, setAt] = useState(current?.at ?? addDays(today(), 90));
  const [every, setEvery] = useState(current?.every ?? 0);
  const [owner, setOwner] = useState(current?.owner ?? user.id);
  const ids = { at: useId(), every: useId(), owner: useId() };
  const known = INTERVALS.some((i) => i.days === every);
  const people = members.people.some((p) => p.id === owner)
    ? members.people
    : [{ id: owner, name: members.name(owner) }, ...members.people];
  const save = () => {
    setReview(root, pageId, { at, every: every || null, owner });
    onOpenChange(false);
  };
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title={t("Review date")}
      description={t("When this page should be checked again, and who is reminded.")}
    >
      <form
        className="flex flex-col gap-3"
        onSubmit={(event) => {
          event.preventDefault();
          if (at) save();
        }}
      >
        <label htmlFor={ids.at} className="flex flex-col gap-1">
          <span className="text-[12px] text-fg-muted">{t("Review on")}</span>
          <DateInput
            id={ids.at}
            withTime={false}
            required
            value={at}
            onCommit={setAt}
            className="h-8 rounded-md border border-border bg-bg px-2"
          />
        </label>
        <label htmlFor={ids.every} className="flex flex-col gap-1">
          <span className="text-[12px] text-fg-muted">{t("Then")}</span>
          <select
            id={ids.every}
            value={every}
            onChange={(event) => setEvery(Number(event.target.value))}
            className="h-8 rounded-md border border-border bg-bg px-2"
          >
            {INTERVALS.map((interval) => (
              <option key={interval.days} value={interval.days}>
                {interval.label()}
              </option>
            ))}
            {!known && <option value={every}>{t("Every {{count}} days", { count: every })}</option>}
          </select>
        </label>
        <label htmlFor={ids.owner} className="flex flex-col gap-1">
          <span className="text-[12px] text-fg-muted">{t("Reviewer")}</span>
          <select
            id={ids.owner}
            value={owner}
            onChange={(event) => setOwner(event.target.value)}
            className="h-8 rounded-md border border-border bg-bg px-2"
          >
            {people.map((person) => (
              <option key={person.id} value={person.id}>
                {person.name}
              </option>
            ))}
          </select>
        </label>
        <div className="flex justify-end gap-2 pt-1">
          {current && (
            <Button
              type="button"
              variant="ghost"
              className="mr-auto"
              onClick={() => {
                clearReview(root, pageId);
                onOpenChange(false);
              }}
            >
              {t("Remove the review date")}
            </Button>
          )}
          <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>
            {t("Cancel")}
          </Button>
          <Button type="submit">{t("Save")}</Button>
        </div>
      </form>
    </Dialog>
  );
}

/** Above a page whose review is due. */
export function ReviewBanner({
  root,
  pageId,
  record,
  canWrite,
}: {
  root: Y.Doc;
  pageId: string;
  record: PageRecord;
  canWrite: boolean;
}) {
  const members = useMembers();
  const review = record.review;
  if (!review || !isReviewDue(review, today())) return null;
  return (
    <div
      role="status"
      className="mb-4 flex flex-wrap items-center gap-2 rounded-md border border-border bg-bg-subtle px-3 py-2 text-[13px]"
    >
      <CalendarClock className="size-4 shrink-0 text-fg-muted" />
      <span className="flex-1">
        {review.owner
          ? t("This page was due for review on {{date}} ({{name}}).", {
              date: dayLabel(review.at),
              name: members.name(review.owner),
            })
          : t("This page was due for review on {{date}}.", { date: dayLabel(review.at) })}
      </span>
      {canWrite && (
        <Button size="sm" onClick={() => markReviewed(root, pageId, today())}>
          {t("Mark as reviewed")}
        </Button>
      )}
    </div>
  );
}

/** The pages of the workspace with a review date, the due ones first. */
export function ReviewsDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const { tree } = useWorkspace();
  const members = useMembers();
  const day = today();
  const pages = [...tree.pages.values()]
    .filter((page) => page.review && !page.isTemplate && !tree.isInTrash(page.id))
    .sort((a, b) => (a.review?.at ?? "").localeCompare(b.review?.at ?? ""));
  return (
    <Dialog open={open} onOpenChange={onOpenChange} title={t("Pages to review")}>
      {pages.length === 0 ? (
        <p className="text-fg-muted">{t("No page has a review date.")}</p>
      ) : (
        <ul className="flex flex-col">
          {pages.map((page) => {
            const review = page.review;
            if (!review) return null;
            const due = isReviewDue(review, day);
            return (
              <li key={page.id}>
                <button
                  type="button"
                  className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left hover:bg-bg-hover"
                  onClick={() => {
                    onOpenChange(false);
                    navigateToPage(page.id);
                  }}
                >
                  <span className="min-w-0 flex-1 truncate">{pageLabel(page.title)}</span>
                  <span className="shrink-0 text-[12px] text-fg-faint">
                    {review.owner ? members.name(review.owner) : ""}
                  </span>
                  <span
                    className={
                      due
                        ? "shrink-0 text-[12px] font-medium text-danger"
                        : "shrink-0 text-[12px] text-fg-muted"
                    }
                  >
                    {due ? t("Due {{date}}", { date: dayLabel(review.at) }) : dayLabel(review.at)}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </Dialog>
  );
}
