import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import {
  addTag,
  addToCollection,
  type CollectionRecord,
  CREATED_COLUMN,
  collectionPages,
  createCollection,
  createPage,
  createProperty,
  createTag,
  deleteCollection,
  readCollections,
  readProperties,
  readTags,
  readTree,
  removeFromCollection,
  renameCollection,
  setCollectionMatch,
  setCollectionRules,
  setCollectionSort,
  setPropertyValue,
  TAGS_COLUMN,
} from "./index.ts";
import { pagesOf } from "./schema.ts";

function setup() {
  const doc = new Y.Doc();
  const [plan, notes, recette, vieux] = ["Plan", "Notes", "Recette", "Vieux"].map((title) =>
    createPage(doc, { title }),
  ) as [string, string, string, string];
  const projet = createTag(doc, "projet");
  const cuisine = createTag(doc, "cuisine");
  addTag(doc, plan, projet);
  addTag(doc, notes, projet);
  addTag(doc, recette, cuisine);
  const status = createProperty(doc, "Avancement", "number");
  setPropertyValue(doc, plan, status, 80);
  setPropertyValue(doc, notes, status, 20);
  (pagesOf(doc).get(vieux) as Y.Map<unknown>).set("createdAt", Date.UTC(2020, 0, 15, 12));
  const pages = (c: CollectionRecord | undefined) =>
    collectionPages(c as CollectionRecord, readTree(doc), readProperties(doc), readTags(doc)).map(
      (p) => p.title,
    );
  const get = (id: string) => readCollections(doc).find((c) => c.id === id);
  return { doc, plan, notes, recette, vieux, projet, status, pages, get };
}

describe("collections (ADR 0020)", () => {
  it("gathers the pages matching all rules, plus the manual list", () => {
    const { doc, recette, projet, status, pages, get } = setup();
    const id = createCollection(doc, "  Projets  ");
    expect(get(id)?.name).toBe("Projets");
    expect(pages(get(id))).toEqual([]); // no rule: manual list only
    setCollectionRules(doc, id, [{ property: TAGS_COLUMN, op: "contains", value: projet }]);
    expect(pages(get(id))).toEqual(["Plan", "Notes"]);
    setCollectionRules(doc, id, [
      { property: TAGS_COLUMN, op: "contains", value: projet },
      { property: status, op: "gt", value: 50 },
    ]);
    expect(pages(get(id))).toEqual(["Plan"]);
    addToCollection(doc, id, recette);
    expect(pages(get(id))).toEqual(["Plan", "Recette"]);
    removeFromCollection(doc, id, recette);
    expect(pages(get(id))).toEqual(["Plan"]);
  });

  it("can match any rule, by title or creation day, and sorts", () => {
    const { doc, status, pages, get } = setup();
    const id = createCollection(doc, "Divers", {
      rules: [
        { property: "title", op: "contains", value: "RECET" },
        { property: CREATED_COLUMN, op: "before", value: "2021-01-01" },
      ],
    });
    expect(pages(get(id))).toEqual([]);
    setCollectionMatch(doc, id, "any");
    expect(pages(get(id))).toEqual(["Recette", "Vieux"]);
    setCollectionRules(doc, id, [{ property: status, op: "notEmpty" }]);
    setCollectionSort(doc, id, { property: status, direction: "asc" });
    expect(pages(get(id))).toEqual(["Notes", "Plan"]);
    setCollectionSort(doc, id, { property: "title", direction: "desc" });
    expect(pages(get(id))).toEqual(["Plan", "Notes"]);
  });

  it("ignores rules on deleted tags or properties, never lists trashed pages", () => {
    const { doc, plan, pages, get } = setup();
    const id = createCollection(doc, "X", {
      rules: [
        { property: TAGS_COLUMN, op: "contains", value: "00000000-0000-4000-8000-000000000000" },
      ],
      pages: [plan],
    });
    expect(pages(get(id))).toEqual(["Plan"]);
    (pagesOf(doc).get(plan) as Y.Map<unknown>).set("trashedAt", 1);
    expect(pages(get(id))).toEqual([]);
    renameCollection(doc, id, "Y");
    expect(get(id)?.name).toBe("Y");
    deleteCollection(doc, id);
    expect(readCollections(doc)).toEqual([]);
  });

  it("keeps pages added offline on two devices", () => {
    const { doc, plan, notes, get, pages } = setup();
    const id = createCollection(doc, "Partagée");
    const other = new Y.Doc();
    Y.applyUpdate(other, Y.encodeStateAsUpdate(doc));
    addToCollection(doc, id, plan);
    addToCollection(other, id, notes);
    Y.applyUpdate(doc, Y.encodeStateAsUpdate(other));
    expect(pages(get(id))).toEqual(["Plan", "Notes"]);
  });
});
