import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import {
  createFromTemplate,
  createPage,
  createProperty,
  createTemplate,
  readTree,
  renderTemplate,
  setPropertyValue,
  setTemplateParent,
  templateChain,
} from "./index.ts";

function paragraph(text: string, attributes?: Record<string, unknown>): Y.XmlElement {
  const p = new Y.XmlElement("paragraph");
  const t = new Y.XmlText();
  t.insert(0, text, attributes);
  p.insert(0, [t]);
  return p;
}

function contentDoc(...blocks: Y.XmlElement[]): Y.Doc {
  const doc = new Y.Doc();
  doc.getXmlFragment("content").insert(0, blocks);
  return doc;
}

function texts(doc: Y.Doc): string[] {
  return doc
    .getXmlFragment("content")
    .toArray()
    .map((node) => ((node as Y.XmlElement).get(0) as Y.XmlText | undefined)?.toString() ?? "");
}

const vars = { date: "4 décembre 2026", time: "14:05", title: "Réunion", author: "Ada" };

describe("template content (#19, #32)", () => {
  it("expands {{PARENT}} recursively and fills the variables, formatting kept", () => {
    const docs = new Map<string, Y.Doc>([
      ["grand", contentDoc(paragraph("Charte du {{date}}"))],
      ["parent", contentDoc(paragraph("Avant"), paragraph(" {{ PARENT }} "), paragraph("Après"))],
      [
        "child",
        contentDoc(
          paragraph("{{parent}}"),
          paragraph("Par {{author}} : {{title}} {{auteur}}", { bold: true }),
        ),
      ],
    ]);
    const parents: Record<string, string | null> = {
      child: "parent",
      parent: "grand",
      grand: null,
    };
    const out = renderTemplate(
      "child",
      (id) => docs.get(id)?.getXmlFragment("content") ?? null,
      (id) => parents[id] ?? null,
      vars,
    );
    expect(texts(out)).toEqual([
      "Avant",
      "Charte du 4 décembre 2026",
      "Après",
      "<bold>Par Ada : Réunion {{auteur}}</bold>",
    ]);
    // The templates themselves are left as they are.
    expect(texts(docs.get("child") as Y.Doc)[0]).toBe("{{parent}}");
  });

  it("drops the macro without a parent or in a cycle", () => {
    const docs = new Map([
      ["a", contentDoc(paragraph("A"), paragraph("{{PARENT}}"))],
      ["b", contentDoc(paragraph("B"), paragraph("{{PARENT}}"))],
    ]);
    const out = renderTemplate(
      "a",
      (id) => docs.get(id)?.getXmlFragment("content") ?? null,
      (id) => (id === "a" ? "b" : "a"),
      vars,
    );
    expect(texts(out)).toEqual(["A", "B"]);
  });

  it("inherits the properties of the parent template, the child's winning", () => {
    const doc = new Y.Doc();
    const parent = createTemplate(doc, "Base");
    const child = createTemplate(doc, "Compte rendu");
    const other = createPage(doc, { title: "Page" });
    const status = createProperty(doc, "Statut", "text");
    const lieu = createProperty(doc, "Lieu", "text");
    setPropertyValue(doc, parent, status, "Brouillon");
    setPropertyValue(doc, parent, lieu, "Genève");
    setPropertyValue(doc, child, status, "À relire");
    expect(setTemplateParent(doc, readTree(doc), child, parent)).toBe(true);
    // A cycle is refused, and an ordinary page is not a template.
    expect(setTemplateParent(doc, readTree(doc), parent, child)).toBe(false);
    expect(templateChain(readTree(doc), child)).toEqual([parent, child]);
    const page = createFromTemplate(doc, child);
    const props = readTree(doc).get(page)?.props ?? {};
    expect(props[status]).toBe("À relire");
    expect(props[lieu]).toBe("Genève");
    expect(other).toBeTruthy();
  });
});
