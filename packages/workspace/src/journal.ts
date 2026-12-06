/**
 * Journal (#4, ADR 0025): one page per day, opened from the sidebar and created on first
 * use in the journal folder.
 *
 *   journal      "YYYY-MM-DD"  on a page: the day it is the journal of
 *   journalHome  true          on a folder: where new journal pages go (made on first use)
 *
 * Two devices may each create the same day offline: the oldest page is the day's page.
 *
 * A new journal page starts from the journal folder's template (`defaultTemplate`, #70),
 * as pages created in any other folder do: attributes here, content by the application.
 */
import * as Y from "yjs";
import { isDay } from "./day.ts";
import { t } from "./i18n.ts";
import { createFolder, createPage } from "./ops.ts";
import { type PageRecord, pagesOf } from "./schema.ts";
import { createFromTemplate } from "./templates.ts";
import { readTree, type TreeSnapshot } from "./tree.ts";

export const JOURNAL = "journal";
export const JOURNAL_HOME = "journalHome";

export { isDay };
/** The local day of a date, `YYYY-MM-DD`. */
export function localDay(date = new Date()): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

function oldest(a: PageRecord, b: PageRecord): number {
  return a.createdAt - b.createdAt || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
}

/** The journal page of a day, trash and templates left out. */
export function journalPage(tree: TreeSnapshot, day: string): PageRecord | undefined {
  let found: PageRecord | undefined;
  for (const page of tree.pages.values()) {
    if (page.journal !== day || page.kind !== "page" || page.isTemplate) continue;
    if (tree.isInTrash(page.id)) continue;
    if (!found || oldest(page, found) < 0) found = page;
  }
  return found;
}

/** Days that have a journal page, in order. */
export function journalDays(tree: TreeSnapshot): string[] {
  const days = new Set<string>();
  for (const page of tree.pages.values()) {
    if (page.journal && page.kind === "page" && !page.isTemplate && !tree.isInTrash(page.id)) {
      days.add(page.journal);
    }
  }
  return [...days].sort();
}

/** The closest day before (-1) or after (1) `day` that has a journal page. */
export function adjacentJournalDay(
  tree: TreeSnapshot,
  day: string,
  direction: -1 | 1,
): string | null {
  const days = journalDays(tree);
  if (direction < 0) return days.filter((d) => d < day).at(-1) ?? null;
  return days.find((d) => d > day) ?? null;
}

function journalHome(tree: TreeSnapshot): PageRecord | undefined {
  let found: PageRecord | undefined;
  for (const page of tree.pages.values()) {
    if (!page.journalHome || page.kind !== "folder" || tree.isInTrash(page.id)) continue;
    if (!found || oldest(page, found) < 0) found = page;
  }
  return found;
}

/** What `openJournal` did: the page, and the template it was just created from. */
export interface JournalOpening {
  id: string;
  /** Set when the page was just created from the journal folder's template: the caller
   * copies its content. */
  template: string | null;
}

/**
 * The journal page of `day`, created if missing at the top of the journal folder (itself
 * created at the end of the root if missing), from the folder's template if it has one.
 */
export function openJournal(doc: Y.Doc, day: string, title: string): JournalOpening {
  if (!isDay(day)) throw new Error(`jour invalide : ${day}`);
  const existing = journalPage(readTree(doc), day);
  if (existing) return { id: existing.id, template: null };
  let id = "";
  let template: string | null = null;
  doc.transact(() => {
    const tree = readTree(doc);
    const home = journalHome(tree);
    let homeId = home?.id;
    if (!homeId) {
      homeId = createFolder(doc, { title: t("Journal"), icon: "icon:calendar-days" });
      (pagesOf(doc).get(homeId) as Y.Map<unknown>).set(JOURNAL_HOME, true);
    }
    const wanted = home?.defaultTemplate ?? null;
    if (wanted !== null && tree.templates.some((p) => p.id === wanted)) template = wanted;
    const options = { parent: homeId, index: 0, title };
    id = template ? createFromTemplate(doc, template, options) : createPage(doc, options);
    (pagesOf(doc).get(id) as Y.Map<unknown>).set(JOURNAL, day);
  });
  return { id, template };
}

/** Makes a page the journal of a day, or (null) takes it out of the journal. */
export function setJournal(doc: Y.Doc, id: string, day: string | null): void {
  const entry = pagesOf(doc).get(id);
  if (!(entry instanceof Y.Map)) return;
  doc.transact(() => {
    if (day !== null && isDay(day)) entry.set(JOURNAL, day);
    else entry.delete(JOURNAL);
  });
}
