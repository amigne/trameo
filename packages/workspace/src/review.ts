/**
 * Review dates of pages (#113): a day after which the page may be out of date, an
 * optional interval that "Reviewed" moves it by, and the account reminded.
 *
 *   reviewAt     string   `YYYY-MM-DD`: due on that day
 *   reviewEvery  number   days between reviews (absent: one review, then none)
 *   reviewOwner  string   account reminded when it is due
 */
import * as Y from "yjs";
import { isDay } from "./day.ts";
import { PAGE_ID_PATTERN, pagesOf } from "./schema.ts";

export const REVIEW_KEYS = ["reviewAt", "reviewEvery", "reviewOwner"] as const;
export const MAX_REVIEW_EVERY = 3660;

export interface Review {
  readonly at: string;
  readonly every: number | null;
  readonly owner: string | null;
}

export function readReview(entry: Y.Map<unknown>): Review | null {
  const at = entry.get("reviewAt");
  if (!isDay(at)) return null;
  const every = entry.get("reviewEvery");
  const owner = entry.get("reviewOwner");
  return {
    at,
    every:
      typeof every === "number" && Number.isInteger(every) && every > 0 && every <= MAX_REVIEW_EVERY
        ? every
        : null,
    owner: typeof owner === "string" && PAGE_ID_PATTERN.test(owner) ? owner : null,
  };
}

/** A day plus some days, `YYYY-MM-DD`. */
export function addDays(day: string, days: number): string {
  const date = new Date(`${day}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}

/** Today in the device's time zone, `YYYY-MM-DD`. */
export function today(now: Date = new Date()): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

export function isReviewDue(review: Review | null, day: string): boolean {
  return review !== null && review.at <= day;
}

function entryOf(doc: Y.Doc, id: string): Y.Map<unknown> {
  const page = pagesOf(doc).get(id);
  if (!(page instanceof Y.Map)) throw new Error(`unknown page: ${id}`);
  return page as Y.Map<unknown>;
}

export function setReview(doc: Y.Doc, id: string, review: Review): void {
  if (!isDay(review.at)) throw new Error(`not a day: ${review.at}`);
  doc.transact(() => {
    const page = entryOf(doc, id);
    page.set("reviewAt", review.at);
    if (review.every) page.set("reviewEvery", Math.min(review.every, MAX_REVIEW_EVERY));
    else if (page.has("reviewEvery")) page.delete("reviewEvery");
    if (review.owner) page.set("reviewOwner", review.owner);
    else if (page.has("reviewOwner")) page.delete("reviewOwner");
  });
}

export function clearReview(doc: Y.Doc, id: string): void {
  doc.transact(() => {
    const page = entryOf(doc, id);
    for (const key of REVIEW_KEYS) if (page.has(key)) page.delete(key);
  });
}

/** Reviewed on `day`: due again after the interval, or no longer without one. */
export function markReviewed(doc: Y.Doc, id: string, day: string): void {
  const review = readReview(entryOf(doc, id));
  if (!review) return;
  if (review.every) setReview(doc, id, { ...review, at: addDays(day, review.every) });
  else clearReview(doc, id);
}
