import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import {
  addOption,
  addPropertyToPage,
  clearPropertyValue,
  createPage,
  createProperty,
  deleteOption,
  deleteProperty,
  mergeProperty,
  moveProperty,
  normalizeValue,
  optionUsage,
  pagesOf,
  propertyUsage,
  rawValues,
  readProperties,
  readTree,
  removePropertyFromPage,
  renameOption,
  renameProperty,
  setFormula,
  setPropertyDisplay,
  setPropertyValue,
  setRelationTarget,
  setSingle,
} from "./index.ts";

function exchange(a: Y.Doc, b: Y.Doc): void {
  const toB = Y.encodeStateAsUpdate(a, Y.encodeStateVector(b));
  const toA = Y.encodeStateAsUpdate(b, Y.encodeStateVector(a));
  Y.applyUpdate(b, toB);
  Y.applyUpdate(a, toA);
}

function fork(doc: Y.Doc): Y.Doc {
  const copy = new Y.Doc();
  Y.applyUpdate(copy, Y.encodeStateAsUpdate(doc));
  return copy;
}

function values(doc: Y.Doc, pageId: string) {
  const page = readTree(doc).get(pageId);
  return Object.fromEntries(readProperties(doc).values(page?.props ?? {}));
}

describe("workspace properties", () => {
  it("creates, renames, orders and deletes definitions", () => {
    const doc = new Y.Doc();
    const status = createProperty(doc, "  Statut ", "select");
    const due = createProperty(doc, "Échéance", "date");
    expect(createProperty(doc, "statut", "select")).toBe(status);
    expect(readProperties(doc).properties.map((p) => p.name)).toEqual(["Statut", "Échéance"]);
    moveProperty(doc, due, 0);
    expect(readProperties(doc).properties.map((p) => p.id)).toEqual([due, status]);
    expect(renameProperty(doc, due, "Statut")).toBe("taken");
    expect(renameProperty(doc, due, "Date limite")).toBe("renamed");
    setPropertyDisplay(doc, due, "always");
    expect(readProperties(doc).get(due)?.display).toBe("always");
    setPropertyDisplay(doc, due, "filled");
    expect(readProperties(doc).get(due)?.display).toBe("filled");

    const page = createPage(doc, { title: "Tâche" });
    setPropertyValue(doc, page, due, { start: "2026-09-03" });
    deleteProperty(doc, due);
    expect(readProperties(doc).get(due)).toBeUndefined();
    expect(readTree(doc).get(page)?.props).toEqual({});
  });

  it("stores and validates values per type", () => {
    const doc = new Y.Doc();
    const page = createPage(doc, { title: "Page" });
    const text = createProperty(doc, "Note", "text");
    const num = createProperty(doc, "Montant", "number");
    const done = createProperty(doc, "Fait", "checkbox");
    const when = createProperty(doc, "Quand", "date");
    const tags = createProperty(doc, "Thèmes", "multiSelect");
    const a = addOption(doc, tags, "Alpha");
    const b = addOption(doc, tags, "Bêta");
    expect(addOption(doc, tags, "alpha")).toBe(a);

    setPropertyValue(doc, page, text, "Bonjour");
    setPropertyValue(doc, page, num, 450.5);
    setPropertyValue(doc, page, done, false);
    setPropertyValue(doc, page, when, { start: "2026-09-03T12:30Z", end: "2026-09-03T14:00Z" });
    setPropertyValue(doc, page, tags, [a, b, a]);
    expect(values(doc, page)).toEqual({
      [text]: "Bonjour",
      [num]: 450.5,
      [done]: false,
      [when]: { start: "2026-09-03T12:30Z", end: "2026-09-03T14:00Z" },
      [tags]: [a, b],
    });

    // Invalid values are refused on write and ignored on read.
    setPropertyValue(doc, page, num, Number.NaN);
    expect(values(doc, page)[num]).toBeUndefined();
    const property = readProperties(doc).get(when);
    if (!property) throw new Error("missing");
    expect(normalizeValue(property, { start: "demain" })).toBeUndefined();
    expect(normalizeValue(property, "2026-09-03")).toBeUndefined();

    deleteOption(doc, tags, a);
    expect(values(doc, page)[tags]).toEqual([b]);
    deleteOption(doc, tags, b);
    expect(values(doc, page)[tags]).toBeUndefined();
    // The page still carries the property, empty (ADR 0017).
    const entry = pagesOf(doc).get(page) as Y.Map<unknown>;
    expect(
      readProperties(doc)
        .carried(rawValues(entry))
        .map((p) => p.id),
    ).toContain(tags);
  });

  it("lets each page carry its own properties, empty ones included (ADR 0017)", () => {
    const doc = new Y.Doc();
    const a = createPage(doc, { title: "A" });
    const b = createPage(doc, { title: "B" });
    const status = createProperty(doc, "Statut", "text");
    const due = createProperty(doc, "Échéance", "date");
    const carried = (page: string) =>
      readProperties(doc)
        .carried(rawValues(pagesOf(doc).get(page) as Y.Map<unknown>))
        .map((p) => p.name);

    addPropertyToPage(doc, a, due);
    setPropertyValue(doc, a, status, "Ouvert");
    expect(carried(a)).toEqual(["Statut", "Échéance"]);
    expect(carried(b)).toEqual([]);

    clearPropertyValue(doc, a, status);
    expect(carried(a)).toEqual(["Statut", "Échéance"]);
    expect(readProperties(doc).values(rawValues(pagesOf(doc).get(a) as Y.Map<unknown>)).size).toBe(
      0,
    );

    // Adding again keeps a value; removing drops the property.
    setPropertyValue(doc, a, status, "Fermé");
    addPropertyToPage(doc, a, status);
    expect(values(doc, a)[status]).toBe("Fermé");
    removePropertyFromPage(doc, a, status);
    expect(carried(a)).toEqual(["Échéance"]);
  });

  it("keeps both values filled offline on two devices", () => {
    const a = new Y.Doc();
    const page = createPage(a, { title: "Page" });
    const note = createProperty(a, "Note", "text");
    const amount = createProperty(a, "Montant", "number");
    const b = fork(a);
    setPropertyValue(a, page, note, "écrit sur A");
    setPropertyValue(b, page, amount, 12);
    exchange(a, b);
    expect(values(a, page)).toEqual({ [note]: "écrit sur A", [amount]: 12 });
    expect(values(b, page)).toEqual(values(a, page));
  });

  it("keeps a property of an unknown type without showing values", () => {
    const doc = new Y.Doc();
    const page = createPage(doc, { title: "Page" });
    const entry = new Y.Map<unknown>();
    entry.set("name", "Formule");
    entry.set("type", "formula");
    entry.set("order", "a0");
    doc.getMap("properties").set("0b5d8f8e-1111-4c4c-8d8d-aaaaaaaaaaaa", entry);
    doc
      .getMap<Y.Map<unknown>>("pages")
      .get(page)
      ?.set("prop:0b5d8f8e-1111-4c4c-8d8d-aaaaaaaaaaaa", { anything: 1 });
    expect(readProperties(doc).properties[0]?.type).toBe("formula");
    expect(values(doc, page)).toEqual({});
  });

  it("merges two properties of the same type (ADR 0017)", () => {
    const doc = new Y.Doc();
    const a = createPage(doc, { title: "A" });
    const b = createPage(doc, { title: "B" });
    const c = createPage(doc, { title: "C" });
    const status = createProperty(doc, "Statut", "select");
    const etat = createProperty(doc, "État", "select");
    const open = addOption(doc, status, "Ouvert");
    const openToo = addOption(doc, etat, "ouvert");
    const closed = addOption(doc, etat, "Fermé");
    setPropertyValue(doc, a, etat, openToo);
    setPropertyValue(doc, b, etat, closed);
    setPropertyValue(doc, b, status, open);
    addPropertyToPage(doc, c, etat);
    expect(propertyUsage(readTree(doc).pages.values()).get(etat)).toBe(3);

    expect(mergeProperty(doc, etat, status)).toEqual({ moved: 2, conflicts: 1 });
    const after = readProperties(doc);
    expect(after.get(etat)).toBeUndefined();
    expect(after.get(status)?.options.map((o) => o.name)).toEqual(["Fermé", "Ouvert"]);
    expect(values(doc, a)[status]).toBe(open);
    expect(values(doc, b)[status]).toBe(open);
    const tree = readTree(doc);
    expect(tree.get(c)?.props).toEqual({ [status]: null });
    expect(() => mergeProperty(doc, status, createProperty(doc, "N", "number"))).toThrow();
  });
});

describe("person properties (#23)", () => {
  it("keeps account ids only, once each", () => {
    const person = { type: "person", options: [] } as const;
    const ada = "00000000-0000-4000-8000-00000000000a";
    expect(normalizeValue(person, [ada, "Ada", ada, 3])).toEqual([ada]);
    expect(normalizeValue(person, [])).toBeUndefined();
    expect(normalizeValue(person, ada)).toBeUndefined();
  });

  it("can be limited to one person", () => {
    const doc = new Y.Doc();
    const p = createProperty(doc, "Responsable", "person");
    expect(readProperties(doc).get(p)?.single).toBe(false);
    setSingle(doc, p, true);
    expect(readProperties(doc).get(p)?.single).toBe(true);
    setSingle(doc, p, false);
    expect(propertiesOfDoc(doc, p).has("single")).toBe(false);
  });
});

describe("relation properties (#318)", () => {
  const page = "00000000-0000-4000-8000-0000000000a1";

  it("keeps page ids only, once each", () => {
    const relation = { type: "relation", options: [] } as const;
    expect(normalizeValue(relation, [page, "Lancement", page, 3])).toEqual([page]);
    expect(normalizeValue(relation, [])).toBeUndefined();
    expect(normalizeValue(relation, page)).toBeUndefined();
  });

  it("links to any page or to the rows of a database", () => {
    const doc = new Y.Doc();
    const p = createProperty(doc, "Projet", "relation");
    expect(readProperties(doc).get(p)?.relationTo).toBeNull();
    setRelationTarget(doc, p, page);
    expect(readProperties(doc).get(p)?.relationTo).toBe(page);
    setRelationTarget(doc, p, null);
    expect(propertiesOfDoc(doc, p).has("relationTo")).toBe(false);
  });

  it("gives pages' titles to formulas", () => {
    const doc = new Y.Doc();
    const p = createProperty(doc, "Projet", "relation");
    const f = createProperty(doc, "Résumé", "formula");
    setFormula(doc, f, 'prop("Projet")');
    const values = readProperties(doc).values({ [p]: [page] }, undefined, {
      titles: (id) => (id === page ? "Lancement" : ""),
    });
    expect(values.get(f)).toBe("Lancement");
  });
});

function propertiesOfDoc(doc: Y.Doc, id: string): Y.Map<unknown> {
  return doc.getMap<Y.Map<unknown>>("properties").get(id) as Y.Map<unknown>;
}

describe("files properties (#24)", () => {
  it("keeps workspace files and links, once each, in order", () => {
    const files = { type: "files", options: [] } as const;
    const photo = "00000000-0000-4000-8000-0000000000a1";
    expect(
      normalizeValue(files, [
        { fileId: photo, name: " photo.png ", type: "image/png" },
        { fileId: photo, name: "again" },
        { url: "https://example.org/a.pdf", name: "A" },
        { url: "javascript:alert(1)", name: "x" },
        { name: "rien" },
      ]),
    ).toEqual([
      { fileId: photo, name: "photo.png", type: "image/png" },
      { url: "https://example.org/a.pdf", name: "A" },
    ]);
    expect(normalizeValue(files, [])).toBeUndefined();
  });
});

describe("options of a select (#392)", () => {
  it("are listed by name, case, accents and numbers as people read them", () => {
    const doc = new Y.Doc();
    const tags = createProperty(doc, "Tags", "multiSelect");
    for (const name of ["zèbre", "Étape 10", "alpha", "Étape 2", "Bravo"])
      addOption(doc, tags, name);
    expect(
      readProperties(doc)
        .get(tags)
        ?.options.map((o) => o.name),
    ).toEqual(["alpha", "Bravo", "Étape 2", "Étape 10", "zèbre"]);
  });

  it("are renamed everywhere, a name in use or empty being refused", () => {
    const doc = new Y.Doc();
    const page = createPage(doc, { title: "Page" });
    const status = createProperty(doc, "Status", "select");
    const open = addOption(doc, status, "Opne");
    addOption(doc, status, "Closed");
    setPropertyValue(doc, page, status, open);

    expect(renameOption(doc, status, open, "  Open ")).toBe("renamed");
    const options = () =>
      readProperties(doc)
        .get(status)
        ?.options.map((o) => o.name);
    expect(options()).toEqual(["Closed", "Open"]);
    expect(values(doc, page)[status]).toBe(open);

    expect(renameOption(doc, status, open, "closed")).toBe("taken");
    expect(renameOption(doc, status, open, "   ")).toBe("empty");
    expect(renameOption(doc, status, open, "Open")).toBe("unchanged");
    expect(renameOption(doc, status, open, "OPEN")).toBe("renamed");
    expect(options()).toEqual(["Closed", "OPEN"]);
  });

  it("count the pages that have them", () => {
    const doc = new Y.Doc();
    const tags = createProperty(doc, "Tags", "multiSelect");
    const a = addOption(doc, tags, "A");
    const b = addOption(doc, tags, "B");
    const c = addOption(doc, tags, "C");
    const one = createPage(doc, { title: "One" });
    const two = createPage(doc, { title: "Two" });
    createPage(doc, { title: "Three" });
    setPropertyValue(doc, one, tags, [a, b]);
    setPropertyValue(doc, two, tags, [a]);
    const usage = optionUsage(doc, tags);
    expect([usage.get(a), usage.get(b), usage.get(c)]).toEqual([2, 1, undefined]);
    setPropertyValue(doc, two, tags, [b]);
    expect(optionUsage(doc, tags).get(a)).toBe(1);
  });
});
