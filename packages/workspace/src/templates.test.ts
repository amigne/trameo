import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { setCover } from "./covers.ts";
import { createFolder, createPage, setIcon, trashPage } from "./ops.ts";
import { addPropertyToPage, createProperty, setPropertyValue } from "./properties.ts";
import { addTag, createTag } from "./tags.ts";
import {
  copyTemplateAttributes,
  createFromTemplate,
  createTemplate,
  isContentEmpty,
  setDefaultTemplate,
  templateFromPage,
} from "./templates.ts";
import { readTree } from "./tree.ts";

describe("templates", () => {
  it("keeps templates out of the tree and copies them into new pages", () => {
    const doc = new Y.Doc();
    const amount = createProperty(doc, "Montant", "number");
    const due = createProperty(doc, "Échéance", "date");
    const invoice = createTemplate(doc, "Facture");
    setPropertyValue(doc, invoice, amount, 100);
    addPropertyToPage(doc, invoice, due);
    setIcon(doc, invoice, "🧾");
    const tag = createTag(doc, "Compta");
    addTag(doc, invoice, tag);

    let tree = readTree(doc);
    expect(tree.children(null)).toEqual([]);
    expect(tree.templates.map((t) => t.title)).toEqual(["Facture"]);
    expect(tree.tagged(new Set([tag]))).toEqual([]);

    const folder = createFolder(doc, { title: "Factures" });
    setDefaultTemplate(doc, folder, invoice);
    const page = createFromTemplate(doc, invoice, { parent: folder });
    tree = readTree(doc);
    expect(tree.get(folder)?.defaultTemplate).toBe(invoice);
    const made = tree.get(page);
    expect(made?.isTemplate).toBe(false);
    expect(made?.parent).toBe(folder);
    expect(made?.props).toEqual({ [amount]: 100, [due]: null });
    expect(made?.icon).toBe("🧾");
    expect(made?.tags).toEqual([tag]);

    trashPage(doc, invoice);
    expect(readTree(doc).templates).toEqual([]);
    expect(readTree(doc).trash.map((t) => t.id)).toEqual([invoice]);
  });

  it("merges into an existing page and makes a template from a page", () => {
    const doc = new Y.Doc();
    const status = createProperty(doc, "Statut", "text");
    const note = createProperty(doc, "Note", "text");
    const template = createTemplate(doc, "Suivi");
    setPropertyValue(doc, template, status, "À faire");
    setPropertyValue(doc, template, note, "—");
    setCover(doc, template, { fileId: null, name: null, url: "https://e.org/a.jpg", position: 50 });
    const page = createPage(doc, { title: "Existante", icon: "📌" });
    setPropertyValue(doc, page, status, "Fait");

    copyTemplateAttributes(doc, template, page, true);
    const merged = readTree(doc).get(page);
    expect(merged?.props).toEqual({ [status]: "Fait", [note]: "—" });
    expect(merged?.icon).toBe("📌");
    expect(merged?.cover?.url).toBe("https://e.org/a.jpg");

    const again = templateFromPage(doc, page, "Copie");
    expect(readTree(doc).get(again)).toMatchObject({ isTemplate: true, title: "Copie" });
    expect(readTree(doc).get(again)?.props).toEqual({ [status]: "Fait", [note]: "—" });
  });

  it("tells an empty content document", () => {
    const content = new Y.Doc();
    expect(isContentEmpty(content)).toBe(true);
    const fragment = content.getXmlFragment("content");
    fragment.insert(0, [new Y.XmlElement("paragraph")]);
    expect(isContentEmpty(content)).toBe(true);
    (fragment.get(0) as Y.XmlElement).insert(0, [new Y.XmlText("x")]);
    expect(isContentEmpty(content)).toBe(false);
  });
});
