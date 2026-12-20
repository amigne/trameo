import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import {
  createFromTemplate,
  createPage,
  createProperty,
  createTemplate,
  expandTemplate,
  MAX_TEMPLATE_BLOCKS,
  MAX_TEMPLATE_SIZE,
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

describe("template expansion bound (#456)", () => {
  const chain = Array.from({ length: 10 }, (_, i) => `t${i}`);
  const parentOf = (id: string) => {
    const at = chain.indexOf(id);
    return at > 0 ? (chain[at - 1] ?? null) : null;
  };

  it("stops after a bounded number of blocks", () => {
    // Ten templates, each repeating {{PARENT}} ten times: 10^10 blocks unbounded.
    const docs = new Map(
      chain.map((id) => [
        id,
        contentDoc(
          ...Array.from({ length: 10 }, () => [paragraph("{{PARENT}}"), paragraph("own")]).flat(),
        ),
      ]),
    );
    const start = performance.now();
    const blocks = expandTemplate(
      "t9",
      (id) => docs.get(id)?.getXmlFragment("content") ?? null,
      parentOf,
    );
    expect(performance.now() - start).toBeLessThan(500);
    expect(blocks.length).toBeGreaterThan(0);
    expect(blocks.length).toBeLessThanOrEqual(MAX_TEMPLATE_BLOCKS);
  });

  it("does not walk forever through {{PARENT}} lines alone", () => {
    const docs = new Map(
      chain.map((id) => [
        id,
        contentDoc(...Array.from({ length: 10 }, () => paragraph("{{PARENT}}"))),
      ]),
    );
    const start = performance.now();
    const blocks = expandTemplate(
      "t9",
      (id) => docs.get(id)?.getXmlFragment("content") ?? null,
      parentOf,
    );
    expect(performance.now() - start).toBeLessThan(500);
    expect(blocks).toEqual([]);
  });

  it("counts a large block for its size (#522)", () => {
    // One large list, repeated through a chain of templates each holding {{PARENT}} twice.
    const list = new Y.XmlElement("bulletList");
    list.insert(
      0,
      Array.from({ length: 3000 }, (_, n) => {
        const item = new Y.XmlElement("listItem");
        item.insert(0, [paragraph(`item ${n} ${"x".repeat(40)}`)]);
        return item;
      }),
    );
    const ids = Array.from({ length: 13 }, (_, i) => `s${i}`);
    const docs = new Map(
      ids.map((id, i) => [
        id,
        i === 0 ? contentDoc(list) : contentDoc(paragraph("{{PARENT}}"), paragraph("{{PARENT}}")),
      ]),
    );
    const start = performance.now();
    const blocks = expandTemplate(
      "s12",
      (id) => docs.get(id)?.getXmlFragment("content") ?? null,
      (id) => {
        const at = ids.indexOf(id);
        return at > 0 ? (ids[at - 1] ?? null) : null;
      },
    );
    expect(performance.now() - start).toBeLessThan(5000);
    expect(blocks.length).toBeGreaterThan(0);
    const size = blocks.reduce((sum, block) => sum + block.toJSON().length, 0);
    expect(size).toBeLessThanOrEqual(MAX_TEMPLATE_SIZE);
  });
});
