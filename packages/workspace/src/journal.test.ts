import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import {
  adjacentJournalDay,
  isDay,
  journalPage,
  localDay,
  openJournal,
  readTree,
  setDefaultTemplate,
  setJournal,
  trashPage,
} from "./index.ts";
import { pagesOf } from "./schema.ts";
import { createTemplate } from "./templates.ts";

describe("journal (#4)", () => {
  it("checks days", () => {
    expect(isDay("2026-12-04")).toBe(true);
    expect(isDay("2026-02-30")).toBe(false);
    expect(isDay("4/12/2026")).toBe(false);
    expect(localDay(new Date(2026, 0, 5, 23, 30))).toBe("2026-01-05");
  });

  it("opens the day's page, creating it once in the journal folder", () => {
    const doc = new Y.Doc();
    const first = openJournal(doc, "2026-12-04", "vendredi 4 décembre 2026").id;
    expect(openJournal(doc, "2026-12-04", "autre titre")).toEqual({ id: first, template: null });
    const second = openJournal(doc, "2026-12-05", "samedi 5 décembre 2026").id;
    const tree = readTree(doc);
    const home = tree.get(first)?.parent;
    expect(home).toBeTruthy();
    expect(tree.get(home as string)?.journalHome).toBe(true);
    // Newest day at the top of the folder.
    expect(tree.children(home as string).map((p) => p.id)).toEqual([second, first]);
    expect(tree.get(first)?.journal).toBe("2026-12-04");
    expect(adjacentJournalDay(tree, "2026-12-05", -1)).toBe("2026-12-04");
    expect(adjacentJournalDay(tree, "2026-12-04", 1)).toBe("2026-12-05");
    expect(adjacentJournalDay(tree, "2026-12-05", 1)).toBeNull();
  });

  it("keeps the oldest page of a day; trash and unmarking take a page out", () => {
    const doc = new Y.Doc();
    const a = openJournal(doc, "2026-12-04", "J").id;
    const b = openJournal(doc, "2026-12-03", "K").id;
    setJournal(doc, b, "2026-12-04");
    (pagesOf(doc).get(b) as Y.Map<unknown>).set("createdAt", 1);
    expect(journalPage(readTree(doc), "2026-12-04")?.id).toBe(b);
    trashPage(doc, b);
    expect(journalPage(readTree(doc), "2026-12-04")?.id).toBe(a);
    setJournal(doc, a, null);
    expect(journalPage(readTree(doc), "2026-12-04")).toBeUndefined();
  });

  it("starts new journal pages from the journal folder's template (#70)", () => {
    const doc = new Y.Doc();
    const old = openJournal(doc, "2026-12-03", "J");
    expect(old.template).toBeNull();
    const home = readTree(doc).get(old.id)?.parent as string;
    const template = createTemplate(doc, "Daily");
    (pagesOf(doc).get(template) as Y.Map<unknown>).set("icon", "icon:sun");
    setDefaultTemplate(doc, home, template);

    const opened = openJournal(doc, "2026-12-04", "vendredi 4 décembre 2026");
    expect(opened.template).toBe(template);
    const tree = readTree(doc);
    expect(tree.get(opened.id)?.title).toBe("vendredi 4 décembre 2026");
    expect(tree.get(opened.id)?.icon).toBe("icon:sun");
    expect(tree.get(opened.id)?.journal).toBe("2026-12-04");
    // Existing pages are left as they were, and reopening creates nothing.
    expect(tree.get(old.id)?.icon ?? null).toBeNull();
    expect(openJournal(doc, "2026-12-04", "x")).toEqual({ id: opened.id, template: null });

    // None: empty again. A trashed template counts as none.
    setDefaultTemplate(doc, home, null);
    expect(openJournal(doc, "2026-12-05", "K").template).toBeNull();
    setDefaultTemplate(doc, home, template);
    trashPage(doc, template);
    expect(openJournal(doc, "2026-12-06", "L").template).toBeNull();
  });
});
