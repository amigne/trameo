/**
 * Scratchpad notes (#413): temporary pages of a personal workspace, kept out of the tree
 * and reached from the sidebar. A note is a page at the root whose entry holds the day
 * its owner is reminded of it:
 *
 *   scratchpad   string   `YYYY-MM-DD`: reminder day (the end of its lifetime, or the
 *                         due date chosen since)
 *
 * A note is never deleted by itself. Filing it (a move to a page or folder) makes it an
 * ordinary page: the key goes, and its creation date becomes the date of the move.
 * Deleting it sends it to the trash, from where it comes back to the scratchpad.
 */
import * as Y from "yjs";
import { isDay } from "./day.ts";
import { createPage, type MoveTarget, movePage } from "./ops.ts";
import { addDays, today } from "./review.ts";
import { type PageWidth, pagesOf } from "./schema.ts";
import { READ_AT, readScratchpad, SAVED_AT, SAVED_URL, SCRATCHPAD } from "./tree.ts";

export { readScratchpad, SCRATCHPAD } from "./tree.ts";
export const DEFAULT_SCRATCHPAD_DAYS = 7;
export const MAX_SCRATCHPAD_DAYS = 31;

/** A lifetime within the limits: 1 to 31 days (more is read as 31), else the default. */
export function scratchpadDays(value: unknown): number {
  return typeof value === "number" && Number.isInteger(value) && value >= 1
    ? Math.min(value, MAX_SCRATCHPAD_DAYS)
    : DEFAULT_SCRATCHPAD_DAYS;
}

/** The latest due date that may be chosen from `day`: 31 days later. */
export function latestReminder(day: string = today()): string {
  return addDays(day, MAX_SCRATCHPAD_DAYS);
}

/**
 * A new note at the root, reminded after `days` (1 to 31), with the `width` its owner chose
 * for the notes, else the workspace's (#1039). Returns its id.
 */
export function createScratchpadNote(
  doc: Y.Doc,
  days: number = DEFAULT_SCRATCHPAD_DAYS,
  day: string = today(),
  width?: PageWidth | undefined,
): string {
  let id = "";
  doc.transact(() => {
    id = createPage(doc, { parent: null, width });
    entryOf(doc, id).set(SCRATCHPAD, addDays(day, scratchpadDays(days)));
  });
  return id;
}

/**
 * A new due date (reminder day), earlier or later, between tomorrow and 31 days from
 * `day`. False if refused.
 */
export function setNoteDue(doc: Y.Doc, id: string, until: string, day: string = today()): boolean {
  if (!isDay(until) || until <= day || until > latestReminder(day)) return false;
  const entry = entryOf(doc, id);
  if (readScratchpad(entry) === null) return false;
  entry.set(SCRATCHPAD, until);
  return true;
}

/**
 * Files a note, or an item of the reading list (ADR 0060), under a page or folder of its
 * workspace (or at the root): it becomes an ordinary page, created now. False if the move is
 * refused: nothing changes then.
 */
export function fileNote(doc: Y.Doc, id: string, target: MoveTarget, now = Date.now()): boolean {
  let moved = false;
  doc.transact(() => {
    const entry = entryOf(doc, id);
    const kept = new Map(
      ASIDE.filter((key) => entry.has(key)).map((key) => [key, entry.get(key)] as const),
    );
    // Out of the list first: at the root, `movePage` moves only the pages of the tree.
    for (const key of kept.keys()) entry.delete(key);
    moved = movePage(doc, id, target);
    if (moved) entry.set("createdAt", now);
    else for (const [key, value] of kept) entry.set(key, value);
  });
  return moved;
}

/** The keys that keep a page out of the tree. */
const ASIDE = [SCRATCHPAD, SAVED_URL, SAVED_AT, READ_AT] as const;

function entryOf(doc: Y.Doc, id: string): Y.Map<unknown> {
  const page = pagesOf(doc).get(id);
  if (!(page instanceof Y.Map)) throw new Error(`unknown page: ${id}`);
  return page as Y.Map<unknown>;
}
