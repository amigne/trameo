import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { setCover } from "./covers.ts";
import {
  createColumn,
  createDatabase,
  createRow,
  createRowTemplate,
  databaseRows,
} from "./database.ts";
import { copyDatabaseDocument, copyPageContent, duplicateItem } from "./duplicate.ts";
import { createFolder, createPage, setDescription, setIcon, setLocked, trashPage } from "./ops.ts";
import { createProperty, rawValues, readProperties, setPropertyValue } from "./properties.ts";
import { pagesOf } from "./schema.ts";
import { addTag, createTag } from "./tags.ts";
import { setDefaultTemplate } from "./templates.ts";
import { readTree } from "./tree.ts";
import { createView, readViews } from "./views.ts";

function paragraph(text: string): Y.XmlElement {
  const p = new Y.XmlElement("paragraph");
  const content = new Y.XmlText();
  content.insert(0, text);
  p.insert(0, [content]);
  return p;
}

function element(name: string, attrs: Record<string, string>): Y.XmlElement {
  const node = new Y.XmlElement(name);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  return node;
}

const FILE = "0f8e6b8a-1c2d-4e5f-8a9b-0c1d2e3f4a5b";

describe("duplicate", () => {
  it("copies a page right after the original, attributes but not dates or lock", () => {
    const doc = new Y.Doc();
    const folder = createFolder(doc, { title: "Projets" });
    const page = createPage(doc, { parent: folder, title: "Plan" });
    const next = createPage(doc, { parent: folder, title: "Suite" });
    const amount = createProperty(doc, "Montant", "number");
    setPropertyValue(doc, page, amount, 12);
    const tag = createTag(doc, "Important");
    addTag(doc, page, tag);
    setIcon(doc, page, "📌");
    setCover(doc, page, { fileId: FILE, name: "a.png", url: null, position: 40 });
    setDescription(doc, page, "Le plan");
    setLocked(doc, page, true);
    pagesOf(doc).get(page)?.set("journal", "2026-12-06");
    createPage(doc, { parent: page, title: "Sous-page" });

    const copy = duplicateItem(doc, page);
    const tree = readTree(doc);
    expect(tree.children(folder).map((p) => p.title)).toEqual(["Plan", "Plan (copy)", "Suite"]);
    const made = tree.get(copy.id);
    expect(made?.props).toEqual({ [amount]: 12 });
    expect(made?.tags).toEqual([tag]);
    expect(made?.icon).toBe("📌");
    expect(made?.cover).toMatchObject({ fileId: FILE });
    expect(made?.description).toBe("Le plan");
    expect(made?.locked).toBe(false);
    expect(made?.journal).toBeNull();
    // Without subpages.
    expect(tree.children(copy.id)).toEqual([]);
    expect(copy.pages).toEqual([page]);
    expect(tree.get(next)?.title).toBe("Suite");
  });

  it("copies subpages, trash left out, and remaps their references in the content", () => {
    const doc = new Y.Doc();
    const page = createPage(doc, { title: "Guide" });
    const child = createPage(doc, { parent: page, title: "Chapitre" });
    const grandchild = createPage(doc, { parent: child, title: "Section" });
    const trashed = createPage(doc, { parent: page, title: "Brouillon" });
    trashPage(doc, trashed);
    const outside = createPage(doc, { title: "Ailleurs" });

    const copy = duplicateItem(doc, page, { withChildren: true });
    const tree = readTree(doc);
    const childCopy = copy.copies.get(child) as string;
    expect(tree.children(copy.id).map((p) => p.title)).toEqual(["Chapitre"]);
    expect(tree.children(childCopy).map((p) => p.title)).toEqual(["Section"]);
    expect(copy.copies.has(trashed)).toBe(false);
    expect(copy.pages).toEqual([page, child, grandchild]);

    const from = new Y.Doc();
    from
      .getXmlFragment("content")
      .insert(0, [
        paragraph("Texte"),
        element("pageLink", { pageId: child, title: "Chapitre" }),
        element("pageLink", { pageId: outside, title: "Ailleurs" }),
        element("image", { fileId: "f2" }),
        element("syncedBlock", { syncId: "s1" }),
      ]);
    const to = new Y.Doc();
    copyPageContent(from, to, copy.copies);
    const nodes = to.getXmlFragment("content").toArray() as Y.XmlElement[];
    expect(nodes.map((n) => n.nodeName)).toEqual([
      "paragraph",
      "pageLink",
      "pageLink",
      "image",
      "syncedBlock",
    ]);
    expect(nodes[1]?.getAttribute("pageId")).toBe(childCopy);
    expect(nodes[2]?.getAttribute("pageId")).toBe(outside);
    expect(nodes[3]?.getAttribute("fileId")).toBe("f2");
    expect(nodes[4]?.getAttribute("syncId")).toBe("s1");
    // The two documents stay independent.
    (from.getXmlFragment("content").get(0) as Y.XmlElement).delete(0, 1);
    expect(to.getXmlFragment("content").get(0)?.toString()).toContain("Texte");
  });

  it("never overwrites content already there", () => {
    const from = new Y.Doc();
    from.getXmlFragment("content").insert(0, [paragraph("A")]);
    const to = new Y.Doc();
    to.getXmlFragment("content").insert(0, [paragraph("B")]);
    copyPageContent(from, to, new Map());
    expect(to.getXmlFragment("content").length).toBe(1);
    expect(to.getXmlFragment("content").toString()).toContain("B");
  });

  it("copies a database: columns, views and row templates, rows on demand", () => {
    const root = new Y.Doc();
    const db = new Y.Doc();
    const base = createDatabase(root, { title: "Tâches" });
    const status = createColumn(db, "Statut", "text");
    const view = createView(db, "board", "Tableau");
    const a = createRow(root, db, base, { title: "Écrire" });
    setPropertyValue(db, a, status, "En cours");
    const template = createRowTemplate(root, db, base, "Bug");
    setPropertyValue(db, template, status, "À trier");
    setDefaultTemplate(root, base, template);

    const empty = duplicateItem(root, base);
    let tree = readTree(root);
    expect(databaseRows(tree, empty.id)).toEqual([]);
    const templateCopy = empty.copies.get(template) as string;
    expect(tree.rowTemplates(empty.id).map((t) => t.id)).toEqual([templateCopy]);
    expect(tree.get(empty.id)?.defaultTemplate).toBe(templateCopy);
    expect(empty.databases).toEqual([base]);
    expect(empty.pages).toEqual([template]);
    const emptyDb = new Y.Doc();
    copyDatabaseDocument(db, emptyDb, empty.copies);
    expect(readProperties(emptyDb).properties.map((p) => p.id)).toEqual([status]);
    expect(readViews(emptyDb).map((v) => v.id)).toEqual(readViews(db).map((v) => v.id));
    expect(readViews(emptyDb).some((v) => v.id === view)).toBe(true);
    expect([...pagesOf(emptyDb).keys()]).toEqual([templateCopy]);

    const full = duplicateItem(root, base, { withChildren: true });
    tree = readTree(root);
    const rowCopy = full.copies.get(a) as string;
    expect(databaseRows(tree, full.id).map((r) => r.title)).toEqual(["Écrire"]);
    const fullDb = new Y.Doc();
    copyDatabaseDocument(db, fullDb, full.copies);
    expect(rawValues(pagesOf(fullDb).get(rowCopy) as Y.Map<unknown>)).toEqual({
      [status]: "En cours",
    });
    // The original keeps its rows and values.
    expect(databaseRows(tree, base).map((r) => r.id)).toEqual([a]);
    expect(rawValues(pagesOf(db).get(a) as Y.Map<unknown>)).toEqual({ [status]: "En cours" });
  });

  it("copies the values of a row duplicated alone, in the same database document", () => {
    const root = new Y.Doc();
    const db = new Y.Doc();
    const base = createDatabase(root, { title: "Tâches" });
    const status = createColumn(db, "Statut", "text");
    const a = createRow(root, db, base, { title: "Écrire" });
    setPropertyValue(db, a, status, "Fait");
    const copy = duplicateItem(root, a);
    expect(copy.rowOf).toBe(base);
    copyDatabaseDocument(db, db, copy.copies);
    expect(databaseRows(readTree(root), base).map((r) => r.title)).toEqual([
      "Écrire",
      "Écrire (copy)",
    ]);
    expect(rawValues(pagesOf(db).get(copy.id) as Y.Map<unknown>)).toEqual({ [status]: "Fait" });
    expect(readProperties(db).properties).toHaveLength(1);
  });

  it("copies the inline database of a page with its subpages and points the block to it", () => {
    const root = new Y.Doc();
    const page = createPage(root, { title: "Suivi" });
    const base = createDatabase(root, { parent: page, title: "Tâches" });
    const copy = duplicateItem(root, page, { withChildren: true });
    const baseCopy = copy.copies.get(base) as string;
    expect(copy.databases).toEqual([base]);

    const from = new Y.Doc();
    from.getXmlFragment("content").insert(0, [element("database", { databaseId: base })]);
    const to = new Y.Doc();
    copyPageContent(from, to, copy.copies);
    expect((to.getXmlFragment("content").get(0) as Y.XmlElement).getAttribute("databaseId")).toBe(
      baseCopy,
    );
  });

  it("refuses folders and items in the trash", () => {
    const doc = new Y.Doc();
    const folder = createFolder(doc);
    const page = createPage(doc);
    trashPage(doc, page);
    expect(() => duplicateItem(doc, folder)).toThrow();
    expect(() => duplicateItem(doc, page)).toThrow();
  });
});
