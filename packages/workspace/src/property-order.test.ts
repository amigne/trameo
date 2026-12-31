import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { createDatabase, createRow, createRowFromTemplate, createRowTemplate } from "./database.ts";
import { restoreEntry } from "./history.ts";
import { createPage } from "./ops.ts";
import { addPropertyToPage, createProperty, mergeProperty, readProperties } from "./properties.ts";
import { inPageOrder, placed, setPropertyOrder } from "./property-order.ts";
import { pagesOf } from "./schema.ts";
import {
  copyTemplateChain,
  createFromTemplate,
  createTemplate,
  setTemplateParent,
  templateFromPage,
} from "./templates.ts";
import { readTree } from "./tree.ts";

function workspace() {
  const doc = new Y.Doc();
  const [a, b, c, d] = ["A", "B", "C", "D"].map((name) => createProperty(doc, name, "text"));
  const ids = { a, b, c, d } as { a: string; b: string; c: string; d: string };
  const page = (...carried: string[]) => {
    const id = createPage(doc, { title: "P" });
    for (const property of carried) addPropertyToPage(doc, id, property);
    return id;
  };
  const own = (id: string) => readTree(doc).get(id)?.propertyOrder;
  const shown = (id: string) => {
    const record = readTree(doc).get(id);
    if (!record) return "";
    const carried = readProperties(doc).carried(record.props);
    return inPageOrder(carried, record.propertyOrder)
      .map((p) => p.name)
      .join("");
  };
  return { doc, ...ids, page, own, shown };
}

describe("the order of the properties in a page", () => {
  it("is the workspace's until the page has its own", () => {
    const { doc, a, b, c, d, page, own, shown } = workspace();
    const one = page(a, b, c);
    const other = page(a, b, c);
    expect(shown(one)).toBe("ABC");
    setPropertyOrder(doc, one, placed([a, b, c], c, a, false));
    expect(shown(one)).toBe("CAB");
    expect(shown(other)).toBe("ABC");
    // One added since goes at the end.
    addPropertyToPage(doc, one, d);
    expect(shown(one)).toBe("CABD");
    setPropertyOrder(doc, one, null);
    expect(shown(one)).toBe("ABCD");
    expect(own(one)).toEqual([]);
  });

  it("puts a property before or after another", () => {
    expect(placed(["a", "b", "c"], "a", "c", true)).toEqual(["b", "c", "a"]);
    expect(placed(["a", "b", "c"], "c", "b", false)).toEqual(["a", "c", "b"]);
    expect(placed(["a", "b"], "a", "a", true)).toEqual(["a", "b"]);
    expect(placed(["a", "b"], "x", "a", true)).toEqual(["a", "b"]);
  });

  it("ignores what is not an order, and the properties that are gone", () => {
    const { doc, a, b, page, own, shown } = workspace();
    const id = page(a, b);
    pagesOf(doc).get(id)?.set("propOrder", "b,a");
    expect(shown(id)).toBe("AB");
    pagesOf(doc).get(id)?.set("propOrder", [3, "gone", b, b, null]);
    expect(own(id)).toEqual(["gone", b]);
    expect(shown(id)).toBe("BA");
    pagesOf(doc).get(id)?.set("propOrder", ["gone"]);
    expect(shown(id)).toBe("AB");
  });

  it("follows two properties made one", () => {
    const { doc, a, b, c, page, own } = workspace();
    const id = page(a, b, c);
    const both = page(a, b, c);
    setPropertyOrder(doc, id, [c, b]);
    setPropertyOrder(doc, both, [c, b, a]);
    mergeProperty(doc, b, a);
    expect(own(id)).toEqual([c, a]);
    expect(own(both)).toEqual([c, a]);
  });

  it("comes back with a past version", () => {
    const { doc, a, b, page, own } = workspace();
    const id = page(a, b);
    expect(restoreEntry(doc, id, { title: "P", propOrder: [b, a] })).toBe(true);
    expect(own(id)).toEqual([b, a]);
  });
});

describe("the order of a template", () => {
  it("is copied to the pages made from it, its own before its parent's", () => {
    const { doc, a, b, c, page, own, shown } = workspace();
    const template = templateFromPage(doc, page(a, b, c), "T");
    expect(own(template)).toEqual([]);
    setPropertyOrder(doc, template, [c, b, a]);
    expect(shown(createFromTemplate(doc, template))).toBe("CBA");
    // The page has its own copy.
    const copy = createFromTemplate(doc, template);
    setPropertyOrder(doc, template, [b, c, a]);
    expect(shown(copy)).toBe("CBA");

    const child = createTemplate(doc, "Child");
    setTemplateParent(doc, readTree(doc), child, template);
    expect(shown(createFromTemplate(doc, child))).toBe("BCA");
    setPropertyOrder(doc, child, [a]);
    expect(shown(createFromTemplate(doc, child))).toBe("ABC");
  });

  it("does not move the properties a page already has", () => {
    const { doc, a, b, c, page, own, shown } = workspace();
    const template = templateFromPage(doc, page(a, b, c), "T");
    setPropertyOrder(doc, template, [c, b, a]);
    const apply = (id: string) => copyTemplateChain(doc, readTree(doc), template, id, true);
    const plain = page(a, b);
    apply(plain);
    expect(own(plain)).toEqual([]);
    expect(shown(plain)).toBe("ABC");
    const ordered = page(a, b);
    setPropertyOrder(doc, ordered, [b, a]);
    apply(ordered);
    expect(shown(ordered)).toBe("BAC");
    // A page without any takes the layout of the template.
    const empty = page();
    apply(empty);
    expect(shown(empty)).toBe("CBA");
  });

  it("goes from a row template to its rows, not from a workspace template", () => {
    const { doc, a, b, page, own } = workspace();
    const db = new Y.Doc();
    const base = createDatabase(doc, { title: "Base" });
    const row = createRow(doc, db, base);
    const template = createRowTemplate(doc, db, base, "Row");
    setPropertyOrder(doc, template, ["y", "x"]);
    expect(own(createRowFromTemplate(doc, db, base, template))).toEqual(["y", "x"]);
    expect(own(row)).toEqual([]);

    const parent = templateFromPage(doc, page(a, b), "T");
    setPropertyOrder(doc, parent, [b, a]);
    setPropertyOrder(doc, template, null);
    setTemplateParent(doc, readTree(doc), template, parent);
    expect(own(createRowFromTemplate(doc, db, base, template))).toEqual([]);
  });
});
