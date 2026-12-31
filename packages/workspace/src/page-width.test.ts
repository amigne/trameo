/** Width of the new pages (#1039): template, then person, then workspace, then narrow. */
import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import {
  copyTemplateChain,
  createDatabase,
  createFolder,
  createFromTemplate,
  createPage,
  createRow,
  createRowFromTemplate,
  createRowTemplate,
  createScratchpadNote,
  createTemplate,
  fileNote,
  openJournal,
  type PageWidth,
  readTree,
  setDefaultTemplate,
  setPageWidth,
  setTemplateParent,
  setWorkspacePageWidth,
  templateFromPage,
} from "./index.ts";

function workspace(width?: PageWidth) {
  const doc = new Y.Doc();
  if (width) setWorkspacePageWidth(doc, width);
  const page = (id: string) => {
    const record = readTree(doc).get(id);
    if (!record) throw new Error("no page");
    return record;
  };
  return { doc, width: (id: string) => page(id).width, page };
}

describe("width of new pages", () => {
  it("is narrow without any setting", () => {
    const { doc, width, page } = workspace();
    const id = createPage(doc);
    expect(width(id)).toBe("narrow");
    expect(page(id).hasWidth).toBe(false);
  });

  it("is the one of the workspace, for pages and rows only", () => {
    const { doc, width, page } = workspace("full");
    const before = createPage(doc);
    setWorkspacePageWidth(doc, "wide");
    expect(width(createPage(doc))).toBe("wide");
    expect(width(before)).toBe("full");
    const base = createDatabase(doc);
    expect(page(base).hasWidth).toBe(false);
    expect(page(createFolder(doc)).hasWidth).toBe(false);
    expect(width(createRow(doc, new Y.Doc(), base))).toBe("wide");
  });

  it("is the one of the template when it has one, narrow included", () => {
    const { doc, width, page } = workspace("wide");
    const template = createTemplate(doc);
    expect(page(template).hasWidth).toBe(false);
    expect(width(createFromTemplate(doc, template))).toBe("wide");
    setPageWidth(doc, template, "narrow");
    expect(width(createFromTemplate(doc, template))).toBe("narrow");
    const child = createTemplate(doc);
    setTemplateParent(doc, readTree(doc), child, template);
    expect(width(createFromTemplate(doc, child))).toBe("narrow");
    setPageWidth(doc, child, "full");
    expect(width(createFromTemplate(doc, child))).toBe("full");
    setPageWidth(doc, child, null);
    expect(width(createFromTemplate(doc, child))).toBe("narrow");
  });

  it("is the one of the row template when it has one", () => {
    const { doc, width, page } = workspace("wide");
    const db = new Y.Doc();
    const base = createDatabase(doc);
    const template = createRowTemplate(doc, db, base);
    expect(page(template).hasWidth).toBe(false);
    expect(width(createRowFromTemplate(doc, db, base, template))).toBe("wide");
    setPageWidth(doc, template, "narrow");
    expect(width(createRowFromTemplate(doc, db, base, template))).toBe("narrow");
  });

  it("a template applied to a page replaces a width nobody chose", () => {
    const { doc, width } = workspace("wide");
    const top = createTemplate(doc);
    const template = createTemplate(doc);
    setTemplateParent(doc, readTree(doc), template, top);
    const apply = (id: string) => copyTemplateChain(doc, readTree(doc), template, id, true);
    const given = createPage(doc);
    apply(given);
    expect(width(given)).toBe("wide");
    setPageWidth(doc, top, "full");
    setPageWidth(doc, template, "narrow");
    apply(given);
    expect(width(given)).toBe("narrow");
    // Narrow by hand stays narrow.
    setPageWidth(doc, template, "full");
    apply(given);
    expect(width(given)).toBe("narrow");
  });

  it("a template made from a page keeps its width", () => {
    const { doc, width } = workspace("wide");
    const page = createPage(doc);
    setPageWidth(doc, page, "narrow");
    expect(width(createFromTemplate(doc, templateFromPage(doc, page, "T")))).toBe("narrow");
  });

  it("follows the person in the journal, except with a template that has one", () => {
    const { doc, width, page } = workspace("wide");
    const open = (day: string, own?: PageWidth) => width(openJournal(doc, day, day, own).id);
    expect(open("2026-12-01")).toBe("wide");
    expect(open("2026-12-02", "full")).toBe("full");
    expect(open("2026-12-03", "narrow")).toBe("narrow");
    // An existing day is only opened.
    expect(open("2026-12-01", "full")).toBe("wide");
    const template = createTemplate(doc);
    const home = page(openJournal(doc, "2026-12-01", "").id).parent as string;
    setDefaultTemplate(doc, home, template);
    expect(open("2026-12-04", "full")).toBe("full");
    setPageWidth(doc, template, "narrow");
    expect(open("2026-12-05", "full")).toBe("narrow");
  });

  it("follows the person in the scratchpad, and stays once filed", () => {
    const { doc, width } = workspace("wide");
    expect(width(createScratchpadNote(doc))).toBe("wide");
    const note = createScratchpadNote(doc, 7, "2026-12-01", "full");
    expect(width(note)).toBe("full");
    expect(fileNote(doc, note, { parent: null, index: 0 })).toBe(true);
    expect(width(note)).toBe("full");
  });
});
